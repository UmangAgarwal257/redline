# Redline

An AI pull request reviewer for GitHub that measures its own quality.

Redline reads a PR, pulls in the surrounding code it needs, and leaves a few
high-confidence inline comments with one-click fixes. It works with any LLM
provider through your own API key.

> Work in progress. See the layout below for what exists so far.

## Layout

- `agent/` — the Python review engine, CLI and eval harness

## Development

```bash
cd agent
uv sync
uv run pytest
```
