"""Read-only dashboard API consumed by the React frontend.

Kept thin: a few aggregate queries. No business logic here.
"""
from fastapi import APIRouter
from .db import get_pool

router = APIRouter(prefix="/api")


@router.get("/stats")
async def stats():
    """Headline numbers for the dashboard cards."""
    pool = await get_pool()
    row = await pool.fetchrow(
        """
        SELECT
            COUNT(*)                                             AS total_reviews,
            COALESCE(SUM(comments_posted), 0)                    AS total_comments,
            COALESCE(SUM(est_cost_usd), 0)                       AS total_cost,
            COALESCE(AVG(est_cost_usd), 0)                       AS avg_cost_per_review,
            COALESCE(SUM(cache_hits)::float
                     / NULLIF(SUM(llm_calls + cache_hits), 0), 0) AS cache_hit_rate
        FROM reviews
        """
    )
    # Acceptance rate across all posted comments (kept vs dismissed).
    acc = await pool.fetchrow(
        """
        SELECT
            COALESCE(SUM((outcome='accepted')::int)::float
                     / NULLIF(SUM((outcome<>'pending')::int), 0), 0) AS acceptance_rate,
            SUM((outcome='pending')::int) AS pending
        FROM comments
        """
    )
    return {**dict(row), **dict(acc)}


@router.get("/reviews")
async def reviews(limit: int = 50):
    """Recent review history for the table view."""
    pool = await get_pool()
    rows = await pool.fetch(
        """
        SELECT id, repo_full_name, pr_number, head_sha, files_reviewed,
               comments_posted, est_cost_usd, llm_calls, cache_hits, created_at
        FROM reviews ORDER BY created_at DESC LIMIT $1
        """,
        limit,
    )
    return [dict(r) for r in rows]


@router.get("/reviews/{review_id}/comments")
async def review_comments(review_id: int):
    pool = await get_pool()
    rows = await pool.fetch(
        """
        SELECT file_path, line, severity, confidence, body, outcome, github_comment_id
        FROM comments WHERE review_id=$1 ORDER BY file_path, line
        """,
        review_id,
    )
    return [dict(r) for r in rows]
