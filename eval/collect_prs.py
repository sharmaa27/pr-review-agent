"""Collect a labelled benchmark set: merged PRs that received HUMAN inline review
comments, from real open-source Python repos.

Output: eval/dataset.jsonl, one PR per line:
  {repo, pr_number, head_sha, human_comments: [{path, line, body}]}

We only keep PRs that have >=1 human inline review comment on a .py file, because
those are the PRs where "did the agent find what a human found?" is answerable.

Usage:
  GITHUB_TOKEN=ghp_xxx python collect_prs.py --repos psf/requests pallets/flask --per-repo 15
"""
import argparse
import json
import os
import time
import httpx

API = "https://api.github.com"


def _headers():
    tok = os.environ["GITHUB_TOKEN"]  # a plain PAT is fine for read-only collection
    return {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"}


def _get(client, url, **params):
    # Simple rate-limit-aware GET.
    while True:
        r = client.get(url, headers=_headers(), params=params)
        if r.status_code == 403 and "rate limit" in r.text.lower():
            reset = int(r.headers.get("X-RateLimit-Reset", time.time() + 60))
            time.sleep(max(5, reset - time.time()) + 1)
            continue
        r.raise_for_status()
        return r


def collect_repo(client, repo, per_repo):
    out = []
    page = 1
    while len(out) < per_repo:
        prs = _get(client, f"{API}/repos/{repo}/pulls",
                   state="closed", per_page=30, page=page).json()
        if not prs:
            break
        page += 1
        for pr in prs:
            if not pr.get("merged_at"):
                continue
            num = pr["number"]
            # Inline review comments (the diff comments), not issue-level comments.
            rcs = _get(client, f"{API}/repos/{repo}/pulls/{num}/comments", per_page=100).json()
            human = [
                {"path": c["path"], "line": c.get("line") or c.get("original_line"),
                 "body": c["body"]}
                for c in rcs
                if not c["user"]["login"].endswith("[bot]")   # exclude other bots
                and (c["path"] or "").endswith(".py")
                and (c.get("line") or c.get("original_line"))
            ]
            if not human:
                continue
            out.append({
                "repo": repo, "pr_number": num,
                "head_sha": pr["head"]["sha"], "human_comments": human,
            })
            if len(out) >= per_repo:
                break
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repos", nargs="+", required=True)
    ap.add_argument("--per-repo", type=int, default=15)
    ap.add_argument("--out", default="dataset.jsonl")
    args = ap.parse_args()

    with httpx.Client(timeout=30) as client, open(args.out, "w") as f:
        for repo in args.repos:
            rows = collect_repo(client, repo, args.per_repo)
            for row in rows:
                f.write(json.dumps(row) + "\n")
            print(f"{repo}: {len(rows)} PRs")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
