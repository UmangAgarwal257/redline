"""Turn a git diff into structured data the reviewer can reason about.

Two things matter here:
1. The model needs to see changed code *with new-file line numbers*, so its
   comments point at real lines.
2. GitHub only accepts inline comments on lines that appear in the diff
   (added or unchanged context lines on the new side). We record those
   "commentable" lines so we never post a comment GitHub would reject.
"""

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from unidiff import PatchSet

from redline.core.lang import detect_language, is_ignored


@dataclass
class Hunk:
    new_start: int
    new_end: int
    # (new-file line number or None for removed lines, marker "+", "-" or " ", text)
    lines: list[tuple[int | None, str, str]] = field(default_factory=list)


@dataclass
class FileDiff:
    path: str
    language: str | None
    is_new: bool
    hunks: list[Hunk] = field(default_factory=list)
    added_lines: set[int] = field(default_factory=set)
    commentable_lines: set[int] = field(default_factory=set)
    # New-file lines next to where code was deleted. Deleting a check can be the bug.
    removed_at: set[int] = field(default_factory=set)
    # The whole file at the PR's head, when known: lets fixes be checked before they're posted.
    source: str | None = None

    @property
    def changed_lines(self) -> set[int]:
        return self.added_lines | self.removed_at

    def new_line_text(self, number: int) -> str | None:
        """Text of a new-file line, if it appears in the diff."""
        for hunk in self.hunks:
            for n, _, text in hunk.lines:
                if n == number:
                    return text
        return None

    def render(self) -> str:
        """The diff as the model sees it: each new-side line prefixed by its number."""
        out = [f"### {self.path}" + (" (new file)" if self.is_new else "")]
        for hunk in self.hunks:
            out.append(f"@@ lines {hunk.new_start}-{hunk.new_end} @@")
            for number, marker, text in hunk.lines:
                label = f"{number:>5}" if number is not None else "     "
                out.append(f"{label} {marker} {text}")
        return "\n".join(out)


def git_diff(repo: Path, base: str, head: str, *, base_is_merge_base: bool = False) -> str:
    """The diff a PR from `head` into `base` shows: changes since their merge base.

    Pass base_is_merge_base=True when `base` already is the merge base (the GitHub
    worker computes it), so shallow clones don't need the history to find it.
    """
    spec = f"{base}..{head}" if base_is_merge_base else f"{base}...{head}"
    result = subprocess.run(
        ["git", "-C", str(repo), "diff", "--no-color", "--no-ext-diff", "-U3", spec],
        capture_output=True,
        text=True,
        errors="replace",  # not every repository is UTF-8
        check=True,
    )
    return result.stdout


def parse_diff(diff_text: str) -> list[FileDiff]:
    """Parse unified diff text into reviewable files, skipping deletions, binaries and generated files."""
    files: list[FileDiff] = []
    for patched in PatchSet(diff_text):
        path = patched.path
        if patched.is_removed_file or patched.is_binary_file or is_ignored(path):
            continue
        fd = FileDiff(path=path, language=detect_language(path), is_new=patched.is_added_file)
        for h in patched:
            hunk = Hunk(new_start=h.target_start, new_end=h.target_start + max(h.target_length - 1, 0))
            last_new = max(h.target_start - 1, 1)
            for line in h:
                text = line.value.rstrip("\n")
                if line.is_added:
                    hunk.lines.append((line.target_line_no, "+", text))
                    fd.added_lines.add(line.target_line_no)
                    fd.commentable_lines.add(line.target_line_no)
                    last_new = line.target_line_no
                elif line.is_removed:
                    hunk.lines.append((None, "-", text))
                    fd.removed_at.add(last_new)
                elif line.is_context:
                    hunk.lines.append((line.target_line_no, " ", text))
                    fd.commentable_lines.add(line.target_line_no)
                    last_new = line.target_line_no
            fd.hunks.append(hunk)
        # Point each deletion at a line GitHub accepts comments on: the one before it, or else the one after.
        fd.removed_at = {_nearest(n, fd.commentable_lines) for n in fd.removed_at if fd.commentable_lines}
        if fd.added_lines or fd.removed_at:
            files.append(fd)
    return files


def _nearest(n: int, lines: set[int]) -> int:
    return n if n in lines else min(lines, key=lambda m: (abs(m - n), m))


def load_diff(repo: Path, base: str, head: str, *, base_is_merge_base: bool = False) -> list[FileDiff]:
    files = parse_diff(git_diff(repo, base, head, base_is_merge_base=base_is_merge_base))
    for fd in files:
        shown = subprocess.run(["git", "-C", str(repo), "show", f"{head}:{fd.path}"], capture_output=True)
        if shown.returncode == 0:
            fd.source = shown.stdout.decode(errors="replace")
    return files


def restrict_to_new_changes(full: list[FileDiff], new: list[FileDiff]) -> list[FileDiff]:
    """Keep only the parts of the PR diff touched by the latest commits.

    `full` is the whole PR (merge base -> head), `new` is just the latest commits
    (last reviewed head -> head). Positions come from `full`, so they stay valid
    for GitHub comments. Within each kept hunk, lines added by earlier commits are
    shown as plain context, and removed lines are kept only directly before a new
    change, so the reviewer focuses on what's new.
    """
    new_lines = {f.path: f.added_lines for f in new}
    out = []
    for fd in full:
        touched = new_lines.get(fd.path)
        if not touched:
            continue
        hunks = []
        for h in fd.hunks:
            if not any(marker == "+" and n in touched for n, marker, _ in h.lines):
                continue
            lines: list[tuple[int | None, str, str]] = []
            for i, (n, marker, text) in enumerate(h.lines):
                if marker == "+":
                    lines.append((n, "+" if n in touched else " ", text))
                elif marker == "-":
                    following = next((m for m in h.lines[i + 1 :] if m[1] != "-"), None)
                    if following is not None and following[1] == "+" and following[0] in touched:
                        lines.append((n, marker, text))
                else:
                    lines.append((n, marker, text))
            hunks.append(Hunk(h.new_start, h.new_end, lines))
        if hunks:
            added = {n for h in hunks for n, marker, _ in h.lines if marker == "+" and n is not None}
            out.append(FileDiff(fd.path, fd.language, fd.is_new, hunks, added, set(fd.commentable_lines), source=fd.source))
    return out
