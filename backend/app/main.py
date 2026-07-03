"""FastAPI app: webhook receiver + dashboard API in one service.

One backend, one language. Async because the work here is I/O-bound (GitHub calls,
DB) — but note the heavy LLM pipeline runs in the SEPARATE worker process, so a slow
review never blocks the webhook from returning 200.
"""
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .db import get_pool, close_pool
from .webhook import router as webhook_router
from .dashboard import router as dashboard_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    await get_pool()      # warm the pool on startup
    yield
    await close_pool()


app = FastAPI(title="PR Review Agent", lifespan=lifespan)

# Dashboard runs on a different port in dev; allow it.
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
)

app.include_router(webhook_router)
app.include_router(dashboard_router)


@app.get("/health")
async def health():
    return {"status": "ok"}
