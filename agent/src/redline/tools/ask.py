"""/ask: answer a question about the PR, optionally about one inline thread."""

from pydantic import BaseModel, Field

from redline.core.llm import LLM
from redline.tools import PRContext

PROMPT = """You answer questions about a pull request for its reviewers and author.
Use the diff and the related code. Point to files and line numbers when it helps.
If the code doesn't show enough to answer, say what is missing instead of guessing.
Keep it short: a few sentences, or a short list. Respond with JSON only."""


class Answer(BaseModel):
    answer: str = Field(description="Markdown answer.")


def run(llm: LLM, pr: PRContext, question: str, thread: dict | None = None) -> Answer:
    task = f"Question: {question}"
    if thread:
        task = (
            f"The question was asked on {thread.get('path')} line {thread.get('line')}.\n"
            f"Diff around that line:\n```\n{thread.get('diff_hunk', '')}\n```\n"
            + (f"Earlier comment in this thread:\n{thread['parent_body']}\n\n" if thread.get("parent_body") else "")
            + task
        )
    return llm.structured(pr.messages(PROMPT, task), Answer)


def render(question: str, a: Answer, model: str | None = None) -> str:
    quoted = "\n".join(f"> {line}" for line in question.splitlines() or [""])
    footer = f"\n\n<sub>Answered by Redline{f' · {model}' if model else ''}</sub>"
    return f"{quoted}\n\n{a.answer.strip()}{footer}"
