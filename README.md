# AI Pull Request Review Agent

A GitHub App that reviews pull requests. When a PR opens on an installed repo, the
system runs a multi-node LangGraph pipeline over the diff — grounded in the repo's own
code via RAG — and posts inline review comments with severity levels. A React dashboard
tracks review history, comment acceptance rate, and cost per review.

Built to be **studied and rebuilt**: no clever abstractions, SQL kept visible, and a
comment at every non-obvious decision (queue locking, idempotency, chunking, caching).

---

## Architecture

```
GitHub PR event
      │  (webhook, must return 200 fast)
      ▼
┌─────────────────────┐        Postgres (jobs table)
│  FastAPI backend    │  enqueue  ┌───────────────────────────┐
│  /webhook  /api/*   │──────────▶│ SELECT ... FOR UPDATE      │
└─────────────────────┘           │   SKIP LOCKED  (the queue) │
      ▲  dashboard reads          └────────────┬──────────────┘
      │                                claim job │
      │                                          ▼
┌─────────────────────┐            ┌───────────────────────────┐
│  React dashboard    │            │  Worker process(es)        │
│  history/cost/accept│            │  LangGraph pipeline:       │
└─────────────────────┘            │   index_repo → fetch_diff  │
                                   │   → analyze(per file, RAG) │
   pgvector (code_chunks,          │   → self_critique          │
    reviews, comments,             │   → aggregate → post       │
    llm_cache)  ◀──────────────────┤                            │
                                   └───────────────────────────┘
```

**Why this shape**
- **One FastAPI service, one language.** The webhook receiver and dashboard API are both
  I/O-bound, so async FastAPI fits; keeping everything Python makes the system explainable
  and avoids a second runtime.
- **The heavy work runs in a separate worker process.** The webhook must return 200 in
  seconds (GitHub redelivers on timeout), so it only enqueues. Slow LLM work happens
  off the request path.
- **Postgres is the queue and the vector store.** `SELECT ... FOR UPDATE SKIP LOCKED`
  gives a durable, idempotent queue with no extra broker; pgvector holds code embeddings.
  One datastore to run and reason about.

## Tech stack

| Concern | Choice | Why |
|---|---|---|
| Backend / API | FastAPI (async) | I/O-bound work; single language |
| Queue | Postgres `SKIP LOCKED` | durable + idempotent, no extra infra |
| Pipeline | LangGraph | explicit multi-node graph, each node testable |
| LLM | Groq (Llama) | free tier; `tenacity` backoff for rate limits |
| Embeddings | fastembed `bge-small-en-v1.5` (384-d) | local, no API (Groq has none) |
| Vector store | pgvector (IVFFlat, cosine) | same DB as everything else |
| Chunking | tree-sitter, by function | semantically whole retrieval units |
| Cost control | sha256 LLM response cache | free, reproducible re-runs |
| Auth | GitHub App JWT → installation token | PyJWT + httpx |
| Frontend | React + Vite + plain CSS | thin dashboard |
| Infra | Docker Compose | one-command boot |

## Repo layout

```
backend/
  app/         FastAPI: config, db pool, github auth/client, webhook, queue, dashboard, embeddings
  worker/      run loop, LangGraph pipeline + nodes, tree-sitter chunking, indexer, Groq+cache, poster
db/init.sql    schema (jobs, code_chunks, reviews, comments, llm_cache)
frontend/      Vite React dashboard + nginx
eval/          collect_prs.py, benchmark.py, README (matching methodology)
docs/AWS_DEPLOY.md   EC2 + GitHub App registration + webhook setup
docker-compose.yml   pgvector + backend + worker + frontend
```

## Run locally

```bash
cp .env.example .env          # fill in GitHub App + Groq values
# put your GitHub App private key somewhere and point GITHUB_PRIVATE_KEY_PATH at it
docker compose up --build     # db + backend(:8000) + worker + dashboard(:5173)
```

To develop the pipeline without a live PR, call `worker.pipeline.run_review(...)` from a
script, or run the eval harness against collected PRs.

Scale workers: `docker compose up --scale worker=3` — safe because of `SKIP LOCKED`.

## Data model (one file: `db/init.sql`)

- **jobs** — the queue. `UNIQUE(delivery_id)` gives idempotency; `status/attempts/locked_at`
  drive retry and stale-job recovery.
- **code_chunks** — per-function chunks + `vector(384)` embedding, IVFFlat cosine index.
- **reviews** — one row per pass, with token/cost/cache accounting.
- **comments** — each posted comment + `outcome` (accepted/dismissed) for acceptance rate.
- **llm_cache** — `sha256(model+prompt) → response`; the cost-control lever.

## Evaluation

`eval/` runs the agent on ~50 real merged PRs and computes precision/recall vs. human
inline review comments. **The matching methodology is documented in `eval/README.md`** —
read it, because the number is only as good as that definition. Re-runs are free and
deterministic thanks to the LLM cache.

## Scope (v1)

- Python repos only (tree-sitter grammar). One review pass per PR event.
- Not a hallucination *guarantee* — the self-critique node reduces noise, it does not
  prove correctness (see below).

## Interview Q&A (answer these from the code before your rebuild)

**pgvector vs Pinecone?** We already run Postgres, so pgvector adds zero infra, keeps
code chunks transactionally close to reviews/jobs, and is plenty for portfolio-scale
corpora. Pinecone/managed vector DBs earn their keep at large scale or when you need
their ops features — not here. Trade-off: pgvector IVFFlat needs index tuning (`lists`)
and rebuilds; a dedicated store handles that for you.

**Duplicate webhook deliveries?** GitHub retries and can deliver the same event twice.
`enqueue()` does `INSERT ... ON CONFLICT (delivery_id) DO NOTHING`, so a duplicate is a
no-op and we return 200. `delivery_id` = `X-GitHub-Delivery`. (See `app/queue.py`,
`app/webhook.py`.)

**Hallucinated comments?** Two layers: RAG grounds analysis in real repo code, and a
`self_critique` node re-scores each draft and drops low-confidence ones. **Be honest:**
LLM confidence is not calibrated and a model judging itself is not a correctness proof —
this reduces *noise/volume*, it does not *eliminate* hallucination. The real defenses are
the confidence gate (`MIN_COMMENT_CONFIDENCE`) plus the acceptance-rate metric that tells
you empirically how often humans keep the comments.

**Bottleneck at 100 concurrent PRs?** Architecturally the bottleneck is worker throughput,
and `SKIP LOCKED` lets you add workers horizontally (`--scale worker=N`) with no coordination.
The webhook path stays fast because it only inserts a row. **The real ceiling is the Groq
rate limit**, not the queue: 100 PRs × multiple graph nodes = many LLM calls, so you'd hit
429s first. Mitigations already in place: `tenacity` exponential backoff and the response
cache; next steps would be a token-bucket limiter and batching per-file analysis.

## Deploy

See `docs/AWS_DEPLOY.md` for EC2 setup, GitHub App registration, and webhook wiring.
Note: a live public deployment is optional — a recorded demo + the benchmark numbers carry
most of the signal for a portfolio, without a 24/7 server bill.
