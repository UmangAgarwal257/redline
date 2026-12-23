# Redline

[![CI](https://github.com/UmangAgarwal257/redline/actions/workflows/ci.yml/badge.svg)](https://github.com/UmangAgarwal257/redline/actions/workflows/ci.yml)

**Catch bugs in pull requests before your reviewers do.**

Redline is an AI reviewer for GitHub. When you open a pull request, it reads the change and the code
around it. Then it leaves a few comments on lines that are actually wrong, each with a fix you can commit
in one click. If it finds nothing, it says nothing.

It works with Python, JavaScript, TypeScript, Go, Rust and Java, and with any AI model you have a key for.

## What it looks like

A real comment Redline left during testing, on the open-source Rust library
[bytes](https://github.com/tokio-rs/bytes). The bug had gone unnoticed there:

> 🟡 **Arguments to `panic_does_not_fit` are swapped**
>
> `panic_does_not_fit(size, nbytes)` expects the integer type's size first and the requested count second.
> Calling `put_int_le(x, 9)` panics with "the integer type can fit 9 bytes, but nbytes is 8", which is
> the reverse of what happened.
>
> ```diff
> -            None => panic_does_not_fit(nbytes, slice.len()),
> +            None => panic_does_not_fit(slice.len(), nbytes),
> ```
> **Commit suggestion**
>
> <sub>bug · confidence 95% · Redline</sub>

## What you get on every pull request

- **A short review.** Up to 5 comments, only on bugs it's confident about. Each one says what goes wrong,
  and comes with a one-click fix whenever the fix is clear.
- **A PR description.** A summary of the change and a file-by-file table, written into the description
  when the PR opens.
- **Follow-ups that stay small.** When you push more commits, Redline reviews only the new ones.
- **A status check** on each commit that shows the review is done. It never blocks merging.

## Ask it for more

Type a command at the start of any comment on the pull request:

| Command | What you get |
|---|---|
| `/review` | A fresh review of the whole PR |
| `/ask <question>` | An answer about the change, e.g. `/ask why is the retry needed?` Reply to one of Redline's comments to ask about that line. |
| `/describe` | The PR description, rewritten |
| `/improve` | Suggestions that aren't bugs: readability, performance, idioms |
| `/test` | Unit tests for the changed code, in the test framework your repo already uses. With the sandbox turned on, Redline runs them first and tells you which pass. |
| `/docs` | Doc comments for the functions you changed |
| `/changelog` | A CHANGELOG entry |
| `/help` | This list |

Redline reacts with 👀 when it picks up a command.

## How good is it?

We tested Redline on 199 pull requests from real open-source projects, in all six languages:

| | Result |
|---|---|
| Real bugs caught (bugs that were really fixed in projects like gson, dayjs and ripgrep) | **81%** |
| Comments that point at a real problem | **94%** |
| Bug-free PRs where it raised a false alarm | **1 in 35**, and that comment turned out to be the real bytes bug above |
| Cost per pull request, with Claude Sonnet 5.6 | **about 1 cent** |

How we measured, and where Redline still falls short: [How accurate is Redline?](agent/evals/README.md)

## Your code, your model, your key

- **You choose the model.** Claude, GPT, Gemini, Llama, or anything else
  [LiteLLM](https://docs.litellm.ai/docs/providers) supports. Claude Sonnet 5.6 is the recommended
  default.
- **You run it.** Redline runs on your own machine or server. Your code goes only to the AI provider you
  picked, under your own account.
- **You control the cost.** Set a spending limit and Redline stops calling the model when it's reached.

## Get started

Redline isn't offered as a hosted app yet, so you run your own copy. It takes about 15 minutes:
**[Set up Redline](docs/setup.md)**.

Then fine-tune it per repository with a `.redline.toml` file: turn automatic reviews on or off, skip
folders, change how many comments it may leave, or give it house rules like "money is always in integer
cents". See **[Configuration](docs/configuration.md)**.

## Questions

**Will it flood my PRs with comments?** No. It leaves at most 5 comments (you can change that), drops
anything it isn't sure about, and stays silent when it finds nothing.

**Does it review style and formatting?** No. Reviews are about bugs. Use `/improve` when you want style
and readability suggestions.

**What about huge pull requests?** Redline reviews the riskiest files first, skips lock files and
generated code, and tells you which files it didn't get to.

**Can a pull request turn its own review off?** No. Settings are read from the branch the pull request
merges into, not from the pull request itself.

---

Want to work on Redline itself? See [CONTRIBUTING.md](CONTRIBUTING.md).
