# Redline evals

How Redline measures its own review quality.

## Cases (`data/`)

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

For every case it checks that the reviewer sees the function containing the bug (whole if up to
80 lines; otherwise its signature and 15 lines either side of the bug) and the definitions of
functions called within a line of the bug that exist in the repo's real source.

## Scoring

A comment within 5 lines of the bug is judged by two models from different providers. Both must
agree it describes the bug. Disagreements (or an unavailable judge) are tie-broken by hand in
`labels.jsonl` and count as misses until then.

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

- Planted "swapped arguments" bugs can be type errors in typed languages (the planter checks syntax,
  not types), so some would never pass a compiler or CI.
- The feature-PR filter is a keyword rule and misses some (e.g. titles with "expose" or "adding");
  it was not changed after seeing results.
- Real-bug benchmarks are public, so models may have seen these fixes in training. Planted bugs are new.
- A PR that undoes one fix is smaller and more focused than a typical PR, so it's easier than real life.
- Planted bugs are single-token or single-line changes; real bugs are more varied.
