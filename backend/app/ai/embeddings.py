from dataclasses import dataclass
import hashlib
import math
from typing import List, Optional
import httpx
from app.core.config import settings


@dataclass
class EmbeddingResult:
    vector: Optional[List[float]]
    provider: str
    model: str
    dimensions: int
    available: bool
    reason: Optional[str] = None


def _deterministic_hash_embedding(text: str, dims: int) -> List[float]:
    """
    Legacy deterministic unit-norm hash projection (retained strictly for isolated math tests).
    Never used as a silent substitute for real semantic embeddings in production paths.
    """
    vec = [0.0] * dims
    tokens = [t.strip(".,!?;:()[]{}\"'").lower() for t in text.split() if len(t) > 1]
    if not tokens:
        tokens = ["lifesync"]

    for token in tokens:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        for i in range(0, len(digest), 4):
            idx = int.from_bytes(digest[i : i + 2], "big") % dims
            sign = 1.0 if (digest[i + 2] % 2 == 0) else -1.0
            weight = 0.5 + (digest[i + 3] / 255.0)
            vec[idx] += sign * weight

    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


async def generate_embedding_with_status(text: str) -> EmbeddingResult:
    """
    Generate semantic embeddings via the configured AI provider without silently
    substituting incompatible synthetic hash vectors on outage or missing config.
    """
    dims = getattr(settings, "EMBEDDING_DIMENSIONS", 1536)
    api_key = getattr(settings, "OPENAI_API_KEY", "")
    base_url = getattr(settings, "OPENAI_BASE_URL", "https://api.openai.com/v1")
    model = getattr(settings, "DEFAULT_EMBEDDING_MODEL", "text-embedding-3-small")

    if api_key and len(api_key.strip()) > 10 and "your-key" not in api_key:
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.post(
                    f"{base_url.rstrip('/')}/embeddings",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json={"model": model, "input": text[:8000]},
                )
                if resp.status_code == 200:
                    data = resp.json()["data"][0]["embedding"]
                    if len(data) == dims:
                        return EmbeddingResult(
                            vector=data,
                            provider="openai_compatible",
                            model=model,
                            dimensions=dims,
                            available=True,
                        )
                    return EmbeddingResult(
                        vector=None,
                        provider="openai_compatible",
                        model=model,
                        dimensions=len(data),
                        available=False,
                        reason=f"Embedding dimension mismatch: expected {dims}, got {len(data)}.",
                    )
                return EmbeddingResult(
                    vector=None,
                    provider="openai_compatible",
                    model=model,
                    dimensions=dims,
                    available=False,
                    reason=f"Embedding provider returned HTTP {resp.status_code}.",
                )
        except Exception as exc:
            return EmbeddingResult(
                vector=None,
                provider="openai_compatible",
                model=model,
                dimensions=dims,
                available=False,
                reason=f"Embedding provider request failed: {exc}",
            )

    if getattr(settings, "DEFAULT_AI_PROVIDER", "") == "ollama_local":
        local_url = getattr(settings, "LOCAL_LLM_BASE_URL", "http://localhost:11434/v1").rstrip("/")
        local_model = getattr(settings, "LOCAL_EMBEDDING_MODEL", "nomic-embed-text")
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                resp = await client.post(
                    f"{local_url}/embeddings",
                    json={"model": local_model, "input": text[:8000]},
                )
                if resp.status_code == 200:
                    data = resp.json()["data"][0]["embedding"]
                    if len(data) == dims:
                        return EmbeddingResult(
                            vector=data,
                            provider="ollama_local",
                            model=local_model,
                            dimensions=dims,
                            available=True,
                        )
                    return EmbeddingResult(
                        vector=None,
                        provider="ollama_local",
                        model=local_model,
                        dimensions=len(data),
                        available=False,
                        reason=f"Local embedding dimension mismatch: expected {dims}, got {len(data)}.",
                    )
        except Exception as exc:
            return EmbeddingResult(
                vector=None,
                provider="ollama_local",
                model=local_model,
                dimensions=dims,
                available=False,
                reason=f"Local Ollama embedding unavailable: {exc}",
            )

    return EmbeddingResult(
        vector=None,
        provider="none",
        model=model,
        dimensions=dims,
        available=False,
        reason="No embedding provider credentials configured; operating in keyword retrieval mode.",
    )


async def generate_embedding(text: str) -> Optional[List[float]]:
    res = await generate_embedding_with_status(text)
    return res.vector
