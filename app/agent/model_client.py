"""Request-scoped inference with fixed destinations and no credential persistence."""

import json
import re
from dataclasses import dataclass, field

import httpx

ENDPOINTS = {
    "ollama": "http://127.0.0.1:11434/api/chat",
    "lmstudio": "http://127.0.0.1:1234/v1/chat/completions",
    "openai": "https://api.openai.com/v1/chat/completions",
    "qwen": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1/chat/completions",
    "qwen-cn": "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
    "deepseek": "https://api.deepseek.com/chat/completions",
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
}
LOCAL = {"ollama", "lmstudio"}


class ModelUnavailable(Exception):
    """Never forward provider error bodies or headers to the browser."""

    def __init__(self, code: str = "model_unavailable"):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class ModelClient:
    provider: str = "ollama"
    model: str = "qwen3:8b"
    key: str = field(default="", repr=False)
    tools: bool = True

    def __post_init__(self) -> None:
        if self.provider not in ENDPOINTS or not re.fullmatch(r"[a-zA-Z0-9_./:+-]{1,160}", self.model):
            raise ModelUnavailable("model_config")
        if self.provider not in LOCAL and not re.fullmatch(r"[!-~]{1,4096}", self.key):
            raise ModelUnavailable("model_key")

    async def complete(self, client: httpx.AsyncClient, payload: dict) -> dict:
        body = {**payload, "model": self.model}
        if not self.tools:
            body.pop("tools", None)
        if self.provider == "ollama":
            if self.model.startswith("qwen3"):
                body["think"] = False
            response = await client.post(ENDPOINTS[self.provider], json=body)
        else:
            options = body.pop("options")
            headers = {}
            if self.provider not in LOCAL:
                headers["Authorization"] = f"Bearer {self.key}"
            limit = "max_completion_tokens" if self.provider == "openai" else "max_tokens"
            body[limit] = options["num_predict"] + 1024
            if self.provider.startswith("qwen"):
                body["enable_thinking"] = False
            if self.provider == "deepseek":
                body["thinking"] = {"type": "disabled"}
            response = await client.post(ENDPOINTS[self.provider], json=body, headers=headers)
        if response.status_code in (401, 403):
            raise ModelUnavailable("model_key")
        if response.status_code in (400, 404, 422):
            raise ModelUnavailable("model_config")
        if response.status_code == 429:
            raise ModelUnavailable("model_limit")
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise ModelUnavailable
        if self.provider != "ollama":
            choices = data.get("choices")
            if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                raise ModelUnavailable
            choice = choices[0]
            if choice.get("finish_reason") not in ("stop", "tool_calls"):
                raise ModelUnavailable
            data = {"message": choice["message"]}
        message = data.get("message")
        if not isinstance(message, dict) or data.get("done_reason") == "length":
            raise ModelUnavailable
        calls = message.get("tool_calls") or []
        if not isinstance(calls, list) or (calls and ("tools" not in body or len(calls) > len(body["tools"]))):
            raise ModelUnavailable
        for call in calls:
            function = call["function"]
            arguments = function.get("arguments", {})
            if isinstance(arguments, str):
                arguments = json.loads(arguments)
            if not isinstance(arguments, dict):
                raise ModelUnavailable
            # Qwen sometimes echoes measurements. Discard all model arguments.
            function["arguments"] = {}
        message["tool_calls"] = calls
        return data


async def installed_models() -> list[str]:
    async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
        response = await client.get("http://127.0.0.1:11434/api/tags")
        response.raise_for_status()
        return [item["name"] for item in response.json()["models"] if isinstance(item["name"], str)]
