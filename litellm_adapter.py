
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

from litellm import completion, RateLimitError

from config import settings
from llm_interface import LLMRateLimitError


def _parse_retry_after(value: Any) -> float | None:
    """Convert a Retry-After value into seconds."""
    if value is None:
        return None

    try:
        seconds = float(value)
        if seconds >= 0:
            return seconds
    except (TypeError, ValueError):
        pass

    if isinstance(value, str):
        try:
            retry_at = parsedate_to_datetime(value)

            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)

            seconds = (
                retry_at - datetime.now(timezone.utc)
            ).total_seconds()

            return max(0.0, seconds)

        except (TypeError, ValueError, OverflowError):
            pass

    return None


def _extract_retry_after(error: Exception) -> float | None:
    """
    Extract retry timing from LiteLLM/provider exception metadata.

    The exception message is only used as a fallback because
    provider-specific message formats are not guaranteed.
    """

    # 1. Structured exception attributes.
    for attribute in (
        "retry_after",
        "retry_after_seconds",
        "cooldown_time",
    ):
        value = getattr(error, attribute, None)

        seconds = _parse_retry_after(value)

        if seconds is not None:
            return seconds

    # 2. Response headers.
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", None)

    if headers is not None:
        retry_after = None

        try:
            retry_after = headers.get("retry-after")
        except (AttributeError, TypeError):
            pass

        if retry_after is None:
            try:
                retry_after = headers.get("Retry-After")
            except (AttributeError, TypeError):
                pass

        seconds = _parse_retry_after(retry_after)

        if seconds is not None:
            return seconds

    # 3. Last resort: parse a duration from the provider message.
    message = str(error)

    patterns = (
        r"try again in\s+(\d+(?:\.\d+)?)\s*s(?:ec(?:onds?)?)?",
        r"retry after\s+(\d+(?:\.\d+)?)\s*s(?:ec(?:onds?)?)?",
        r"retry in\s+(\d+(?:\.\d+)?)\s*s(?:ec(?:onds?)?)?",
    )

    for pattern in patterns:
        match = re.search(pattern, message, re.IGNORECASE)

        if match:
            return float(match.group(1))

    return None


def _call_completion(**kwargs):
    try:
        return completion(**kwargs)

    except RateLimitError as error:
        retry_after_seconds = _extract_retry_after(error)

        raise LLMRateLimitError(
            message=str(error),
            retry_after_seconds=retry_after_seconds,
        ) from error


class LiteLLMAdapter:
    """
    Communicates with different LLM providers
    through a unified LiteLLM interface.
    """

    def __init__(
        self,
        model: str | None = None,
        num_retries: int = 2,
        api_key: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ):
        self.model = model or settings.model
        self.num_retries = num_retries
        self.api_key = api_key
        self.temperature = temperature
        self.max_tokens = max_tokens

    def _provider_kwargs(self) -> dict[str, Any]:
        values: dict[str, Any] = {}
        if self.api_key:
            values["api_key"] = self.api_key
        if self.temperature is not None:
            values["temperature"] = self.temperature
        if self.max_tokens is not None:
            values["max_tokens"] = self.max_tokens
        return values

    def complete(
        self,
        messages: list[dict[str, str]],
    ) -> str:
        try:
            response = _call_completion(
                model=self.model,
                messages=messages,
                timeout=30,
                num_retries=self.num_retries,
                **self._provider_kwargs(),
            )

        except LLMRateLimitError:
            raise

        except Exception as error:
            raise RuntimeError(
                f"LLM request failed: {error}"
            ) from error

        content = response.choices[0].message.content

        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("LLM returned an invalid response")

        return content.strip()

    def complete_with_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> dict[str, Any]:
        try:
            response = _call_completion(
                model=self.model,
                messages=messages,
                tools=tools,
                tool_choice="auto",
                timeout=30,
                num_retries=self.num_retries,
                **self._provider_kwargs(),
            )

        except LLMRateLimitError:
            raise

        except Exception as error:
            raise RuntimeError(
                f"LLM tool request failed: {error}"
            ) from error

        message = response.choices[0].message

        normalized_tool_calls = []

        for call in message.tool_calls or []:
            normalized_tool_calls.append({
                "id": call.id,
                "type": "function",
                "function": {
                    "name": call.function.name,
                    "arguments": call.function.arguments,
                },
            })

        return {
            "role": "assistant",
            "content": message.content,
            "tool_calls": normalized_tool_calls,
        }
