"""LangGraph node implementations. Each takes state, returns a partial state update.

Kept deliberately linear and readable — the point of this repo is that you can
trace exactly what the agent does to produce a comment.
"""
from app.config import settings
from .indexer import index_repo, retrieve_context
from .diff_utils import parse_file_patch, added_block
from . import llm

_SKIP_EXT = (".lock", ".min.js")

# ---- prompts -------------------------------------------------------------------

_ANALYZE_SYSTEM = (
    "You are a senior Python code reviewer. Review ONLY the added lines of a diff. "
    "Report real problems: bugs, security issues, resource leaks, missing error "
    "handling, incorrect logic. Do NOT comment on style, formatting, or nitpicks. "
    "If the code is fine, return an empty list. Return STRICT JSON only."
)

_ANALYZE_TEMPLATE = """File: {path}

Added lines (format is `LINE: code`):
{added}

Relevant existing code from the same repo (for context):
{context}

Return a JSON array. Each item:
{{"line": <int, one of the added line numbers>,
  "severity": "info"|"warning"|"error",
  "confidence": <float 0..1>,
  "body": "<concise explanation + suggested fix>"}}
"""

_CRITIQUE_SYSTEM = (
    "You are a strict reviewer of AI-generated review comments. For each comment, "
    "decide if it is correct, specific, and actionable given the code. Lower the "
    "confidence of vague, speculative, or likely-wrong comments. Return STRICT JSON."
)

_CRITIQUE_TEMPLATE = """Here are draft review comments as JSON:
{comments}

For EACH comment return an item:
{{"index": <int, position in the input array>,
  "keep": <bool>,
  "confidence": <float 0..1, your re-assessment>,
  "reason": "<one line>"}}
Return a JSON array only.
"""


# ---- nodes ---------------------------------------------------------------------

async def index_repo_node(state):
    n = await index_repo(
        state["pool"],
        installation_id=state["installation_id"],
        repo_full_name=state["repo_full_name"],
        head_sha=state["head_sha"],
    )
    return {"files_reviewed": 0}  # placeholder; fetch_diff sets real count (LangGraph needs a write)


async def fetch_diff_node(state):
    files = await state["gh"].get_pr_files(state["pr_number"])
    patches = []
    total = 0
    for f in files:
        path = f["filename"]
        if not path.endswith(".py") or path.endswith(_SKIP_EXT):
            continue  # v1: Python files only
        if f.get("status") == "removed":
            continue
        fp = parse_file_patch(path, f.get("patch"))
        if not fp.added:
            continue
        total += len(f.get("patch") or "")
        if total > settings.max_diff_bytes:
            break  # bound cost on huge PRs
        patches.append(fp)
    return {"file_patches": patches, "files_reviewed": len(patches)}


async def analyze_node(state):
    """Per-file: retrieve related code, then ask the LLM for issues on added lines."""
    pool = state["pool"]
    drafts, pt, ct, calls, hits = [], 0, 0, 0, 0

    for fp in state.get("file_patches", []):
        added = added_block(fp)
        # Retrieve context using the added code itself as the query.
        ctx_rows = await retrieve_context(
            pool, repo_full_name=state["repo_full_name"], query=added[:2000], k=5
        )
        context = "\n\n".join(
            f"# {c['file_path']}:{c['start_line']} ({c['symbol']})\n{c['content']}"
            for c in ctx_rows
        ) or "(no related code found)"

        prompt = _ANALYZE_TEMPLATE.format(path=fp.path, added=added, context=context)
        res = await llm.complete(pool, prompt, system=_ANALYZE_SYSTEM)
        pt += res.prompt_tokens; ct += res.completion_tokens
        calls += 0 if res.cached else 1
        hits += 1 if res.cached else 0

        try:
            items = llm.parse_json(res.text)
        except Exception:
            items = []
        valid_lines = {a.new_line for a in fp.added}
        for it in items if isinstance(items, list) else []:
            if it.get("line") in valid_lines and it.get("body"):
                drafts.append({
                    "file_path": fp.path,
                    "line": it["line"],
                    "severity": it.get("severity", "info"),
                    "confidence": float(it.get("confidence", 0.5)),
                    "body": it["body"],
                })

    return {"draft_comments": drafts, "prompt_tokens": pt,
            "completion_tokens": ct, "llm_calls": calls, "cache_hits": hits}


async def self_critique_node(state):
    """Second LLM pass: re-score drafts, drop the ones it can't stand behind."""
    drafts = state.get("draft_comments", [])
    if not drafts:
        return {"final_comments": []}

    pool = state["pool"]
    import json
    prompt = _CRITIQUE_TEMPLATE.format(comments=json.dumps(drafts, indent=2))
    res = await llm.complete(pool, prompt, system=_CRITIQUE_SYSTEM)

    verdicts = {}
    try:
        for v in llm.parse_json(res.text):
            verdicts[v["index"]] = v
    except Exception:
        verdicts = {}

    final = []
    for i, c in enumerate(drafts):
        v = verdicts.get(i)
        if v is not None:
            if not v.get("keep", True):
                continue
            c["confidence"] = float(v.get("confidence", c["confidence"]))
        # Confidence gate: noise control, not a correctness guarantee.
        if c["confidence"] >= settings.min_comment_confidence:
            final.append(c)

    return {
        "final_comments": final,
        "prompt_tokens": state.get("prompt_tokens", 0) + res.prompt_tokens,
        "completion_tokens": state.get("completion_tokens", 0) + res.completion_tokens,
        "llm_calls": state.get("llm_calls", 0) + (0 if res.cached else 1),
        "cache_hits": state.get("cache_hits", 0) + (1 if res.cached else 0),
    }


async def aggregate_node(state):
    """Nothing to compute here in v1 — the poster/persistence happens in run_worker
    after the graph returns. This node is a seam for future dedup/grouping logic."""
    return {"final_comments": state.get("final_comments", [])}
