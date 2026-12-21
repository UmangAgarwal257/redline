"""Measure context retrieval without any model.

Whatever model a user brings, it can only reason about code it is shown. For
every eval case this checks what Redline shows the reviewer around the known bug:

- enclosing: is the function containing the bug visible (in the diff or in the
  added context)? Whole if it's up to 80 lines; otherwise its signature and the
  15 lines either side of the bug.
- definitions: of the functions called on the bug lines (+-1) that are defined in
  the repo, how many definitions were added to the context?
- size: how big the prompt is, and whether the budget forced snippets out.

    uv run python -m redline.evals.context_eval --lang all
"""

import json
import statistics
from collections import defaultdict
from dataclasses import asdict, dataclass, field

import typer
from rich.console import Console
from rich.table import Table

from redline.core.context import DEFAULT_BUDGET, SKIP_NAMES, Repo, _definition_at, gather_snippets
from redline.core.diff import load_diff
from redline.core.grammar import callee_name, grammar, walk
from redline.core.lang import is_ignored, is_test_path
from redline.core.review import build_user_prompt
from redline.evals.dataset import EVALS_DIR, Case, materialize
from redline.evals.run import select_cases

console = Console()
app = typer.Typer(add_completion=False)


@dataclass
class ContextCheck:
    case_id: str
    lang: str
    kind: str
    enclosing_visible: bool | None = None  # None: the bug isn't inside a function
    needed: list[str] = field(default_factory=list)  # callees on bug lines defined in the repo
    found: list[str] = field(default_factory=list)  # of those, definitions present in the context
    prompt_chars: int = 0
    snippets: int = 0
    dropped_for_budget: bool = False
    error: str | None = None


def check_case(case: Case) -> ContextCheck:
    out = ContextCheck(case.id, case.lang, case.kind)
    try:
        repo_path, base, head = materialize(case)
        files = load_diff(repo_path, base, head)
    except Exception as exc:  # noqa: BLE001
        out.error = str(exc)[:120]
        return out
    fd = next((f for f in files if f.path == case.path), None)
    if fd is None:
        out.error = "case file not in diff"
        return out

    snippets = gather_snippets(repo_path, head, files)
    unlimited = gather_snippets(repo_path, head, files, budget=10**9)
    out.snippets = len(snippets)
    out.dropped_for_budget = len(unlimited) > len(snippets)
    rendered = build_user_prompt(files, "\n\n".join(s.render() for s in snippets))
    out.prompt_chars = len(rendered)

    if case.kind == "clean":
        return out

    repo = Repo(repo_path, head)
    g = grammar(case.lang)
    root = repo.tree(case.path)
    if g is None or root is None:
        out.error = "file did not parse"
        return out
    bug_lines = case.target_lines
    diff_lines = {n for h in fd.hunks for n, _, _ in h.lines if n is not None}

    # 1. The whole function containing the bug: visible in the diff, or added as context.
    enclosing = [
        n for n in walk(root) if n.type in g.functions and any(n.start_point[0] + 1 <= b <= n.end_point[0] + 1 for b in bug_lines)
    ]
    if enclosing:
        fn = min(enclosing, key=lambda n: n.end_point[0] - n.start_point[0])  # innermost
        first, last = fn.start_point[0] + 1, fn.end_point[0] + 1
        shown = set(diff_lines)
        for s in snippets:
            if s.path == case.path:
                shown.update(range(s.start, s.end + 1))
        # Short functions must be fully visible; for long ones, the signature and 15 lines around the bug.
        if last - first + 1 <= 80:
            needed_lines = range(first, last + 1)
        else:
            needed_lines = [first] + [n for b in bug_lines for n in range(max(first, b - 15), min(last, b + 15) + 1)]
        out.enclosing_visible = all(n in shown for n in needed_lines)

    # 2. Definitions of functions called on the bug lines (+-1) that exist in the repo.
    near = {n for b in bug_lines for n in (b - 1, b, b + 1)}
    names = set()
    for node in walk(root):
        if node.type in g.calls and node.start_point[0] + 1 in near:
            name = callee_name(node, g)
            if name and name not in SKIP_NAMES and len(name) > 2:
                names.add(name)
    context_text = "\n".join(s.reason for s in snippets)
    for name in sorted(names):
        defined = any(
            _definition_at(repo, path, line, name) is not None
            for path, line in repo.grep(name, case.lang)
            if not is_ignored(path) and not is_test_path(path)
        )
        if not defined:
            continue  # library, builtin, or only defined in tests/build output: nothing worth showing
        out.needed.append(name)
        in_context = f"definition of `{name}`" in context_text or f"function `{name}` containing changes" in context_text
        if in_context:
            out.found.append(name)
    return out


def summarize(checks: list[ContextCheck]) -> dict:
    ok = [c for c in checks if c.error is None]
    enc = [c.enclosing_visible for c in ok if c.enclosing_visible is not None]
    needed = sum(len(c.needed) for c in ok)
    found = sum(len(c.found) for c in ok)
    sizes = [c.prompt_chars for c in ok]
    return {
        "cases": len(ok),
        "errors": len(checks) - len(ok),
        "enclosing_visible": sum(enc) / len(enc) if enc else None,
        "n_enclosing": len(enc),
        "definitions_found": found / needed if needed else None,
        "n_definitions": needed,
        "median_prompt_tokens": statistics.median(sizes) / 4 if sizes else None,
        "max_prompt_tokens": max(sizes) / 4 if sizes else None,
        "budget_dropped": sum(c.dropped_for_budget for c in ok),
    }


@app.command()
def main(
    lang: str = typer.Option("all"),
    kinds: str = typer.Option("seeded,real,clean"),
    show_misses: bool = typer.Option(False, help="List cases with missing definitions or hidden functions."),
) -> None:
    cases = select_cases(lang, "all", kinds)
    checks = [check_case(c) for c in cases]  # sequential: cases share git clones
    by_lang = defaultdict(list)
    for c in checks:
        by_lang[c.lang].append(c)
        by_lang["all"].append(c)

    table = Table(title=f"Context retrieval (budget {DEFAULT_BUDGET} chars)")
    for col in (
        "Language",
        "Bug's function visible",
        "Called definitions found",
        "Median prompt",
        "Largest prompt",
        "Cut by budget",
        "Errors",
    ):
        table.add_column(col, justify="left" if col == "Language" else "right")
    pct = lambda x: "–" if x is None else f"{x:.0%}"  # noqa: E731
    for name in sorted(by_lang, key=lambda n: (n == "all", n)):
        s = summarize(by_lang[name])
        table.add_row(
            "[bold]all[/bold]" if name == "all" else name,
            f"{pct(s['enclosing_visible'])} ({s['n_enclosing']})",
            f"{pct(s['definitions_found'])} ({s['n_definitions']})",
            f"{s['median_prompt_tokens']:.0f} tok" if s["median_prompt_tokens"] else "–",
            f"{s['max_prompt_tokens']:.0f} tok" if s["max_prompt_tokens"] else "–",
            str(s["budget_dropped"]),
            str(s["errors"]),
        )
    console.print(table)
    if show_misses:
        for c in checks:
            missing = sorted(set(c.needed) - set(c.found))
            if c.error or missing or c.enclosing_visible is False:
                console.print(
                    f"  {c.case_id}: "
                    + (c.error or "")
                    + (f" missing defs {missing}" if missing else "")
                    + (" · function not fully visible" if c.enclosing_visible is False else "")
                )
    out = EVALS_DIR / "results" / f"context-{lang.replace(',', '+')}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps({"summary": {k: summarize(v) for k, v in by_lang.items()}, "checks": [asdict(c) for c in checks]}, indent=2)
    )
    console.print(f"[dim]Saved {out}[/dim]")


if __name__ == "__main__":
    app()
