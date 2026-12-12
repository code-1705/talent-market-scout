"""LLM access. One function for structured output, one for the tool-calling scout model.

Structured output uses Claude's native JSON-schema mode (`method="json_schema"`). Current Claude models reject
forced tool choice, which LangChain's default `function_calling` method relies on.

Stub mode (no API key, or SCOUT_LLM=stub): every call site passes a deterministic `offline` function, used
instead of the LLM. Stub mode exists for tests and keyless demos; run notes always say which mode ran.
"""

from __future__ import annotations

import logging
from typing import Callable, TypeVar

from pydantic import BaseModel, ValidationError

from scout.config import settings

log = logging.getLogger("scout.llm")
T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    pass


def is_stub() -> bool:
    return settings().use_stub_llm


def describe() -> str:
    s = settings()
    if s.use_stub_llm:
        return "stub (offline heuristics, no LLM was called)"
    return s.model if s.extract_model == s.model else f"{s.model} (extraction: {s.extract_model})"


def chat(kind: str = "main", effort: str = "medium", max_tokens: int = 16000):
    from langchain_anthropic import ChatAnthropic

    s = settings()
    return ChatAnthropic(
        model=s.extract_model if kind == "extract" else s.model,
        max_tokens=max_tokens,
        reasoning_effort=s.effort,  # every call runs at the configured effort (default "low")
        max_retries=3,
        default_request_timeout=180,
    )


def structured(
    schema: type[T],
    system: str,
    user: str,
    *,
    offline: Callable[[], T],
    kind: str = "main",
    effort: str = "medium",
) -> T:
    """Ask the model for `schema`. On a schema error, retry once with the error shown to the model."""
    if is_stub():
        return offline()
    model = chat(kind, effort).with_structured_output(schema, method="json_schema")
    messages: list = [("system", system), ("human", user)]
    last: Exception | None = None
    for attempt in range(2):
        try:
            out = model.invoke(messages)
            if isinstance(out, schema):
                return out
            return schema.model_validate(out)
        except ValidationError as e:
            last = e
            messages = messages + [("human", f"Your last answer did not match the schema: {e.errors()[:3]}. Answer again, matching the schema exactly.")]
        except Exception as e:  # API errors after the SDK's own retries
            last = e
            break
    raise LLMError(f"{schema.__name__}: {type(last).__name__}: {str(last)[:300]}")
