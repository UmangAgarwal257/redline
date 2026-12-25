import json

from redline.core.diff import load_diff
from redline.core.engine import ReviewConfig, review_files
from redline.core.llm import LLM
from redline.core.models import ReviewComment
from redline.core.review import batch_files, validate_locations
from tests.test_diff import BASE, HEAD


def comment(**overrides) -> ReviewComment:
    data = dict(
        path="stats.py",
        line=3,
        severity="major",
        category="bug",
        title="Loop reads past the end of the list",
        body="range(len(items) + 1) makes the last iteration index items[len(items)], raising IndexError.",
        confidence=0.95,
        suggested_fix="    for i in range(len(items)):",
    )
    data.update(overrides)
    return ReviewComment(**data)


def test_validate_locations(make_repo):
    repo, base, head = make_repo({"stats.py": BASE}, {"stats.py": HEAD})
    files = load_diff(repo, base, head)
    kept, dropped = validate_locations(
        [
            comment(),
            comment(line=9),  # outside the diff
            comment(path="other.py"),  # not in the PR
            comment(start_line=2, line=4),  # range fully inside the diff
            comment(start_line=3, line=3),  # degenerate range becomes a single line
        ],
        files,
    )
    assert [(c.start_line, c.line) for c in kept] == [(None, 3), (2, 4), (None, 3)]
    assert sorted(d.reason for d in dropped) == ["file not in diff", "line outside diff"]


def test_batching_splits_by_size(make_repo):
    repo, base, head = make_repo({"a.py": "a = 1\n", "b.py": "b = 1\n"}, {"a.py": "a = 2\n", "b.py": "b = 2\n"})
    files = load_diff(repo, base, head)
    assert len(batch_files(files)) == 1
    assert len(batch_files(files, max_chars=60)) == 2  # each file fits alone, not together


def test_review_end_to_end_with_mock_model(make_repo, tmp_path):
    repo, base, head = make_repo({"stats.py": BASE}, {"stats.py": HEAD})
    files = load_diff(repo, base, head)
    canned = json.dumps({"comments": [comment().model_dump(), comment(line=9).model_dump()]})
    llm = LLM("openai/gpt-4o-mini", cache_dir=tmp_path / "cache", extra={"mock_response": canned})

    result = review_files(files, ReviewConfig(model=llm.model, use_critique=False), llm)

    assert [(c.path, c.line) for c in result.comments] == [("stats.py", 3)]
    assert [d.reason for d in result.dropped] == ["line outside diff"]
    assert result.calls == 1 and result.cached_calls == 0

    # Same request again: served from the cache, no model call.
    again = review_files(files, ReviewConfig(model=llm.model, use_critique=False), llm)
    assert len(again.comments) == 1
    assert llm.usage.cached_calls == 1


def test_claude_models_are_not_asked_to_write_out_their_reasoning(make_repo):
    from redline.core.models import PlainReviewOutput, ReviewOutput
    from redline.core.review import review_messages

    repo, base, head = make_repo({"stats.py": BASE}, {"stats.py": HEAD})
    files = load_diff(repo, base, head)
    for model in ("anthropic/claude-sonnet-5-5", "claude-opus-5-5", "openrouter/anthropic/claude-sonnet-5-5"):
        messages, output = review_messages(model, files, None)
        assert output is PlainReviewOutput
        assert "analysis" not in messages[0]["content"]
        assert "analysis" not in PlainReviewOutput.model_json_schema()["properties"]
    messages, output = review_messages("gemini/gemini-3.5-flash-lite", files, None)
    assert output is ReviewOutput and "write your working in the `analysis` field" in messages[0]["content"]


def test_large_prs_review_important_files_first_and_split_huge_ones(make_repo):
    from redline.core.review import batch_files

    big = "".join(f"def f{i}(x):\n    return x + {i}\n\n\n" for i in range(400))
    repo, base, head = make_repo(
        {"docs/guide.md": "a\n", "tests/test_core.py": "x = 1\n", "core.py": "y = 1\n", "big.py": "z = 0\n"},
        {
            "docs/guide.md": "b\n",
            "tests/test_core.py": "x = 2\n",
            "core.py": "y = 2\n",
            "big.py": big,
        },
    )
    files = load_diff(repo, base, head)
    order = [f.path for batch in batch_files(files, max_chars=6000) for f in batch]
    assert order[0] == "big.py"  # most-changed source first
    assert order.index("core.py") < order.index("tests/test_core.py") < order.index("docs/guide.md")
    assert order.count("big.py") > 1  # the huge file was split into pieces
    assert all(sum(len(f.render()) for f in b) <= 6000 or len(b) == 1 for b in batch_files(files, max_chars=6000))


def test_review_cap_names_skipped_files(make_repo, monkeypatch, tmp_path):
    import json

    from redline.core import engine
    from redline.github.format import review_summary

    monkeypatch.setattr(engine, "MAX_REQUESTS_PER_REVIEW", 1)
    monkeypatch.setattr(engine, "batch_files", lambda files: [[f] for f in files])
    repo, base, head = make_repo({"a.py": "a = 1\n", "b.py": "b = 1\n"}, {"a.py": "a = 2\n", "b.py": "b = 2\n"})
    files = load_diff(repo, base, head)
    llm = LLM("openai/gpt-4o-mini", cache=False, extra={"mock_response": json.dumps({"comments": []})})
    result = review_files(files, ReviewConfig(model=llm.model), llm)
    assert result.calls == 1 and result.skipped_files == ["b.py"]
    assert "1 lowest-priority file was not reviewed: `b.py`" in review_summary(result)


def test_a_spending_limit_reached_midway_keeps_the_findings_so_far(make_repo, monkeypatch):
    import json

    from redline.core import engine
    from redline.core.llm import AccountBudget
    from redline.github.format import review_summary, status_description

    monkeypatch.setenv("REDLINE_CACHE", "off")  # as hosted; a cached answer is free, so the limit lets it through
    repo, base, head = make_repo({"stats.py": BASE, "b.py": BASE}, {"stats.py": HEAD, "b.py": HEAD})
    monkeypatch.setattr(engine, "batch_files", lambda files: [[f] for f in sorted(files, key=lambda f: f.path, reverse=True)])
    config = engine.ReviewConfig(
        model="openai/gpt-4o-mini",
        llm_kwargs={"mock_response": json.dumps({"comments": [comment().model_dump()]})},
        budget=AccountBudget(limit_usd=0.000001, spent_usd=0.0, resumes="January 1"),  # room for one call
    )
    result = engine.review(repo, base, head, config)
    assert [c.path for c in result.comments] == ["stats.py"] and result.calls == 1
    assert result.limit_reached and result.skipped_files == ["b.py"]
    assert "monthly AI spending limit was reached, so the 1 lowest-priority file was not reviewed: `b.py`" in review_summary(
        result
    )
    assert status_description(result) == "1 issue · most severe: major · 1 file not reviewed: spending limit reached"
