"""The review pipeline as a LangGraph graph.

Why a graph and not one big prompt? Each node has a single job, is independently
testable, and the control flow is explicit:

    index_repo -> fetch_diff -> [per file: retrieve_context -> analyze_file]
              -> self_critique -> aggregate

The two "quality" nodes are the interesting ones:
  - retrieve_context grounds analysis in the actual surrounding code (RAG over the
    indexed repo), so the model reasons about real callers/definitions, not guesses.
  - self_critique re-scores each drafted comment and drops low-confidence ones.
    IMPORTANT (and say this in interviews): this reduces NOISE, it does not *prove*
    a comment is correct. LLM confidence is not calibrated. It's a filter, not a proof.

State is a plain TypedDict passed between nodes.
"""
from typing import TypedDict
import asyncpg

from langgraph.graph import StateGraph, END

from app.config import settings
from app.github_client import GitHubClient
from . import nodes


class ReviewState(TypedDict, total=False):
    # inputs
    pool: asyncpg.Pool
    gh: GitHubClient
    installation_id: int
    repo_full_name: str
    pr_number: int
    head_sha: str
    # working data
    file_patches: list          # list[FilePatch]
    draft_comments: list        # list[dict] before critique
    final_comments: list        # list[dict] after critique + confidence filter
    # accounting
    prompt_tokens: int
    completion_tokens: int
    llm_calls: int
    cache_hits: int
    files_reviewed: int


def build_graph():
    g = StateGraph(ReviewState)
    g.add_node("index_repo", nodes.index_repo_node)
    g.add_node("fetch_diff", nodes.fetch_diff_node)
    g.add_node("analyze", nodes.analyze_node)         # loops over files internally
    g.add_node("self_critique", nodes.self_critique_node)
    g.add_node("aggregate", nodes.aggregate_node)

    g.set_entry_point("index_repo")
    g.add_edge("index_repo", "fetch_diff")
    g.add_edge("fetch_diff", "analyze")
    g.add_edge("analyze", "self_critique")
    g.add_edge("self_critique", "aggregate")
    g.add_edge("aggregate", END)
    return g.compile()


_graph = build_graph()


async def run_review(pool: asyncpg.Pool, *, installation_id: int, repo_full_name: str,
                     pr_number: int, head_sha: str) -> ReviewState:
    gh = GitHubClient(installation_id, repo_full_name)
    initial: ReviewState = {
        "pool": pool, "gh": gh,
        "installation_id": installation_id, "repo_full_name": repo_full_name,
        "pr_number": pr_number, "head_sha": head_sha,
        "draft_comments": [], "final_comments": [],
        "prompt_tokens": 0, "completion_tokens": 0,
        "llm_calls": 0, "cache_hits": 0, "files_reviewed": 0,
    }
    return await _graph.ainvoke(initial)
