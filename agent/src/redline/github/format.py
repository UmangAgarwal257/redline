"""Turn Redline's results into what it posts on GitHub: review comments, the review summary, the check.

Every comment Redline posts ends with a hidden marker (an HTML comment GitHub doesn't show),
so later jobs can recognise their own comments and what kind they are.
"""

from redline.core.models import ReviewComment, ReviewResult

SEVERITY = {"critical": ("🔴", "Critical"), "major": ("🟠", "Major"), "minor": ("🟡", "Minor")}
SEVERITY_ORDER = ["critical", "major", "minor"]
CATEGORY = {
    "bug": "Bug",
    "security": "Security",
    "concurrency": "Concurrency",
    "error-handling": "Error handling",
    "performance": "Performance",
    "other": "Other",
}

BUG_MARKER = "<!-- redline:bug -->"
IMPROVE_MARKER = "<!-- redline:improve -->"
OLD_MARKER = "· Redline</sub>"  # footer of comments posted before the markers existed
FOOTER = "Reply <code>/ask</code> with a question about this line · 👍 or 👎 helps Redline learn"


def title_text(title: str) -> str:
    """Titles read as headings: no trailing full stop."""
    return title.strip().rstrip(".").strip()


def suggestion_block(fix: str) -> list[str]:
    # GitHub renders this as a diff with a "Commit suggestion" button. Four backticks,
    # so a fix that itself contains ``` can't break out of the block.
    return ["````suggestion", fix.rstrip("\n"), "````"]


def comment_body(c: ReviewComment) -> str:
    icon, label = SEVERITY[c.severity]
    parts = [f"{icon} **{label}** · {CATEGORY.get(c.category, c.category)}", "", f"**{title_text(c.title)}**", "", c.body.strip()]
    if c.suggested_fix is not None:
        parts += ["", *suggestion_block(c.suggested_fix)]
    parts += ["", f"<sub>Confidence {c.confidence:.0%} · {FOOTER}</sub>", "", BUG_MARKER]
    return "\n".join(parts)


def mark_fixed(body: str, sha: str) -> str:
    """The comment with a line saying the commit that applied its fix."""
    note = f"✅ **Fixed** in {sha[:7]}"
    if note in body:
        return body
    marker = BUG_MARKER if BUG_MARKER in body else None
    head, tail = (body.rsplit(marker, 1)[0].rstrip(), marker) if marker else (body.rstrip(), "")
    return f"{head}\n\n---\n{note}\n\n{tail}".rstrip() + "\n"


def review_comments(result: ReviewResult) -> list[dict]:
    out = []
    for c in result.comments:
        item = {"path": c.path, "line": c.line, "side": "RIGHT", "body": comment_body(c)}
        if c.start_line is not None and c.start_line < c.line:
            item["start_line"] = c.start_line
            item["start_side"] = "RIGHT"
        out.append(item)
    return out


def _issues(n: int) -> str:
    return f"{n} issue{'s' if n != 1 else ''}"


def review_summary(
    result: ReviewResult,
    *,
    repo: str | None = None,
    head: str | None = None,
    since: str | None = None,
    files_reviewed: int | None = None,
) -> str:
    """The body of the review: what was found and where, with run details folded away."""
    comments = sorted(result.comments, key=lambda c: (SEVERITY_ORDER.index(c.severity), c.path, c.line))
    scope = f" in the new commits since `{since[:7]}`" if since else ""
    lines = [f"### 🔍 Redline found {_issues(len(comments))}{scope}", ""]

    lines += ["| | Issue | Where |", "|---|---|---|"]
    for c in comments:
        icon, label = SEVERITY[c.severity]
        where = f"`{c.path}:{c.line}`"
        if repo and head:
            where = f"[{where}](https://github.com/{repo}/blob/{head}/{c.path}#L{c.line})"
        lines.append(f"| {icon} {label} | {title_text(c.title)} | {where} |")

    if result.skipped_files:
        n = len(result.skipped_files)
        shown = ", ".join(f"`{p}`" for p in result.skipped_files[:10]) + (", …" if n > 10 else "")
        were = "files were" if n != 1 else "file was"
        why = (
            "This account's monthly AI spending limit was reached" if result.limit_reached else "This pull request is very large"
        )
        note = f"> {why}, so the {n} lowest-priority {were} not reviewed: {shown}"
        lines += ["", "> [!NOTE]", note]

    details = [f"- Model: `{result.model}`"]
    if files_reviewed is not None:
        details.append(f"- Files reviewed: {files_reviewed}")
    details.append(f"- Time: {result.latency_s:.0f} s" + (f" · Cost: ${result.cost_usd:.2f}" if result.cost_usd else ""))
    if result.dropped:
        details.append(f"- Weaker findings filtered out: {len(result.dropped)}")
    lines += ["", "<details>", "<summary>Review details</summary>", "", *details, "", "</details>"]
    return "\n".join(lines)


def not_reviewed(result: ReviewResult) -> str:
    """ " · 3 files not reviewed", so a check or reply never implies the whole PR was covered."""
    n = len(result.skipped_files)
    if not n:
        return ""
    return f" · {n} file{'s' if n != 1 else ''} not reviewed" + (": spending limit reached" if result.limit_reached else "")


def status_description(result: ReviewResult) -> str:
    if not result.comments:
        return "No issues found" + not_reviewed(result)
    worst = min((c.severity for c in result.comments), key=SEVERITY_ORDER.index)
    return f"{_issues(len(result.comments))} · most severe: {SEVERITY[worst][1].lower()}" + not_reviewed(result)


def is_redline_comment(c: dict) -> bool:
    body = c.get("body") or ""
    return c.get("user", {}).get("type") == "Bot" and (BUG_MARKER in body or IMPROVE_MARKER in body or OLD_MARKER in body)
