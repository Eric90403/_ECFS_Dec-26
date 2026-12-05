"""OpenAI-compatible clients for the V2 pipeline (LLM :8009, embed :8003)."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from lib import config


def chat(messages, *, max_tokens=8192, temperature=0.0, thinking=True,
         timeout=600, attempts=4):
    body = {"model": config.LLM_MODEL, "messages": messages,
            "max_tokens": max_tokens, "temperature": temperature}
    if not thinking:
        body["chat_template_kwargs"] = {"enable_thinking": False}
    data = json.dumps(body).encode()
    last = None
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(
                config.LLM_URL, data=data,
                headers={"Content-Type": "application/json"})
            response = json.load(urllib.request.urlopen(request, timeout=timeout))
            message = response["choices"][0]["message"]
            return {"content": message.get("content") or "",
                    "reasoning": message.get("reasoning") or "",
                    "usage": response.get("usage", {})}
        except urllib.error.HTTPError as exc:
            last = f"HTTP {exc.code}: {exc.read().decode(errors='replace')[:200]}"
        except Exception as exc:
            last = str(exc)
        time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"chat failed after {attempts}: {last}")


def embed(texts, *, timeout=300, attempts=6):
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
    """Extract the first valid JSON value from plain, fenced, or prose text."""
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
        try:
            value, _ = decoder.raw_decode(text[start:])
            return value
        except Exception:
            continue
    raise ValueError(f"no JSON in content: {content[:200]!r}")