"""One wrapper around every LLM call Redline makes.

- LiteLLM turns "gemini/...", "groq/...", "anthropic/...", "openai/..." into the
  right API call, so the rest of the code never cares which provider is used.
- Instructor asks for JSON matching a Pydantic class and retries on bad output.
- A disk cache keyed on the exact request means re-running an eval costs nothing.
- A simple rate limiter keeps us under free-tier requests-per-minute limits.
- Every call's cost and latency is recorded, so reviews and evals can report them.
"""

import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

import diskcache
import instructor
import litellm
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

litellm.suppress_debug_info = True
litellm.drop_params = True  # ignore params a provider doesn't support instead of failing

DEFAULT_CACHE_DIR = Path(os.environ.get("REDLINE_CACHE_DIR", Path.cwd() / ".redline-cache"))


@dataclass
class Usage:
    calls: int = 0
    cached_calls: int = 0
    cost_usd: float = 0.0
    latency_s: float = 0.0


class RateLimiter:
    """Allows at most `rpm` calls per minute by spacing calls evenly."""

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
        cache: bool = True,
        cache_dir: Path = DEFAULT_CACHE_DIR,
        mode: instructor.Mode = instructor.Mode.JSON,
        num_retries: int = 4,
        extra: dict | None = None,
    ):
        self.model = model
        self.api_key = api_key
        self.usage = Usage()
        self.limiter = RateLimiter(rpm if rpm is not None else _env_int("REDLINE_RPM"))
        self.cache = diskcache.Cache(str(cache_dir)) if cache else None
        self.client = instructor.from_litellm(litellm.completion, mode=mode)
        # LiteLLM retries rate limits (429) and overloaded providers (503) with backoff.
        self.extra = {"num_retries": num_retries, **(extra or {})}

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

        self.limiter.wait()
        started = time.perf_counter()
        obj, completion = self.client.chat.completions.create_with_completion(
            model=self.model,
            messages=messages,
            response_model=response_model,
            temperature=temperature,
            max_retries=max_retries,
            api_key=self.api_key,
            **self.extra,
        )
        self.usage.calls += 1
        self.usage.latency_s += time.perf_counter() - started
        self.usage.cost_usd += _cost(completion)

        if self.cache is not None:
            self.cache.set(key, obj.model_dump_json())
        return obj

    def _cache_key(self, messages: list[dict], response_model: type[BaseModel], temperature: float) -> str:
        payload = json.dumps(
            {
                "model": self.model,
                "messages": messages,
                "schema": response_model.model_json_schema(),
                "temperature": temperature,
            },
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode()).hexdigest()


def _cost(completion) -> float:
    try:
        return float(litellm.completion_cost(completion_response=completion) or 0.0)
    except Exception:
        return 0.0  # unknown pricing (e.g. free tiers, local models)


def _env_int(name: str) -> int | None:
    value = os.environ.get(name)
    return int(value) if value else None
