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
    repo, base, head = make_repo(
        {"a.py": "a = 1\n", "b.py": "b = 1\n"}, {"a.py": "a = 2\n", "b.py": "b = 2\n"}
    )
    files = load_diff(repo, base, head)
    assert len(batch_files(files)) == 1
    assert len(batch_files(files, max_chars=10)) == 2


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
