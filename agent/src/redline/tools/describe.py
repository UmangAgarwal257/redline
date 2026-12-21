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


def render(d: PRDescription) -> str:
    rows = "\n".join(f"| `{c.path}` | {c.summary} |" for c in d.changes)
    risk_icon = {"low": "🟢", "medium": "🟡", "high": "🔴"}[d.risk]
    return (
        f"{START}\n### Summary (by Redline)\n\n{d.summary}\n\n"
        f"| File | Change |\n|---|---|\n{rows}\n\n"
        f"**Risk:** {risk_icon} {d.risk} · {d.risk_notes}\n{END}"
    )


def merge_into_body(body: str | None, section: str) -> str:
    """Replace Redline's previous section, or append one. Text the author wrote is kept."""
    body = body or ""
    pattern = re.compile(re.escape(START) + r".*?" + re.escape(END), re.DOTALL)
    if pattern.search(body):
        return pattern.sub(lambda _: section, body)
    return (body.rstrip() + "\n\n" + section) if body.strip() else section
