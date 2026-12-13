"""Model providers. Each returns (text, usage) for one system+user exchange.

Only the standard library is used for HTTP. Keys come from the environment.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request


class ProviderError(RuntimeError):
    pass


class OpenAIProvider:
    name = "openai"

    def __init__(self, model: str, api_key: str | None = None, timeout: int = 120):
        self.model = model
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY")
        self.timeout = timeout

    def complete(self, system: str, user: str) -> tuple[str, dict]:
        if not self.api_key:
            raise ProviderError("OPENAI_API_KEY is not set")
        body = json.dumps({
            "model": self.model,
            "max_completion_tokens": 1024,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }).encode()
        req = urllib.request.Request(
            "https://api.openai.com/v1/chat/completions", data=body,
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"})
        data = _post(req, self.timeout)
        text = data["choices"][0]["message"]["content"] or ""
        u = data.get("usage", {})
        return text, {"input_tokens": u.get("prompt_tokens"), "output_tokens": u.get("completion_tokens")}


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, model: str, api_key: str | None = None, timeout: int = 120):
        self.model = model
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        self.timeout = timeout

    def complete(self, system: str, user: str) -> tuple[str, dict]:
        if not self.api_key:
            raise ProviderError("ANTHROPIC_API_KEY is not set")
        body = json.dumps({
            "model": self.model,
            "max_tokens": 1024,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }).encode()
        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages", data=body,
            headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01",
                     "content-type": "application/json"})
        data = _post(req, self.timeout)
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        u = data.get("usage", {})
        return text, {"input_tokens": u.get("input_tokens"), "output_tokens": u.get("output_tokens")}


def _post(req: urllib.request.Request, timeout: int) -> dict:
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        # Never echo request headers; the body is provider error text.
        raise ProviderError(f"model API error {e.code}") from None


def get_provider(name: str, model: str):
    if name == "openai":
        return OpenAIProvider(model)
    if name == "anthropic":
        return AnthropicProvider(model)
    raise ProviderError(f"unknown provider {name}")
