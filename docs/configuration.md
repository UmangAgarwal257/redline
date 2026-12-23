# Configuration

Each repository can have its own settings. Add a file named `.redline.toml` to the repository's main
branch, or whichever branch your pull requests merge into. Every setting is optional: leave out anything
you're happy with.

```toml
[review]
auto = true                  # review every pull request when it opens and after each push
max_comments = 5             # most comments per review (1 to 20)
min_confidence = 0.6         # drop comments Redline is less sure about (0 to 1)
ignore = ["docs/**", "*.generated.ts"]
extra_instructions = "Money is always integer cents. Never log user emails."

[describe]
auto = true                  # write a summary into the description when a pull request opens

[improve]
auto = false                 # also post improvement suggestions automatically
```

## Settings

| Setting | Default | What it does |
|---|---|---|
| `review.auto` | `true` | Review automatically. Turn off to review only when someone types `/review`. |
| `review.max_comments` | `5` | The most comments one review may leave. Redline keeps the most important ones. |
| `review.min_confidence` | `0.6` | Raise it for fewer, surer comments; lower it to see more possible problems. |
| `review.ignore` | none | Files to skip, as patterns like `docs/**` or `*.min.js`. Lock files, build output and generated code are always skipped. |
| `review.extra_instructions` | none | House rules for the reviewer, in plain words, up to 2,000 characters. |
| `review.critique` | `false` | A second pass that double-checks each comment before posting. It can help weaker or smaller models avoid false alarms, at the cost of missing a few bugs and taking longer. Leave it off with strong models. |
| `describe.auto` | `true` | Write the pull request description when it opens. |
| `improve.auto` | `false` | Post `/improve` suggestions automatically. |

## Good to know

- **Settings come from the branch the pull request merges into**, not from the pull request itself. A
  pull request can't switch off its own review or loosen its rules.
- **Mistakes don't break reviews.** If a setting is invalid, Redline uses the default for it, lists the
  problem in its review summary, and adds "check .redline.toml" to the commit's check.
- **Commands always work.** With `auto` turned off, `/review`, `/describe` and `/improve` still run when
  you type them.

## Choosing a model

The model is set when you run Redline, in `.env`, and applies to every repository:

```bash
REDLINE_MODEL=anthropic/claude-sonnet-5-6
```

Any provider supported by [LiteLLM](https://docs.litellm.ai/docs/providers) works. Stronger models catch
noticeably more bugs: in our tests a small free model caught about half as many real bugs as Claude
Sonnet 5.6. See [How accurate is Redline?](../agent/evals/README.md)
