"""Request-scoped inference with fixed destinations and no credential persistence."""

import json
import re
from collections.abc import AsyncIterator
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
REPLY_TOKENS = 900


class ModelUnavailable(Exception):
    """Never forward provider error bodies or headers to the browser."""

    def __init__(self, code: str = "model_unavailable"):
        self.code = code
        super().__init__(code)


class ModelBusy(ModelUnavailable):
    """A failure worth retrying: a dropped connection, a rate limit or a server error."""

    def __init__(self, code: str = "model_unavailable", wait: float | None = None):
        super().__init__(code)
        self.wait = wait


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict | None  # None when the model sent something that is not a JSON object.


@dataclass(frozen=True)
class Reply:
    """The end of one streamed model turn."""

    text: str
    calls: tuple[ToolCall, ...] = ()
    truncated: bool = False


def _raise_for_status(response: httpx.Response, provider: str) -> None:
    status = response.status_code
    if status == 404 and provider == "ollama":
        raise ModelUnavailable("model_missing")
    if status in (401, 403):
        raise ModelUnavailable("model_key")
    if status in (400, 404, 422):
        raise ModelUnavailable("model_config")
    if status == 429 or status >= 500:
        try:
            wait = float(response.headers.get("retry-after", ""))
        except ValueError:
            wait = None
        raise ModelBusy("model_limit" if status == 429 else "model_unavailable", wait)
    if status != 200:
        raise ModelUnavailable


def _arguments(value: object) -> dict | None:
    if isinstance(value, str):
        try:
            value = json.loads(value or "{}")
        except ValueError:
            return None
    return {} if value is None else value if isinstance(value, dict) else None


class _Thinking:
    """Drop a leading <think> block that some local servers leave in the text."""

    def __init__(self) -> None:
        self._held = ""
        self._state = "start"

    def feed(self, text: str) -> str:
        if self._state == "text":
            return text
        self._held += text
        if self._state == "start":
            start = self._held.lstrip()
            if "<think>".startswith(start[:7]) and len(start) < 7:
                return ""
            self._state = "thinking" if start.startswith("<think>") else "text"
            if self._state == "text":
                return self._held
        _, end, rest = self._held.partition("</think>")
        if not end:
            return ""
        self._state = "text"
        return rest.lstrip()

    def finish(self) -> str:
        return self._held if self._state == "start" else ""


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

    @property
    def local(self) -> bool:
        return self.provider in LOCAL

    @property
    def context(self) -> int:
        """Tokens one request may use, including the reply. Ollama drops the start of anything longer."""
        return 8192 if self.local else 32_000

    @property
    def patience(self) -> float:
        """Seconds one model turn may take. A computer without a fast GPU reads a long prompt slowly."""
        return 600 if self.local else 180

    def _request(self, messages: list[dict], tools: list[dict], limit: int) -> tuple[dict, dict]:
        """Translate the neutral conversation into the provider's request."""
        native = self.provider == "ollama"
        wire = []
        for message in messages:
            if message.get("calls"):
                wire.append({"role": "assistant", "content": message["content"], "tool_calls": [
                    {"function": {"name": call.name, "arguments": call.arguments or {}}} if native else
                    {"id": call.id, "type": "function", "function": {
                        "name": call.name, "arguments": json.dumps(call.arguments or {}, ensure_ascii=False),
                    }}
                    for call in message["calls"]
                ]})
            elif message["role"] == "tool":
                wire.append({"role": "tool", "content": message["content"], **(
                    {"tool_name": message["name"]} if native else {"tool_call_id": message["id"]})})
            else:
                wire.append({"role": message["role"], "content": message["content"]})
        body = {"model": self.model, "messages": wire, "stream": True}
        if tools and self.tools:
            body["tools"] = tools
        headers = {}
        if native:
            body["options"] = {"temperature": 0.2, "num_predict": limit, "num_ctx": self.context}
            # Reloading a model takes far longer than answering, so keep it between questions.
            body["keep_alive"] = "30m"
            if self.model.startswith("qwen3"):
                body["think"] = False
            return body, headers
        if self.provider not in LOCAL:
            headers["Authorization"] = f"Bearer {self.key}"
        body["max_completion_tokens" if self.provider == "openai" else "max_tokens"] = limit + 1024
        if self.provider.startswith("qwen"):
            body["enable_thinking"] = False
        if self.provider == "deepseek":
            body["thinking"] = {"type": "disabled"}
        return body, headers

    async def stream(
        self, client: httpx.AsyncClient, messages: list[dict], tools: list[dict], limit: int = REPLY_TOKENS,
    ) -> AsyncIterator[str | Reply]:
        """Yield text as it arrives, then one :class:`Reply` with any tool calls."""
        body, headers = self._request(messages, tools, limit)
        read = self._read_ollama if self.provider == "ollama" else self._read_events
        try:
            async with client.stream("POST", ENDPOINTS[self.provider], json=body, headers=headers) as response:
                _raise_for_status(response, self.provider)
                async for item in read(response):
                    yield item
        except httpx.ConnectError as exc:
            raise ModelBusy("model_offline" if self.local else "model_unavailable") from exc
        except httpx.HTTPError as exc:
            raise ModelBusy from exc
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ModelUnavailable from exc

    async def _read_ollama(self, response: httpx.Response) -> AsyncIterator[str | Reply]:
        text, calls, clean = "", [], _Thinking()
        async for line in response.aiter_lines():
            if not line.strip():
                continue
            data = json.loads(line)
            if "error" in data:
                raise ModelBusy
            message = data.get("message") or {}
            for item in message.get("tool_calls") or []:
                function = item["function"]
                calls.append(ToolCall(f"call_{len(calls)}", function["name"], _arguments(function.get("arguments"))))
            if delta := clean.feed(message.get("content") or ""):
                text += delta
                yield delta
            if data.get("done"):
                if rest := clean.finish():
                    text += rest
                    yield rest
                yield Reply(text, tuple(calls), data.get("done_reason") == "length")
                return
        raise ModelBusy

    async def _read_events(self, response: httpx.Response) -> AsyncIterator[str | Reply]:
        text, parts, finish, clean = "", {}, None, _Thinking()
        async for line in response.aiter_lines():
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            data = json.loads(payload)
            if data.get("error"):
                raise ModelBusy
            for choice in (data.get("choices") or [])[:1]:
                finish = choice.get("finish_reason") or finish
                delta = choice.get("delta") or {}
                for item in delta.get("tool_calls") or []:
                    part = parts.setdefault(item.get("index", len(parts)), {"id": "", "name": "", "arguments": ""})
                    function = item.get("function") or {}
                    part["id"] = item.get("id") or part["id"]
                    part["name"] = function.get("name") or part["name"]
                    part["arguments"] += function.get("arguments") or ""
                if piece := clean.feed(delta.get("content") or ""):
                    text += piece
                    yield piece
        if finish is None:
            raise ModelBusy
        if finish == "content_filter":
            raise ModelUnavailable
        if rest := clean.finish():
            text += rest
            yield rest
        calls = tuple(
            ToolCall(part["id"] or f"call_{index}", part["name"], _arguments(part["arguments"]))
            for index, part in sorted(parts.items())
        )
        yield Reply(text, calls, finish == "length")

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
