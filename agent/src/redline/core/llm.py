"""One wrapper around every LLM call Redline makes.

- LiteLLM turns "gemini/...", "groq/...", "anthropic/...", "openai/..." into the
  right API call, so the rest of the code never cares which provider is used.
- Instructor asks for JSON matching a Pydantic class and retries on bad output.
- A disk cache keyed on the exact request means re-running an eval costs nothing.
- A simple rate limiter keeps us under free-tier requests-per-minute limits.
- Every call's cost and latency is recorded, so reviews and evals can report them.
"""

import fcntl
import hashlib
import json
import logging
import os
import random
import re
import threading
import time
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import TypeVar

import diskcache
import instructor
import litellm
from pydantic import BaseModel, ValidationError
from tenacity import Retrying, retry_if_exception_type, stop_after_attempt

T = TypeVar("T", bound=BaseModel)

litellm.suppress_debug_info = True
litellm.drop_params = True  # ignore params a provider doesn't support instead of failing
logging.getLogger("LiteLLM").setLevel(logging.ERROR)  # hide "dropping unsupported params" notices
logging.getLogger("instructor").setLevel(logging.CRITICAL)  # failures are reported as LLMError instead

# Temporary provider problems worth retrying. Anything else fails at once.
RETRYABLE = (
    litellm.RateLimitError,
    litellm.ServiceUnavailableError,
    litellm.InternalServerError,
    litellm.Timeout,
    litellm.APIConnectionError,
)
# Rate-limit errors that retrying can't fix: the account has no credit.
# Gemini uses "exceeded your current quota" for per-minute limits too, so that alone is not permanent.
PERMANENT_MARKERS = ("insufficient_quota", "no credits remaining")
# A spent daily quota won't come back for hours, so retrying it only wastes time.
DAILY_QUOTA_MARKERS = ("per day limit exceeded", "requests per day (rpd)", "perday")


class LLMError(Exception):
    """A model call failed in a way the user needs to fix (key, credit, model name)."""


class PendingAnswer(LLMError):
    """A manual/ model has no answer file for this request yet; the request was written out."""


# "manual/<name>" models answer from files instead of an API: each request is written to
# <dir>/<name>/requests/<key>.md and its answer is read from <dir>/<name>/answers/<key>.json.
# This lets a person or an agent act as the model, through exactly the same pipeline.
MANUAL_DIR = Path(os.environ.get("REDLINE_MANUAL_DIR", Path.home() / ".redline-manual"))

DEFAULT_CACHE_DIR = Path(os.environ.get("REDLINE_CACHE_DIR", Path.cwd() / ".redline-cache"))

# Prices LiteLLM doesn't know yet (USD per token), from Anthropic's pricing page.
EXTRA_PRICES = {
    "claude-sonnet-5-6": (2e-06, 1e-05),
    "claude-opus-5-6": (4e-06, 2e-05),
}
for _name, (_in, _out) in EXTRA_PRICES.items():
    if _name not in litellm.model_cost:
        litellm.register_model(
            {
                _name: {
                    "input_cost_per_token": _in,
                    "output_cost_per_token": _out,
                    "litellm_provider": "anthropic",
                    "mode": "chat",
                    "max_tokens": 128000,
                    "max_output_tokens": 128000,
                    "max_input_tokens": 1000000,
                },
            }
        )


def is_claude(model: str) -> bool:
    name = model.lower()
    return not name.startswith("manual/") and (name.startswith(("anthropic/", "claude")) or "/claude" in name)


def known_price(model: str) -> bool:
    """Whether LiteLLM can price this model, by the same lookup that prices each call."""
    try:
        return sum(litellm.cost_per_token(model=model, prompt_tokens=1000, completion_tokens=1000)) > 0
    except Exception:  # noqa: BLE001  it raises different errors for models it doesn't know
        return False


class SpendLimitReached(Exception):
    """An account's monthly spending limit rules out another model call.

    The message is posted on the pull request, so it never says how much was spent;
    `status` is the short form for the commit's check.
    """

    def __init__(self, message: str, status: str):
        super().__init__(message)
        self.status = status


class AccountBudget:
    """An account's monthly limit on its own key, checked before every model call."""

    def __init__(self, limit_usd: float, spent_usd: float, resumes: str):
        self.limit_usd = limit_usd
        self.spent_usd = spent_usd  # this month so far, across all of the account's jobs
        self.resumes = resumes  # when the next month starts, e.g. "January 1"

    def add(self, usd: float) -> None:
        self.spent_usd += usd

    def check(self, model: str) -> None:
        if not known_price(model):
            raise SpendLimitReached(
                f"Redline doesn't know what `{model}` costs, so it can't keep to this account's monthly spending limit. "
                "Choose another model or remove the limit on the Redline dashboard.",
                "Paused: this model's price is unknown, so the spending limit can't be kept",
            )
        if self.spent_usd >= self.limit_usd:
            raise SpendLimitReached(
                f"This account's monthly AI spending limit is reached, so Redline is paused until {self.resumes}. "
                "The limit can be raised on the Redline dashboard.",
                f"Paused until {self.resumes}: monthly AI spending limit reached",
            )


class SpendLedger:
    """Total paid spend across every process, in a small JSON file, with a cap.

    Set REDLINE_MAX_SPEND_USD to enforce a cap (calls are refused once it's reached) and
    REDLINE_SPEND_LEDGER to choose the file (default ~/.redline-spend.json).
    """

    def __init__(self, path: Path | None = None, cap: float | None = None):
        self.path = path or Path(os.environ.get("REDLINE_SPEND_LEDGER", Path.home() / ".redline-spend.json"))
        cap_env = os.environ.get("REDLINE_MAX_SPEND_USD")
        self.cap = cap if cap is not None else (float(cap_env) if cap_env else None)

    def _locked(self, update=None) -> float:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a+") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.seek(0)
            raw = f.read().strip()
            data = json.loads(raw) if raw else {"total_usd": 0.0, "calls": 0}
            if update is not None:
                data["total_usd"] += update
                data["calls"] += 1
                f.seek(0)
                f.truncate()
                f.write(json.dumps(data))
            return data["total_usd"]

    def total(self) -> float:
        return self._locked()

    def add(self, usd: float) -> float:
        return self._locked(usd)

    def check(self, model: str) -> None:
        if self.cap is None:
            return
        if not known_price(model):
            raise LLMError(f"{model}: no known price, so the spending cap can't be enforced; refusing to call it")
        spent = self.total()
        if spent >= self.cap:
            raise LLMError(f"spending cap reached: ${spent:.2f} of ${self.cap:.2f} spent")


@dataclass
class Usage:
    calls: int = 0
    cached_calls: int = 0
    cost_usd: float = 0.0
    latency_s: float = 0.0


class RateLimiter:
    """Allows at most `rpm` calls per minute by spacing calls evenly.

    One limiter is shared by every LLM object using the same model, so parallel
    eval workers stay under the provider's limit together."""

    _shared: dict[tuple[str, int | None], "RateLimiter"] = {}
    _shared_lock = threading.Lock()

    @classmethod
    def for_model(cls, model: str, rpm: int | None) -> "RateLimiter":
        with cls._shared_lock:
            return cls._shared.setdefault((model, rpm), cls(rpm))

    def __init__(self, rpm: int | None):
        self.interval = 60.0 / rpm if rpm else 0.0
        self._next = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        if not self.interval:
            return
        with self._lock:
            now = time.monotonic()
            delay = self._next - now
            self._next = max(now, self._next) + self.interval
        if delay > 0:
            time.sleep(delay)


class LLM:
    def __init__(
        self,
        model: str,
        *,
        api_key: str | None = None,
        rpm: int | None = None,
        cache: bool | None = None,
        cache_dir: Path = DEFAULT_CACHE_DIR,
        mode: instructor.Mode | None = None,
        retries: int = 5,
        timeout: float = 180.0,
        cache_only: bool = False,
        extra: dict | None = None,
        budget: AccountBudget | None = None,
    ):
        self.model = model
        self.api_key = api_key
        self.usage = Usage()
        self.limiter = RateLimiter.for_model(model, rpm if rpm is not None else _env_int("REDLINE_RPM"))
        if cache is None:
            # A hosted Redline sets REDLINE_CACHE=off: it shouldn't keep copies of other people's code on disk.
            cache = os.environ.get("REDLINE_CACHE", "on").strip().lower() not in ("off", "0", "false", "no")
        self.cache = diskcache.Cache(str(cache_dir)) if cache else None
        # Claude 5.5+ rejects forced tool use, which JSON mode turns into for Anthropic, so ask for JSON in the text.
        if mode is None:
            mode = instructor.Mode.MD_JSON if is_claude(model) else instructor.Mode.JSON
        # max_retries=0 turns off the OpenAI client's own hidden retries; we retry in _call_with_retries.
        self.client = instructor.from_litellm(partial(litellm.completion, max_retries=0), mode=mode)
        # The server's cap covers its own keys. An account's key is covered by the limit that account set, if any.
        self.ledger = budget or (SpendLedger() if api_key is None else None)
        self.retries = retries
        self.timeout = timeout  # seconds per request; a hung provider must not stall an eval
        self.cache_only = cache_only  # evals: score what's cached, mark the rest pending
        self.extra = extra or {}

    def structured(
        self,
        messages: list[dict],
        response_model: type[T],
        *,
        temperature: float = 0.0,
        max_retries: int = 2,
    ) -> T:
        key = self._cache_key(messages, response_model, temperature)
        if self.cache is not None and (hit := self.cache.get(key)) is not None:
            self.usage.calls += 1
            self.usage.cached_calls += 1
            return response_model.model_validate_json(hit)

        if self.cache_only:
            raise PendingAnswer(f"{self.model}: not cached yet")
        if self.model.startswith("manual/"):
            obj = self._manual(key, messages, response_model)
            self.usage.calls += 1
            if self.cache is not None:
                self.cache.set(key, obj.model_dump_json())
            return obj

        if self.ledger is not None:
            self.ledger.check(self.model)
        started = time.perf_counter()
        obj, completion = self._call_with_retries(messages, response_model, temperature, max_retries)
        cost = _cost(completion)
        self.usage.calls += 1
        self.usage.latency_s += time.perf_counter() - started
        self.usage.cost_usd += cost
        if cost and self.ledger is not None:
            self.ledger.add(cost)

        if self.cache is not None:
            self.cache.set(key, obj.model_dump_json())
        return obj

    def _manual(self, key: str, messages: list[dict], response_model: type[T]) -> T:
        base = MANUAL_DIR / self.model.split("/", 1)[1]
        answer = base / "answers" / f"{key}.json"
        if answer.exists():
            text = answer.read_text().strip()
            if text.startswith("```"):  # tolerate a fenced answer
                text = text.strip("`").removeprefix("json").strip()
            return response_model.model_validate_json(text)
        request = base / "requests" / f"{key}.md"
        request.parent.mkdir(parents=True, exist_ok=True)
        answer.parent.mkdir(parents=True, exist_ok=True)
        parts = [f"# Request {key}\n"]
        for m in messages:
            parts.append(f"## {m['role'].upper()}\n\n{m['content']}\n")
        schema = json.dumps(response_model.model_json_schema(), indent=1)
        parts.append(
            "## RESPONSE FORMAT\n\nReply with one JSON object matching this JSON Schema, and nothing else:\n\n"
            f"```json\n{schema}\n```\n"
        )
        request.write_text("\n".join(parts))
        raise PendingAnswer(f"{self.model}: waiting for {answer}")

    def _call_with_retries(self, messages, response_model, temperature, max_retries):
        for attempt in range(self.retries + 1):
            self.limiter.wait()
            try:
                return self._bounded(
                    self.client.chat.completions.create_with_completion,
                    model=self.model,
                    messages=messages,
                    response_model=response_model,
                    # Instructor re-asks only when the JSON fails validation; API errors come to us.
                    max_retries=Retrying(
                        stop=stop_after_attempt(max_retries + 1),
                        retry=retry_if_exception_type(ValidationError),
                        reraise=True,
                    ),
                    num_retries=0,  # we handle API retries here
                    timeout=self.timeout,
                    api_key=self.api_key,
                    **self._model_params(temperature),
                    **self.extra,
                )
            except Exception as exc:
                root = _provider_error(exc)
                message = _short_message(root or exc)
                if root is None or not isinstance(root, RETRYABLE) or _is_permanent(message) or _daily_quota_spent(root):
                    raise LLMError(f"{self.model}: {message}") from exc
                if attempt == self.retries:
                    raise LLMError(f"{self.model}: still failing after {self.retries} retries: {message}") from exc
                # Exponential backoff with jitter: ~2s, 4s, 8s, 16s, 32s.
                time.sleep(2 ** (attempt + 1) * (0.75 + random.random() / 2))
        raise AssertionError("unreachable")

    def _model_params(self, temperature: float) -> dict:
        """Claude 5.5+ rejects a temperature and thinks before answering (billed as output), so
        it gets room for that instead; other models get the requested temperature."""
        if is_claude(self.model):
            return {"max_tokens": 16000}
        return {"temperature": temperature}

    def _bounded(self, fn, **kwargs):
        """Run one request, giving up after `self.timeout` seconds of wall-clock time.

        Libraries underneath (LiteLLM, the OpenAI client, Instructor) each have their
        own retry and timeout behaviour, so we bound the total time here instead.
        """
        # A daemon thread, so an abandoned request never keeps the program from exiting.
        outcome: dict = {}

        def target():
            try:
                outcome["value"] = fn(**kwargs)
            except BaseException as exc:  # noqa: BLE001 - re-raised in the caller's thread
                outcome["error"] = exc

        worker = threading.Thread(target=target, daemon=True)
        worker.start()
        worker.join(self.timeout)
        if worker.is_alive():
            raise litellm.Timeout(
                message=f"no response within {self.timeout:.0f}s", model=self.model, llm_provider=self.model.split("/")[0]
            )
        if "error" in outcome:
            raise outcome["error"]
        return outcome["value"]

    def _cache_key(self, messages: list[dict], response_model: type[BaseModel], temperature: float) -> str:
        key = {
            "model": self.model,
            "messages": messages,
            "schema": response_model.model_json_schema(),
            "temperature": temperature,
        }
        if self.extra:
            # Different endpoints (api_base) or options can answer differently for the same model name.
            # Only added when present, so existing cache entries stay valid.
            key["extra"] = self.extra
        payload = json.dumps(key, sort_keys=True, default=str)
        return hashlib.sha256(payload.encode()).hexdigest()


def _provider_error(exc: BaseException) -> BaseException | None:
    """Find the LiteLLM error inside whatever Instructor wrapped it in."""
    seen = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, (litellm.exceptions.APIError, litellm.exceptions.OpenAIError, *RETRYABLE)):
            return current
        current = current.__cause__ or current.__context__
    return None


def _daily_quota_spent(exc: BaseException) -> bool:
    text = str(exc).lower()
    return any(marker in text for marker in DAILY_QUOTA_MARKERS)


def _is_permanent(message: str) -> bool:
    lowered = message.lower()
    return any(marker in lowered for marker in PERMANENT_MARKERS)


def _short_message(exc: BaseException) -> str:
    """One readable line instead of a provider's JSON blob."""
    text = str(exc)
    match = re.search(r'"message":\s*"([^"]+)"', text)
    if match:
        text = match.group(1)
    text = re.sub(r"^litellm\.\w+:\s*", "", text)
    text = re.sub(r"^\w+Exception\s*-\s*", "", text)
    return " ".join(text.split())[:300]


def _cost(completion) -> float:
    try:
        return float(litellm.completion_cost(completion_response=completion) or 0.0)
    except Exception:
        return 0.0  # unknown pricing (e.g. free tiers, local models)


def _env_int(name: str) -> int | None:
    value = os.environ.get(name)
    return int(value) if value else None
