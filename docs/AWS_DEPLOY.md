# Deploy on AWS EC2 + register the GitHub App

End-to-end: register the App, boot the stack on an EC2 box, and wire the webhook.

> Reality check: keeping an EC2 box up 24/7 costs money and reviewers rarely install
> your App. For a portfolio, a recorded demo + the benchmark numbers carry most of the
> signal. Do this if you specifically want a live install-able App or to practice deploys.

---

## Part A — Register the GitHub App

1. GitHub → **Settings → Developer settings → GitHub Apps → New GitHub App**.
2. Fill in:
   - **Name**: anything unique (e.g. `yourname-pr-review-agent`).
   - **Homepage URL**: your repo URL is fine.
   - **Webhook URL**: `https://<your-domain-or-EC2-DNS>/webhook` (set after Part B; you
     can put a placeholder and edit later).
   - **Webhook secret**: generate a long random string → this is `GITHUB_WEBHOOK_SECRET`.
3. **Permissions** (Repository):
   - **Pull requests**: Read & write (post reviews).
   - **Contents**: Read-only (clone/index the repo).
   - **Metadata**: Read-only (auto).
4. **Subscribe to events**: **Pull request**.
5. **Where can this App be installed**: "Only on this account" is fine for a portfolio.
6. Create. On the App page note the **App ID** (`GITHUB_APP_ID`).
7. **Generate a private key** → downloads a `.pem`. This is your signing key
   (`GITHUB_PRIVATE_KEY_PATH`). Keep it secret; never commit it.
8. **Install** the App (App page → Install App) on a test repo you own.

---

## Part B — EC2 host

1. Launch an **Ubuntu 22.04** instance (`t3.small` is enough; `t3.micro` is tight for
   the embedding model). Security group inbound: **22** (your IP), **80**, **443**.
2. SSH in and install Docker:
   ```bash
   sudo apt update && sudo apt install -y docker.io docker-compose-plugin git
   sudo usermod -aG docker $USER && newgrp docker
   ```
3. Clone your repo:
   ```bash
   git clone https://github.com/<you>/pr-review-agent.git && cd pr-review-agent
   ```
4. Create `.env` from `.env.example` and fill in `GITHUB_APP_ID`, `GITHUB_WEBHOOK_SECRET`,
   `GROQ_API_KEY`, DB creds.
5. Copy the private key up and point at it:
   ```bash
   mkdir -p secrets && nano secrets/github_app_key.pem   # paste the .pem contents
   ```
   Set `GITHUB_PRIVATE_KEY_PATH=/run/secrets/github_app_key.pem` and mount it by adding
   to the `backend` and `worker` services in `docker-compose.yml`:
   ```yaml
       volumes:
         - ./secrets/github_app_key.pem:/run/secrets/github_app_key.pem:ro
   ```
6. Boot:
   ```bash
   docker compose up -d --build
   curl localhost:8000/health   # {"status":"ok"}
   ```

---

## Part C — HTTPS + webhook (GitHub requires HTTPS)

GitHub will only send webhooks to an HTTPS URL with a valid cert. Two options:

**Option 1 — Caddy (simplest, auto-TLS).** Point a domain's A record at the EC2 IP, then:
```bash
sudo apt install -y caddy
# /etc/caddy/Caddyfile
your-domain.com {
    reverse_proxy /webhook localhost:8000
    reverse_proxy /api/*   localhost:8000
    reverse_proxy /*       localhost:5173
}
sudo systemctl restart caddy
```
Caddy fetches a Let's Encrypt cert automatically.

**Option 2 — quick demo without a domain.** Run an `ngrok http 8000` tunnel and use the
`https://xxxx.ngrok.io/webhook` URL. Fine for a demo, not for anything persistent.

Then edit the App's **Webhook URL** to `https://your-domain.com/webhook`.

---

## Part D — Verify the loop

1. GitHub App page → **Advanced** → **Recent Deliveries** shows each webhook and its
   response. Open a PR on the installed test repo.
2. You should see a `pull_request` delivery with a **200**.
3. `docker compose logs -f worker` → "claimed job … done job … comments=N".
4. The PR gets inline review comments; the dashboard (`https://your-domain.com/`) shows
   the review, cost, and cache stats.

### Troubleshooting
- **401 bad signature** in backend logs → `GITHUB_WEBHOOK_SECRET` mismatch.
- **JWT / 401 from GitHub API** → wrong App ID or the private key wasn't mounted / has
  mangled newlines. `docker compose exec backend cat /run/secrets/github_app_key.pem`.
- **Webhook 200 but no comments** → check worker logs; often a Groq rate limit (429) or
  the repo failed to clone (Contents permission not granted).
- **Slow first review** → the embedding model loads on first use; it's baked into the
  image build, so rebuild if you skipped that step.
