from typing import Protocol, Any


class LLMRateLimitError(Exception):
    """
    Raised when an LLM provider rejects a request because
    its rate limit or token-per-minute limit has been exceeded.
    """

    def __init__(
        self,
        message: str,
        retry_after_seconds: float | None = None,
        turn_id: str | None = None,
    ):
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds
        self.turn_id = turn_id


class LLMClient(Protocol):
    """
    Standard interface for all LLM providers.
    """

    def complete(
        self,
        messages: list[dict[str, str]],
    ) -> str:
        ...

    def complete_with_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> dict[str, Any]:
        ...