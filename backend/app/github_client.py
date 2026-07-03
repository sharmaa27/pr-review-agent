"""Thin GitHub REST wrapper used by the worker. All calls use an installation token."""
import httpx
from .github_auth import get_installation_token

_GITHUB_API = "https://api.github.com"


class GitHubClient:
    def __init__(self, installation_id: int, repo_full_name: str):
        self.installation_id = installation_id
        self.repo = repo_full_name

    async def _headers(self, accept: str = "application/vnd.github+json") -> dict:
        token = await get_installation_token(self.installation_id)
        return {"Authorization": f"Bearer {token}", "Accept": accept}

    async def get_pr_diff(self, pr_number: int) -> str:
        """Unified diff for the PR (the 'diff' media type returns raw patch text)."""
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.get(
                f"{_GITHUB_API}/repos/{self.repo}/pulls/{pr_number}",
                headers=await self._headers("application/vnd.github.v3.diff"),
            )
            r.raise_for_status()
            return r.text

    async def get_pr_files(self, pr_number: int) -> list[dict]:
        """Per-file metadata incl. the 'patch' hunks and file 'sha'/'status'."""
        files, page = [], 1
        async with httpx.AsyncClient(timeout=30) as c:
            while True:
                r = await c.get(
                    f"{_GITHUB_API}/repos/{self.repo}/pulls/{pr_number}/files",
                    headers=await self._headers(),
                    params={"per_page": 100, "page": page},
                )
                r.raise_for_status()
                batch = r.json()
                files.extend(batch)
                if len(batch) < 100:
                    break
                page += 1
        return files

    async def post_review(self, pr_number: int, commit_id: str, comments: list[dict]) -> dict:
        """Post a single review with many inline comments in one API call.

        Each comment: {path, line, side, body}. Posting as one 'review' (event=COMMENT)
        is atomic and rate-friendly vs. one request per comment.
        """
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(
                f"{_GITHUB_API}/repos/{self.repo}/pulls/{pr_number}/reviews",
                headers=await self._headers(),
                json={"commit_id": commit_id, "event": "COMMENT", "comments": comments},
            )
            r.raise_for_status()
            return r.json()
