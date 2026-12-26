"""Model providers behind one interface: `complete(system, messages, max_tokens, effort, json_mode)`.

* Anthropic through the official SDK (adaptive thinking is the model default; effort per model class;
  server-side refusal fallback where the model supports it).
* Any OpenAI-compatible endpoint (OpenAI, OpenRouter, Groq, Together, vLLM, Ollama, LiteLLM) over HTTP.
* The simulation provider, which needs no key and answers deterministically from the evidence.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from ..guard.safety import PinnedTransport, UnsafeURL
from . import mock


class ProviderError(Exception):
    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class RefusalError(ProviderError):
    pass


@dataclass
class Completion:
    text: str
    tokens_in: int = 0
    tokens_out: int = 0
    model: str = ""


# Models that accept the server-side refusal fallback (`fallbacks: "default"`).
_FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5", "claude-fable-5-1", "claude-fable-5-2"}
# Models with the effort parameter (everything current; older ids are sent without it).
_EFFORT_PREFIXES = ("claude-opus-5", "claude-sonnet-5", "claude-haiku-5", "claude-fable-5", "claude-opus-4-8",
                    "claude-opus-4-7", "claude-opus-4-6", "claude-sonnet-4-6")


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str, model: str):
        import anthropic

        self._anthropic = anthropic
        self.client = anthropic.Anthropic(api_key=api_key, max_retries=2, timeout=180.0)
        self.model = model or "claude-opus-5-5"

    def complete(self, system: str, messages: list[dict[str, str]], max_tokens: int, effort: str,
                 json_mode: bool) -> Completion:
        a = self._anthropic
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": messages,
        }
        if self.model.startswith(_EFFORT_PREFIXES):
            kwargs["output_config"] = {"effort": effort}
        if self.model in _FALLBACK_MODELS:
            kwargs["betas"] = ["server-side-fallback-2026-07-01"]
            kwargs["fallbacks"] = "default"
        try:
            response = self.client.beta.messages.create(**kwargs)
        except a.AuthenticationError as exc:
            raise ProviderError("The Anthropic API key was rejected.") from exc
        except a.PermissionDeniedError as exc:
            raise ProviderError(f"Permission denied for model {self.model}.") from exc
        except a.NotFoundError as exc:
            raise ProviderError(f"Model {self.model} was not found.") from exc
        except a.RateLimitError as exc:
            raise ProviderError("Rate limited by Anthropic; try again shortly.", retryable=True) from exc
        except a.BadRequestError as exc:
            raise ProviderError(f"Anthropic rejected the request: {exc.message}") from exc
        except a.APIStatusError as exc:
            raise ProviderError(f"Anthropic error {exc.status_code}.", retryable=exc.status_code >= 500) from exc
        except a.APIConnectionError as exc:
            raise ProviderError("Could not reach the Anthropic API.", retryable=True) from exc
        if response.stop_reason == "refusal":
            category = getattr(response.stop_details, "category", None) if response.stop_details else None
            raise RefusalError(f"The model declined this request (category: {category or 'unspecified'}).")
        text = "".join(b.text for b in response.content if b.type == "text")
        usage = response.usage
        return Completion(text, usage.input_tokens or 0, usage.output_tokens or 0, response.model)


class OpenAICompatibleProvider:
    name = "openai_compatible"

    def __init__(self, api_key: str, model: str, base_url: str, pinned: bool = False, allow_private: bool = False):
        if not model:
            raise ProviderError("Name the model to use for this endpoint.")
        self.model = model
        self.base_url = (base_url or "https://api.openai.com/v1").rstrip("/")
        self.headers = {"Content-Type": "application/json"}
        if api_key:
            self.headers["Authorization"] = f"Bearer {api_key}"
        self._json_supported = True
        # An address typed by a visitor is resolved and checked at the moment of each connection.
        self._transport = {"transport": PinnedTransport(allow_private)} if pinned else {}

    def complete(self, system: str, messages: list[dict[str, str]], max_tokens: int, effort: str,
                 json_mode: bool) -> Completion:
        body: dict[str, Any] = {"model": self.model, "messages": [{"role": "system", "content": system}, *messages]}
        if "api.openai.com" in self.base_url:
            body["max_completion_tokens"] = max_tokens
        else:
            body["max_tokens"] = max_tokens
        if json_mode and self._json_supported:
            body["response_format"] = {"type": "json_object"}
        try:
            with httpx.Client(timeout=180, **self._transport) as client:
                r = client.post(f"{self.base_url}/chat/completions", headers=self.headers, json=body)
        except UnsafeURL as exc:
            raise ProviderError(f"Base URL rejected: {exc}") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Could not reach {self.base_url}.", retryable=True) from exc
        if r.status_code == 400 and "response_format" in body:
            self._json_supported = False
            return self.complete(system, messages, max_tokens, effort, json_mode)
        if r.status_code in (401, 403):
            raise ProviderError("The API key was rejected by the endpoint.")
        if r.status_code == 429 or r.status_code >= 500:
            raise ProviderError(f"Endpoint returned {r.status_code}.", retryable=True)
        if r.status_code >= 400:
            raise ProviderError(f"Endpoint returned {r.status_code}: {r.text[:300]}")
        data = r.json()
        choice = (data.get("choices") or [{}])[0]
        if choice.get("finish_reason") == "content_filter":
            raise RefusalError("The model's content filter declined this request.")
        text = (choice.get("message") or {}).get("content") or ""
        usage = data.get("usage") or {}
        return Completion(text, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0), self.model)


class SimulationProvider:
    """Deterministic stand-in for a model: lets anyone explore the full workflow without a key."""

    name = "simulation"
    model = "simulated-agent"

    def __init__(self) -> None:
        self.task = ""
        self.context: dict[str, Any] = {}

    def complete(self, system: str, messages: list[dict[str, str]], max_tokens: int, effort: str,
                 json_mode: bool) -> Completion:
        text = mock.respond(self.task, self.context, messages)
        n_in = sum(len(m["content"]) for m in messages) // 4 + len(system) // 4
        return Completion(text, n_in, len(text) // 4, self.model)
