# Brand: Redline

An AI reviewer that catches bugs in your pull requests and suggests fixes you can commit in one click.

_Set up with the `brand-design` skill on 2026-12-23._

## Palette: Graphite Crimson

**Vibe:** minimal · serious · one red accent
**Category:** ai/tech

Neutral graphite surfaces so code and review comments lead; crimson only where it matters (the logo,
the main action, key numbers). Errors use a separate red-orange so they never look like the brand.

### Seeds

| Role | Light | Dark |
|---|---|---|
| bg-base | `oklch(0.980 0.002 260)` · `#F8F8FA` | `oklch(0.140 0.003 260)` · `#08090A` |
| bg-elevated | `oklch(1.000 0.000 0)` · `#FFFFFF` | `oklch(0.190 0.004 260)` · `#131416` |
| primary | `oklch(0.480 0.180 15)` · `#AB153B` | `oklch(0.660 0.190 15)` · `#EF546C` |
| primary-soft | `oklch(0.640 0.120 15)` · `#CA6B74` | `oklch(0.780 0.120 15)` · `#FA969F` |
| fg-base | `oklch(0.200 0.005 260)` · `#151618` | `oklch(0.950 0.003 260)` · `#EDEEF0` |

### Tokens

The full shadcn token set lives in `src/app/globals.css` (`:root` for light, `.dark` for dark). The
original shadcn theme is backed up at `src/app/globals.css.bak`.

| Token | Light | Dark |
|---|---|---|
| `--background` | `oklch(0.980 0.002 260)` | `oklch(0.140 0.003 260)` |
| `--foreground` | `oklch(0.200 0.005 260)` | `oklch(0.950 0.003 260)` |
| `--primary` | `oklch(0.480 0.180 15)` | `oklch(0.660 0.190 15)` |
| `--primary-foreground` | `oklch(0.985 0.005 15)` | `oklch(0.130 0.010 15)` |
| `--destructive` | `oklch(0.550 0.190 38)` | `oklch(0.640 0.190 38)` |

### Contrast (WCAG AA: 4.5:1 for text, 3:1 for large text and UI)

| Pair | Light | Dark |
|---|---|---|
| foreground on background | 17.1:1 | 17.2:1 |
| foreground on card | 18.1:1 | 16.0:1 |
| muted-foreground on background | 7.0:1 | 6.2:1 |
| muted-foreground on card | 7.4:1 | 5.7:1 |
| primary-foreground on primary | 6.9:1 | 5.9:1 |
| primary on background | 6.8:1 | 5.8:1 |
| destructive on background | 5.0:1 | 5.5:1 |
| destructive on card | 5.3:1 | 5.1:1 |

## Typography: Geist + Geist Mono

- **Display and body:** Geist
- **Mono (code, diffs, numbers):** Geist Mono

Loaded with `next/font/google` in `src/app/layout.tsx` as `--font-sans` and `--font-geist-mono`
(Tailwind: `font-sans`, `font-mono`).

| Role | Class | Use |
|---|---|---|
| Display | `text-5xl font-semibold tracking-tight` | Hero only, one per page |
| H1 | `text-3xl font-semibold tracking-tight` | Page title |
| H2 | `text-xl font-semibold` | Section |
| H3 | `text-base font-medium` | Card title |
| Body | `text-sm` | Default UI text |
| Reading | `text-base leading-7` | Long text |
| Caption | `text-xs text-muted-foreground` | Meta, timestamps |
| Mono | `font-mono tabular-nums` | Code, diffs, numbers that change |

## Gradients (not used)

The mood is minimal and serious; gradients would fight it.

## Tone and voice

**Use:** direct, specific, number-forward. Say what Redline does and what happens, in short active
sentences. One idea per sentence. Numbers over adjectives ("81% of real bugs", not "catches most bugs").

**Avoid:** hype (revolutionary, supercharge, unleash, game-changing), "simply", "just", "easy",
"powerful", "seamless", exclamation marks, emoji in product copy.

**Example:** "Found 2 bugs in this pull request. Both come with a fix you can commit."

## Dos and don'ts

**Do:** use the tokens (`bg-background`, `text-foreground`, `bg-primary`) everywhere; keep crimson rare
(one primary action per view); use `font-mono tabular-nums` for code and changing numbers; check every
screen in light and dark mode.

**Don't:** hardcode colors in components; use crimson for errors or warnings (that's `destructive`);
use `transition: all`; override tokens per component (fix them in `globals.css` once).
