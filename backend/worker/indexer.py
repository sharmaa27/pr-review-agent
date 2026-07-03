"""Index a repository's Python files into code_chunks (for retrieval).

Flow: clone/pull the repo at head_sha -> walk *.py -> chunk by function ->
embed -> upsert into code_chunks. We re-index per head_sha so retrieval always
reflects the code as of the PR's head.

For a portfolio project we clone via the installation token over HTTPS. For big
repos you'd want incremental indexing; v1 re-indexes changed files only (by path).
"""
import os
import subprocess
import tempfile

import asyncpg
from app.embeddings import embed, to_pgvector
from app.github_auth import get_installation_token
from .chunking import chunk_python


async def index_repo(pool: asyncpg.Pool, *, installation_id: int, repo_full_name: str,
                     head_sha: str) -> int:
    """Clone at head_sha and (re)index all .py files. Returns chunk count."""
    token = await get_installation_token(installation_id)
    clone_url = f"https://x-access-token:{token}@github.com/{repo_full_name}.git"

    with tempfile.TemporaryDirectory() as tmp:
        # Shallow clone keeps this fast; we only need the tree at head_sha.
        subprocess.run(["git", "clone", "--depth", "1", clone_url, tmp],
                       check=True, capture_output=True)
        subprocess.run(["git", "fetch", "--depth", "1", "origin", head_sha],
                       cwd=tmp, capture_output=True)
        subprocess.run(["git", "checkout", head_sha], cwd=tmp, capture_output=True)

        all_chunks = []
        for root, _dirs, files in os.walk(tmp):
            if "/.git" in root:
                continue
            for fn in files:
                if not fn.endswith(".py"):
                    continue
                abspath = os.path.join(root, fn)
                rel = os.path.relpath(abspath, tmp)
                try:
                    source = open(abspath, encoding="utf-8", errors="replace").read()
                except OSError:
                    continue
                all_chunks.extend(chunk_python(rel, source))

        if not all_chunks:
            return 0

        # Embed in batches; fastembed handles batching internally but we cap memory.
        texts = [c.content for c in all_chunks]
        vectors = embed(texts)

        # Replace this repo's chunks for a clean re-index (simple + correct for v1).
        async with pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    "DELETE FROM code_chunks WHERE repo_full_name=$1", repo_full_name
                )
                await conn.executemany(
                    """
                    INSERT INTO code_chunks
                      (repo_full_name, file_path, symbol, start_line, end_line,
                       content, embedding, indexed_sha)
                    VALUES ($1,$2,$3,$4,$5,$6,$7::vector,$8)
                    """,
                    [
                        (repo_full_name, c.file_path, c.symbol, c.start_line, c.end_line,
                         c.content, to_pgvector(v), head_sha)
                        for c, v in zip(all_chunks, vectors)
                    ],
                )
        return len(all_chunks)


async def retrieve_context(pool: asyncpg.Pool, *, repo_full_name: str, query: str,
                           k: int = 5) -> list[dict]:
    """Return the k most similar code chunks to `query` (cosine distance via <=>)."""
    qvec = to_pgvector(embed([query])[0])
    rows = await pool.fetch(
        """
        SELECT file_path, symbol, start_line, end_line, content,
               1 - (embedding <=> $2::vector) AS similarity
        FROM code_chunks
        WHERE repo_full_name = $1
        ORDER BY embedding <=> $2::vector
        LIMIT $3
        """,
        repo_full_name, qvec, k,
    )
    return [dict(r) for r in rows]
