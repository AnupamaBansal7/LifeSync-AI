from typing import Any, Dict, List, Optional
from app.ai.providers.base import BaseAIProvider
from app.ai.providers.ollama_local import OllamaLocalProvider
from app.ai.providers.openai_compat import OpenAICompatibleProvider
from app.core.config import settings


def is_valid_cloud_api_key(key: Optional[str]) -> bool:
    cleaned = (key or "").strip()
    if len(cleaned) < 12:
        return False
    lowered = cleaned.lower()
    return not any(marker in lowered for marker in ("your-key", "changeme", "placeholder", "sk-your"))


class SmartRoutingAIProvider(BaseAIProvider):
    """Routes to cloud OpenAI-compatible provider when configured & responsive, falling back to local Ollama."""

    def __init__(self) -> None:
        self.cloud = OpenAICompatibleProvider()
        self.local = OllamaLocalProvider()

    @property
    def provider_name(self) -> str:
        if is_valid_cloud_api_key(self.cloud.api_key):
            return "openai_compatible"
        return "ollama_local"

    async def chat_complete(
        self,
        messages: List[Dict[str, str]],
        model: Optional[str] = None,
        temperature: float = 0.3,
        max_tokens: Optional[int] = 1500,
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> Optional[str]:
        if is_valid_cloud_api_key(self.cloud.api_key):
            res = await self.cloud.chat_complete(
                messages=messages, model=model, temperature=temperature, max_tokens=max_tokens, tools=tools
            )
            if res:
                return res
        return await self.local.chat_complete(
            messages=messages, temperature=temperature, max_tokens=max_tokens, tools=tools
        )

    async def chat_complete_with_tools(
        self,
        messages: List[Dict[str, str]],
        tools: List[Dict[str, Any]],
        model: Optional[str] = None,
        temperature: float = 0.2,
    ) -> Dict[str, Any]:
        if is_valid_cloud_api_key(self.cloud.api_key):
            res = await self.cloud.chat_complete_with_tools(
                messages=messages, tools=tools, model=model, temperature=temperature
            )
            if res.get("content") or res.get("tool_calls"):
                return res
        return await self.local.chat_complete_with_tools(
            messages=messages, tools=tools, temperature=temperature
        )

    async def generate_embedding(self, text: str, model: Optional[str] = None) -> Optional[List[float]]:
        if is_valid_cloud_api_key(self.cloud.api_key):
            vec = await self.cloud.generate_embedding(text=text, model=model)
            if vec:
                return vec
        return await self.local.generate_embedding(text=text, model=model)


class ProviderRegistry:
    """Registry allowing runtime selection, swapping, and fallback across AI providers."""

    _instances: Dict[str, BaseAIProvider] = {}

    @classmethod
    def reset_cache(cls) -> None:
        cls._instances.clear()

    @classmethod
    def get_provider(cls, provider_type: Optional[str] = None) -> BaseAIProvider:
        target = provider_type or getattr(settings, "DEFAULT_AI_PROVIDER", "openai_compatible")
        target = target.lower()

        if target not in cls._instances:
            if target in {"ollama_local", "ollama"}:
                cls._instances[target] = OllamaLocalProvider()
            elif provider_type is None and not is_valid_cloud_api_key(getattr(settings, "OPENAI_API_KEY", "")):
                cls._instances[target] = SmartRoutingAIProvider()
            elif target == "openai_compatible":
                cls._instances[target] = SmartRoutingAIProvider()
            else:
                cls._instances[target] = OpenAICompatibleProvider()

        return cls._instances[target]

    @classmethod
    def register_provider(cls, name: str, provider: BaseAIProvider) -> None:
        cls._instances[name.lower()] = provider

    @classmethod
    def list_providers(cls) -> list[str]:
        return ["openai_compatible", "ollama_local"]


def get_default_ai_provider() -> BaseAIProvider:
    return ProviderRegistry.get_provider()
