"""Minimal client for a Chat Completions-compatible HTTP endpoint."""

import json
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener


class LLMError(Exception):
    """The request failed or the response did not match the expected format."""


class RejectRedirects(HTTPRedirectHandler):
    # A redirect could forward the prompt or authorization header to another host.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def complete_messages(
    *,
    base_url: str,
    api_key: str,
    model: str,
    messages: list[dict],
    temperature: float,
    max_tokens: int,
    timeout_seconds: float,
    tools: list[dict] | None = None,
    tool_choice: str = "auto",
) -> dict:
    body = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if tools is not None:
        body.update(tools=tools, tool_choice=tool_choice)
    request = Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with build_opener(RejectRedirects()).open(request, timeout=timeout_seconds) as response:
            payload = json.load(response)
    except HTTPError as exc:
        exc.close()
        raise LLMError(f"HTTP {exc.code}") from exc
    except (URLError, OSError) as exc:
        raise LLMError(f"Request failed: {exc}") from exc
    except (ValueError, UnicodeError) as exc:
        raise LLMError("Invalid JSON response") from exc

    try:
        choice = payload["choices"][0]
        message = choice["message"]
        content = message.get("content")
        tool_calls = message.get("tool_calls") or []
        if not isinstance(tool_calls, list) or (content is not None and not isinstance(content, str)):
            raise TypeError("Expected text or tool calls")
        if content is None and not tool_calls:
            raise TypeError("Missing message content")
        if tool_calls and tools is None:
            raise TypeError("Unexpected tool calls")
        usage = payload.get("usage")
        if tools is not None and usage is not None and not isinstance(usage, dict):
            raise TypeError("Expected a token usage object")
        result = {
            "response": content,
            "response_model": payload.get("model"),
            "usage": usage,
            "finish_reason": choice.get("finish_reason"),
        }
        if tools is not None:
            result["tool_calls"] = tool_calls
        return result
    except (AttributeError, KeyError, IndexError, TypeError) as exc:
        raise LLMError("Response did not contain a valid completion") from exc


def complete(*, prompt: str, **settings) -> dict:
    return complete_messages(messages=[{"role": "user", "content": prompt}], **settings)
