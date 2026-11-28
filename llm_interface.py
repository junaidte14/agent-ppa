
from typing import Protocol, Any


class LLMRateLimitError(Exception):
    """
    Raised when an LLM provider rejects a request because
    its rate limit or token-per-minute limit has been exceeded.

    This exception is provider-independent.
    """

    pass


class LLMClient(Protocol):
    """
    Standard interface for all LLM providers.

    Any provider adapter implementing this interface
    must provide complete() and complete_with_tools().
    """

    def complete(self, messages: list[dict[str, str]]) -> str:
        ...

    def complete_with_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> dict[str, Any]:
        ...
