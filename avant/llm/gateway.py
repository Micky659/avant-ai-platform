"""The LLM gateway: the only way agents reach a model.

It enforces the run's call budget and deadline, retries transient failures, validates structured
answers against Pydantic models (feeding the validation error back to the model), and records every
call (full prompt and answer, tokens, latency) for the trace. Keys stay in memory only.
"""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from .providers import (
    AnthropicProvider,
    Completion,
    OpenAICompatibleProvider,
    ProviderError,
    RefusalError,
    SimulationProvider,
)

T = TypeVar("T", bound=BaseModel)

EFFORT = {"fast": "low", "balanced": "medium", "deep": "high"}

PRESETS = {
    "openai": "https://api.openai.com/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "groq": "https://api.groq.com/openai/v1",
    "together": "https://api.together.xyz/v1",
}


class LLMError(Exception):
    pass


class BudgetExceeded(LLMError):
    pass


class Refused(LLMError):
    pass


@dataclass
class Creds:
    provider: str = "simulation"  # simulation | anthropic | openai | openrouter | groq | together | custom
    api_key: str = ""
    model: str = ""
    base_url: str = ""
    embed_provider: str = ""  # "" | openai | jina
    embed_key: str = ""
    via_demo: bool = False
    allow_private: bool = False  # local endpoints such as Ollama, only on a machine that permits private addresses

    @property
    def simulated(self) -> bool:
        return self.provider == "simulation"

    def label(self) -> str:
        if self.simulated:
            return "Simulation (no model)"
        who = "demo key" if self.via_demo else "your key"
        return f"{self.provider} · {self.model or 'default model'} · {who}"

    def redacted(self) -> dict[str, Any]:
        return {"provider": self.provider, "model": self.model, "base_url": self.base_url,
                "embed_provider": self.embed_provider, "via_demo": self.via_demo,
                "api_key": "set" if self.api_key else "", "embed_key": "set" if self.embed_key else ""}


def make_provider(creds: Creds):
    if creds.provider == "simulation":
        return SimulationProvider()
    if creds.provider == "anthropic":
        if not creds.api_key:
            raise LLMError("An Anthropic API key is required.")
        return AnthropicProvider(creds.api_key, creds.model)
    base = creds.base_url or PRESETS.get(creds.provider, "")
    if not base:
        raise LLMError("A base URL is required for a custom OpenAI-compatible endpoint.")
    return OpenAICompatibleProvider(creds.api_key, creds.model, base, pinned=creds.provider == "custom" and not creds.via_demo,
                                    allow_private=creds.allow_private)


def extract_json(text: str) -> Any:
    """Parse the first JSON object in a model answer (tolerates code fences and preambles)."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    start = text.find("{")
    if start < 0:
        raise ValueError("no JSON object in the answer")
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start : i + 1])
    raise ValueError("unterminated JSON object")


def schema_hint(model: type[BaseModel]) -> str:
    schema = model.model_json_schema()
    return json.dumps(schema, separators=(",", ":"))


class Gateway:
    def __init__(self, creds: Creds, store=None, scope: str = "", max_calls: int = 100, max_tokens: int = 0,
                 deadline: float | None = None, on_call: Callable[[dict[str, Any]], None] | None = None):
        self.creds = creds
        self.store = store
        self.scope = scope
        self.max_calls = max_calls
        self.max_tokens = max_tokens      # tokens in and out for the whole run; 0 means no limit
        self.deadline = deadline
        self.on_call = on_call
        self.calls = 0
        self.tokens_in = 0
        self.tokens_out = 0
        self._lock = threading.Lock()
        self._provider = None if creds.simulated else make_provider(creds)

    # ------------------------------------------------------------------ public
    def text(self, task: str, system: str, user: str, model_class: str = "balanced", max_tokens: int = 4000,
             context: dict[str, Any] | None = None) -> str:
        return self._call(task, system, [{"role": "user", "content": user}], model_class, max_tokens, False,
                          context or {}).text

    def structured(self, task: str, system: str, user: str, schema: type[T], model_class: str = "balanced",
                   context: dict[str, Any] | None = None, retries: int = 2, max_tokens: int = 8000) -> T:
        instruction = (
            "\n\nAnswer with one JSON object only, no prose and no code fences. It must validate against "
            f"this JSON Schema:\n{schema_hint(schema)}"
        )
        messages = [{"role": "user", "content": user + instruction}]
        last_error, limit = "", max_tokens
        for attempt in range(retries + 1):
            try:
                done = self._call(task, system, messages, model_class, limit, True, context or {}, attempt + 1)
            except (BudgetExceeded, Refused):
                raise
            except LLMError:
                if limit == max_tokens:
                    raise
                limit = max_tokens      # the model does not allow longer answers
                continue
            try:
                return schema.model_validate(extract_json(done.text))
            except (ValueError, ValidationError) as exc:
                last_error = str(exc)[:1200]
                if done.tokens_out >= limit and limit == max_tokens:
                    limit = 2 * max_tokens   # the answer was cut off: ask again with more room, not for a correction
                    continue
                messages = messages + [
                    {"role": "assistant", "content": done.text[:6000]},
                    {"role": "user", "content": "That answer did not validate:\n" + last_error +
                     "\nReturn the corrected JSON object only."},
                ]
        raise LLMError(f"{task}: no valid structured answer after {retries + 1} attempts ({last_error[:200]})")

    def usage(self) -> dict[str, Any]:
        return {"calls": self.calls, "max_calls": self.max_calls, "tokens_in": self.tokens_in,
                "tokens_out": self.tokens_out, "max_tokens": self.max_tokens}

    def pause(self, seconds: float) -> None:
        """Time spent waiting for a person does not count against the run's limit."""
        with self._lock:
            if self.deadline:
                self.deadline += seconds

    # ----------------------------------------------------------------- private
    def _reserve(self, prompt_chars: int = 0) -> None:
        with self._lock:
            used = self.tokens_in + self.tokens_out
            if self.max_tokens and used + prompt_chars // 4 > self.max_tokens:
                raise BudgetExceeded(f"The run reached its limit of {self.max_tokens:,} tokens ({used:,} used).")
            if self.deadline and time.time() > self.deadline:
                raise BudgetExceeded("The run reached its time limit.")
            if self.calls >= self.max_calls:
                raise BudgetExceeded(f"The run reached its limit of {self.max_calls} model calls.")
            self.calls += 1

    def _call(self, task: str, system: str, messages: list[dict[str, str]], model_class: str, max_tokens: int,
              json_mode: bool, context: dict[str, Any], attempt: int = 1) -> Completion:
        self._reserve(len(system) + sum(len(m["content"]) for m in messages))
        effort = EFFORT.get(model_class, "medium")
        provider = self._provider
        if provider is None:
            provider = SimulationProvider()
            provider.task, provider.context = task, context
        record: dict[str, Any] = {
            "id": f"call_{uuid.uuid4().hex[:12]}", "scope": self.scope, "task": task,
            "provider": getattr(provider, "name", "?"), "model": getattr(provider, "model", ""),
            "messages": [{"role": "system", "content": system}, *messages], "attempt": attempt,
        }
        t0 = time.time()
        done: Completion | None = None
        error = ""
        for net_try in range(3):
            try:
                done = provider.complete(system, messages, max_tokens, effort, json_mode)
                break
            except RefusalError as exc:
                error = str(exc)
                self._record(record, None, error, t0)
                raise Refused(error) from exc
            except ProviderError as exc:
                error = str(exc)
                if not exc.retryable or net_try == 2:
                    self._record(record, None, error, t0)
                    raise LLMError(error) from exc
                time.sleep(2 * (net_try + 1))
        assert done is not None
        with self._lock:
            self.tokens_in += done.tokens_in
            self.tokens_out += done.tokens_out
        record["model"] = done.model or record["model"]
        self._record(record, done, "", t0)
        return done

    def _record(self, record: dict[str, Any], done: Completion | None, error: str, t0: float) -> None:
        record.update(
            response=done.text if done else "", ok=done is not None, error=error,
            tokens_in=done.tokens_in if done else 0, tokens_out=done.tokens_out if done else 0,
            ms=int((time.time() - t0) * 1000),
        )
        if self.store is not None:
            self.store.add_call(record)
        if self.on_call:
            self.on_call({k: record[k] for k in ("id", "task", "model", "ok", "error", "tokens_in", "tokens_out",
                                                  "ms", "attempt")})
