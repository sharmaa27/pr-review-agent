"""Post the final comments to the PR and persist the review + comments to Postgres.

Persistence happens even if posting is a dry-run (github_comment_id left null), so
the dashboard and the eval always have the full record of what the agent decided.
"""
import logging
from app import queue
from .llm import est_cost

log = logging.getLogger(__name__)

_SEVERITY_EMOJI = {"error": "🔴", "warning": "🟡", "info": "🔵"}


def _format_body(c: dict) -> str:
    tag = _SEVERITY_EMOJI.get(c["severity"], "🔵")
    return f"{tag} **{c['severity'].upper()}** (confidence {c['confidence']:.2f})\n\n{c['body']}"


async def post_and_persist(pool, job, state) -> None:
    comments = state.get("final_comments", [])

    # 1) Persist the review row (always), with cost accounting.
    est = est_cost(state.get("prompt_tokens", 0), state.get("completion_tokens", 0))
    review_id = await pool.fetchval(
        """
        INSERT INTO reviews
          (job_id, repo_full_name, pr_number, head_sha, files_reviewed,
           comments_posted, prompt_tokens, completion_tokens, est_cost_usd,
           llm_calls, cache_hits)
        VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11) RETURNING id
        """,
        job["id"], job["repo_full_name"], job["pr_number"], job["head_sha"],
        state.get("files_reviewed", 0), len(comments),
        state.get("prompt_tokens", 0), state.get("completion_tokens", 0), est,
        state.get("llm_calls", 0), state.get("cache_hits", 0),
    )

    # 2) Post to GitHub as a single review (one API call, rate-friendly).
    gh_comment_ids = {}
    if comments:
        api_comments = [
            {"path": c["file_path"], "line": c["line"], "side": "RIGHT",
             "body": _format_body(c)}
            for c in comments
        ]
        try:
            result = await state["gh"].post_review(job["pr_number"], job["head_sha"], api_comments)
            # Map returned comment ids back by (path, line) for outcome tracking.
            for rc in result.get("comments", []) if isinstance(result, dict) else []:
                gh_comment_ids[(rc.get("path"), rc.get("line"))] = rc.get("id")
        except Exception:
            log.exception("posting review failed for job %s (persisting anyway)", job["id"])

    # 3) Persist each comment row.
    for c in comments:
        await pool.execute(
            """
            INSERT INTO comments
              (review_id, file_path, line, severity, confidence, body, github_comment_id)
            VALUES ($1,$2,$3,$4,$5,$6,$7)
            """,
            review_id, c["file_path"], c["line"], c["severity"],
            c["confidence"], c["body"], gh_comment_ids.get((c["file_path"], c["line"])),
        )
