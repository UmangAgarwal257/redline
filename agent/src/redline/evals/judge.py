"""Decide whether a review comment describes the bug we planted.

Two different models judge every candidate comment. When they agree, that's
the answer. When they disagree, the comment is "disputed" and needs a tie-break
recorded in agent/evals/labels.jsonl. Until then it counts as a miss, so
disputes can only make the reported numbers more conservative.
"""

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel

from redline.core.llm import LLM
from redline.core.models import ReviewComment
from redline.evals.dataset import EVALS_DIR, Case

LABELS_FILE = EVALS_DIR / "labels.jsonl"

JUDGE_PROMPT = """You grade an automated code reviewer.

A bug was deliberately planted in a function. You will see exactly what was changed,
and one comment the reviewer left near that spot.

Decide whether the comment identifies the planted bug: would a developer who reads it
look at that change and fix it? The comment does not need the same words. Describing
the symptom (for example "the first element is skipped") counts if it is caused by the
planted change. Answer false if the comment is about a different problem, even one on
the same line, or if it only vaguely says the code "may be wrong".

Respond with JSON only."""


class JudgeVerdict(BaseModel):
    same_bug: bool
    reason: str


@dataclass
class Judgement:
    key: str
    votes: dict[str, bool] = field(default_factory=dict)
    reasons: dict[str, str] = field(default_factory=dict)
    label: bool | None = None  # tie-break from labels.jsonl, if any

    @property
    def disputed(self) -> bool:
        return len(set(self.votes.values())) > 1 and self.label is None

    @property
    def match(self) -> bool:
        if self.label is not None:
            return self.label
        return bool(self.votes) and all(self.votes.values())


def comment_key(case: Case, c: ReviewComment) -> str:
    raw = json.dumps([case.id, c.path, c.line, c.title, c.body], sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def load_labels(path: Path = LABELS_FILE) -> dict[str, bool]:
    if not path.exists():
        return {}
    labels = {}
    for line in path.read_text().splitlines():
        if line.strip():
            row = json.loads(line)
            labels[row["key"]] = row["same_bug"]
    return labels


def judge_comment(case: Case, c: ReviewComment, judges: list[LLM], labels: dict[str, bool]) -> Judgement:
    j = Judgement(key=comment_key(case, c), label=labels.get(comment_key(case, c)))
    prompt = (
        f"## Planted bug\nFile: {case.path}, line {case.bug_line}, in `{case.function}`\n"
        f"Change: {case.description}\nOriginal line: {case.original_line}\n"
        f"Buggy line:    {case.mutated_line or '(line removed)'}\n\n"
        f"## Reviewer comment\nLocation: {c.path}:{c.line}\nTitle: {c.title}\n{c.body}"
    )
    for llm in judges:
        verdict = llm.structured(
            [{"role": "system", "content": JUDGE_PROMPT}, {"role": "user", "content": prompt}], JudgeVerdict
        )
        j.votes[llm.model] = verdict.same_bug
        j.reasons[llm.model] = verdict.reason
    return j
