import json
from typing import Any, Dict, List, Optional
import httpx
from app.ai.providers.base import BaseAIProvider
from app.core.config import settings


class OllamaLocalProvider(BaseAIProvider):
    """Provider for locally hosted open-source LLMs via Ollama or compatible vLLM server."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        chat_model: Optional[str] = None,
        embedding_model: Optional[str] = None,
        timeout: float = 60.0,
    ):
        self.base_url = (base_url or getattr(settings, "LOCAL_LLM_BASE_URL", "http://localhost:11434/v1")).rstrip("/")
        self.chat_model = chat_model or getattr(settings, "LOCAL_CHAT_MODEL", "llama3.1:8b")
        self.embedding_model = embedding_model or getattr(settings, "LOCAL_EMBEDDING_MODEL", "nomic-embed-text")
        self.timeout = timeout
        self._resolved_chat_model: Optional[str] = None

    async def resolve_chat_model(self) -> str:
        """Return configured chat model if pulled in Ollama, else auto-pick an available local chat model."""
        if self._resolved_chat_model:
            return self._resolved_chat_model
        configured = getattr(settings, "LOCAL_CHAT_MODEL", self.chat_model) or self.chat_model
        root_url = self.base_url[:-3] if self.base_url.endswith("/v1") else self.base_url
        try:
            async with httpx.AsyncClient(timeout=2.5) as client:
                resp = await client.get(f"{root_url}/api/tags")
                if resp.status_code == 200:
                    models = [str(m.get("name") or "") for m in resp.json().get("models", []) if m.get("name")]
                    if configured in models:
                        self._resolved_chat_model = configured
                        return configured
                    # Pick first pulled conversational model (skipping embedding-only models)
                    chat_candidates = [m for m in models if "embed" not in m.lower()]
                    if chat_candidates:
                        self._resolved_chat_model = chat_candidates[0]
                        return chat_candidates[0]
        except Exception:
            pass
        return configured

    @property
    def provider_name(self) -> str:
        return "ollama_local"

    async def chat_complete(
        self,
        messages: List[Dict[str, str]],
        model: Optional[str] = None,
        temperature: float = 0.3,
        max_tokens: Optional[int] = 1500,
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> Optional[str]:
        target_model = model or await self.resolve_chat_model()
        headers = {"Content-Type": "application/json"}
        payload: Dict[str, Any] = {
            "model": target_model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            payload["tools"] = tools

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json=payload,
                )
                if response.status_code == 200:
                    data = response.json()
                    choices = data.get("choices", [])
                    if choices:
                        return choices[0].get("message", {}).get("content")
        except Exception:
            return None
        return None

    async def chat_complete_with_tools(
        self,
        messages: List[Dict[str, str]],
        tools: List[Dict[str, Any]],
        model: Optional[str] = None,
        temperature: float = 0.2,
    ) -> Dict[str, Any]:
        target_model = model or await self.resolve_chat_model()
        headers = {"Content-Type": "application/json"}
        payload = {
            "model": target_model,
            "messages": messages,
            "temperature": temperature,
            "tools": tools,
        }

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json=payload,
                )
                if response.status_code == 200:
                    data = response.json()
                    choices = data.get("choices", [])
                    if choices:
                        msg = choices[0].get("message", {})
                        content = msg.get("content")
                        tool_calls = []
                        for tc in msg.get("tool_calls", []):
                            fn = tc.get("function", {})
                            name = fn.get("name")
                            args_raw = fn.get("arguments", "{}")
                            if isinstance(args_raw, str):
                                try:
                                    args = json.loads(args_raw)
                                except Exception:
                                    args = {}
                            else:
                                args = args_raw
                            tool_calls.append({"name": name, "arguments": args})
                        if content or tool_calls:
                            return {"content": content, "tool_calls": tool_calls}
        except Exception:
            pass

        # Compact local models (e.g. llama3.2:1b) sometimes omit content when passed 30+ tool schemas;
        # fall back to clean direct chat completion so conversational answers never drop.
        plain_text = await self.chat_complete(messages=messages, model=target_model, temperature=temperature)
        return {"content": plain_text, "tool_calls": []}


    async def generate_embedding(
        self,
        text: str,
        model: Optional[str] = None,
    ) -> Optional[List[float]]:
        headers = {"Content-Type": "application/json"}
        payload = {
            "model": model or self.embedding_model,
            "input": text[:8000],
        }

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    f"{self.base_url}/embeddings",
                    headers=headers,
                    json=payload,
                )
                if response.status_code == 200:
                    data = response.json()
                    items = data.get("data", [])
                    if items and "embedding" in items[0]:
                        return items[0]["embedding"]
        except Exception:
            return None
        return None
