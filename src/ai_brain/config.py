"""AI Brain configuration, read from environment variables and the project's ``.env`` file.

Nothing here is required: with no settings the AI Brain reports "not configured" and explains what is needed.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROVIDERS = ("auto", "claude", "ollama", "off")
EFFORTS = ("", "low", "medium", "high", "xhigh", "max")
DEFAULT_CLAUDE_MODEL = "claude-opus-5-5"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"


@dataclass(frozen=True)
class AIConfig:
    provider: str = "auto"  # auto: Claude if a key is set, with local Ollama as the fallback
    ollama_url: str = DEFAULT_OLLAMA_URL
    ollama_model: str = ""  # empty: use the first model installed in Ollama
    anthropic_api_key: str = ""
    claude_model: str = DEFAULT_CLAUDE_MODEL
    claude_effort: str = ""  # empty: the model's own default
    timeout_seconds: int = 120
    max_per_minute: int = 10
    max_per_day: int = 200
    problems: tuple[str, ...] = ()

    @property
    def enabled(self) -> bool:
        return self.provider != "off"

    @property
    def claude_configured(self) -> bool:
        return bool(self.anthropic_api_key) and self.provider in ("auto", "claude")

    @property
    def ollama_wanted(self) -> bool:
        return self.provider in ("auto", "ollama")


def load_config(environ: dict[str, str] | None = None, env_file: Path | None = None) -> AIConfig:
    """Real environment variables win over the ``.env`` file (same rule as the platform's settings)."""
    if environ is None:
        environ = dict(os.environ)
        try:  # reuse the platform's .env reader when available (read-only)
            from student_platform import settings as platform_settings

            file_values = platform_settings.read_env_file(env_file)
        except ImportError:  # pragma: no cover - ai_brain used on its own
            file_values = {}
        environ = {**file_values, **{k: v for k, v in environ.items() if v != ""}}

    problems: list[str] = []

    def get(key: str, default: str = "") -> str:
        return (environ.get(key) or default).strip()

    def to_int(key: str, default: int, lo: int, hi: int) -> int:
        raw = get(key)
        if not raw:
            return default
        try:
            return max(lo, min(hi, int(raw)))
        except ValueError:
            problems.append(f"{key} must be a whole number; using {default}.")
            return default

    provider = get("AI_PROVIDER", "auto").lower()
    if provider not in PROVIDERS:
        problems.append(f"AI_PROVIDER must be one of {', '.join(PROVIDERS)}; using auto.")
        provider = "auto"
    effort = get("AI_CLAUDE_EFFORT").lower()
    if effort not in EFFORTS:
        problems.append(f"AI_CLAUDE_EFFORT must be one of {', '.join(e for e in EFFORTS if e)}; using the default.")
        effort = ""
    ollama_url = get("AI_OLLAMA_URL", DEFAULT_OLLAMA_URL).rstrip("/")
    if not ollama_url.startswith(("http://", "https://")):
        problems.append("AI_OLLAMA_URL must start with http:// or https://; using the default.")
        ollama_url = DEFAULT_OLLAMA_URL
    return AIConfig(
        provider=provider,
        ollama_url=ollama_url,
        ollama_model=get("AI_OLLAMA_MODEL"),
        anthropic_api_key=get("ANTHROPIC_API_KEY"),
        claude_model=get("AI_CLAUDE_MODEL", DEFAULT_CLAUDE_MODEL),
        claude_effort=effort,
        timeout_seconds=to_int("AI_TIMEOUT_SECONDS", 120, 5, 600),
        max_per_minute=to_int("AI_MAX_REQUESTS_PER_MINUTE", 10, 1, 1000),
        max_per_day=to_int("AI_MAX_REQUESTS_PER_DAY", 200, 1, 100000),
        problems=tuple(problems),
    )
