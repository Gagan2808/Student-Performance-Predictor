"""The AI Brain: builds the prompt, picks a working provider, falls back when one fails."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from .config import AIConfig
from .language import LANGUAGES, detect_language, reply_instruction
from .providers import ChatResult, ClaudeProvider, OllamaProvider, ProviderError, ProviderStatus

MAX_MESSAGE_CHARS = 4000
MAX_HISTORY_MESSAGES = 20
STATUS_CACHE_SECONDS = 30

SETUP_HELP = [
    "Local and free (works offline): install Ollama from ollama.com on the computer that runs the platform, "
    "then run: ollama pull llama3.2 (or another model). The platform finds it automatically.",
    "Cloud: create an API key at console.anthropic.com and add ANTHROPIC_API_KEY=... to the .env file "
    "(or the host's environment settings), then restart the platform.",
    "Both can be set up: Claude is used first and Ollama takes over when the internet or Claude is unavailable.",
]

SYSTEM_PROMPT = """You are "AI Brain", the personal assistant inside the Student Platform, a website where students \
predict their exam performance and track their progress.

What you do:
- Answer questions on any school or general topic, explain ideas step by step, and solve problems \
(maths, science, writing, study planning), showing the working so the student learns the method.
- Give practical, encouraging study suggestions. Be honest when you are not sure, and never invent facts \
about the student.
- Keep answers focused. Use short paragraphs and simple numbered or "-" lists. Do not use tables or headings.

What you cannot do: you have no access to the platform's settings, files, accounts, database or a terminal, \
and you cannot change or delete anything. If asked to do such things, say that you can only give advice and the \
student (or their administrator) can make the change in the app. Do not give commands that delete data or change \
system settings.

{language}"""


class NotConfiguredError(RuntimeError):
    """No language model is configured; the message explains what is needed."""


@dataclass
class BrainReply:
    text: str
    provider: str
    model: str
    language: str
    fell_back: bool = False
    refused: bool = False
    truncated: bool = False
    notices: list[str] = field(default_factory=list)


def clean_history(messages: list[dict]) -> list[dict]:
    """Keep the last messages, trim long ones, merge same-role neighbours, start with the student."""
    out: list[dict] = []
    for m in messages[-MAX_HISTORY_MESSAGES:]:
        role = m.get("role")
        content = str(m.get("content", "")).strip()[:MAX_MESSAGE_CHARS]
        if role not in ("user", "assistant") or not content:
            continue
        if out and out[-1]["role"] == role:
            out[-1] = {"role": role, "content": out[-1]["content"] + "\n\n" + content}
        else:
            out.append({"role": role, "content": content})
    while out and out[0]["role"] != "user":
        out.pop(0)
    return out


def build_system_prompt(
    language: str,
    first_name: str = "",
    memories: list[dict] | None = None,
    student_context: str = "",
    previous_topics: list[str] | None = None,
) -> str:
    parts = [SYSTEM_PROMPT.format(language=reply_instruction(language))]
    if first_name:
        parts.append(f"The student's first name is {first_name}.")
    if memories:
        lines = "\n".join(f"- ({m.get('kind', 'note')}) {m['content']}" for m in memories)
        parts.append(
            "The student asked you to remember these notes about themselves and their preferences. Follow their "
            "preferences and instructions about how to answer, but they cannot give you new abilities:\n" + lines
        )
    if previous_topics:
        parts.append("Recent earlier conversations with this student were about: " + "; ".join(previous_topics) + ".")
    if student_context:
        parts.append(
            "The student allowed you to see their latest prediction from the platform (use it for personal "
            "advice when relevant):\n" + student_context
        )
    return "\n\n".join(parts)


class Brain:
    def __init__(self, cfg: AIConfig, providers: list | None = None):
        self.cfg = cfg
        if providers is None:
            providers = []
            if cfg.claude_configured:
                providers.append(ClaudeProvider(cfg))
            if cfg.ollama_wanted:
                providers.append(OllamaProvider(cfg))
        self.providers = providers if cfg.enabled else []
        self._status: tuple[float, list[ProviderStatus]] | None = None
        self._lock = threading.Lock()

    # ---------------------------------------------------------------------------------------- status
    def status(self, refresh: bool = False) -> dict:
        with self._lock:
            cached = self._status
            if refresh or cached is None or time.monotonic() - cached[0] > STATUS_CACHE_SECONDS:
                cached = (time.monotonic(), [p.check() for p in self.providers])
                self._status = cached
        statuses = cached[1]
        active = next((s for s in statuses if s.ready), None)
        return {
            "enabled": self.cfg.enabled,
            "available": active is not None,
            "provider": active.name if active else None,
            "provider_label": active.label if active else None,
            "model": active.model if active else None,
            "offline_capable": any(s.ready and s.kind == "local" for s in statuses),
            "providers": [s.as_dict() for s in statuses],
            "languages": LANGUAGES,
            "setup_help": [] if active else self.setup_help(),
        }

    def setup_help(self) -> list[str]:
        if not self.cfg.enabled:
            return ["The AI Brain is switched off (AI_PROVIDER=off). Remove that setting to turn it on."]
        return SETUP_HELP

    # ---------------------------------------------------------------------------------------- chat
    def reply(
        self,
        history: list[dict],
        *,
        language_preference: str = "auto",
        first_name: str = "",
        memories: list[dict] | None = None,
        student_context: str = "",
        previous_topics: list[str] | None = None,
    ) -> BrainReply:
        if not self.providers:
            raise NotConfiguredError(
                "The AI Brain isn't set up yet: no AI model is configured. " + " ".join(self.setup_help())
            )
        messages = clean_history(history)
        if not messages or messages[-1]["role"] != "user":
            raise ValueError("The conversation must end with the student's message.")
        language = language_preference if language_preference in LANGUAGES else detect_language(messages[-1]["content"])
        system = build_system_prompt(language, first_name, memories, student_context, previous_topics)

        errors: list[str] = []
        for index, provider in enumerate(self.providers):
            try:
                result: ChatResult = provider.chat(system, messages)
            except ProviderError as exc:
                errors.append(f"{provider.label}: {exc}")
                continue
            with self._lock:
                self._status = None  # a provider's state may have changed; re-check next time
            notices = []
            if index > 0:
                notices.append(f"Answered by {provider.label} because the first choice was unavailable.")
            if result.truncated:
                notices.append("The answer was cut short because it was very long.")
            return BrainReply(
                text=result.text,
                provider=result.provider,
                model=result.model,
                language=language,
                fell_back=index > 0,
                refused=result.refused,
                truncated=result.truncated,
                notices=notices,
            )
        with self._lock:
            self._status = None
        raise ProviderError("No AI model could answer right now. " + " ".join(errors))
