# Running Redline as a GitHub App

This guide sets up Redline on your machine so it reviews pull requests on a repo you own.
It takes about 15 minutes.

## How the pieces fit

```
GitHub ──webhook──▶ smee.io ──▶ redline serve (localhost:8000) ──▶ Postgres job queue
                                                                        │
GitHub ◀── review + status ── redline worker ◀── claims jobs ───────────┘
```

- **smee.io** gives you a public URL and relays GitHub's webhooks to your laptop.
- **`redline serve`** checks each webhook's signature and queues a job.
- **`redline worker`** reviews queued PRs and posts the results.

## 1. Create a webhook relay

Go to <https://smee.io/new> and copy the URL it gives you, for example `https://smee.io/AbC123`.

## 2. Create the GitHub App

Open GitHub → **Settings → Developer settings → GitHub Apps → New GitHub App**, and fill in:

| Field | Value |
|---|---|
| GitHub App name | Something unique, e.g. `redline-yourname` |
| Homepage URL | Your Redline repo URL |
| Webhook → Active | ✅ |
| Webhook URL | Your smee URL from step 1 |
| Webhook secret | Output of `openssl rand -hex 32` (save it for step 4) |

**Repository permissions:**

| Permission | Access |
|---|---|
| Contents | Read-only |
| Pull requests | Read and write |
| Commit statuses | Read and write |
| Metadata | Read-only (selected automatically) |

**Subscribe to events:** ✅ Pull request

**Where can this GitHub App be installed?** Only on this account.

Click **Create GitHub App**. On the next page:

1. Note the **App ID** near the top.
2. Scroll to **Private keys** → **Generate a private key**. A `.pem` file downloads.
   Move it outside the repo, e.g. `~/.config/redline/redline.pem`.

## 3. Install the app on a test repo

On the app's page, click **Install App** → your account → **Only select repositories** → pick a test repo.

## 4. Configure Redline

Add these to `.env` in the Redline repo root (see `.env.example`):

```bash
GITHUB_APP_ID=123456
GITHUB_PRIVATE_KEY_PATH=~/.config/redline/redline.pem
GITHUB_WEBHOOK_SECRET=the-secret-from-step-2
DATABASE_URL=postgresql://redline@localhost:5433/redline
REDLINE_MODEL=gemini/gemini-3.5-flash-lite
```

## 5. Run it

Use four terminals, all in the Redline repo root:

```bash
scripts/dev-db.sh start                          # 1. Postgres (once per boot)
uv run --project agent redline serve             # 2. webhook server on :8000
uv run --project agent redline worker            # 3. review worker
npx smee-client --url https://smee.io/AbC123 --target http://localhost:8000/webhooks/github   # 4. relay
```

## 6. Try it

Open a pull request on the test repo with a small bug in it. Within a minute you should see:

- a **redline** status on the commit (pending, then success),
- an inline review comment on the buggy line, with a **Commit suggestion** button when Redline has a fix.

If nothing happens, check in this order:
1. The smee terminal shows the delivery arriving.
2. The `serve` terminal shows `POST /webhooks/github 200`. A `401` means the webhook secret doesn't match.
3. The `worker` terminal shows the job and any error.
4. GitHub → the app's **Advanced** tab lists recent deliveries and their responses.
