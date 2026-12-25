# How Redline looks

A printer's proof. Before a book is printed, a proof comes back on a white sheet, and an editor marks the
mistakes on it in red pen, with notes in the margin. That's what Redline does to a pull request, so the
site looks like one: a white sheet on a pale blue board, notes in the right margin, and a red pen.

## Red is the pen

Red means one thing on every page: Redline marked this, or something is wrong here. That's a bug in the
code on the home page, a tally stroke for each comment in the review list, the line where the spending
limit sits, and an error under a field. The line under the logo is the pen's too. Don't use it for links or
decoration. The only button that gets it is the last step before something is deleted.

Everything else you read or press is ink.

## Colors

The board is "non-photo blue", the blue printers draw guide lines in because it doesn't show up in print.
At night the sheet goes dark and the board becomes a blueprint. All of them are set once, in
`src/app/globals.css`; use the names, never the values.

| Token | Light | Dark | What it's for |
|---|---|---|---|
| `background` | `#BAE3F2` | `#1C3C66` | The board, behind everything |
| `card` | `#FFFFFF` | `#0D192E` | The sheet |
| `foreground`, `primary` | `#11254B` | `#E1EFF7` | Ink: text and main buttons |
| `muted-foreground` | `#445671` | `#A0B8C8` | Notes and details, only on the sheet |
| `border` | `#A0D4E8` | `#2D4A6A` | Ruled lines on the sheet |
| `input` | `#688EAA` | `#587896` | Edges of fields, unmarked tally strokes |
| `pen`, `destructive` | `#D81327` | `#FB7172` | The red pen |
| `success` | `#007047` | `#5DD19E` | Fixed, saved, in use |

Every pair in use passes WCAG AA in both themes: 4.5:1 or more for text, 3:1 or more for lines and fields.
The closest is red text on its own pale tint, at 4.6:1. Check again after changing a color.

## Type

One family, [Recursive](https://www.recursive.design), in three voices:

- **Text:** `font-sans`. Headings are 800 weight with tight spacing.
- **Code and model names:** `font-mono`, the same letters on a fixed grid.
- **The pen's handwriting:** `font-pen`, slanted and casual. Only for words the pen wrote, on the home page.

It's one variable font, which is what lets the handwritten "+ 1" turn into code when you commit the
suggestion.

The two files in `src/app/fonts/` are cut from the full font with
[fontTools](https://github.com/fonttools/fonttools), to keep them small: `recursive-text.woff2` keeps the
weight and mono axes, with basic and accented Latin; `recursive-pen.woff2` also keeps the casual and slant
axes, with basic Latin only. A character outside those falls back to the system font. Recursive is free to
use under the SIL Open Font License, in `src/app/fonts/OFL.txt`.

## Layout

- Each page is a title on the board, then one sheet. No cards inside the sheet: thin ruled lines separate
  rows.
- On wide screens a line runs down the sheet. The content sits left of it; what explains the content sits
  right of it, level with what it explains. A page's main button lines up with that margin too.
- On small screens the sheet fills the width, and notes go under their heading.

`sheet`, `sheet-row` and `wrap` in `globals.css` do this.

The picture people see when the link is shared, `src/app/opengraph-image.png`, is the top of the home page
at 1200 × 630 pixels. Take it again when the headline or the example changes.

## Motion

One moment: when the home page loads, the pen marks the bug. After that, things only move in answer to a
click, or while something loads. With reduced motion turned on, the marks are there from the start.

## Words

Say what Redline does and what happens next, in short sentences. Numbers over adjectives: "81% of real
bugs", not "catches most bugs". A button names its action: "Raise the limit", not "Continue". When
something fails, say what happened, whether anything changed, and what to do.

No hype, no exclamation marks, no emoji, and no labels in capitals.
