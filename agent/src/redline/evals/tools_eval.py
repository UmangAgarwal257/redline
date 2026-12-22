"""Light evals for /describe, /improve and /test, scored by checks rather than judges.

    uv run python -m redline.evals.tools_eval describe --per-lang 5
    uv run python -m redline.evals.tools_eval improve --per-lang 5
    uv run python -m redline.evals.tools_eval test --lang python --count 10     # needs REDLINE_SANDBOX=docker

describe: lists every changed file, invents no paths, names the function the PR adds.
improve:  every suggestion still parses after it's applied (and Python still compiles).
test:     tests written for the *correct* function pass on it and fail on the planted bug
          (mutation testing: do the generated tests actually catch bugs?).
"""

import json
import random
import subprocess
import tempfile
from collections import defaultdict
from pathlib import Path

import typer
from dotenv import find_dotenv, load_dotenv
from rich.console import Console
from rich.table import Table

from redline import sandbox
from redline.core.context import gather_context
from redline.core.diff import load_diff
from redline.core.grammar import parse
from redline.core.llm import LLM, LLMError
from redline.evals.dataset import EVALS_DIR, Case, load_cases, materialize
from redline.evals.run import LANGUAGES
from redline.tools import PRContext, describe, improve, testgen

console = Console()
app = typer.Typer(add_completion=False)
DEFAULT_MODEL = "gemini/gemini-3.1-flash-lite"


def _sample(per_lang: int, kinds: set[str], seed: int = 3) -> list[Case]:
    rng = random.Random(seed)
    out = []
    for lang in LANGUAGES:
        pool = [c for c in load_cases(lang) if c.kind in kinds]
        rng.shuffle(pool)
        out += pool[:per_lang]
    return out


def _pr(case: Case):
    repo, base, head = materialize(case)
    files = load_diff(repo, base, head)
    return (
        repo,
        head,
        files,
        PRContext(f"Add {case.function}" if case.function else (case.title or ""), "", files, gather_context(repo, head, files)),
    )


def _save(name: str, rows: list[dict], summary: dict) -> None:
    out = EVALS_DIR / "results" / f"tools-{name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "rows": rows}, indent=2))
    console.print(f"[dim]Saved {out}[/dim]")


def _table(title: str, cols: list[str], rows: list[list[str]]) -> None:
    t = Table(title=title)
    for c in cols:
        t.add_column(c, justify="left" if c == cols[0] else "right")
    for r in rows:
        t.add_row(*r)
    console.print(t)


@app.command("describe")
def describe_eval(per_lang: int = 5, model: str = DEFAULT_MODEL) -> None:
    load_dotenv(find_dotenv(usecwd=True))
    llm = LLM(model, rpm=6)
    rows = []
    for case in _sample(per_lang, {"seeded", "clean"}):
        repo, head, files, pr = _pr(case)
        try:
            d = describe.run(llm, pr)
        except LLMError as exc:
            rows.append({"case": case.id, "lang": case.lang, "error": str(exc)[:120]})
            continue
        listed = {c.path for c in d.changes}
        changed = {f.path for f in files}
        text = d.summary + " " + " ".join(c.summary for c in d.changes)
        rows.append(
            {
                "case": case.id,
                "lang": case.lang,
                "risk": d.risk,
                "covers_all_files": changed <= listed,
                "invented_paths": sorted(listed - changed),
                "names_function": case.function in text,
            }
        )
    ok = [r for r in rows if "error" not in r]
    by = defaultdict(list)
    for r in ok:
        by[r["lang"]].append(r)
        by["all"].append(r)

    def pct(rs, key, invert=False):
        vals = [bool(r[key]) != invert for r in rs]
        return f"{sum(vals) / len(vals):.0%}" if vals else "–"

    _table(
        f"/describe · {model}",
        ["Language", "Lists every changed file", "No invented paths", "Names the function", "Cases"],
        [
            [k, pct(v, "covers_all_files"), pct(v, "invented_paths", invert=True), pct(v, "names_function"), str(len(v))]
            for k, v in sorted(by.items(), key=lambda kv: (kv[0] == "all", kv[0]))
        ],
    )
    _save("describe", rows, {"model": model, "cases": len(ok), "errors": len(rows) - len(ok)})


@app.command("improve")
def improve_eval(per_lang: int = 5, model: str = DEFAULT_MODEL, docs: bool = False) -> None:
    """Every posted suggestion must still parse once applied. With --docs, checks /docs instead,
    which must also leave the original code lines unchanged."""
    load_dotenv(find_dotenv(usecwd=True))
    llm = LLM(model, rpm=6)
    rows = []
    for case in _sample(per_lang, {"clean"}):
        repo, head, files, pr = _pr(case)
        try:
            suggestions = improve.run(llm, pr, docs=docs)
        except LLMError as exc:
            rows.append({"case": case.id, "lang": case.lang, "error": str(exc)[:120]})
            continue
        source = subprocess.run(["git", "-C", str(repo), "show", f"{head}:{case.path}"], capture_output=True).stdout
        lines = source.decode(errors="replace").splitlines(keepends=True)
        for s in suggestions:
            start = (s.start_line or s.line) - 1
            fix = s.suggested_fix if s.suggested_fix.endswith("\n") else s.suggested_fix + "\n"
            applied = "".join(lines[:start] + [fix] + lines[s.line :]).encode()
            root = parse(case.lang, applied)
            valid = root is not None and not root.has_error
            if valid and case.lang == "python":
                try:
                    compile(applied, case.path, "exec")
                except SyntaxError:
                    valid = False
            original = [line.rstrip() for line in lines[start : s.line]]
            keeps_code = all(o in [x.rstrip() for x in fix.splitlines()] for o in original if o.strip())
            rows.append(
                {
                    "case": case.id,
                    "lang": case.lang,
                    "category": s.category,
                    "title": s.title,
                    "valid": valid and (keeps_code or not docs),
                }
            )
        if not suggestions:
            rows.append({"case": case.id, "lang": case.lang, "category": None, "valid": None})
    sugg = [r for r in rows if r.get("valid") is not None]
    by = defaultdict(list)
    for r in sugg:
        by[r["lang"]].append(r)
        by["all"].append(r)
    cases = len({r["case"] for r in rows if "error" not in r})
    _table(
        f"/{'docs' if docs else 'improve'} · {model} · {cases} clean PRs",
        ["Language", "Suggestions", "Still parses after applying"],
        [
            [k, str(len(v)), f"{sum(r['valid'] for r in v) / len(v):.0%}"]
            for k, v in sorted(by.items(), key=lambda kv: (kv[0] == "all", kv[0]))
        ],
    )
    _save("docs" if docs else "improve", rows, {"model": model, "cases": cases, "suggestions": len(sugg)})


@app.command("test")
def test_eval(lang: str = "python", count: int = 10, model: str = DEFAULT_MODEL) -> None:
    """Mutation testing: tests for the correct function should pass on it and fail on the planted bug."""
    load_dotenv(find_dotenv(usecwd=True))
    if not sandbox.enabled():
        console.print("[red]Set REDLINE_SANDBOX=docker (and make sure `docker` works) to run this eval.[/red]")
        raise typer.Exit(1)
    llm = LLM(model, rpm=6)
    rng = random.Random(5)
    seeded = [c for c in load_cases(lang) if c.kind == "seeded"]
    rng.shuffle(seeded)
    rows = []
    for case in seeded[:count]:
        correct = case.model_copy(update={"kind": "clean", "id": case.id + "-correct"})
        repo, head_ok, files, pr = _pr(correct)
        _, _, head_bug = materialize(case)
        framework = testgen.detect_framework(lang, lambda p, r=repo, h=head_ok: _read(r, h, p))
        try:
            t = testgen.run(llm, pr, lang, framework, None)
        except LLMError as exc:
            rows.append({"case": case.id, "error": str(exc)[:120]})
            continue
        path = testgen.safe_path(
            t.path, testgen.default_path(case.path, lang), exists=lambda p, r=repo, h=head_ok: _read(r, h, p) is not None
        )
        on_correct, out_correct, per_ok = _run_at(repo, head_ok, lang, path, t.code, framework)
        on_buggy, _, per_bug = _run_at(repo, head_bug, lang, path, t.code, framework)
        valid = [name for name, st in per_ok.items() if st == "passed"]  # tests right about the correct code
        catching = [name for name in valid if per_bug.get(name) in ("failed", "error")]
        rows.append(
            {
                "case": case.id,
                "operator": case.operator,
                "path": path,
                "output_on_correct": out_correct,
                "tests": len(per_ok),
                "valid_tests": len(valid),
                "catching_tests": len(catching),
                "on_correct": on_correct,
                "on_buggy": on_buggy,
                "useful": bool(catching),
            }
        )
        console.print(f"  {case.id}: correct={on_correct} buggy={on_buggy}")
    ok = [r for r in rows if "error" not in r]
    passes = sum(r["on_correct"] == "passed" for r in ok)
    useful = sum(r["useful"] for r in ok)
    tests = sum(r["tests"] for r in ok)
    valid = sum(r["valid_tests"] for r in ok)
    _table(
        f"/test · {model} · {lang}",
        ["Metric", "Value"],
        [
            ["Cases", str(len(ok))],
            ["Tests written", str(tests)],
            ["Tests that pass on the correct code", f"{valid}/{tests} ({valid / tests:.0%})" if tests else "–"],
            ["Whole file passes on the correct code", f"{passes}/{len(ok)}"],
            ["Catches the planted bug (a valid test fails on it)", f"{useful}/{len(ok)}"],
        ],
    )
    _save(
        f"test-{lang}-{model.replace('/', '_')}",
        rows,
        {"model": model, "cases": len(ok), "pass_on_correct": passes, "catch_bug": useful},
    )


def _read(repo: Path, ref: str, path: str) -> str | None:
    r = subprocess.run(["git", "-C", str(repo), "show", f"{ref}:{path}"], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def _run_at(repo: Path, ref: str, lang: str, test_path: str, code: str, framework: str = "") -> tuple[str, str, dict]:
    with tempfile.TemporaryDirectory(prefix="redline-test-") as tmp:
        subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", "--detach", tmp + "/wt", ref], check=True)
        try:
            result = sandbox.run_tests(Path(tmp) / "wt", lang, test_path, code, framework=framework)
            return result.status, result.output[-1500:], sandbox.test_outcomes(result.output)
        finally:
            subprocess.run(["git", "-C", str(repo), "worktree", "remove", "--force", tmp + "/wt"], capture_output=True)


if __name__ == "__main__":
    app()
