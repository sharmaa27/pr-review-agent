"""Local embeddings via fastembed (bge-small-en-v1.5, 384-dim).

Groq has no embeddings endpoint, so we embed locally. fastembed runs ONNX on CPU,
loads once per process, and needs no API key or network at runtime. 384-dim keeps
the pgvector index small and fast for a portfolio-scale corpus.
"""
from functools import lru_cache
from fastembed import TextEmbedding
from .config import settings


@lru_cache(maxsize=1)
def _model() -> TextEmbedding:
    # Loaded lazily and reused; loading is the expensive part.
    return TextEmbedding(model_name=settings.embed_model)


def embed(texts: list[str]) -> list[list[float]]:
    """Return one 384-dim vector per input text."""
    return [vec.tolist() for vec in _model().embed(texts)]


def embed_one(text: str) -> list[float]:
    return embed([text])[0]


def to_pgvector(vec: list[float]) -> str:
    """asyncpg has no native vector type; pass the literal '[a,b,c]' string and
    let pgvector cast it. Keeps us off extra codec registration."""
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
