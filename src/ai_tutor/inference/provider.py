"""Provider boundary. No model runtime or HTTP client is loaded at import time."""
from typing import Protocol, Iterator


class ProviderUnavailable(RuntimeError):
    """An unavailable provider must not be retried as malformed model output."""


class LLMProvider(Protocol):
    last_prompt_tokens: int
    last_reused: int
    last_finish_reason: str | None

    def reset(self) -> None: ...
    def stream(self, system: str, history: list, user: str, reference: str = '') -> Iterator[str]: ...
    def extract(self, system: str, user: str) -> str: ...
    def extract_structured(self, system: str, user: str, schema: dict) -> str: ...


def create_provider(config) -> LLMProvider:
    if config.provider == 'local':
        from .llm import LLM
        return LLM(config)
    if config.provider == 'deepseek':
        from .deepseek import DeepSeek
        key = getattr(config, 'deepseek_api_key', None)
        return DeepSeek(config) if key is None else DeepSeek(config, api_key=key)
    raise ValueError('Unknown LLM provider')
