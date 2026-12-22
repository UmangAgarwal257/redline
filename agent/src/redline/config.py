"""Per-repository settings from `.redline.toml`.

The file is read from the PR's *base* branch, not the PR itself, so a pull
request can't switch off its own review or loosen the rules it's judged by.

Example:

    [review]
    auto = true                 # review every PR automatically
    min_confidence = 0.6
    max_comments = 5
    critique = false            # second pass that re-checks each comment (helps weak models a little)
    ignore = ["docs/**", "*.lock"]
    extra_instructions = "We use integer cents for all money values."

    [describe]
    auto = true                 # write a summary into the PR description when it opens

    [improve]
    auto = false
"""

import fnmatch
import tomllib
from dataclasses import dataclass, field


@dataclass
class ToolSettings:
    auto: bool = False


@dataclass
class ReviewSettings(ToolSettings):
    auto: bool = True
    min_confidence: float = 0.6
    max_comments: int = 5
    critique: bool = False  # a second pass that re-checks comments; opt in for weaker models


@dataclass
class RepoConfig:
    review: ReviewSettings = field(default_factory=ReviewSettings)
    describe: ToolSettings = field(default_factory=lambda: ToolSettings(auto=True))
    improve: ToolSettings = field(default_factory=ToolSettings)
    ignore: list[str] = field(default_factory=list)
    extra_instructions: str = ""
    warnings: list[str] = field(default_factory=list)

    def ignored(self, path: str) -> bool:
        return any(fnmatch.fnmatch(path, pattern) for pattern in self.ignore)


def parse_config(text: str | None) -> RepoConfig:
    """Parse `.redline.toml`. Bad values are reported in `warnings` instead of failing the review."""
    cfg = RepoConfig()
    if not text:
        return cfg
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        cfg.warnings.append(f".redline.toml is not valid TOML ({exc}); using defaults.")
        return cfg

    review = data.get("review", {})
    for key, cast, target in (
        ("auto", bool, cfg.review),
        ("min_confidence", float, cfg.review),
        ("max_comments", int, cfg.review),
        ("critique", bool, cfg.review),
    ):
        if key in review:
            try:
                setattr(target, key, cast(review[key]))
            except (TypeError, ValueError):
                cfg.warnings.append(f"Ignored review.{key} = {review[key]!r}: expected {cast.__name__}.")
    if not 0 <= cfg.review.min_confidence <= 1:
        cfg.warnings.append("review.min_confidence must be between 0 and 1; using 0.6.")
        cfg.review.min_confidence = 0.6
    cfg.review.max_comments = max(1, min(cfg.review.max_comments, 20))

    for name in ("describe", "improve"):
        section = data.get(name, {})
        if "auto" in section:
            getattr(cfg, name).auto = bool(section["auto"])

    ignore = review.get("ignore", data.get("ignore", []))
    cfg.ignore = [str(p) for p in ignore] if isinstance(ignore, list) else []
    cfg.extra_instructions = str(review.get("extra_instructions", data.get("extra_instructions", "")))[:2000]
    return cfg
