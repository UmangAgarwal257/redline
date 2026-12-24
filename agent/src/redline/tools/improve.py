"""/improve and /docs: committable suggestions that aren't bug fixes."""

from typing import Literal

from pydantic import BaseModel, Field

from redline.core.critique import _check_fix
from redline.core.diff import FileDiff
from redline.core.llm import LLM
from redline.tools import PRContext

IMPROVE_PROMPT = """You suggest worthwhile improvements to the code a pull request adds or changes.
Focus on readability, simpler logic, performance, and idiomatic use of the language and its libraries.
Do NOT report bugs (a separate review handles those), and skip cosmetic nitpicks.
Every suggestion must include suggested_fix: the exact replacement code for lines start_line..line
(or just line), with correct indentation, that a maintainer could commit as-is.
Only suggest changes on lines inside the diff. At most 5 suggestions; fewer is fine. Respond with JSON only."""

DOCS_PROMPT = """You add documentation to functions and classes a pull request adds or changes.
For each one that lacks a docstring or doc comment, write one in the language's usual style
(Python docstrings, JSDoc/TSDoc, Go doc comments, Rust /// comments, Javadoc).
Describe what it does, its parameters and its return value in a few lines; don't restate the code.
suggested_fix replaces lines start_line..line, so it must contain the original line(s) unchanged
plus the new documentation in the right place (after the signature for Python, before it otherwise).
Only use lines inside the diff. Respond with JSON only."""


class Suggestion(BaseModel):
    path: str
    line: int
    start_line: int | None = None
    category: Literal["readability", "simplification", "performance", "idiom", "documentation"]
    title: str
    body: str = Field(description="Why this is better, in one or two sentences.")
    suggested_fix: str
    confidence: float = Field(ge=0, le=1)


class Suggestions(BaseModel):
    suggestions: list[Suggestion] = Field(default_factory=list)


def run(
    llm: LLM, pr: PRContext, *, docs: bool = False, limit: int = 5, taken: set[tuple[str, int]] | None = None
) -> list[Suggestion]:
    """`taken` holds (path, line) pairs that already have a Redline bug comment: the
    review owns those lines, so suggestions there would only repeat it."""
    out = llm.structured(pr.messages(DOCS_PROMPT if docs else IMPROVE_PROMPT), Suggestions)
    by_path = {f.path: f for f in pr.files}
    valid = []
    for s in out.suggestions:
        fd = by_path.get(s.path)
        start = s.start_line or s.line
        if fd is None or start > s.line or any(n not in fd.commentable_lines for n in range(start, s.line + 1)):
            continue  # GitHub only accepts suggestions on lines inside the diff
        if taken and any((s.path, n) in taken for n in range(start, s.line + 1)):
            continue  # the bug review already commented here
        checked = _check_fix(s, by_path.get(s.path))  # type: ignore[arg-type]
        if checked.suggested_fix is None:  # the fix wouldn't change anything
            continue
        if docs and not _keeps_original(s, by_path.get(s.path)):
            continue  # a docs suggestion must not rewrite the code it documents
        valid.append(checked)
    valid.sort(key=lambda s: -s.confidence)
    return valid[:limit]


def _keeps_original(s: Suggestion, fd: FileDiff | None) -> bool:
    if fd is None:
        return False
    start = s.start_line or s.line
    originals = [fd.new_line_text(n) for n in range(start, s.line + 1)]
    fix_lines = [line.rstrip() for line in s.suggested_fix.splitlines()]
    return all(o is not None and o.rstrip() in fix_lines for o in originals)


ICON = {"readability": "📖", "simplification": "✂️", "performance": "⚡", "idiom": "🧩", "documentation": "📝"}


LABEL = {
    "readability": "Readability",
    "simplification": "Simplification",
    "performance": "Performance",
    "idiom": "Idiom",
    "documentation": "Documentation",
}


def comment_body(s: Suggestion) -> str:
    from redline.github.format import FOOTER, IMPROVE_MARKER, suggestion_block, title_text

    return "\n".join(
        [
            f"{ICON[s.category]} **{LABEL[s.category]}** · Suggestion",
            "",
            f"**{title_text(s.title)}**",
            "",
            s.body.strip(),
            "",
            *suggestion_block(s.suggested_fix),
            "",
            f"<sub>{FOOTER}</sub>",
            "",
            IMPROVE_MARKER,
        ]
    )


def review_comments(suggestions: list[Suggestion]) -> list[dict]:
    out = []
    for s in suggestions:
        item = {"path": s.path, "line": s.line, "side": "RIGHT", "body": comment_body(s)}
        if s.start_line is not None and s.start_line < s.line:
            item.update(start_line=s.start_line, start_side="RIGHT")
        out.append(item)
    return out
