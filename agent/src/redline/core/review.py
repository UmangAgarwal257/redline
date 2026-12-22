"""The review step: show the model the diff (plus any context) and get comments back."""

from redline.core.diff import FileDiff
from redline.core.llm import LLM
from redline.core.models import DroppedComment, PlainReviewOutput, ReviewComment, ReviewOutput

# Roughly 4 characters per token. Keeps each request well inside small context windows.
MAX_CHARS_PER_REQUEST = 60_000

SYSTEM_PROMPT = """You are Redline, a senior engineer reviewing a pull request.

Your only job is to find defects this change introduces that would make the code behave incorrectly:
logic errors, off-by-one errors, wrong conditions, null/None/nil handling, unhandled errors,
broken edge cases, race conditions, resource leaks, security holes, and API misuse.

How to review (write your working in the `analysis` field before listing comments):
1. For each changed function, work out what it is supposed to do, from its name, signature, docstring,
   comments, and how callers in the related code use it.
2. Go through the changed lines one at a time. For each condition, loop, index, calculation, return
   value and early exit, trace it with concrete inputs, including edge cases (empty, zero, one,
   negative, None/null/nil, the exact boundary value), and check the result matches the intent.
3. Check the code agrees with its own comments and docstring, and that arguments are passed in the
   order and type the callee expects.
4. Only then decide which problems are real.

Rules:
- Comment only on problems you can tie to a concrete failure: say what input or situation breaks it.
- Do NOT comment on style, naming, formatting, missing docs, missing tests, or "consider" suggestions.
- Only comment on lines inside the diff. Prefer lines marked "+". Use the new-file line numbers shown at the left.
- Lines marked "-" were removed. Removing code can itself be the bug (a deleted check, cleanup or error
  handling). Never put a comment on a "-" line: comment on the nearest numbered line next to the removal.
- If the change looks correct, return an empty list. Most good PRs deserve zero comments.
- confidence must be honest: below 0.5 if you are guessing or missing context.
- suggested_fix replaces exactly lines start_line..line (or just line). Keep the original indentation.
  Leave it null when the fix needs changes elsewhere.

Respond with JSON only."""


def build_user_prompt(files: list[FileDiff], context: str | None) -> str:
    parts = ["## Pull request diff", "", "\n\n".join(f.render() for f in files)]
    if context:
        parts += ["", "## Related code from the repository (read-only, for understanding)", "", context]
    return "\n".join(parts)


MAX_REQUESTS_PER_REVIEW = 8  # each request is a paid model call under BYOK


def review_priority(f: FileDiff) -> tuple:
    """Source code first, most-changed first; tests, docs and config last."""
    from redline.core.lang import is_test_path

    return (f.language is None, is_test_path(f.path), -len(f.changed_lines), f.path)


def split_large_file(f: FileDiff, max_chars: int) -> list[FileDiff]:
    """Split a file whose diff exceeds the budget into pieces of whole hunks."""
    if len(f.render()) <= max_chars:
        return [f]
    from redline.core.diff import Hunk

    # First break any single hunk that is itself too big into runs of lines (keeping their numbers).
    hunks: list = []
    for hunk in f.hunks:
        chunk: list = []
        for line in hunk.lines:
            chunk.append(line)
            if sum(len(text) + 10 for _, _, text in chunk) > max_chars * 0.8:
                hunks.append(_hunk_from(chunk, Hunk))
                chunk = []
        if chunk:
            hunks.append(_hunk_from(chunk, Hunk))
    pieces: list[FileDiff] = []
    current: list = []
    for hunk in hunks:
        trial = FileDiff(f.path, f.language, f.is_new, current + [hunk])
        if current and len(trial.render()) > max_chars:
            pieces.append(current)
            current = []
        current.append(hunk)
    if current:
        pieces.append(current)
    out = []
    for hunks in pieces:
        added = {n for h in hunks for n, m, _ in h.lines if m == "+" and n is not None}
        lines = {n for h in hunks for n, _, _ in h.lines if n is not None}
        out.append(
            FileDiff(
                f.path,
                f.language,
                f.is_new,
                hunks,
                added,
                set(f.commentable_lines),
                {n for n in f.removed_at if n in lines},
                f.source,
            )
        )
    return out


def _hunk_from(lines: list, hunk_cls):
    numbers = [n for n, _, _ in lines if n is not None] or [0]
    return hunk_cls(min(numbers), max(numbers), list(lines))


def batch_files(files: list[FileDiff], max_chars: int = MAX_CHARS_PER_REQUEST) -> list[list[FileDiff]]:
    """Group files into requests that each fit the size budget, most important first."""
    ordered = [piece for f in sorted(files, key=review_priority) for piece in split_large_file(f, max_chars)]
    batches: list[list[FileDiff]] = []
    current: list[FileDiff] = []
    size = 0
    for f in ordered:
        rendered = len(f.render())
        if current and size + rendered > max_chars:
            batches.append(current)
            current, size = [], 0
        current.append(f)
        size += rendered
    if current:
        batches.append(current)
    return batches


WORKING_NOTES = "How to review (write your working in the `analysis` field before listing comments):"
NATIVE_THINKING = "How to review (think it through before answering):"


def reasons_natively(model: str) -> bool:
    """Claude models think before answering on their own, and shouldn't be asked to write
    their reasoning into the output, so they get the plain output format instead."""
    name = model.lower()
    return name.startswith(("anthropic/", "claude")) or "/claude" in name


def review_messages(model: str, files: list[FileDiff], context: str | None, extra_instructions: str = ""):
    """The review request for `model`: (messages, output type)."""
    system = SYSTEM_PROMPT
    output = ReviewOutput
    if reasons_natively(model):
        system = system.replace(WORKING_NOTES, NATIVE_THINKING)
        output = PlainReviewOutput
    if extra_instructions:
        system += f"\n\nRepository guidance from the maintainers:\n{extra_instructions}"
    messages = [{"role": "system", "content": system}, {"role": "user", "content": build_user_prompt(files, context)}]
    return messages, output


def review_batch(
    llm: LLM, files: list[FileDiff], context: str | None = None, extra_instructions: str = ""
) -> list[ReviewComment]:
    messages, output = review_messages(llm.model, files, context, extra_instructions)
    return llm.structured(messages, output).comments


def validate_locations(comments: list[ReviewComment], files: list[FileDiff]) -> tuple[list[ReviewComment], list[DroppedComment]]:
    """Keep comments GitHub will accept: right file, and every line of the range inside the diff."""
    by_path = {f.path: f for f in files}
    kept: list[ReviewComment] = []
    dropped: list[DroppedComment] = []
    for c in comments:
        fd = by_path.get(c.path)
        if fd is None:
            dropped.append(DroppedComment(comment=c, reason="file not in diff"))
            continue
        start = c.start_line if c.start_line is not None else c.line
        if start > c.line:
            start, c.start_line = c.line, None
        if any(n not in fd.commentable_lines for n in range(start, c.line + 1)):
            dropped.append(DroppedComment(comment=c, reason="line outside diff"))
            continue
        if c.start_line == c.line:
            c.start_line = None
        kept.append(c)
    return kept, dropped
