"""Turn Redline's results into GitHub review payloads."""

from redline.core.models import ReviewComment, ReviewResult

SEVERITY_ICON = {"critical": "🔴", "major": "🟠", "minor": "🟡"}


def comment_body(c: ReviewComment) -> str:
    parts = [f"{SEVERITY_ICON[c.severity]} **{c.title}**", "", c.body]
    if c.suggested_fix is not None:
        # GitHub renders this block as a diff with a "Commit suggestion" button.
        # Four backticks, so a fix that itself contains ``` can't break the block.
        parts += ["", "````suggestion", c.suggested_fix.rstrip("\n"), "````"]
    parts += ["", f"<sub>{c.category} · confidence {c.confidence:.0%} · Redline</sub>"]
    return "\n".join(parts)


def review_comments(result: ReviewResult) -> list[dict]:
    out = []
    for c in result.comments:
        item = {"path": c.path, "line": c.line, "side": "RIGHT", "body": comment_body(c)}
        if c.start_line is not None and c.start_line < c.line:
            item["start_line"] = c.start_line
            item["start_side"] = "RIGHT"
        out.append(item)
    return out


def review_summary(result: ReviewResult) -> str:
    n = len(result.comments)
    worst = min((c.severity for c in result.comments), key=["critical", "major", "minor"].index, default=None)
    head = f"**Redline** found {n} issue{'s' if n != 1 else ''}" + (f" (most severe: {worst})." if worst else ".")
    stats = f"{result.model} · {result.latency_s:.0f}s"
    if result.dropped:
        stats += f" · {len(result.dropped)} weaker finding{'s' if len(result.dropped) != 1 else ''} filtered out"
    if result.skipped_files:
        n = len(result.skipped_files)
        head += f"\n\nThis PR is very large, so the {n} lowest-priority file{'s were' if n != 1 else ' was'} not reviewed: "
        head += ", ".join(f"`{p}`" for p in result.skipped_files[:10]) + (", ..." if n > 10 else "")
    return f"{head}\n\n<sub>{stats}</sub>"


def status_description(result: ReviewResult) -> str:
    n = len(result.comments)
    return "No issues found" if n == 0 else f"{n} issue{'s' if n != 1 else ''} commented"
