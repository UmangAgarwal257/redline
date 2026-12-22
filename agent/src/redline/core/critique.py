"""Second pass: be the skeptical reviewer of the first reviewer's comments.

Developers uninstall bots that post noise, so Redline favours precision:
1. An LLM verifier re-reads each comment next to the code and keeps it only
   if the failure it describes can really happen (optional, for ablations).
2. Comments below a confidence threshold are dropped.
3. Duplicates on the same line are merged, and at most `max_comments` remain,
   most severe first.
4. A suggested fix that wouldn't change the code is removed (the comment stays).
"""

from pydantic import BaseModel, Field

from redline.core.diff import FileDiff
from redline.core.grammar import parse
from redline.core.llm import LLM
from redline.core.models import DroppedComment, ReviewComment

SEVERITY_RANK = {"critical": 0, "major": 1, "minor": 2}

CRITIQUE_PROMPT = """You are verifying comments another reviewer left on a pull request.
Be skeptical: false alarms cost the team more than a missed minor issue.

For each numbered comment, check it against the diff and the related code, then decide:
- keep = true only if the failure it describes can really happen with this code and a maintainer
  would want it fixed before merging.
- keep = false if it is speculative, already handled elsewhere in the code shown, about style or
  preference, about code this PR did not change, or a duplicate of another comment.
- confidence: your own probability (0-1) that the comment is correct and worth fixing.
- reason: one short sentence explaining the decision.

Return one verdict per comment, using the comment's index. Respond with JSON only."""


class Verdict(BaseModel):
    index: int
    keep: bool
    confidence: float = Field(ge=0, le=1)
    reason: str


class CritiqueOutput(BaseModel):
    verdicts: list[Verdict] = Field(default_factory=list)


def verify(llm: LLM, comments: list[ReviewComment], diff_prompt: str) -> tuple[list[ReviewComment], list[DroppedComment]]:
    """Ask the model to keep or drop each comment. Comments it forgets to judge are kept."""
    if not comments:
        return [], []
    listing = "\n\n".join(
        f"[{i}] {c.path}:{c.line} ({c.severity}, {c.category}) {c.title}\n{c.body}"
        + (f"\nSuggested fix:\n{c.suggested_fix}" if c.suggested_fix else "")
        for i, c in enumerate(comments)
    )
    out = llm.structured(
        [
            {"role": "system", "content": CRITIQUE_PROMPT},
            {"role": "user", "content": f"{diff_prompt}\n\n## Comments to verify\n\n{listing}"},
        ],
        CritiqueOutput,
    )
    verdicts = {v.index: v for v in out.verdicts}
    kept: list[ReviewComment] = []
    dropped: list[DroppedComment] = []
    for i, c in enumerate(comments):
        v = verdicts.get(i)
        if v is None:
            kept.append(c)
        elif v.keep:
            # Trust the more cautious of the two confidence estimates.
            kept.append(c.model_copy(update={"confidence": min(c.confidence, v.confidence)}))
        else:
            dropped.append(DroppedComment(comment=c, reason=f"critique: {v.reason}"))
    return kept, dropped


def apply_limits(
    comments: list[ReviewComment], files: list[FileDiff], min_confidence: float, max_comments: int
) -> tuple[list[ReviewComment], list[DroppedComment]]:
    by_path = {f.path: f for f in files}
    dropped: list[DroppedComment] = []

    confident: list[ReviewComment] = []
    for c in comments:
        if c.confidence < min_confidence:
            dropped.append(DroppedComment(comment=c, reason=f"confidence {c.confidence:.2f} below {min_confidence}"))
        else:
            confident.append(_check_fix(c, by_path.get(c.path)))

    # Most important first, so the first comment seen on each line is the one we keep.
    best: dict[tuple[str, int], ReviewComment] = {}
    for c in sorted(confident, key=_priority_key):
        if (c.path, c.line) in best:
            dropped.append(DroppedComment(comment=c, reason="duplicate on same line"))
        else:
            best[(c.path, c.line)] = c

    ranked = list(best.values())
    for c in ranked[max_comments:]:
        dropped.append(DroppedComment(comment=c, reason=f"over the {max_comments}-comment limit"))
    return ranked[:max_comments], dropped


def _priority_key(c: ReviewComment):
    return (SEVERITY_RANK[c.severity], -c.confidence)


def _check_fix(c: ReviewComment, fd: FileDiff | None) -> ReviewComment:
    """Remove a suggested fix that is empty, identical to the current code, or breaks the file."""
    if c.suggested_fix is None or fd is None:
        return c
    start = c.start_line or c.line
    current = [fd.new_line_text(n) for n in range(start, c.line + 1)]
    if None in current:
        return c.model_copy(update={"suggested_fix": None})
    if _normalize(c.suggested_fix) == _normalize("\n".join(current)):  # type: ignore[arg-type]
        return c.model_copy(update={"suggested_fix": None})
    if not fix_applies(fd, start, c.line, c.suggested_fix):
        return c.model_copy(update={"suggested_fix": None})
    return c


def fix_applies(fd: FileDiff, start: int, end: int, fix: str) -> bool:
    """Would committing `fix` over lines start..end leave a working file?

    Catches the two ways suggestions broke code in evals: a fix that covers more lines
    than its range (so the lines after it end up duplicated) and a fix that isn't valid
    code. Files that can't be checked (unknown source or language) pass.
    """
    if fd.source is None or not fd.language:
        return True
    lines = fd.source.splitlines(keepends=True)
    fix_lines = fix.rstrip("\n").splitlines()
    after = [line.strip() for line in lines[end:] if line.strip()]
    tail = [line.strip() for line in fix_lines if line.strip()]
    if len(fix_lines) > end - start + 1 and after and tail and tail[-1] == after[0]:
        return False  # the fix already includes the code that follows its range
    if _parses(fd.language, fd.source) is False:
        return True  # the file doesn't parse as it is, so parsing can't judge the fix
    patched = "".join(lines[: start - 1]) + fix.rstrip("\n") + "\n" + "".join(lines[end:])
    return _parses(fd.language, patched) is not False


def _parses(lang: str, source: str) -> bool | None:
    root = parse(lang, source.encode())
    if root is None:
        return None
    if root.has_error:
        return False
    if lang == "python":
        try:
            compile(source, "<fix>", "exec", dont_inherit=True)
        except (SyntaxError, ValueError):
            return False
    return True


def _normalize(code: str) -> str:
    return "\n".join(line.rstrip() for line in code.strip("\n").splitlines())
