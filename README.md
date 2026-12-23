# Redline

[![CI](https://github.com/UmangAgarwal257/redline/actions/workflows/ci.yml/badge.svg)](https://github.com/UmangAgarwal257/redline/actions/workflows/ci.yml)

An AI pull request reviewer for GitHub that measures its own quality.

Redline reads a PR, pulls in the surrounding code it needs, and leaves a few high-confidence inline
comments with one-click fixes. It works with any LLM provider through your own API key, and supports
Python, JavaScript, TypeScript, Go, Rust and Java.

## Results

Measured on 199 PRs built from real open-source projects in all six languages, with Claude Sonnet 5.6
as the reviewer:

| Planted bugs caught | Real bugs caught | Comments correct | Clean PRs flagged | Cost per PR |
|---|---|---|---|---|
| 88% | 81% | 94% | 1 of 35* | $0.012 |

\* That comment found a real, previously unreported bug in tokio-rs/bytes. It still counts as a false
alarm.

Real bugs come from SWE-bench Verified and Multi-SWE-bench: each PR undoes a human-verified fix, so it
brings the bug back. Two judge models must agree that a comment describes the bug. Method, comparisons
and limitations: [agent/evals/README.md](agent/evals/README.md).

## Features

- **Reviews** with committable ```` ```suggestion ```` blocks. Comments are capped and filtered by
  confidence, and every suggested fix is checked to still parse before it's posted.
- **Context retrieval** with tree-sitter: the function around each change, the definitions of the
  functions it calls, and its call sites.
- **Commands in PR comments:**

  | Command | What it does |
  |---|---|
  | `/review` | Bug-focused review with suggested fixes |
  | `/describe` | Writes the PR title and description |
  | `/ask <question>` | Answers questions about the PR, also in inline threads |
  | `/improve` | Non-bug improvements as suggestions |
  | `/docs` | Doc comments for changed functions |
  | `/test` | Writes unit tests in the repo's own framework and runs them in a Docker sandbox |
  | `/changelog` | Proposes a CHANGELOG entry |

- **Incremental reviews:** a new push reviews only the new commits.
- **Large PRs:** riskier files first, big files split into chunks, generated and lock files skipped.
- **Per-repo settings** in `.redline.toml`, read from the base branch so a PR can't loosen its own review.
- **Any model:** LiteLLM in `<provider>/<model>` format, with a disk cache, retries and an optional
  spend cap (`REDLINE_MAX_SPEND_USD`).

## How it works

```
GitHub ── webhook ──▶ FastAPI (signature checked) ──▶ Postgres job queue ──▶ worker
                                                                              │
             diff → context (tree-sitter) → review (LLM) → filters → GitHub review
```

The review engine doesn't depend on GitHub: the worker, the CLI and the eval harness all call it.

## Layout

- `agent/src/redline/core/`: diff parsing, context retrieval, review, model wrapper
- `agent/src/redline/tools/`: describe, ask, improve, changelog, test generation
- `agent/src/redline/github/`: GitHub App auth, webhooks, commands, posting reviews
- `agent/src/redline/evals/`: eval harness (case builders, bug planter, judges, scoring)
- `docs/github-app.md`: setting up your own GitHub App

## Getting started

```bash
cp .env.example .env      # set REDLINE_MODEL and your provider's API key
cd agent && uv sync
```

Review a branch from the command line:

```bash
uv run --project agent redline review --repo path/to/repo --base main --head my-branch
```

Run it as a GitHub App: see [docs/github-app.md](docs/github-app.md).

## Development

```bash
scripts/dev-db.sh start   # local Postgres, used by the queue tests
cd agent
uv run pytest
```
