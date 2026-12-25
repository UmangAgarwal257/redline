"""Per-installation model and API key (bring your own key).

Each GitHub account that installs Redline can store its own model and key, encrypted
(see crypto.py), and a monthly limit on what Redline may spend with it. Reviews for that
account then run on its key. Installations without
one fall back to the server's REDLINE_MODEL and key from the environment, if the
operator set them; leave REDLINE_MODEL unset to require every account to bring a key.
"""

import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from redline import crypto, db
from redline.core.engine import ReviewConfig
from redline.core.llm import AccountBudget

# Providers that authenticate with the API key alone. Others (bedrock, vertex_ai, azure,
# ollama, ...) can read credentials or endpoints from the server's environment, which would
# let one account run on the operator's cloud account or reach the server's network.
KEY_ONLY_PROVIDERS = {
    "anthropic",
    "openai",
    "gemini",
    "groq",
    "mistral",
    "deepseek",
    "xai",
    "openrouter",
    "together_ai",
    "fireworks_ai",
    "cohere",
}


class NoModelConfigured(Exception):
    """Neither the installation nor the server has a model and key."""


def validate_model(model: str) -> str:
    model = model.strip()
    provider, sep, name = model.partition("/")
    if not sep or not name:
        raise ValueError(f"model must look like <provider>/<model>, e.g. anthropic/claude-sonnet-5-6 (got {model!r})")
    if provider not in KEY_ONLY_PROVIDERS:
        supported = ", ".join(sorted(KEY_ONLY_PROVIDERS))
        raise ValueError(f"provider {provider!r} isn't supported for stored keys; use one of: {supported}")
    return model


@dataclass
class Settings:
    installation_id: int
    account: str
    model: str
    api_key: str
    monthly_limit_usd: float | None = None


def save(conn, installation_id: int, account: str, model: str, api_key: str) -> None:
    model = validate_model(model)
    if not api_key.strip():
        raise ValueError("API key is empty")
    db.save_installation(conn, installation_id, account, model, crypto.encrypt(api_key.strip(), installation_id))


def load(conn, installation_id: int) -> Settings | None:
    row = db.get_installation(conn, installation_id)
    if row is None or not row["model"] or not row["api_key_encrypted"]:
        return None
    key = crypto.decrypt(row["api_key_encrypted"], installation_id)
    return Settings(installation_id, row["account"], row["model"], key, row["monthly_limit_usd"])


def next_month(now: datetime | None = None) -> str:
    """When the monthly limit starts over, e.g. "January 1"."""
    now = now or datetime.now(UTC)
    first = datetime(now.year + now.month // 12, now.month % 12 + 1, 1, tzinfo=UTC)
    return f"{first:%B} 1"


def config_resolver(conn, fallback_model: str | None = None) -> Callable[[db.Job], ReviewConfig]:
    """The worker's `config` callable: the installation's own model and key, else the server's."""
    fallback_model = fallback_model if fallback_model is not None else os.environ.get("REDLINE_MODEL")

    def resolve(job: db.Job) -> ReviewConfig:
        settings = load(conn, job.installation_id)
        if settings is not None:
            budget = None
            if settings.monthly_limit_usd is not None:
                spent = db.month_spend(conn, job.installation_id)
                budget = AccountBudget(settings.monthly_limit_usd, spent, next_month())
            return ReviewConfig(model=settings.model, api_key=settings.api_key, budget=budget)
        if fallback_model:
            return ReviewConfig(model=fallback_model)  # the server's key, from the environment
        raise NoModelConfigured("No AI key is set up for this account yet. Add one on the Redline dashboard.")

    return resolve
