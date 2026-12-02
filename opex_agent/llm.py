# Outcome: Opex Variance Agent: model connections (Plan Phase 6: Local AI and demo). Map: FP-01.
"""Model backends. The agent only needs one method: chat(messages) -> str (JSON text).

- OllamaBackend: free, runs on your own machine, data never leaves it.
- ClaudeBackend: optional; needs an Anthropic API key (pay per use).
- RulesBackend: no AI at all; the agent follows a fixed investigation plan.
Swapping models is a dropdown change, not a rebuild.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request


class BackendError(RuntimeError):
    pass


def _post(url: str, payload: dict, headers: dict | None = None, timeout: int = 180) -> dict:
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise BackendError(f"HTTP {e.code}: {e.read().decode()[:300]}") from e
    except urllib.error.URLError as e:
        raise BackendError(f"Could not reach {url}: {e.reason}") from e


class OllamaBackend:
    name = "Local model (Ollama)"

    def __init__(self, model: str = "qwen2.5:7b", url: str = "http://localhost:11434"):
        self.model, self.url = model, url.rstrip("/")

    def chat(self, messages: list[dict]) -> str:
        out = _post(f"{self.url}/api/chat", {
            "model": self.model, "messages": messages, "stream": False,
            "format": "json", "options": {"temperature": 0.1, "num_ctx": 8192},
        })
        return out["message"]["content"]

    def available_models(self) -> list[str]:
        try:
            with urllib.request.urlopen(f"{self.url}/api/tags", timeout=3) as r:
                return [m["name"] for m in json.loads(r.read()).get("models", [])]
        except Exception:
            return []


class ClaudeBackend:
    name = "Claude (API key)"

    def __init__(self, api_key: str, model: str = "claude-sonnet-5-5"):
        self.api_key, self.model = api_key, model

    def chat(self, messages: list[dict]) -> str:
        system = "\n".join(m["content"] for m in messages if m["role"] == "system")
        convo = [m for m in messages if m["role"] != "system"]
        out = _post("https://api.anthropic.com/v1/messages",
                    {"model": self.model, "max_tokens": 1000, "system": system, "messages": convo},
                    {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"})
        return "".join(b.get("text", "") for b in out.get("content", []))


class RulesBackend:
    """Placeholder: the agent detects this and runs its fixed plan instead of asking a model."""
    name = "Rules only (no AI)"

    def chat(self, messages: list[dict]) -> str:  # pragma: no cover
        raise BackendError("RulesBackend does not chat.")


KEY_NAMES = ("ANTHROPIC_API_KEY", "anthropic_api_key", "CLAUDE_API_KEY")


def claude_key_from_secrets() -> str | None:
    """An Anthropic API key from Streamlit's secrets (or the environment), if the owner set one."""
    import os
    try:
        import streamlit as st
        for n in KEY_NAMES:
            if n in st.secrets:
                return str(st.secrets[n])
    except Exception:                           # no secrets file
        pass
    return next((os.environ[n] for n in KEY_NAMES if os.environ.get(n)), None)


def claude_model_from_secrets(default: str) -> str:
    try:
        import streamlit as st
        return str(st.secrets.get("CLAUDE_MODEL", default))
    except Exception:
        return default
