-- Runs once on first DB boot (docker-entrypoint-initdb.d).
-- Single source of truth for the schema. Deliberately explicit, not ORM-migrated,
-- so you can read the whole data model in one file.

CREATE EXTENSION IF NOT EXISTS vector;

-- ---------------------------------------------------------------------------
-- jobs: the Postgres-backed work queue.
-- The webhook receiver INSERTs a row; workers claim rows with FOR UPDATE SKIP LOCKED.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS jobs (
    id              BIGSERIAL PRIMARY KEY,
    -- GitHub's unique delivery id (X-GitHub-Delivery). UNIQUE => idempotency:
    -- a duplicate webhook delivery hits this constraint and is ignored.
    delivery_id     TEXT UNIQUE NOT NULL,
    repo_full_name  TEXT NOT NULL,        -- "owner/repo"
    installation_id BIGINT NOT NULL,
    pr_number       INTEGER NOT NULL,
    head_sha        TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'queued',  -- queued | running | done | failed
    attempts        INTEGER NOT NULL DEFAULT 0,
    last_error      TEXT,
    -- Set when a worker claims the job; lets us reclaim jobs from crashed workers.
    locked_at       TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Partial index: the dequeue query only ever scans 'queued' rows.
CREATE INDEX IF NOT EXISTS idx_jobs_queued ON jobs (created_at) WHERE status = 'queued';

-- ---------------------------------------------------------------------------
-- code_chunks: per-function chunks of an indexed repo + their embeddings.
-- Chunked by function via tree-sitter (Python only in v1).
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS code_chunks (
    id             BIGSERIAL PRIMARY KEY,
    repo_full_name TEXT NOT NULL,
    file_path      TEXT NOT NULL,
    symbol         TEXT,                  -- function/method name
    start_line     INTEGER NOT NULL,
    end_line       INTEGER NOT NULL,
    content        TEXT NOT NULL,
    embedding      vector(384) NOT NULL,  -- must match EMBED_DIM (bge-small = 384)
    indexed_sha    TEXT NOT NULL,         -- commit the chunk was indexed from
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- IVFFlat ANN index for cosine similarity. Build AFTER you have some rows for good centroids.
-- cosine distance operator is <=>.
CREATE INDEX IF NOT EXISTS idx_chunks_embedding
    ON code_chunks USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);
CREATE INDEX IF NOT EXISTS idx_chunks_repo ON code_chunks (repo_full_name);

-- ---------------------------------------------------------------------------
-- reviews: one row per completed review pass on a PR.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS reviews (
    id             BIGSERIAL PRIMARY KEY,
    job_id         BIGINT REFERENCES jobs(id),
    repo_full_name TEXT NOT NULL,
    pr_number      INTEGER NOT NULL,
    head_sha       TEXT NOT NULL,
    files_reviewed INTEGER NOT NULL DEFAULT 0,
    comments_posted INTEGER NOT NULL DEFAULT 0,
    -- Cost accounting for the "cost per review" dashboard metric.
    prompt_tokens  INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    est_cost_usd   NUMERIC(10,6) NOT NULL DEFAULT 0,
    llm_calls      INTEGER NOT NULL DEFAULT 0,
    cache_hits     INTEGER NOT NULL DEFAULT 0,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- comments: individual inline comments the agent posted.
-- github_comment_id lets us later poll whether a human resolved/kept it => acceptance rate.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS comments (
    id             BIGSERIAL PRIMARY KEY,
    review_id      BIGINT REFERENCES reviews(id),
    file_path      TEXT NOT NULL,
    line           INTEGER,
    severity       TEXT NOT NULL,         -- info | warning | error
    confidence     REAL NOT NULL,
    body           TEXT NOT NULL,
    github_comment_id BIGINT,             -- null if posting failed / dry-run
    -- Acceptance signal, refreshed by the dashboard: was the comment kept, or dismissed/deleted?
    outcome        TEXT NOT NULL DEFAULT 'pending', -- pending | accepted | dismissed
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_comments_review ON comments (review_id);

-- ---------------------------------------------------------------------------
-- llm_cache: content-addressed cache of LLM responses.
-- Key = sha256(model + prompt). Identical analysis inputs never pay twice.
-- This is the main cost-control lever (and survives across benchmark re-runs).
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS llm_cache (
    prompt_hash    TEXT PRIMARY KEY,
    model          TEXT NOT NULL,
    response       TEXT NOT NULL,
    prompt_tokens  INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
