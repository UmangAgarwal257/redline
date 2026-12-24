"""/describe: a summary and a table of changes, written into the PR description."""

import re
from typing import Literal

from pydantic import BaseModel, Field

from redline.core.llm import LLM
from redline.tools import PRContext

START, END = "<!-- redline:describe:start -->", "<!-- redline:describe:end -->"

PROMPT = """You write pull request descriptions for reviewers.
Describe what the change does and why it matters, based only on the diff and related code.
Be specific and brief. Don't praise the change and don't speculate beyond the code.
Respond with JSON only."""


class FileChange(BaseModel):
    path: str
    summary: str = Field(description="One short line: what changed in this file.")


class PRDescription(BaseModel):
    summary: str = Field(description="2-4 sentences: what the PR does and why.")
    changes: list[FileChange]
    risk: Literal["low", "medium", "high"] = Field(description="How risky the change is to merge.")
    risk_notes: str = Field(description="One or two sentences on what could break, or what reviewers should check.")


def run(llm: LLM, pr: PRContext) -> PRDescription:
    return llm.structured(pr.messages(PROMPT), PRDescription)


# GitHub alert boxes: red for high risk, yellow for medium, green for low.
RISK_ALERT = {"high": "CAUTION", "medium": "WARNING", "low": "TIP"}


def render(d: PRDescription, head: str | None = None) -> str:
    rows = "\n".join(f"| `{c.path}` | {c.summary.strip()} |" for c in d.changes)
    n = len(d.changes)
    lines = [
        START,
        "### ✨ Summary by Redline",
        "",
        d.summary.strip(),
        "",
        f"> [!{RISK_ALERT[d.risk]}]",
        f"> **{d.risk.capitalize()} risk.** {d.risk_notes.strip()}",
        "",
        "<details>",
        f"<summary>Changes in {n} file{'s' if n != 1 else ''}</summary>",
        "",
        "| File | Change |",
        "|---|---|",
        rows,
        "",
        "</details>",
    ]
    if head:
        lines += ["", f"<sub>Updated for {head[:7]}</sub>"]
    lines.append(END)
    return "\n".join(lines)


def merge_into_body(body: str | None, section: str) -> str:
    """Replace Redline's previous section, or append one. Text the author wrote is kept."""
    body = body or ""
    pattern = re.compile(re.escape(START) + r".*?" + re.escape(END), re.DOTALL)
    if pattern.search(body):
        return pattern.sub(lambda _: section, body)
    return (body.rstrip() + "\n\n" + section) if body.strip() else section
