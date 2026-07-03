"""Groq LLM client with a content-addressed Postgres cache and rate-limit backoff.

Cost control has two layers:
  1. Cache: key = sha256(model + prompt). Identical prompts (same file, same code,
     re-run benchmark) return the stored response for $0. This is what makes the
     eval reproducible without re-billing every run.
  2. Backoff: Groq's free tier rate-limits aggressively. tenacity retries 429/5xx
     with exponential backoff so a burst of PRs degrades gracefully instead of erroring.

Every call reports token usage so the worker can attribute cost per review.
"""
import hashlib
import json
from dataclasses import dataclass

import asyncpg
from groq import AsyncGroq, RateLimitError, APIStatusError
from tenacity import retry, wait_exponential, stop_after_attempt, retry_if_exception_type

from app.config import settings

_client = AsyncGroq(api_key=settings.groq_api_key)


@dataclass
class LLMResult:
    text: str
    prompt_tokens: int
    completion_tokens: int
    cached: bool


def _hash(model: str, prompt: str) -> str:
    return hashlib.sha256(f"{model}\x00{prompt}".encode()).hexdigest()


@retry(
    retry=retry_if_exception_type((RateLimitError, APIStatusError)),
    wait=wait_exponential(multiplier=2, min=2, max=60),
    stop=stop_after_attempt(5),
    reraise=True,
)
async def _call_groq(prompt: str, system: str) -> tuple[str, int, int]:
    resp = await _client.chat.completions.create(
        model=settings.groq_model,
        messages=[{"role": "system", "content": system},
                  {"role": "user", "content": prompt}],
        temperature=0.1,   # low: we want consistent, conservative review output
    )
    usage = resp.usage
    return (resp.choices[0].message.content or "",
            usage.prompt_tokens, usage.completion_tokens)


async def complete(pool: asyncpg.Pool, prompt: str, system: str = "") -> LLMResult:
    key = _hash(settings.groq_model, system + "\x00" + prompt)

    cached = await pool.fetchrow(
        "SELECT response, prompt_tokens, completion_tokens FROM llm_cache WHERE prompt_hash=$1",
        key,
    )
    if cached:
        return LLMResult(cached["response"], cached["prompt_tokens"],
                         cached["completion_tokens"], cached=True)

    text, pt, ct = await _call_groq(prompt, system)

    # DO NOTHING on conflict: a concurrent worker may have written the same key.
    await pool.execute(
        """
        INSERT INTO llm_cache (prompt_hash, model, response, prompt_tokens, completion_tokens)
        VALUES ($1,$2,$3,$4,$5) ON CONFLICT (prompt_hash) DO NOTHING
        """,
        key, settings.groq_model, text, pt, ct,
    )
    return LLMResult(text, pt, ct, cached=False)


def parse_json(text: str) -> dict | list:
    """LLMs wrap JSON in prose or ```json fences. Extract the first {...} or [...]."""
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```", 2)[1].removeprefix("json").strip()
    start = min([i for i in (text.find("{"), text.find("[")) if i != -1], default=0)
    return json.loads(text[start:])


def est_cost(prompt_tokens: int, completion_tokens: int) -> float:
    return (prompt_tokens / 1_000_000 * settings.llm_input_cost_per_1m
            + completion_tokens / 1_000_000 * settings.llm_output_cost_per_1m)
