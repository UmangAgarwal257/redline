# Redline

An AI pull request reviewer for GitHub that measures its own quality.

Redline reads a PR, pulls in the surrounding code it needs, and leaves a few
high-confidence inline comments with one-click fixes. It works with any LLM
provider through your own API key.

> Work in progress.

## What exists so far

- **Review engine:** diff parsing, tree-sitter context for Python, JS, TS, Go,
  Rust and Java, an LLM review pass and a critique pass that drops weak comments.
- **GitHub App:** webhook server, Postgres job queue and worker that posts inline
  reviews with committable suggestions. Setup: [docs/github-app.md](docs/github-app.md).
- **Commands in PR comments:** `/review`, `/describe`, `/ask`, `/improve`, `/docs`,
  `/changelog`, plus per-repo settings in `.redline.toml` and incremental reviews.
- **Eval harness, six languages:** 200 cases from real open-source projects: planted
  bugs, clean PRs, and real bugs from SWE-bench Verified and Multi-SWE-bench. Two-judge
  scoring, a dev/test split, and a model-free check of context retrieval.
  See [agent/evals/README.md](agent/evals/README.md).

## Layout

- `agent/` — the Python review engine, GitHub App, CLI and eval harness
- `docs/` — setup guides
- `scripts/dev-db.sh` — a local Postgres for development

## Development

```bash
scripts/dev-db.sh start   # local Postgres, used by the queue tests
cd agent
uv sync
uv run pytest
```

Review a branch from the command line:

```bash
uv run --project agent redline review --repo path/to/repo --base main --head my-branch
```
