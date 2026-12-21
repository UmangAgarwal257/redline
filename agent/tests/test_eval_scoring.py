from redline.evals.judge import Judgement
from redline.evals.run import CaseResult, _near, summarize

from tests.test_review import comment


def test_near_window_and_ranges():
    assert _near(comment(line=10), [15])
    assert not _near(comment(line=10), [16])
    assert _near(comment(start_line=20, line=30), [25])
    assert _near(comment(start_line=20, line=30), [35])
    assert not _near(comment(start_line=20, line=30), [14])


def test_judgement_needs_both_votes_or_a_label():
    agree = Judgement(key="k", votes={"a": True, "b": True})
    split = Judgement(key="k", votes={"a": True, "b": False})
    settled = Judgement(key="k", votes={"a": True, "b": False}, label=True)
    assert agree.match and not agree.disputed
    assert not split.match and split.disputed  # counted as a miss until tie-broken
    assert settled.match and not settled.disputed


def test_summary_metrics():
    results = [
        CaseResult("s1", "seeded", "boundary", "full", comments=2, caught=True, true_comments=1, latency_s=2.0),
        CaseResult("s2", "seeded", "guard", "full", comments=0, latency_s=4.0),
        CaseResult("c1", "clean", None, "full", comments=1, latency_s=3.0),
        CaseResult("c2", "clean", None, "full", comments=0, latency_s=1.0),
        CaseResult("s3", "seeded", "logic", "full", error="quota"),
    ]
    s = summarize(results)
    assert s["cases"] == 4 and s["errors"] == 1
    assert s["recall_seeded"] == 0.5 and s["recall_real"] is None
    assert s["precision"] == 1 / 3
    assert s["clean_flagged"] == 0.5 and s["fp_per_clean"] == 0.5
    assert s["p50_latency_s"] == 2.5


def test_unavailable_judge_needs_tie_break():
    one_yes = Judgement(key="k", votes={"a": True}, missing=["b"])
    one_no = Judgement(key="k", votes={"a": False}, missing=["b"])
    none = Judgement(key="k", missing=["a", "b"])
    assert one_yes.disputed and not one_yes.match
    assert not one_no.disputed and not one_no.match
    assert none.disputed and not none.match


def test_real_bug_cases_match_any_bug_line():
    assert _near(comment(line=40), [10, 37])
    assert not _near(comment(line=40), [10, 20])
