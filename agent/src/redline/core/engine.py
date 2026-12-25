"""Runs a full review. The GitHub worker and the eval harness both call `review()`,
so the eval numbers describe exactly what users get."""

import dataclasses
from dataclasses import dataclass, field
from pathlib import Path

from redline.core.context import gather_context
from redline.core.critique import apply_limits, verify
from redline.core.diff import FileDiff, load_diff
from redline.core.llm import LLM, AccountBudget, SpendLimitReached
from redline.core.models import ReviewResult
from redline.core.review import MAX_REQUESTS_PER_REVIEW, batch_files, build_user_prompt, review_batch, validate_locations


@dataclass
class ReviewConfig:
    model: str
    api_key: str | None = None
    use_context: bool = True
    # Off by default: on the dev split it cost recall for a weak model and changed nothing for a strong one.
    use_critique: bool = False
    min_confidence: float = 0.6
    max_comments: int = 5
    # Extra options for the model call, e.g. api_base for a self-hosted or proxied endpoint.
    llm_kwargs: dict = field(default_factory=dict)
    # Guidance from the repo's maintainers (.redline.toml), added to the review prompt.
    extra_instructions: str = ""
    # The account's monthly spending limit on its own key, if it set one.
    budget: AccountBudget | None = None


def review(
    repo: Path, base: str, head: str, config: ReviewConfig, llm: LLM | None = None, *, base_is_merge_base: bool = False
) -> ReviewResult:
    files = load_diff(repo, base, head, base_is_merge_base=base_is_merge_base)
    return review_files(files, config, llm, repo=repo, head=head)


def review_files(
    files: list[FileDiff],
    config: ReviewConfig,
    llm: LLM | None = None,
    *,
    repo: Path | None = None,
    head: str | None = None,
) -> ReviewResult:
    llm = llm or LLM(config.model, api_key=config.api_key, extra=config.llm_kwargs, budget=config.budget)
    # The LLM may be shared by a whole job (a description is written first), so count only this review's calls.
    before = dataclasses.replace(llm.usage)
    result = ReviewResult(model=config.model)
    candidates = []

    batches = batch_files(files)
    if len(batches) > MAX_REQUESTS_PER_REVIEW:
        reviewed = {f.path for b in batches[:MAX_REQUESTS_PER_REVIEW] for f in b}
        result.skipped_files = sorted({f.path for b in batches[MAX_REQUESTS_PER_REVIEW:] for f in b} - reviewed)
        batches = batches[:MAX_REQUESTS_PER_REVIEW]
    for i, batch in enumerate(batches):
        context = gather_context(repo, head, batch) if config.use_context and repo and head else None
        try:
            raw = review_batch(llm, batch, context, config.extra_instructions)
            kept, dropped = validate_locations(raw, batch)
            if config.use_critique:
                kept, weak = verify(llm, kept, build_user_prompt(batch, context))
                dropped = [*dropped, *weak]
        except SpendLimitReached:
            if i == 0:
                raise
            # Keep what the account has already paid for, and say which files are missing.
            missing = {f.path for b in batches[i:] for f in b} - {f.path for b in batches[:i] for f in b}
            result.skipped_files = sorted(missing | set(result.skipped_files))
            result.limit_reached = True
            break
        result.dropped.extend(dropped)
        candidates.extend(kept)

    final, dropped = apply_limits(candidates, files, config.min_confidence, config.max_comments)
    result.comments = sorted(final, key=lambda c: (c.path, c.line))
    result.dropped.extend(dropped)
    result.calls = llm.usage.calls - before.calls
    result.cached_calls = llm.usage.cached_calls - before.cached_calls
    result.cost_usd = llm.usage.cost_usd - before.cost_usd
    result.latency_s = llm.usage.latency_s - before.latency_s
    return result
