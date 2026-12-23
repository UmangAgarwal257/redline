# Set up Redline

By the end of this guide, Redline will review pull requests on a repository you choose. It takes about
15 minutes, and everything runs on your own computer.

## What you need

- A GitHub account with a repository to try it on. A small test repository is best for the first run.
- An API key for an AI model, for example from [Anthropic](https://console.anthropic.com/) (Claude),
  OpenAI or Google. Reviews with Claude Sonnet 5.6 cost about 1 cent per pull request.
- [Docker](https://docs.docker.com/get-docker/), [Node.js](https://nodejs.org/) and
  [uv](https://docs.astral.sh/uv/getting-started/installation/) installed.

## 1. Download Redline

```bash
git clone https://github.com/UmangAgarwal257/redline.git
cd redline
cp .env.example .env
```

Run every command in this guide from this `redline` folder. You'll fill in `.env` as you go.

## 2. Add your AI key

Open `.env` and set the model and your key:

```bash
REDLINE_MODEL=anthropic/claude-sonnet-5-6
ANTHROPIC_API_KEY=sk-ant-...
```

Using a different provider? Set `REDLINE_MODEL` to `<provider>/<model>` and add that provider's key,
for example `REDLINE_MODEL=openai/<model>` with `OPENAI_API_KEY=...`. The full list is on
[LiteLLM's provider page](https://docs.litellm.ai/docs/providers).

Optionally, cap what Redline may spend with this key:

```bash
REDLINE_MAX_SPEND_USD=10
```

## 3. Get a public address for GitHub to reach you

GitHub has to tell Redline when something happens on a pull request, but your computer isn't on the
public internet. [smee.io](https://smee.io) forwards those messages to you for free.

Open <https://smee.io/new> and copy the address it shows, for example `https://smee.io/AbC123`.

## 4. Create your GitHub App

Redline comments on GitHub as an app that you own. On GitHub, open **Settings → Developer settings →
GitHub Apps → New GitHub App** and fill in:

| Field | What to enter |
|---|---|
| GitHub App name | Any unique name, e.g. `redline-yourname`. Comments will show this name. |
| Homepage URL | Any URL, e.g. `https://github.com/UmangAgarwal257/redline` |
| Webhook: Active | ✅ |
| Webhook URL | Your smee address from step 3 |
| Webhook secret | A random password. Create one with `openssl rand -hex 32` and keep it for step 5. |

Under **Repository permissions**, set:

| Permission | Access |
|---|---|
| Contents | Read-only |
| Pull requests | Read and write |
| Commit statuses | Read and write |
| Issues | Read-only (lets Redline see the commands you type in comments) |

Under **Subscribe to events**, tick **Pull request**, **Issue comment** and **Pull request review
comment**.

For **Where can this GitHub App be installed?**, choose **Only on this account**. Then click **Create
GitHub App**.

On the page that opens:

1. Copy the **App ID** near the top.
2. Under **Private keys**, click **Generate a private key**. A `.pem` file downloads. Move it somewhere
   safe outside the `redline` folder, e.g. `~/.config/redline/redline.pem`.
3. Click **Install App** in the sidebar, choose your account, then **Only select repositories**, and pick
   the repository Redline should review.

## 5. Connect Redline to your app

Add these to `.env`:

```bash
GITHUB_APP_ID=123456                                    # the App ID from step 4
GITHUB_PRIVATE_KEY_PATH=~/.config/redline/redline.pem   # where you saved the .pem file
GITHUB_WEBHOOK_SECRET=...                               # the secret from step 4
DATABASE_URL=postgresql://redline@localhost:5433/redline
```

## 6. Start Redline

Redline keeps a small queue of pull requests to review in a database. Start one with Docker (once; it
keeps running until you stop it):

```bash
docker run -d --name redline-db -p 127.0.0.1:5433:5432 \
  -e POSTGRES_USER=redline -e POSTGRES_DB=redline -e POSTGRES_HOST_AUTH_METHOD=trust postgres:17
```

Then open three terminals in the `redline` folder and run one command in each:

```bash
uv run --project agent redline serve      # receives messages from GitHub
uv run --project agent redline worker     # does the reviewing
npx smee-client --url https://smee.io/AbC123 --target http://localhost:8000/webhooks/github
```

Use your own smee address in the last one. Keep all three running while you want reviews.

## 7. Try it

Open a pull request on your repository with a small bug in it, such as `<` instead of `<=` in a loop.
Within a minute you should see:

- a **redline** check on the commit, first "Reviewing…", then the result,
- a summary of the change in the pull request's description,
- a comment on the buggy line, usually with a **Commit suggestion** button.

Type `/help` in a comment to see everything else Redline can do.

## Optional: let `/test` run the tests it writes

`/test` writes unit tests for your change. If you also want Redline to run them before posting, add this
to `.env` and restart the worker:

```bash
REDLINE_SANDBOX=docker
```

Tests then run in a throwaway Docker container with no access to anything else on your machine, and the
comment says which tests passed. Without this, Redline posts the tests marked "not run".

## Next

- Tune Redline for each repository: [Configuration](configuration.md).
- To stop Redline, close the three terminals. Stop the database with `docker stop redline-db`; start it
  again later with `docker start redline-db`.

## If nothing happens

Check these in order:

1. **The smee terminal** should show a message arriving when you open the pull request. If not, check the
   webhook URL in your GitHub App settings.
2. **The `serve` terminal** should show `POST /webhooks/github 200`. A `401` means the webhook secret in
   `.env` doesn't match the one in your GitHub App.
3. **The `worker` terminal** shows each review and any error, such as a missing or invalid AI key.
4. On GitHub, your app's **Advanced** tab lists every message GitHub sent and the response it got.
