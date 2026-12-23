# Working on Redline

## Setup

You need [uv](https://docs.astral.sh/uv/) and git. Docker is optional (only for running `/test` tests in
the sandbox), and the queue tests need Postgres.

```bash
cd agent
uv sync
uv run pytest
```

The queue tests are skipped unless a test database is running. Start one with Docker:

```bash
docker run -d --name redline-test-db -p 127.0.0.1:5433:5432 \
  -e POSTGRES_USER=redline -e POSTGRES_DB=redline_test -e POSTGRES_HOST_AUTH_METHOD=trust postgres:17
```

or, if Postgres is installed locally, `scripts/dev-db.sh start`.

Lint and format with ruff (CI checks both):

```bash
uv run ruff check src tests
uv run ruff format src tests
```

## Try a review without GitHub

Review the difference between two branches of any local repository and print the comments:

```bash
uv run --project agent redline review --repo path/to/repo --base main --head my-branch
```

## How it fits together

```
GitHub ── webhook ──▶ redline serve (checks the signature) ──▶ Postgres job queue ──▶ redline worker
                                                                                          │
                diff → surrounding code (tree-sitter) → review (LLM) → filters → GitHub review
```

The review engine doesn't depend on GitHub: the worker, the CLI and the evals all call it.

| Folder | What's in it |
|---|---|
| `agent/src/redline/core/` | Diff parsing, finding the surrounding code, the review prompt, the model wrapper (cache, retries, spend cap) |
| `agent/src/redline/tools/` | `/describe`, `/ask`, `/improve`, `/changelog`, `/test` |
| `agent/src/redline/github/` | App authentication, webhooks, commands, formatting reviews |
| `agent/src/redline/worker.py` | Runs queued jobs: fetches the PR, runs the tools, posts results |
| `agent/src/redline/evals/` | The eval harness: case builders, bug planter, judges, scoring |
| `agent/tests/` | Tests, including a six-language eval smoke test that needs no model |

## Changing prompts or the review pipeline

Tests check that the code works, not that reviews are good. If you change a prompt, the context step or
the filters, also run the evals before and after and compare: see
[How accurate is Redline?](agent/evals/README.md#running-the-evals-yourself). Make decisions on the `dev`
split and report on `test`.
