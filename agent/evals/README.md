# How accurate is Redline?

**Short answer:** with Claude Sonnet 5.6, Redline caught 81% of real bugs and 88% of planted bugs, and 94%
of its comments pointed at a real problem. It raised a false alarm on 1 of 35 bug-free pull requests, and
that one comment turned out to be a real bug nobody had noticed. A review cost about 1 cent.

## Results

199 pull requests from real open-source projects, in Python, JavaScript, TypeScript, Go, Rust and Java:

| What we measured | Result |
|---|---|
| Real bugs caught | **81%** of 59 |
| Planted bugs caught | **88%** of 105 |
| Comments that point at a real problem | **94%** |
| Bug-free PRs with a false alarm | **1 of 35*** |
| Cost per pull request | **$0.012** |
| Typical time per review | **16 seconds** |

\* That comment found a real, previously unreported bug in the Rust library
[bytes](https://github.com/tokio-rs/bytes) (arguments passed in the wrong order, so an error message was
backwards). By our own rule it still counts as a false alarm.

**The model matters, and Redline works with any of them.** On the same 91 pull requests:

| Model | Real bugs caught | Comments correct | False alarms on bug-free PRs |
|---|---|---|---|
| Claude Sonnet 5.6 | **75%** | **94%** | **1 of 16** |
| GPT-6 Luna (through the Codex CLI) | 71% | 90% | 4 of 16 |

**Showing the model the surrounding code helps.** Redline doesn't send only the changed lines: it also
sends the whole function around each change and the definitions of the functions it calls. Measured with
and without that on the same pull requests, it caught 4 points more planted bugs with Sonnet, and with Luna
4 points more real bugs and 3 points more correct comments. Checked without any model, that surrounding
code reached the reviewer in 100% of cases, in all six languages.

**Generated tests (`/test`) work.** Of 211 tests Sonnet wrote, all 211 passed on the correct code, and they
caught 7 of 10 planted bugs.

## How we test it

Each test is a pull request with a known answer, of one of three kinds:

- **Real bugs.** We take a bug fix that was really made and verified in an open-source project (from the
  SWE-bench Verified and Multi-SWE-bench collections, e.g. gson, dayjs, ripgrep, dubbo) and undo it, so the
  pull request brings the bug back. The lines the fix changed are the answer.
- **Planted bugs.** A pull request adds a real function from an open-source project with one small bug
  inserted at a known line: `<` instead of `<=`, a removed null check, two arguments swapped, a dropped
  `await`, and so on.
- **Bug-free pull requests.** The same kind of pull request with no bug added. Any comment is a false
  alarm.

**When does a comment count?** It has to be within 5 lines of the bug, and two AI judges (Claude Sonnet
5.6 and Claude Haiku 5.5) must both agree it describes that bug. When they disagree, a person decides and
writes down why. Until then the comment counts as a miss.

**No tuning on the test.** The pull requests are split in half once, by a fixed rule. All prompt and
design decisions were made on one half; the results above come from both halves, and the model
comparison from the half never used for decisions.

**The test pull requests stay private** so that they can't leak into the training data of future AI models,
which would make the results look better than they are.

## Where Redline still falls short

- **Easier than real life.** A pull request that undoes one fix is smaller and more focused than a typical
  pull request.
- **Models may have seen these bugs.** The real-bug collections are public, so a model may have seen the
  fixes during training. Planted bugs are new, and Redline catches those at least as often.
- **Simple planted bugs.** Planted bugs are one-line changes; real bugs are more varied. A few planted
  changes don't change behaviour at all and can't be caught, and a few would be type errors a compiler
  catches first.
- **Small numbers.** With 199 pull requests, differences of a few points between models or settings are
  within noise.

## Running the evals yourself

The original test pull requests are private, but you can build your own set the same way and test any
model. Commands run from the repository root; the reviewer is `$REDLINE_MODEL` unless you pass `--model`.

Build cases (planted bugs and bug-free PRs from open-source repos, and real bugs from the benchmark files):

```bash
uv run --project agent python -m redline.evals.dataset --lang go --seeded 15 --clean 5
uv run --project agent python -m redline.evals.realbugs --lang go --count 10
```

The real-bug benchmark files go in `agent/evals/sources/`:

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

Run and score:

```bash
uv run --project agent python -m redline.evals.run run --lang all --split test   # review and judge
uv run --project agent python -m redline.evals.label show                        # judge disagreements to settle
uv run --project agent python -m redline.evals.run rescore                       # re-score after settling, no model calls
uv run --project agent python -m redline.evals.context_eval --lang all           # surrounding-code check, no model
```

Judges are set with `REDLINE_JUDGES` (two LiteLLM models), and `REDLINE_MAX_SPEND_USD` caps spending.
`--model manual/<name>` writes each review request to `~/.redline-manual/<name>/requests/` and reads
answers from `.../answers/`, so a person, another tool or another agent can act as the reviewer through
the same pipeline.
