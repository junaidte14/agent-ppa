
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from litellm_adapter import (
    LiteLLMAdapter,
    _extract_retry_after,
    _parse_retry_after,
)
from llm_interface import LLMRateLimitError


def test_extracts_retry_duration_from_groq_error():
    error = Exception(
        'Rate limit reached. Please try again in 8.3625s.'
    )

    assert _extract_retry_after(error) == pytest.approx(8.3625)


def test_extracts_retry_after_attribute():
    error = Exception("Rate limited")
    error.retry_after = 12.5

    assert _extract_retry_after(error) == pytest.approx(12.5)


def test_extracts_retry_after_response_header():
    error = Exception("Rate limited")
    error.response = SimpleNamespace(
        headers={"retry-after": "15"}
    )

    assert _extract_retry_after(error) == pytest.approx(15.0)


def test_extracts_retry_after_case_insensitively():
    error = Exception("Rate limited")
    error.response = SimpleNamespace(
        headers={"Retry-After": "20"}
    )

    assert _extract_retry_after(error) == pytest.approx(20.0)


def test_returns_none_when_retry_duration_is_unknown():
    error = Exception("Rate limit exceeded")

    assert _extract_retry_after(error) is None


def test_parse_retry_after_numeric_value():
    assert _parse_retry_after("8.5") == pytest.approx(8.5)


def test_parse_retry_after_rejects_negative_value():
    assert _parse_retry_after("-2") is None



def test_adapter_preserves_retry_duration(monkeypatch):
    import litellm_adapter

    class FakeRateLimitError(Exception):
        pass

    provider_error = FakeRateLimitError(
        "Please try again in 8.3625s"
    )

    monkeypatch.setattr(
        litellm_adapter,
        "RateLimitError",
        FakeRateLimitError,
    )

    monkeypatch.setattr(
        litellm_adapter,
        "completion",
        lambda **kwargs: (_ for _ in ()).throw(provider_error),
    )

    adapter = LiteLLMAdapter(
        model="test-model",
        num_retries=0,
    )

    with pytest.raises(LLMRateLimitError) as captured:
        adapter.complete_with_tools(
            messages=[{"role": "user", "content": "Hello"}],
            tools=[],
        )

    assert captured.value.retry_after_seconds == pytest.approx(8.3625)
