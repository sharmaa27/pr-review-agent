"""Benchmark: run the agent on the collected PRs and compute precision/recall
against the human review comments.

READ eval/README.md FIRST — the matching methodology IS the result. A precision/recall
number is meaningless unless "what counts as a match" is defined and defensible. This
script implements exactly one definition and is explicit about its limits.

--- Matching definition (v1) ---
A human comment H and an agent comment A "match" iff:
  1. same file, AND
  2. |H.line - A.line| <= LINE_TOL   (default 3; reviewers/agents anchor slightly
     differently on the same issue), AND
  3. topical similarity(H.body, A.body) >= SIM_THRESHOLD, measured by cosine of the
     SAME bge-small embeddings the agent uses.
Matching is 1:1 and greedy by descending similarity (a human comment is consumed once).

Then:
  precision = matched_agent_comments / total_agent_comments
  recall    = matched_human_comments / total_human_comments

--- Honest limits (put these in your README and say them in interviews) ---
  * Human review comments are NOT ground truth for "all real defects". Humans miss
    things and comment on non-defects (questions, praise, style). So recall here means
    "overlap with what this human happened to flag", not "fraction of true bugs found".
  * Semantic match at a threshold is fuzzy; report the threshold and a couple of
    example matches so a reader can judge calibration.
  * Report per-severity and also agent-only comments (potential true positives the
    human didn't make) separately — don't bury them as "false positives".

Usage:
  python benchmark.py --dataset dataset.jsonl --out results.json
Requires the same env as the worker (DATABASE_URL, GROQ_API_KEY, GITHUB_* for the App).
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

# Import the worker's own pipeline so we benchmark the REAL system, not a copy.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.db import get_pool, close_pool            # noqa: E402
from app.embeddings import embed                    # noqa: E402
from worker.pipeline import run_review              # noqa: E402
from worker.github_review import est_cost           # noqa: E402  (re-exported)

LINE_TOL = 3
SIM_THRESHOLD = 0.55


def _cos(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    return dot / (na * nb + 1e-9)


def match(human, agent):
    """Greedy 1:1 matching. Returns (matched_pairs, matched_human_idx, matched_agent_idx)."""
    if not human or not agent:
        return [], set(), set()

    # Embed once per side.
    h_vecs = embed([h["body"] for h in human])
    a_vecs = embed([a["body"] for a in agent])

    candidates = []
    for hi, h in enumerate(human):
        for ai, a in enumerate(agent):
            if h["path"] != a["file_path"]:
                continue
            if abs((h["line"] or -999) - (a["line"] or 999)) > LINE_TOL:
                continue
            sim = _cos(h_vecs[hi], a_vecs[ai])
            if sim >= SIM_THRESHOLD:
                candidates.append((sim, hi, ai))

    candidates.sort(reverse=True)
    used_h, used_a, pairs = set(), set(), []
    for sim, hi, ai in candidates:
        if hi in used_h or ai in used_a:
            continue
        used_h.add(hi); used_a.add(ai)
        pairs.append({"sim": round(sim, 3),
                      "human": human[hi], "agent": agent[ai]})
    return pairs, used_h, used_a


async def run_one(pool, row):
    """Run the real pipeline on one PR (dry-run: we don't post to GitHub in eval)."""
    state = await run_review(
        pool,
        installation_id=row.get("installation_id", 0),  # eval uses a token via App install
        repo_full_name=row["repo"],
        pr_number=row["pr_number"],
        head_sha=row["head_sha"],
    )
    agent = [
        {"file_path": c["file_path"], "line": c["line"], "body": c["body"],
         "severity": c["severity"]}
        for c in state.get("final_comments", [])
    ]
    return agent, state


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default="dataset.jsonl")
    ap.add_argument("--out", default="results.json")
    args = ap.parse_args()

    rows = [json.loads(l) for l in open(args.dataset) if l.strip()]
    pool = await get_pool()

    tot_h = tot_a = tot_match_h = tot_match_a = 0
    total_cost = 0.0
    examples = []
    per_pr = []

    try:
        for i, row in enumerate(rows, 1):
            try:
                agent, state = await run_one(pool, row)
            except Exception as e:  # keep going; a few PRs will fail to index/clone
                print(f"[{i}/{len(rows)}] {row['repo']}#{row['pr_number']} ERROR {e}")
                continue

            human = row["human_comments"]
            pairs, mh, ma = match(human, agent)
            tot_h += len(human); tot_a += len(agent)
            tot_match_h += len(mh); tot_match_a += len(ma)
            total_cost += float(est_cost(state.get("prompt_tokens", 0),
                                         state.get("completion_tokens", 0)))
            per_pr.append({"repo": row["repo"], "pr": row["pr_number"],
                           "human": len(human), "agent": len(agent),
                           "matched": len(pairs)})
            examples.extend(pairs[:1])  # keep one example match per PR for the README
            print(f"[{i}/{len(rows)}] {row['repo']}#{row['pr_number']} "
                  f"human={len(human)} agent={len(agent)} matched={len(pairs)}")
    finally:
        await close_pool()

    precision = tot_match_a / tot_a if tot_a else 0.0
    recall = tot_match_h / tot_h if tot_h else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0

    result = {
        "config": {"line_tolerance": LINE_TOL, "sim_threshold": SIM_THRESHOLD},
        "totals": {"prs": len(per_pr), "human_comments": tot_h,
                   "agent_comments": tot_a,
                   "matched_human": tot_match_h, "matched_agent": tot_match_a},
        "metrics": {"precision": round(precision, 3),
                    "recall": round(recall, 3), "f1": round(f1, 3)},
        "total_est_cost_usd": round(total_cost, 4),
        "example_matches": examples[:10],
        "per_pr": per_pr,
    }
    json.dump(result, open(args.out, "w"), indent=2)
    print("\n=== RESULT ===")
    print(json.dumps(result["metrics"], indent=2))
    print(f"precision measured over {tot_a} agent comments, "
          f"recall over {tot_h} human comments, {len(per_pr)} PRs")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    asyncio.run(main())
