"""Decide whether a review comment describes the case's known bug.

Two models from different families judge each candidate comment. If they
agree, that's the answer. If they disagree, or one of them is unavailable
(free-tier quotas run out), the comment is "disputed" and needs a tie-break in
agent/evals/labels.jsonl. Until then it counts as a miss, so disputes can only
make the reported numbers more conservative.
"""

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel

from redline.core.llm import LLM, LLMError
from redline.core.models import ReviewComment
from redline.evals.dataset import EVALS_DIR, Case

LABELS_FILE = EVALS_DIR / "private" / "labels.jsonl"

JUDGE_PROMPT = """You grade an automated code reviewer.

You will see a known bug in a pull request and one comment the reviewer left near it.
Decide whether the comment identifies that bug: would a developer who reads it look at
the buggy change and fix it? The comment does not need the same words. Describing the
symptom counts if it is caused by the known bug. Answer false if the comment is about a
different problem, even one on the same line, or if it only vaguely says the code "may be wrong".

Respond with JSON only."""


class JudgeVerdict(BaseModel):
    same_bug: bool
    reason: str


@dataclass
class Judgement:
    key: str
    votes: dict[str, bool] = field(default_factory=dict)
    reasons: dict[str, str] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)  # judges that couldn't answer
    label: bool | None = None  # tie-break from labels.jsonl, if any

    @property
    def disputed(self) -> bool:
        if self.label is not None:
            return False
        if len(set(self.votes.values())) > 1:
            return True
        # A judge was unavailable: a tie-break is needed unless the judge that answered said "no".
        return bool(self.missing) and (not self.votes or any(self.votes.values()))

    @property
    def match(self) -> bool:
        if self.label is not None:
            return self.label
        return bool(self.votes) and not self.missing and all(self.votes.values())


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


def describe_bug(case: Case) -> str:
    if case.kind == "real":
        patch = case.fix_patch or ""
        if len(patch) > 3000:
            patch = patch[:3000] + "\n... (truncated)"
        return (
            f"## Known bug (real, from {case.source})\nIssue: {case.title}\n"
            f"File: {case.path}, around lines {', '.join(map(str, case.target_lines[:6]))} of the PR's version.\n"
            "The pull request undoes the fix below, so it brings this bug back:\n"
            f"```diff\n{patch}\n```"
        )
    return (
        f"## Known bug (planted)\nFile: {case.path}, line {case.bug_line}, in `{case.function}`\n"
        f"Change: {case.description}\nOriginal line: {case.original_line}\n"
        f"Buggy line:    {case.mutated_line or '(line removed)'}"
    )


def judge_comment(case: Case, c: ReviewComment, judges: list[LLM], labels: dict[str, bool]) -> Judgement:
    j = Judgement(key=comment_key(case, c), label=labels.get(comment_key(case, c)))
    prompt = f"{describe_bug(case)}\n\n## Reviewer comment\nLocation: {c.path}:{c.line}\nTitle: {c.title}\n{c.body}"
    for llm in judges:
        try:
            verdict = llm.structured(
                [{"role": "system", "content": JUDGE_PROMPT}, {"role": "user", "content": prompt}], JudgeVerdict
            )
        except LLMError as exc:
            j.missing.append(llm.model)
            j.reasons[llm.model] = f"(unavailable: {str(exc)[:80]})"
            continue
        j.votes[llm.model] = verdict.same_bug
        j.reasons[llm.model] = verdict.reason
    return j
