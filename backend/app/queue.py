"""Postgres-backed job queue. The core interview talking point of this project.

Why Postgres instead of Redis/RabbitMQ/SQS?
  - We already run Postgres for pgvector. Adding a broker means another service to
    deploy, monitor, and explain. For this workload (low throughput, needs
    durability + idempotency + transactional coupling with the reviews table),
    `SELECT ... FOR UPDATE SKIP LOCKED` is the boring correct choice.

The two properties that matter:
  - Idempotency: enqueue() relies on the UNIQUE(delivery_id) constraint, so a
    duplicated webhook delivery cannot create a second job.
  - Safe concurrent claim: dequeue() uses FOR UPDATE SKIP LOCKED so N workers can
    poll simultaneously and each grabs a *different* row, never the same one.
"""
import asyncpg


async def enqueue(pool: asyncpg.Pool, *, delivery_id: str, repo_full_name: str,
                  installation_id: int, pr_number: int, head_sha: str) -> bool:
    """Insert a job. Returns True if newly queued, False if it was a duplicate delivery.

    ON CONFLICT DO NOTHING makes this idempotent: GitHub retries deliveries and may
    send the same X-GitHub-Delivery more than once; we must not review twice.
    """
    row = await pool.fetchrow(
        """
        INSERT INTO jobs (delivery_id, repo_full_name, installation_id, pr_number, head_sha)
        VALUES ($1, $2, $3, $4, $5)
        ON CONFLICT (delivery_id) DO NOTHING
        RETURNING id
        """,
        delivery_id, repo_full_name, installation_id, pr_number, head_sha,
    )
    return row is not None


async def claim_next_job(pool: asyncpg.Pool) -> asyncpg.Record | None:
    """Atomically claim the oldest queued job.

    The UPDATE ... FROM (SELECT ... FOR UPDATE SKIP LOCKED LIMIT 1) pattern:
      - locks exactly one queued row,
      - SKIP LOCKED tells other workers to ignore already-locked rows instead of
        blocking, so workers never serialize behind each other,
      - flips it to 'running' in the same statement so it won't be re-claimed.
    """
    return await pool.fetchrow(
        """
        UPDATE jobs
        SET status = 'running', attempts = attempts + 1,
            locked_at = now(), updated_at = now()
        WHERE id = (
            SELECT id FROM jobs
            WHERE status = 'queued'
            ORDER BY created_at
            FOR UPDATE SKIP LOCKED
            LIMIT 1
        )
        RETURNING id, delivery_id, repo_full_name, installation_id, pr_number, head_sha, attempts
        """
    )


async def mark_done(pool: asyncpg.Pool, job_id: int) -> None:
    await pool.execute(
        "UPDATE jobs SET status='done', updated_at=now() WHERE id=$1", job_id
    )


async def mark_failed(pool: asyncpg.Pool, job_id: int, error: str, max_attempts: int = 3) -> None:
    """Fail a job. If it still has attempts left, put it back to 'queued' for retry;
    otherwise leave it 'failed' (a dead-letter you can inspect in the jobs table)."""
    await pool.execute(
        """
        UPDATE jobs
        SET status = CASE WHEN attempts >= $3 THEN 'failed' ELSE 'queued' END,
            last_error = $2, locked_at = NULL, updated_at = now()
        WHERE id = $1
        """,
        job_id, error[:2000], max_attempts,
    )


async def reclaim_stale_jobs(pool: asyncpg.Pool, stale_seconds: int = 600) -> int:
    """Recover jobs from crashed workers: 'running' rows locked longer than
    stale_seconds go back to 'queued'. Run this periodically in the worker loop."""
    result = await pool.execute(
        """
        UPDATE jobs SET status='queued', locked_at=NULL, updated_at=now()
        WHERE status='running' AND locked_at < now() - ($1 || ' seconds')::interval
        """,
        str(stale_seconds),
    )
    return int(result.split()[-1])  # "UPDATE N"
