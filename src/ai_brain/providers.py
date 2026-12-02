"""Language-model providers: Ollama (local, offline) and Claude (cloud).

Each provider can ``check()`` its connection and ``chat()``. Neither is given any tools, so a model can only
return text: it cannot run commands or touch files, settings or databases.
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass

import httpx

from .config import AIConfig

log = logging.getLogger("ai_brain")

# Models that accept the server-side refusal fallback (a declined request is re-run on a fallback model).
FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-fable-5-2", "claude-fable-5-1", "claude-sonnet-5-5"}


class ProviderError(RuntimeError):
    """The provider was tried and failed (unreachable, rejected key, missing model...)."""


@dataclass
class ProviderStatus:
    name: str  # "claude" | "ollama"
    label: str
    kind: str  # "cloud" | "local"
    configured: bool
    ready: bool
    model: str = ""
    detail: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class ChatResult:
    text: str
    provider: str
    model: str
    refused: bool = False
    truncated: bool = False


class OllamaProvider:
    name, label, kind = "ollama", "Ollama (on this computer or school network)", "local"

    def __init__(self, cfg: AIConfig, transport: httpx.BaseTransport | None = None):
        self.cfg = cfg
        self.transport = transport  # tests pass a mock transport
        self._model = cfg.ollama_model

    def _client(self, timeout: float) -> httpx.Client:
        # trust_env=False: a local model server must never be reached through an outside proxy.
        return httpx.Client(base_url=self.cfg.ollama_url, timeout=timeout, transport=self.transport, trust_env=False)

    def check(self) -> ProviderStatus:
        status = ProviderStatus(self.name, self.label, self.kind, configured=True, ready=False, model=self._model)
        try:
            with self._client(3.0) as c:
                r = c.get("/api/tags")
                r.raise_for_status()
                installed = [m.get("name", "") for m in r.json().get("models", [])]
        except (httpx.HTTPError, ValueError) as exc:
            status.detail = (
                f"Ollama isn't running at {self.cfg.ollama_url} ({type(exc).__name__}). Install it from ollama.com, "
                "start it, and download a model, for example: ollama pull llama3.2"
            )
            return status
        if not installed:
            status.detail = "Ollama is running but has no models. Download one, for example: ollama pull llama3.2"
            return status
        wanted = self.cfg.ollama_model
        if wanted:
            names = {n for n in installed} | {n.split(":")[0] for n in installed}
            if wanted not in names:
                status.detail = f"The model '{wanted}' isn't installed in Ollama. Run: ollama pull {wanted}"
                return status
            self._model = wanted
        else:
            self._model = installed[0]
        status.model, status.ready = self._model, True
        status.detail = "Connected"
        return status

    def chat(self, system: str, messages: list[dict]) -> ChatResult:
        if not self._model:
            status = self.check()
            if not status.ready:
                raise ProviderError(status.detail)
        body = {
            "model": self._model,
            "messages": [{"role": "system", "content": system}, *messages],
            "stream": False,
        }
        try:
            with self._client(float(self.cfg.timeout_seconds)) as c:
                r = c.post("/api/chat", json=body)
        except httpx.TimeoutException as exc:
            raise ProviderError("The local model took too long to answer. Try a shorter question.") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Can't reach Ollama at {self.cfg.ollama_url}.") from exc
        if r.status_code != 200:
            try:
                reason = r.json().get("error", "")
            except ValueError:
                reason = r.text[:200]
            raise ProviderError(f"Ollama returned an error ({r.status_code}): {reason}")
        try:
            text = r.json()["message"]["content"].strip()
        except (ValueError, KeyError, TypeError) as exc:
            raise ProviderError("Ollama sent an answer in an unexpected format.") from exc
        if not text:
            raise ProviderError("The local model returned an empty answer.")
        return ChatResult(text=text, provider=self.name, model=self._model)


class ClaudeProvider:
    name, label, kind = "claude", "Claude (Anthropic cloud API)", "cloud"

    def __init__(self, cfg: AIConfig, client=None):
        self.cfg = cfg
        self._client = client  # tests pass a fake client with the same interface

    def client(self):
        if self._client is None:
            try:
                import anthropic
            except ImportError as exc:  # pragma: no cover - it is in requirements.txt
                raise ProviderError("The 'anthropic' Python package is missing. Run: pip install anthropic") from exc
            self._client = anthropic.Anthropic(
                api_key=self.cfg.anthropic_api_key, timeout=float(self.cfg.timeout_seconds), max_retries=1
            )
        return self._client

    def check(self) -> ProviderStatus:
        status = ProviderStatus(
            self.name,
            self.label,
            self.kind,
            configured=bool(self.cfg.anthropic_api_key),
            ready=False,
            model=self.cfg.claude_model,
        )
        if not status.configured:
            status.detail = "Set ANTHROPIC_API_KEY (from console.anthropic.com) to use Claude."
            return status
        try:
            self.client().with_options(timeout=10.0).models.retrieve(self.cfg.claude_model)
        except Exception as exc:  # noqa: BLE001 - every failure becomes a readable status
            status.detail = self._explain(exc)
            return status
        status.ready, status.detail = True, "Connected"
        return status

    @staticmethod
    def _explain(exc: Exception) -> str:
        try:
            import anthropic
        except ImportError:  # pragma: no cover
            return str(exc)
        if isinstance(exc, anthropic.AuthenticationError):
            return "The Claude API key was rejected. Check ANTHROPIC_API_KEY."
        if isinstance(exc, anthropic.PermissionDeniedError):
            return "This API key isn't allowed to use that model."
        if isinstance(exc, anthropic.NotFoundError):
            return "That Claude model isn't available. Check AI_CLAUDE_MODEL."
        if isinstance(exc, anthropic.RateLimitError):
            return "Claude is busy or the account's limit is reached. Try again shortly."
        if isinstance(exc, anthropic.APIStatusError):
            return f"Claude returned an error ({exc.status_code})."
        if isinstance(exc, anthropic.APIConnectionError):
            return "Can't reach the Claude API (no internet or blocked by a firewall)."
        if isinstance(exc, ProviderError):
            return str(exc)
        return f"Claude failed ({type(exc).__name__})."

    def chat(self, system: str, messages: list[dict]) -> ChatResult:
        model = self.cfg.claude_model
        kwargs: dict = {"model": model, "max_tokens": 16000, "system": system, "messages": messages}
        if self.cfg.claude_effort:
            kwargs["output_config"] = {"effort": self.cfg.claude_effort}
        if model in FALLBACK_MODELS:
            # If the model declines (safety classifiers), the API re-runs the request on a suitable fallback model.
            kwargs["betas"] = ["server-side-fallback-2026-07-01"]
            kwargs["fallbacks"] = "default"
        try:
            response = self.client().beta.messages.create(**kwargs)
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(self._explain(exc)) from exc
        if response.stop_reason == "refusal":
            return ChatResult(
                text="Sorry, I can't help with that. Please ask something else.",
                provider=self.name,
                model=response.model,
                refused=True,
            )
        text = "\n".join(b.text for b in response.content if b.type == "text").strip()
        if not text:
            raise ProviderError("Claude returned an empty answer.")
        return ChatResult(
            text=text, provider=self.name, model=response.model, truncated=response.stop_reason == "max_tokens"
        )
