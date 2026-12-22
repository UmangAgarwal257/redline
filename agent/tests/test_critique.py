import json

from redline.core.critique import apply_limits, verify
from redline.core.diff import load_diff
from redline.core.engine import ReviewConfig, review_files
from redline.core.llm import LLM
from tests.test_diff import BASE, HEAD
from tests.test_review import comment


def mock_llm(tmp_path, payload: dict) -> LLM:
    return LLM("openai/gpt-4o-mini", cache=False, extra={"mock_response": json.dumps(payload)})


def test_verify_keeps_drops_and_lowers_confidence(tmp_path):
    comments = [comment(title="real bug"), comment(title="style nit", line=4), comment(title="unjudged", line=5)]
    llm = mock_llm(
        tmp_path,
        {
            "verdicts": [
                {"index": 0, "keep": True, "confidence": 0.8, "reason": "IndexError on last iteration"},
                {"index": 1, "keep": False, "confidence": 0.1, "reason": "style preference"},
            ]
        },
    )
    kept, dropped = verify(llm, comments, "diff")
    assert [c.title for c in kept] == ["real bug", "unjudged"]
    assert kept[0].confidence == 0.8  # min(0.95, 0.8)
    assert [d.reason for d in dropped] == ["critique: style preference"]


def test_verify_skips_model_when_nothing_to_check(tmp_path):
    llm = mock_llm(tmp_path, {"verdicts": []})
    assert verify(llm, [], "diff") == ([], [])
    assert llm.usage.calls == 0


def test_limits_threshold_dedupe_and_cap(make_repo):
    repo, base, head = make_repo({"stats.py": BASE}, {"stats.py": HEAD})
    files = load_diff(repo, base, head)
    comments = [
        comment(title="unsure", line=2, confidence=0.4),
        comment(title="minor dup", line=3, severity="minor", confidence=0.9),
        comment(title="major", line=3, severity="major", confidence=0.7),
        comment(title="critical", line=4, severity="critical", confidence=0.65),
        comment(title="minor", line=5, severity="minor", confidence=0.99),
    ]
    kept, dropped = apply_limits(comments, files, min_confidence=0.6, max_comments=2)
    assert [c.title for c in kept] == ["critical", "major"]
    reasons = {d.comment.title: d.reason for d in dropped}
    assert reasons == {
        "unsure": "confidence 0.40 below 0.6",
        "minor dup": "duplicate on same line",
        "minor": "over the 2-comment limit",
    }


def test_fix_identical_to_current_code_is_removed(make_repo):
    repo, base, head = make_repo({"stats.py": BASE}, {"stats.py": HEAD})
    files = load_diff(repo, base, head)
    no_op = comment(suggested_fix="    for i in range(len(items) + 1):\n")
    real = comment(line=4, suggested_fix="        result += items[i - 1]")
    kept, _ = apply_limits([no_op, real], files, min_confidence=0.0, max_comments=5)
    fixes = {c.line: c.suggested_fix for c in kept}
    assert fixes == {3: None, 4: "        result += items[i - 1]"}


def test_engine_runs_review_then_critique(make_repo, tmp_path):
    """One request reviews, a second verifies. The mock answers both with the same JSON,
    which carries no verdicts, so every comment is kept."""
    repo, base, head = make_repo({"stats.py": BASE}, {"stats.py": HEAD})
    files = load_diff(repo, base, head)
    llm = mock_llm(tmp_path, {"comments": [comment().model_dump()], "verdicts": []})
    result = review_files(files, ReviewConfig(model=llm.model, use_critique=True), llm, repo=repo, head=head)
    assert result.calls == 2
    assert [(c.path, c.line) for c in result.comments] == [("stats.py", 3)]


def test_fixes_that_break_the_file_are_dropped(make_repo):
    repo, base, head = make_repo({"stats.py": BASE}, {"stats.py": HEAD})
    files = load_diff(repo, base, head)
    fd = files[0]
    from redline.core.critique import fix_applies

    assert fix_applies(fd, 3, 3, "    for i in range(len(items)):")
    # Covers more lines than its range: the line after it would be duplicated.
    assert not fix_applies(fd, 3, 3, "    for i in range(len(items)):\n        result += items[i]")
    # Not valid Python.
    assert not fix_applies(fd, 3, 3, "    for i in range(len(items):")
    kept, _ = apply_limits([comment(suggested_fix="    for i in range(len(items):")], files, 0.0, 5)
    assert kept[0].suggested_fix is None  # the comment stays, the broken fix goes
