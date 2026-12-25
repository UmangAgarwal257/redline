"""Bring your own key: encrypted storage, allowed providers, and spend tracking."""

import base64

import pytest

from redline import crypto
from redline.core.llm import LLM
from redline.feedback import comment_kind, is_redline_comment, suggestion_applied
from redline.installations import validate_model

SECRET = base64.b64encode(b"k" * 32).decode()


def test_encrypt_round_trip_and_never_plain():
    token = crypto.encrypt("sk-ant-secret", 42, secret=SECRET)
    assert token.startswith("v1.") and "sk-ant-secret" not in token
    assert crypto.decrypt(token, 42, secret=SECRET) == "sk-ant-secret"
    assert crypto.encrypt("sk-ant-secret", 42, secret=SECRET) != token  # fresh nonce every time


def test_key_bound_to_its_installation_and_secret():
    token = crypto.encrypt("sk-ant-secret", 42, secret=SECRET)
    with pytest.raises(crypto.SecretError):
        crypto.decrypt(token, 43, secret=SECRET)  # copied into another installation's row
    with pytest.raises(crypto.SecretError):
        crypto.decrypt(token, 42, secret=base64.b64encode(b"x" * 32).decode())
    tampered = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
    with pytest.raises(crypto.SecretError):
        crypto.decrypt(tampered, 42, secret=SECRET)


# Made by the dashboard (web/src/lib/secrets.ts): encryptKey("sk-test-node-vector", 4242) with this secret.
FROM_DASHBOARD = "v1.vJWD7mItqdo2pAFK-nav62NgVm67r-bRwywZ-kXaULatUexD-Q6x6gIPHlE5PmY="
VECTOR_SECRET = base64.b64encode(b"t" * 32).decode()


def test_reads_a_key_the_dashboard_encrypted():
    assert crypto.decrypt(FROM_DASHBOARD, 4242, secret=VECTOR_SECRET) == "sk-test-node-vector"
    with pytest.raises(crypto.SecretError):
        crypto.decrypt(FROM_DASHBOARD, 4243, secret=VECTOR_SECRET)


def test_secret_must_be_set_and_valid(monkeypatch):
    monkeypatch.delenv("REDLINE_SECRET_KEY", raising=False)
    with pytest.raises(crypto.SecretError, match="openssl rand"):
        crypto.encrypt("k", 1)
    with pytest.raises(crypto.SecretError, match="32 bytes"):
        crypto.encrypt("k", 1, secret=base64.b64encode(b"short").decode())
    with pytest.raises(crypto.SecretError, match="base64"):
        crypto.encrypt("k", 1, secret="not base64!")


@pytest.mark.parametrize("model", ["anthropic/claude-sonnet-5-6", "openai/gpt-6", "gemini/gemini-3.5-pro", " groq/llama-5 "])
def test_key_only_providers_allowed(model):
    assert validate_model(model) == model.strip()


@pytest.mark.parametrize(
    "model", ["bedrock/anthropic.claude", "vertex_ai/gemini", "ollama/llama3", "azure/gpt", "claude", "openai/"]
)
def test_providers_using_server_credentials_or_network_rejected(model):
    with pytest.raises(ValueError):
        validate_model(model)


def test_spend_cap_only_tracks_the_servers_own_key(tmp_path):
    assert LLM("anthropic/claude-sonnet-5-6", cache_dir=tmp_path).ledger is not None
    assert LLM("anthropic/claude-sonnet-5-6", api_key="sk-user", cache_dir=tmp_path).ledger is None


def test_feedback_helpers():
    bug = {"user": {"type": "Bot"}, "body": "🟠 **Off by one**\n\nx\n\n<sub>bug · confidence 90% · Redline</sub>"}
    new_bug = {"user": {"type": "Bot"}, "body": "🟠 **Major** · Bug\n\nx\n\n<!-- redline:bug -->"}
    new_improve = {"user": {"type": "Bot"}, "body": "📖 **Readability** · Suggestion\n\n<!-- redline:improve -->"}
    assert is_redline_comment(new_bug) and comment_kind(new_bug["body"]) == "bug"
    assert is_redline_comment(new_improve) and comment_kind(new_improve["body"]) == "improve"
    improve = {"user": {"type": "Bot"}, "body": "📖 **Rename**\n\n<sub>readability · Redline</sub>"}
    human = {"user": {"type": "User"}, "body": "<sub>bug · confidence 90% · Redline</sub>"}
    assert is_redline_comment(bug) and is_redline_comment(improve) and not is_redline_comment(human)
    assert comment_kind(bug["body"]) == "bug" and comment_kind(improve["body"]) == "improve"

    before, after = "for i in range(n + 1):\n    total += i\n", "for i in range(n):\n    total += i\n"
    assert suggestion_applied("for i in range(n):", before, after) is True
    assert suggestion_applied("for i in range(n):", before, before) is False
    assert suggestion_applied("for i in range(n):", after, after) is False  # was already there
    assert suggestion_applied("", before, after) is None  # deleting lines: can't tell
    assert suggestion_applied("x = 1", before, None) is None


def test_posted_errors_never_quote_a_key_or_a_token(tmp_path, monkeypatch):
    import subprocess

    from redline import worker
    from redline.core.llm import LLMError

    rejected = LLMError("openai/gpt-6: Incorrect API key provided: sk-proj-********WXYZ. You can find your API key at ...")
    assert worker._describe(rejected) == "openai/gpt-6: Incorrect API key provided: <key>. You can find your API key at ..."

    def hangs(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(worker.subprocess, "run", hangs)
    with pytest.raises(subprocess.CalledProcessError) as stuck:
        worker.Checkout(tmp_path, "https://github.test/o/r.git", "ghs_token", 1).git("fetch", "-q")
    assert worker._describe(stuck.value) == f"git failed: fetch took longer than {worker.GIT_TIMEOUT}s"
    assert "Authorization" not in str(stuck.value)


def test_the_limit_says_when_it_starts_over():
    from datetime import UTC, datetime

    from redline.installations import next_month

    assert next_month(datetime(2026, 12, 25, tzinfo=UTC)) == "January 1"
    assert next_month(datetime(2026, 1, 31, tzinfo=UTC)) == "February 1"
    assert next_month(datetime(2026, 11, 30, 23, 59, tzinfo=UTC)) == "December 1"


def test_prices_are_known_for_every_provider_litellm_can_price():
    from redline.core.llm import known_price

    assert all(known_price(m) for m in ("anthropic/claude-sonnet-5-6", "openai/gpt-4o-mini", "gemini/gemini-2.5-flash"))
    assert not known_price("openai/made-up-model")
