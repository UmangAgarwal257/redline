import pytest
from pydantic import BaseModel

from redline.core import llm as llm_module
from redline.core.llm import LLM, LLMError, RateLimiter, _short_message


class Answer(BaseModel):
    value: int


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    sleeps = []
    monkeypatch.setattr(llm_module.time, "sleep", sleeps.append)
    return sleeps


def test_transient_errors_are_retried_then_reported(no_sleep):
    llm = LLM("openai/gpt-4o-mini", cache=False, retries=2, extra={"mock_response": "litellm.RateLimitError"})
    with pytest.raises(LLMError, match="still failing after 2 retries"):
        llm.structured([{"role": "user", "content": "hi"}], Answer)
    assert len(no_sleep) == 2  # backed off twice before giving up


def test_permanent_errors_fail_immediately(no_sleep, monkeypatch):
    llm = LLM("openai/gpt-4o-mini", cache=False, retries=3)

    def no_credit(*args, **kwargs):
        import litellm

        raise litellm.RateLimitError(
            message="You have no credits remaining.", llm_provider="openai", model="gpt-4o-mini"
        )

    monkeypatch.setattr(llm.client.chat.completions, "create_with_completion", no_credit)
    with pytest.raises(LLMError, match="no credits remaining"):
        llm.structured([{"role": "user", "content": "hi"}], Answer)
    assert no_sleep == []


def test_short_message_extracts_provider_text():
    raw = 'litellm.NotFoundError: GeminiException - {"error": {"code": 404, "message": "Model gone.", "status": "NOT_FOUND"}}'
    assert _short_message(Exception(raw)) == "Model gone."


def test_rate_limiter_is_shared_per_model():
    assert RateLimiter.for_model("a", 10) is RateLimiter.for_model("a", 10)
    assert RateLimiter.for_model("a", 10) is not RateLimiter.for_model("b", 10)


def test_hung_provider_is_cut_off_by_wall_clock(monkeypatch):
    import threading

    llm = LLM("openai/gpt-4o-mini", cache=False, retries=0, timeout=0.2)
    release = threading.Event()
    monkeypatch.setattr(llm.client.chat.completions, "create_with_completion", lambda **kw: release.wait(5))
    started = llm_module.time.perf_counter()
    with pytest.raises(LLMError, match="no response within"):
        llm.structured([{"role": "user", "content": "hi"}], Answer)
    release.set()
    assert llm_module.time.perf_counter() - started < 2


def test_manual_model_writes_request_then_reads_answer(tmp_path, monkeypatch):
    from redline.core.llm import PendingAnswer

    monkeypatch.setattr(llm_module, "MANUAL_DIR", tmp_path)
    llm = LLM("manual/tester", cache=False)
    messages = [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "What is 2+2?"}]
    with pytest.raises(PendingAnswer):
        llm.structured(messages, Answer)
    [request] = (tmp_path / "tester" / "requests").glob("*.md")
    text = request.read_text()
    assert "## SYSTEM\n\nBe brief." in text and "What is 2+2?" in text and '"value"' in text

    (tmp_path / "tester" / "answers" / f"{request.stem}.json").write_text('```json\n{"value": 4}\n```')
    assert llm.structured(messages, Answer).value == 4


def test_spent_daily_quota_fails_immediately(no_sleep, monkeypatch):
    import litellm

    llm = LLM("gemini/x", cache=False, retries=3)

    def daily(*args, **kwargs):
        raise litellm.RateLimitError(
            message="You exceeded your current quota. * Quota exceeded for metric: free_tier_requests, "
                    "description: Generate content requests per day limit exceeded on Free Tier.",
            llm_provider="gemini", model="x",
        )

    monkeypatch.setattr(llm.client.chat.completions, "create_with_completion", daily)
    with pytest.raises(LLMError):
        llm.structured([{"role": "user", "content": "hi"}], Answer)
    assert no_sleep == []
