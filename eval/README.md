# Evaluation

This is the part of the project you will get grilled on in interviews, so it is
built to be *defensible*, not to produce an impressive-looking number.

## What it measures

"When the agent reviews a PR, how much does it overlap with what a human reviewer
flagged on the same PR?" — expressed as precision, recall, and F1.

## The dataset

`collect_prs.py` pulls **merged** PRs from real open-source Python repos that received
**at least one human inline review comment on a `.py` file**. Each record:

```json
{"repo": "psf/requests", "pr_number": 1234, "head_sha": "abc...",
 "human_comments": [{"path": "requests/models.py", "line": 88, "body": "..."}]}
```

Target ~50 PRs across a few repos so no single project's review style dominates.

## The matching definition (this is the whole game)

A human comment `H` matches an agent comment `A` iff **all three** hold:

1. same file,
2. `|H.line − A.line| ≤ 3` (a human and the agent may anchor the same issue a few
   lines apart),
3. cosine similarity of `embed(H.body)` and `embed(A.body)` `≥ 0.55`, using the
   **same** bge-small embeddings the agent itself uses.

Matching is **1:1 and greedy by descending similarity** — one human comment can be
consumed by at most one agent comment. Then:

- `precision = matched_agent / total_agent`
- `recall = matched_human / total_human`

Every threshold is a CLI-visible constant (`LINE_TOL`, `SIM_THRESHOLD`) and is written
into `results.json`. Change them and the number changes — that transparency is the point.

## Limits you must state out loud (do not hide these)

- **Human comments are not ground truth for "all real defects."** Humans miss bugs and
  also comment on non-defects (questions, praise, nits). So `recall` = "overlap with
  what this reviewer happened to flag," **not** "fraction of true bugs found."
- **Semantic matching at a threshold is fuzzy.** `results.json` stores up to 10 example
  matched pairs so a reader can judge whether 0.55 is calibrated. Look at them.
- **Agent-only comments are not automatically wrong.** A comment the human didn't make
  may be a real find the human missed. The report counts these against precision, so the
  precision number is a *lower bound* on usefulness. Say that.

## Running it

```bash
# 1. collect (needs a plain GitHub PAT, read-only)
GITHUB_TOKEN=ghp_xxx python collect_prs.py --repos psf/requests pallets/click --per-repo 25

# 2. benchmark (needs the full worker env: DATABASE_URL, GROQ_API_KEY, GitHub App creds)
python benchmark.py --dataset dataset.jsonl --out results.json
```

The LLM cache (`llm_cache` table) makes re-runs free and deterministic — the second run
of the same dataset costs $0 and returns identical comments, so your reported number is
reproducible.

## What to put on the resume

Not just "F1 = 0.4". Instead:

> Benchmarked the agent on N=50 merged open-source Python PRs; measured precision/recall
> against human inline review comments using a fixed line-tolerance + embedding-similarity
> matching rule (thresholds reported). Achieved P=__, R=__, F1=__ at $__ per review.
> Documented that recall reflects overlap with human reviewers, not exhaustive bug detection.

That last sentence is what separates you from a candidate who quotes a number they can't defend.
