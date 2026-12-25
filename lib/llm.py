"""OpenAI-compatible clients for the V2 pipeline (LLM :8011, embed :8003)."""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request

from lib import config

_bedrock_key = None

# Startup ramp gate: stagger the first N LLM calls per process by INTERVAL
# seconds so concurrent workers don't thundering-herd vLLM at t=0 and call #1
# populates the automatic prefix cache before the full pool ramps up.
_RAMP_LOCK = threading.Lock()
_RAMP_COUNT = 0
_RAMP_LAST_SLOT = 0.0
_RAMP_DONE_AT = 0.0


def _ramp_config() -> tuple[int, float]:
    try:
        calls = int(os.environ.get("ECFS_LLM_RAMP_CALLS", "8"))
    except ValueError:
        calls = 8
    try:
        interval = float(os.environ.get("ECFS_LLM_RAMP_INTERVAL", "1.0"))
    except ValueError:
        interval = 1.0
    return max(0, calls), max(0.0, interval)


def reset_startup_ramp() -> None:
    """Reset the process-wide startup ramp state (for tests)."""
    global _RAMP_COUNT, _RAMP_LAST_SLOT, _RAMP_DONE_AT
    with _RAMP_LOCK:
        _RAMP_COUNT = 0
        _RAMP_LAST_SLOT = 0.0
        _RAMP_DONE_AT = 0.0


def _wait_startup_ramp() -> float:
    """Reserve a startup ramp slot and sleep outside the lock if needed.

    Returns the delay slept (in seconds).
    """
    global _RAMP_COUNT, _RAMP_LAST_SLOT, _RAMP_DONE_AT
    ramp_calls, interval = _ramp_config()
    if ramp_calls <= 1 or interval <= 0.0:
        return 0.0

    with _RAMP_LOCK:
        now = time.monotonic()
        if _RAMP_COUNT < ramp_calls:
            if _RAMP_COUNT == 0:
                slot = now
            else:
                slot = max(now, _RAMP_LAST_SLOT + interval)
            _RAMP_LAST_SLOT = slot
            _RAMP_COUNT += 1
            if _RAMP_COUNT == ramp_calls:
                _RAMP_DONE_AT = slot + interval
        else:
            slot = max(now, _RAMP_DONE_AT)
        delay = slot - now

    if delay > 0.0:
        time.sleep(delay)
    return delay


def _get_bedrock_key():
    global _bedrock_key
    if config.BEDROCK_API_KEY:
        return config.BEDROCK_API_KEY
    if _bedrock_key is None:
        from lib.secrets import load
        load({"BEDROCK_API_KEY": "aws/bedrock_inference_key"})
        _bedrock_key = os.environ.get("BEDROCK_API_KEY", "")
    if not _bedrock_key:
        raise RuntimeError("BEDROCK_API_KEY unavailable (pass: "
                           "aws/bedrock_inference_key)")
    return _bedrock_key


def bedrock_payload(messages, max_tokens, temperature):
    """Convert OpenAI-style messages to a Bedrock Converse request body."""
    system = []
    converted = []
    for message in messages:
        content = message.get("content")
        if isinstance(content, str):
            parts = [{"text": content}]
        else:
            parts = [{"text": part} if isinstance(part, str) else
                     {"text": part["text"]} for part in (content or [])
                     if isinstance(part, str) or
                     (isinstance(part, dict) and "text" in part)]
        if message.get("role") == "system":
            system.extend(parts)
        else:
            converted.append({"role": message.get("role", "user"),
                              "content": parts})
    # Bedrock model ids that reject temperature (e.g. amazon.ergo-1.0)
    # are the norm here; send only maxTokens.
    body = {"messages": converted,
            "inferenceConfig": {"maxTokens": max_tokens}}
    if system:
        body["system"] = system
    return body


def _bedrock_chat(messages, *, max_tokens, temperature, timeout, attempts):
    key = _get_bedrock_key()
    url = (f"https://bedrock-runtime.{config.BEDROCK_REGION}.amazonaws.com"
           f"/model/{config.BEDROCK_MODEL_ID}/converse")
    data = json.dumps(bedrock_payload(messages, max_tokens,
                                      temperature)).encode()
    last = None
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(
                url, data=data,
                headers={"Content-Type": "application/json",
                         "Authorization": f"Bearer {key}"})
            response = json.load(urllib.request.urlopen(request,
                                                        timeout=timeout))
            blocks = (response.get("output", {}).get("message", {})
                      .get("content", []))
            text = "".join(block.get("text", "") for block in blocks
                           if isinstance(block, dict) and "text" in block)
            return {"content": text, "reasoning": "",
                    "usage": response.get("usage", {}),
                    "finish_reason": response.get("stopReason")}
        except urllib.error.HTTPError as exc:
            last = f"HTTP {exc.code}: {exc.read().decode(errors='replace')[:200]}"
        except Exception as exc:
            last = str(exc)
        time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"bedrock chat failed after {attempts}: {last}")


_REASONING_EFFORT_ALIASES = {
    "minimal": "low",
    "medium": "high",
    "xhigh": "max",
}


def _normalize_reasoning_effort(value):
    """Map legacy effort names onto :8011 model-supported low/high/max."""
    if not value:
        return None
    effort = str(value).lower()
    if effort in {"off", "none", "false", "0"}:
        return None
    return _REASONING_EFFORT_ALIASES.get(effort, effort)


def chat(messages, *, max_tokens=8192, temperature=0.0, thinking=True,
         reasoning_effort=None, thinking_token_budget=None, timeout=600,
         attempts=4):
    _wait_startup_ramp()
    if config.LLM_PROVIDER == "bedrock":
        return _bedrock_chat(messages, max_tokens=max_tokens,
                             temperature=temperature, timeout=timeout,
                             attempts=attempts)
    # :8011 nemochonk-nano-95b uses a Mistral tokenizer and rejects
    # chat_template/chat_template_kwargs (HTTP 400). The legacy `thinking`
    # argument is retained for call-site compatibility; reasoning is controlled
    # via reasoning_effort (low/high/max).
    # Old :8009 qwen4 body:
    # body = {"model": config.LLM_MODEL, "messages": messages,
    #         "max_tokens": max_tokens, "temperature": temperature,
    #         "chat_template_kwargs": {"enable_thinking": bool(thinking)}}
    body = {"model": config.LLM_MODEL, "messages": messages,
            "max_tokens": max_tokens, "temperature": temperature}
    effort = _normalize_reasoning_effort(reasoning_effort)
    if effort:
        body["reasoning_effort"] = effort
    if thinking_token_budget is not None:
        body["thinking_token_budget"] = thinking_token_budget
    data = json.dumps(body).encode()
    request_headers = {"Content-Type": "application/json"}
    if config.LLM_API_KEY:
        request_headers["Authorization"] = f"Bearer {config.LLM_API_KEY}"
    last = None
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(
                config.LLM_URL, data=data,
                headers=request_headers)
            response = json.load(urllib.request.urlopen(request, timeout=timeout))
            choice = response["choices"][0]
            message = choice["message"]
            return {"content": message.get("content") or "",
                    "reasoning": message.get("reasoning") or "",
                    "usage": response.get("usage", {}),
                    "finish_reason": choice.get("finish_reason")}
        except urllib.error.HTTPError as exc:
            last = f"HTTP {exc.code}: {exc.read().decode(errors='replace')[:200]}"
        except Exception as exc:
            last = str(exc)
        time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"chat failed after {attempts}: {last}")


def embed(texts, *, timeout=300, attempts=6):
    if os.environ.get("ECFS_NO_VECTOR_CALLS"):
        raise RuntimeError("embedding calls disabled "
                           "(ECFS_NO_VECTOR_CALLS=1)")
    if not texts:
        return []
    body = json.dumps({"model": config.EMBED_MODEL, "input": list(texts)}).encode()
    last = None
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(
                config.EMBED_URL, data=body,
                headers={"Content-Type": "application/json"})
            response = json.load(urllib.request.urlopen(request, timeout=timeout))
            return [d["embedding"] for d in
                    sorted(response["data"], key=lambda x: x["index"])]
        except urllib.error.HTTPError as exc:
            last = f"HTTP {exc.code}: {exc.read().decode(errors='replace')[:200]}"
        except Exception as exc:
            last = str(exc)
        time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"embed failed after {attempts}: {last}")


def parse_json(content: str):
    """Extract the first valid JSON value from plain, fenced, or prose text.

    Refuses to descend inside an unclosed/truncated outer JSON object or array
    (which previously allowed raw_decode to silently return just the first
    inner item of a length-truncated {"positions": [...]} payload).
    """
    text = (content or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        return json.loads(text)
    except Exception:
        pass
    decoder = json.JSONDecoder()
    starts = [i for i, char in enumerate(text) if char in "[{"]
    for start in starts:
        sub = text[start:]
        try:
            value, _ = decoder.raw_decode(sub)
            return value
        except json.JSONDecodeError as exc:
            # If this position started a real JSON container and decoding failed
            # at EOF / inside an unterminated structure, the payload was
            # truncated — do NOT continue scanning into inner '{'/'[' elements.
            tail_len = len(sub.rstrip())
            is_truncated = (
                "Unterminated" in exc.msg
                or (exc.pos > 1 and exc.pos >= tail_len - 1)
            )
            if is_truncated:
                raise ValueError(
                    f"truncated JSON in content ({exc.msg} at pos {exc.pos}/{tail_len}): "
                    f"{content[:200]!r}"
                ) from exc
            continue
    raise ValueError(f"no JSON in content: {content[:200]!r}")