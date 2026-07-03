"""GitHub webhook receiver.

Contract with GitHub: respond 2xx FAST (they time out ~10s and will redeliver).
So this endpoint does the minimum — verify signature, enqueue, return 200 — and
hands all real work to the worker via the jobs table.
"""
import hashlib
import hmac
import json

from fastapi import APIRouter, Request, Header, HTTPException
from .config import settings
from .db import get_pool
from . import queue

router = APIRouter()


def _verify_signature(body: bytes, signature: str | None) -> None:
    """Verify X-Hub-Signature-256 (HMAC-SHA256 of the raw body with the shared secret).
    Constant-time compare to avoid timing attacks. Reject anything that doesn't match."""
    if not signature:
        raise HTTPException(status_code=401, detail="missing signature")
    digest = hmac.new(settings.github_webhook_secret.encode(), body, hashlib.sha256).hexdigest()
    expected = f"sha256={digest}"
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(status_code=401, detail="bad signature")


@router.post("/webhook")
async def github_webhook(
    request: Request,
    x_github_event: str = Header(default=""),
    x_github_delivery: str = Header(default=""),
    x_hub_signature_256: str | None = Header(default=None),
):
    # Read the RAW body BEFORE parsing — signature is computed over exact bytes.
    body = await request.body()
    _verify_signature(body, x_hub_signature_256)
    payload = json.loads(body)

    # We only act on PRs being opened or updated with new commits.
    if x_github_event != "pull_request":
        return {"ok": True, "ignored": f"event={x_github_event}"}
    if payload.get("action") not in ("opened", "synchronize", "reopened"):
        return {"ok": True, "ignored": f"action={payload.get('action')}"}

    pr = payload["pull_request"]
    pool = await get_pool()

    # delivery_id is GitHub's unique id per delivery attempt; it powers idempotency.
    newly_queued = await queue.enqueue(
        pool,
        delivery_id=x_github_delivery,
        repo_full_name=payload["repository"]["full_name"],
        installation_id=payload["installation"]["id"],
        pr_number=pr["number"],
        head_sha=pr["head"]["sha"],
    )

    # Either way we return 200: a duplicate delivery is a success from GitHub's view.
    return {"ok": True, "queued": newly_queued, "duplicate": not newly_queued}
