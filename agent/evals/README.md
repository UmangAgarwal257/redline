# Redline evals

How Redline measures its own review quality.

## Cases (`private/data/`, not published)

| File | What it is |
|---|---|
| `<lang>.jsonl` | **Planted bugs** and **clean PRs**. Each PR adds one real function from an open-source project. Planted cases have one bug inserted by `mutate.py` at a known line; clean cases are untouched, so any comment is a false alarm. |
| `<lang>-real.jsonl` | **Real bugs** from SWE-bench Verified (Python) and Multi-SWE-bench (other languages). Each PR undoes a real, human-verified fix, so it brings the bug back; the lines the fix touched are the answer. |

Every case has a fixed **dev/test split** (a hash of its id). Tune prompts on `dev`, report `test`.

## Running

```bash
# From the repo root. Reviewer = $REDLINE_MODEL unless --model is given.
uv run --project agent python -m redline.evals.run run --lang all --split test
uv run --project agent python -m redline.evals.run rescore          # re-apply labels.jsonl, no model calls
uv run --project agent python -m redline.evals.label show           # judge disagreements needing a tie-break
```

`--model manual/<name>` writes each request to `~/.redline-manual/<name>/requests/` and reads
answers from `.../answers/`, so a person or an agent can act as the reviewer through the same
pipeline. Run the command again after answering to continue (reviews, then critique).

## Context retrieval (no model needed)

Any model can only reason about code it's shown, so this measures Redline's own context step:

```bash
uv run --project agent python -m redline.evals.context_eval --lang all --show-misses
```

It checks that the reviewer sees the function containing the bug and the definitions of functions called
next to it.

## Results (headline)

Test split, 92 cases across six languages (planted bugs, real bugs from SWE-bench Verified and
Multi-SWE-bench, and clean PRs), default pipeline:

| Model | Real bugs caught | Comments correct |
|---|---|---|
| Claude Opus 5.6 (through Claude Code)* | 88% | 96% |
| GPT-6 Luna (through the Codex CLI) | 72% | 90% |
| Gemini 3.5 Flash Lite (free tier) | 40% | 92% |

\* Real bugs and clean PRs only (40 cases), answered in one Claude Code session rather than one request at
a time, so not strictly like-for-like.

Context retrieval makes comments more accurate: about +4 points of correct comments with both models,
measured with and without it on the same cases. Context retrieval (no model needed): the function around the bug and the definitions it calls are shown
to the reviewer in 100% of measured cases, in all six languages. Generated tests (`/test`) catch 6 of 10
planted bugs when run in the sandbox.

Case files, judge tie-breaks and detailed per-language tables are kept in `private/` (not published).

## Scoring

A comment within 5 lines of the bug is judged by two models from different providers. Both must
agree it describes the bug. Disagreements (or an unavailable judge) are tie-broken by hand, with a written
reason, and count as misses until then.

## Rebuilding the cases

```bash
uv run --project agent python -m redline.evals.dataset --lang go --seeded 15 --clean 5
uv run --project agent python -m redline.evals.realbugs --lang go --count 10
```

Real-bug sources go in `sources/` (not committed):

```bash
D=agent/evals/sources
curl -sL -o $D/swebench_verified.parquet https://huggingface.co/datasets/princeton-nlp/SWE-bench_Verified/resolve/main/data/test-00000-of-00001.parquet
B=https://huggingface.co/datasets/ByteDance-Seed/Multi-SWE-bench/resolve/main
for f in js/axios__axios js/expressjs__express js/iamkun__dayjs ts/darkreader__darkreader ts/vuejs__core \
         go/grpc__grpc-go go/zeromicro__go-zero java/google__gson java/fasterxml__jackson-core \
         java/mockito__mockito java/apache__dubbo java/googlecontainertools__jib java/fasterxml__jackson-dataformat-xml \
         rust/BurntSushi__ripgrep rust/sharkdp__fd rust/tokio-rs__bytes rust/tokio-rs__tokio \
         rust/tokio-rs__tracing rust/sharkdp__bat rust/rayon-rs__rayon; do
  curl -sL -o "$D/$(basename $f).jsonl" "$B/${f}_dataset.jsonl"
done
```

## Known limitations

- Some planted bugs are equivalent mutants (e.g. `key[0]` vs `key[1]` on a doubled-letter key), which
  change nothing and can't be caught.
- Planted "swapped arguments" bugs can be type errors in typed languages (the planter checks syntax,
  not types), so some would never pass a compiler or CI.
- The feature-PR filter is a keyword rule and misses some (e.g. titles with "expose" or "adding");
  it was not changed after seeing results.
- Real-bug benchmarks are public, so models may have seen these fixes in training. Planted bugs are new.
- A PR that undoes one fix is smaller and more focused than a typical PR, so it's easier than real life.
- Planted bugs are single-token or single-line changes; real bugs are more varied.
