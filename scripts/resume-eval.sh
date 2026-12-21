#!/usr/bin/env bash
# Finish the six-language eval after free-tier quotas reset.
# Reviews already cached cost nothing; only pending cases call the model.
set -euo pipefail
cd "$(dirname "$0")/.."
export REDLINE_JUDGES="${REDLINE_JUDGES:-gemini/gemini-3.5-flash-lite,groq/openai/gpt-oss-20b}"
uv run --project agent python -m redline.evals.run run \
  --lang all --split all --model gemini/gemini-3.5-flash-lite --rpm 12 --tag stage4-v1 "$@"
uv run --project agent python -m redline.evals.label show
