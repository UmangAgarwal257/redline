"""/changelog: draft an entry in the Keep a Changelog style."""

from typing import Literal

from pydantic import BaseModel, Field

from redline.core.llm import LLM
from redline.tools import PRContext

PROMPT = """You write CHANGELOG entries in the "Keep a Changelog" style for a pull request.
Write for the project's users: what changed for them, not how the code changed.
Use one to four short bullet points. Respond with JSON only."""


class ChangelogEntry(BaseModel):
    section: Literal["Added", "Changed", "Fixed", "Removed", "Deprecated", "Security"]
    entries: list[str] = Field(description="Bullet points, each one short sentence.")


def run(llm: LLM, pr: PRContext) -> ChangelogEntry:
    return llm.structured(pr.messages(PROMPT), ChangelogEntry)


def render(e: ChangelogEntry, pr_number: int, has_changelog: bool) -> str:
    bullets = "\n".join(f"- {text} (#{pr_number})" for text in e.entries)
    where = "Add this under `## [Unreleased]` in `CHANGELOG.md`:" if has_changelog else "Suggested CHANGELOG entry:"
    return f"{where}\n\n```markdown\n### {e.section}\n{bullets}\n```"
