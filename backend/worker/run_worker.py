"""Worker process: the consumer side of the queue.

Loop: reclaim stale jobs -> claim one job (SKIP LOCKED) -> run the LangGraph review
-> post comments -> persist review+comments -> mark done. On error, mark_failed
(which requeues up to max_attempts, then dead-letters).

Run N of these for throughput: `docker compose up --scale worker=3`. Because
claim_next_job uses FOR UPDATE SKIP LOCKED, they never collide.

The webhook already returned 200 long ago; everything slow happens here, off the
request path.
"""
import asyncio
import logging

from app.db import get_pool, close_pool
from app import queue
from app.config import settings
from .pipeline import run_review
from .github_review import post_and_persist

logging.basicConfig(level=logging.INFO, format="%(asctime)s worker %(levelname)s %(message)s")
log = logging.getLogger(__name__)

POLL_INTERVAL = 2.0  # seconds between polls when queue is empty


async def process_job(pool, job) -> None:
    log.info("claimed job %s repo=%s pr=%s attempt=%s",
             job["id"], job["repo_full_name"], job["pr_number"], job["attempts"])
    state = await run_review(
        pool,
        installation_id=job["installation_id"],
        repo_full_name=job["repo_full_name"],
        pr_number=job["pr_number"],
        head_sha=job["head_sha"],
    )
    await post_and_persist(pool, job, state)
    await queue.mark_done(pool, job["id"])
    log.info("done job %s comments=%s", job["id"], len(state.get("final_comments", [])))


async def main() -> None:
    pool = await get_pool()
    log.info("worker started")
    try:
        while True:
            # Housekeeping: recover jobs abandoned by crashed workers.
            reclaimed = await queue.reclaim_stale_jobs(pool)
            if reclaimed:
                log.info("reclaimed %s stale jobs", reclaimed)

            job = await queue.claim_next_job(pool)
            if job is None:
                await asyncio.sleep(POLL_INTERVAL)
                continue
            try:
                await process_job(pool, job)
            except Exception as e:                       # noqa: BLE001
                log.exception("job %s failed", job["id"])
                await queue.mark_failed(pool, job["id"], repr(e))
    finally:
        await close_pool()


if __name__ == "__main__":
    asyncio.run(main())
