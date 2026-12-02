"""AI Brain: an add-on personal assistant for the Student Platform.

This package is independent of the web platform: it knows how to talk to a language model
(local Ollama or Claude in the cloud), detect Hindi / English / Hinglish, and build the prompt.
It has **no tools**: it cannot run commands, read or change files, settings or database records.
The platform's ``/api/ai`` routes (``student_platform.routers.ai``) store the optional memory.
"""

from .brain import Brain, BrainReply, NotConfiguredError, ProviderError
from .config import AIConfig, load_config

__all__ = ["AIConfig", "Brain", "BrainReply", "NotConfiguredError", "ProviderError", "load_config"]
