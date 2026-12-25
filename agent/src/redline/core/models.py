"""Typed shapes for what the model returns and what Redline produces.

The model's JSON is validated against these Pydantic classes. If it returns
something malformed (a missing field, a confidence of 7), validation fails and
the request is retried with the error message, instead of crashing later.
"""

from typing import Literal

from pydantic import BaseModel, Field

Severity = Literal["critical", "major", "minor"]
Category = Literal["bug", "security", "concurrency", "error-handling", "performance", "other"]


class ReviewComment(BaseModel):
    path: str = Field(description="File path exactly as shown after '###' in the diff.")
    line: int = Field(description="New-file line number the problem is on (or the last line of a range).")
    start_line: int | None = Field(
        default=None,
        description="First line of a multi-line range. Leave null for a single line.",
    )
    severity: Severity
    category: Category
    title: str = Field(description="One short sentence naming the problem.")
    body: str = Field(description="What goes wrong and when: a concrete input or situation that triggers it. 1-3 sentences.")
    confidence: float = Field(ge=0, le=1, description="Probability this is a real problem a maintainer would want fixed.")
    suggested_fix: str | None = Field(
        default=None,
        description=(
            "Exact replacement code for lines start_line..line (or just `line`), with correct indentation. "
            "Null if the fix is not a small local edit."
        ),
    )


class ReviewOutput(BaseModel):
    # Comes first, so the model reasons through the code before committing to comments.
    # Never shown to users.
    analysis: str = Field(
        default="",
        description="Brief working notes: what each changed function should do, and what you traced to check it.",
    )
    comments: list[ReviewComment] = Field(default_factory=list)


class DroppedComment(BaseModel):
    comment: ReviewComment
    reason: str


class ReviewResult(BaseModel):
    """What one review run produced, including what was thrown away and why."""

    comments: list[ReviewComment] = Field(default_factory=list)
    dropped: list[DroppedComment] = Field(default_factory=list)
    model: str
    skipped_files: list[str] = Field(default_factory=list)  # left out of a very large PR, or past the spending limit
    limit_reached: bool = False  # the account's monthly spending limit cut the review short
    calls: int = 0
    cached_calls: int = 0
    cost_usd: float = 0.0
    latency_s: float = 0.0


class PlainReviewOutput(BaseModel):
    """ReviewOutput without the analysis field, for models that reason natively (Claude)."""

    comments: list[ReviewComment] = Field(default_factory=list)
