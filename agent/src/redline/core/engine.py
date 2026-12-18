"""Runs a full review. The GitHub worker and the eval harness both call `review()`,
so the eval numbers describe exactly what users get."""

from dataclasses import dataclass
from pathlib import Path

from redline.core.diff import FileDiff, load_diff
from redline.core.llm import LLM
from redline.core.models import ReviewResult
from redline.core.review import batch_files, review_batch, validate_locations


@dataclass
class ReviewConfig:
    model: str
    api_key: str | None = None
    use_context: bool = True
    use_critique: bool = True


def review(repo: Path, base: str, head: str, config: ReviewConfig, llm: LLM | None = None) -> ReviewResult:
    files = load_diff(repo, base, head)
    return review_files(files, config, llm)


def review_files(files: list[FileDiff], config: ReviewConfig, llm: LLM | None = None) -> ReviewResult:
    llm = llm or LLM(config.model, api_key=config.api_key)
    result = ReviewResult(model=config.model)

    for batch in batch_files(files):
        raw = review_batch(llm, batch)
        kept, dropped = validate_locations(raw, batch)
        result.comments.extend(kept)
        result.dropped.extend(dropped)

    result.comments.sort(key=lambda c: (c.path, c.line))
    result.calls = llm.usage.calls
    result.cached_calls = llm.usage.cached_calls
    result.cost_usd = llm.usage.cost_usd
    result.latency_s = llm.usage.latency_s
    return result
