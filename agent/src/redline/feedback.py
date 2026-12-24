"""How people responded to Redline's comments: 👍/👎, and whether suggested fixes were committed.

GitHub sends no webhook for reactions, so this runs once a pull request closes: it reads
Redline's inline comments on the PR and stores one row per comment. A suggested fix counts
as committed when its lines are in the PR's final version of the file but weren't in the
version Redline reviewed.
"""

import re

from redline import db
from redline.github.client import GitHubClient
from redline.github.format import BUG_MARKER, IMPROVE_MARKER, OLD_MARKER, is_redline_comment
from redline.tools.improve import ICON as IMPROVE_CATEGORIES

SUGGESTION = re.compile(r"`{3,}suggestion\n(.*?)\n?`{3,}", re.DOTALL)


def comment_kind(body: str) -> str:
    if IMPROVE_MARKER in body:
        return "improve"
    if BUG_MARKER in body:
        return "bug"
    # Comments posted before the markers existed: /improve ones ended "<category> · Redline</sub>".
    return "improve" if any(f"{cat} {OLD_MARKER}" in body for cat in IMPROVE_CATEGORIES) else "bug"


def suggestion_applied(block: str, before: str | None, after: str | None) -> bool | None:
    """True if the suggested lines appear in `after` and not in `before`; None when it can't be told."""
    lines = [line.rstrip() for line in block.splitlines()]
    if not any(line.strip() for line in lines) or before is None or after is None:
        return None  # a suggestion that deletes lines, or a file we couldn't read

    def contains(text: str) -> bool:
        file_lines = [line.rstrip() for line in text.splitlines()]
        n = len(lines)
        return any(file_lines[i : i + n] == lines for i in range(len(file_lines) - n + 1))

    return contains(after) and not contains(before)


def collect(conn, gh: GitHubClient, job: db.Job) -> str:
    final_head = job.head_sha
    merged = bool(job.payload.get("merged"))
    files: dict[tuple[str, str], str | None] = {}

    def read(path: str, ref: str) -> str | None:
        if (path, ref) not in files:
            files[path, ref] = gh.get_file_text(job.repo, path, ref)
        return files[path, ref]

    rows = []
    for c in gh.list_review_comments(job.repo, job.pr_number):
        if not is_redline_comment(c):
            continue
        body = c["body"]
        reactions = c.get("reactions") or {}
        match = SUGGESTION.search(body)
        applied = None
        if match and c.get("original_commit_id"):
            applied = suggestion_applied(match.group(1), read(c["path"], c["original_commit_id"]), read(c["path"], final_head))
        rows.append(
            {
                "github_comment_id": c["id"],
                "installation_id": job.installation_id,
                "repo": job.repo,
                "pr_number": job.pr_number,
                "path": c["path"],
                "line": c.get("original_line") or c.get("line"),
                "model": db.model_for_review(conn, c.get("pull_request_review_id")),
                "kind": comment_kind(body),
                "thumbs_up": int(reactions.get("+1", 0)),
                "thumbs_down": int(reactions.get("-1", 0)),
                "has_suggestion": match is not None,
                "suggestion_applied": applied,
                "pr_merged": merged,
            }
        )
    db.save_feedback(conn, rows)
    up, down = sum(r["thumbs_up"] for r in rows), sum(r["thumbs_down"] for r in rows)
    fixes = sum(r["has_suggestion"] for r in rows)
    applied_count = sum(bool(r["suggestion_applied"]) for r in rows)
    return f"feedback: {len(rows)} comments, +{up}/-{down} reactions, {applied_count} of {fixes} fixes committed"
