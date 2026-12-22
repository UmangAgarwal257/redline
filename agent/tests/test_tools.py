import json

from redline.config import parse_config
from redline.core.diff import load_diff, restrict_to_new_changes
from redline.core.llm import LLM
from redline.tools import PRContext, describe, improve
from tests.test_diff import BASE, HEAD

# ------------------------------------------------------------------ config


def test_config_defaults():
    cfg = parse_config(None)
    assert cfg.review.auto and cfg.describe.auto and not cfg.improve.auto
    assert cfg.review.min_confidence == 0.6 and cfg.review.max_comments == 5


def test_config_overrides_and_ignore_globs():
    cfg = parse_config(
        """
        [review]
        auto = false
        min_confidence = 0.8
        max_comments = 3
        ignore = ["docs/**", "*.lock"]
        extra_instructions = "Money is integer cents."
        [describe]
        auto = false
        """
    )
    assert not cfg.review.auto and not cfg.describe.auto
    assert (cfg.review.min_confidence, cfg.review.max_comments) == (0.8, 3)
    assert cfg.ignored("docs/guide/intro.md") and cfg.ignored("poetry.lock") and not cfg.ignored("src/app.py")
    assert cfg.extra_instructions == "Money is integer cents."


def test_bad_config_falls_back_with_warnings():
    assert parse_config("[review\nauto = ").warnings[0].startswith(".redline.toml is not valid TOML")
    cfg = parse_config("[review]\nmin_confidence = 7\nmax_comments = 'lots'")
    assert cfg.review.min_confidence == 0.6 and cfg.review.max_comments == 5
    assert len(cfg.warnings) == 2


# ------------------------------------------------------------- incremental


def test_restrict_to_new_changes(make_repo):
    # The PR first changes total(); a later push changes mean() only.
    second_push = HEAD.replace("return total(items) / len(items)", "return total(items) / max(len(items), 1)")
    repo, base, head = make_repo({"stats.py": BASE}, {"stats.py": HEAD})
    import subprocess

    first_head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    (repo / "stats.py").write_text(second_push)
    subprocess.run(["git", "-C", str(repo), "commit", "-qam", "push 2"], check=True)

    full = load_diff(repo, base, "pr")
    new = load_diff(repo, first_head, "pr", base_is_merge_base=True)
    [fd] = restrict_to_new_changes(full, new)
    assert fd.added_lines == {9}  # only mean()'s line, not the earlier change on line 3
    assert 3 in fd.commentable_lines  # positions still come from the full PR diff
    assert restrict_to_new_changes(full, []) == []


# --------------------------------------------------------------- describe


def test_describe_section_replaces_itself_and_keeps_author_text():
    d = describe.PRDescription(
        summary="Adds checkout.",
        changes=[describe.FileChange(path="a.py", summary="new")],
        risk="medium",
        risk_notes="Check discounts.",
    )
    section = describe.render(d)
    body = describe.merge_into_body("My notes.", section)
    assert body.startswith("My notes.\n\n<!-- redline:describe:start -->")
    again = describe.merge_into_body(body, section.replace("Adds checkout.", "Adds checkout v2."))
    assert again.count("redline:describe:start") == 1 and "v2" in again and again.startswith("My notes.")
    assert describe.merge_into_body(None, section) == section


# ---------------------------------------------------------------- improve


def _pr(make_repo):
    repo, base, head = make_repo({"stats.py": BASE}, {"stats.py": HEAD})
    return PRContext("Fix totals", "", load_diff(repo, base, head), None)


def _suggestion(**kw):
    data = dict(
        path="stats.py",
        line=3,
        category="readability",
        title="Iterate directly",
        body="Simpler.",
        suggested_fix="    for item in items:",
        confidence=0.8,
    )
    data.update(kw)
    return data


def test_improve_keeps_only_valid_committable_suggestions(make_repo):
    pr = _pr(make_repo)
    canned = {
        "suggestions": [
            _suggestion(),
            _suggestion(line=30, title="outside diff"),
            _suggestion(title="no-op", suggested_fix="    for i in range(len(items) + 1):"),
        ]
    }
    llm = LLM("openai/gpt-4o-mini", cache=False, extra={"mock_response": json.dumps(canned)})
    kept = improve.run(llm, pr)
    assert [s.title for s in kept] == ["Iterate directly"]
    [c] = improve.review_comments(kept)
    assert c["line"] == 3 and "````suggestion\n    for item in items:\n````" in c["body"]


def test_docs_suggestions_must_keep_the_original_code(make_repo):
    pr = _pr(make_repo)
    canned = {
        "suggestions": [
            _suggestion(
                line=1, category="documentation", title="good", suggested_fix='def total(items):\n    """Sum of items."""'
            ),
            _suggestion(
                line=1, category="documentation", title="rewrites the signature", suggested_fix='def total(xs):\n    """Sum."""'
            ),
        ]
    }
    llm = LLM("openai/gpt-4o-mini", cache=False, extra={"mock_response": json.dumps(canned)})
    assert [s.title for s in improve.run(llm, pr, docs=True)] == ["good"]


def test_improve_skips_lines_the_bug_review_owns(make_repo):
    pr = _pr(make_repo)
    canned = {
        "suggestions": [
            _suggestion(title="duplicate of a bug comment"),
            _suggestion(line=4, title="fresh", suggested_fix="        result += items[i]  # accumulate"),
        ]
    }
    llm = LLM("openai/gpt-4o-mini", cache=False, extra={"mock_response": json.dumps(canned)})
    assert [s.title for s in improve.run(llm, pr, taken={("stats.py", 3)})] == ["fresh"]


def test_feature_prs_are_not_real_bug_cases():
    from redline.evals.realbugs import looks_like_feature

    assert looks_like_feature("support snapshot versioning")
    assert looks_like_feature("Add `mark_unchanged` method to `watch::Receiver`")
    assert not looks_like_feature("Fix: support for empty headers crashes the parser")
    assert not looks_like_feature("requests.get is ALWAYS sending content length")


def test_critique_is_off_by_default_and_can_be_enabled():
    assert parse_config(None).review.critique is False
    assert parse_config("[review]\ncritique = true\n").review.critique is True
