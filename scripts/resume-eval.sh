#!/usr/bin/env bash
# Run (or resume) the six-language eval. Set REDLINE_MAX_SPEND_USD to cap spend.
# Reviews already cached cost nothing; only pending cases call the model.
set -euo pipefail
cd "$(dirname "$0")/.."
export REDLINE_JUDGES="${REDLINE_JUDGES:-anthropic/claude-sonnet-5-6,anthropic/claude-haiku-5-5}"
uv run --project agent python -m redline.evals.run run \
  --lang all --split all --model anthropic/claude-sonnet-5-6 --tag claude-sonnet "$@"
uv run --project agent python -m redline.evals.label show
