"""GitHub App authentication: JWT -> installation access token.

Why two steps?
  1. A GitHub App proves *who it is* with a short-lived JWT signed by the App's
     private key (RS256). The JWT is NOT enough to touch a repo.
  2. To act on a specific installation (an org/user that installed the App), the
     App exchanges that JWT for an *installation access token* (valid ~1h),
     scoped to just that installation's repos.

We cache installation tokens in-process until shortly before expiry so we don't
mint a new one on every webhook.
"""
import time
import httpx
import jwt  # PyJWT
from .config import settings

_GITHUB_API = "https://api.github.com"

# installation_id -> (token, expires_at_epoch)
_token_cache: dict[int, tuple[str, float]] = {}


def _app_jwt() -> str:
    """Signed JWT identifying the App itself. Valid 10 min; we use 9 for clock skew."""
    now = int(time.time())
    payload = {
        "iat": now - 60,          # backdate 60s to tolerate clock skew
        "exp": now + 9 * 60,
        "iss": settings.github_app_id,
    }
    return jwt.encode(payload, settings.private_key(), algorithm="RS256")


async def get_installation_token(installation_id: int) -> str:
    cached = _token_cache.get(installation_id)
    if cached and cached[1] - 60 > time.time():   # 60s safety margin
        return cached[0]

    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.post(
            f"{_GITHUB_API}/app/installations/{installation_id}/access_tokens",
            headers={
                "Authorization": f"Bearer {_app_jwt()}",
                "Accept": "application/vnd.github+json",
            },
        )
        resp.raise_for_status()
        data = resp.json()

    # GitHub returns ISO8601; convert to epoch for cheap comparison.
    expires = time.mktime(time.strptime(data["expires_at"], "%Y-%m-%dT%H:%M:%SZ"))
    _token_cache[installation_id] = (data["token"], expires)
    return data["token"]
