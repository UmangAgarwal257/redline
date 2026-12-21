"""Run the eval: review every case with each variant, score it, and print a table.

    uv run python -m redline.evals.run run --lang python   # review, judge, score
    uv run python -m redline.evals.run rescore             # re-apply labels, no model calls

Variants switch pipeline stages on and off, so the table shows what each
stage is worth:
    diff-only  the diff alone
    context    + related code found with tree-sitter
    full       + the critique pass (what users get)
"""

import os
import statistics
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

import typer
from dotenv import find_dotenv, load_dotenv
from rich.console import Console
from rich.progress import Progress
from rich.table import Table

from redline.core.engine import ReviewConfig, review
from redline.core.llm import LLM, LLMError
from redline.evals.dataset import EVALS_DIR, Case, load_cases, materialize
from redline.evals.judge import judge_comment, load_labels

RESULTS_DIR = EVALS_DIR / "results"
LINE_WINDOW = 5  # a comment within this many lines of the bug is a candidate match
VARIANTS = {
    "diff-only": dict(use_context=False, use_critique=False),
    "context": dict(use_context=True, use_critique=False),
    "full": dict(use_context=True, use_critique=True),
}
# Two judges from different providers. Override with REDLINE_JUDGES in .env.
DEFAULT_JUDGES = "gemini/gemini-3.5-flash-lite,groq/openai/gpt-oss-20b"

console = Console()
app = typer.Typer(add_completion=False)


@dataclass
class CaseResult:
    case_id: str
    kind: str
    operator: str | None
    variant: str
    comments: int = 0
    caught: bool = False
    true_comments: int = 0
    disputed: list[dict] = field(default_factory=list)
    cost_usd: float = 0.0
    latency_s: float = 0.0
    error: str | None = None
    detail: list[dict] = field(default_factory=list)


def score_case(case: Case, variant: str, model: str, judges: list[LLM], labels, repo: Path, base: str, head: str, rpm):
    config = ReviewConfig(model=model, **VARIANTS[variant])
    llm = LLM(model, rpm=rpm)
    out = CaseResult(case.id, case.kind, case.operator, variant)
    try:
        result = review(repo, base, head, config, llm)
    except LLMError as exc:
        out.error = str(exc)
        return out
    out.comments = len(result.comments)
    out.cost_usd = result.cost_usd
    out.latency_s = result.latency_s
    for c in result.comments:
        entry = {"path": c.path, "line": c.line, "title": c.title, "body": c.body, "confidence": c.confidence}
        if case.kind == "seeded" and c.path == case.path and _near(c, case.bug_line):
            try:
                j = judge_comment(case, c, judges, labels)
            except LLMError as exc:
                out.error = f"judge: {exc}"
                return out
            entry.update(match=j.match, votes=j.votes, reasons=j.reasons, key=j.key)
            if j.match:
                out.true_comments += 1
            if j.disputed:
                out.disputed.append({"key": j.key, "case": case.id, "description": case.description, "bug_line": case.bug_line, **entry})
        else:
            entry["match"] = False
        out.detail.append(entry)
    out.caught = out.true_comments > 0
    return out


def _near(c, bug_line: int) -> bool:
    start = c.start_line or c.line
    return start - LINE_WINDOW <= bug_line <= c.line + LINE_WINDOW


def summarize(results: list[CaseResult]) -> dict:
    ok = [r for r in results if r.error is None]
    seeded = [r for r in ok if r.kind == "seeded"]
    clean = [r for r in ok if r.kind == "clean"]
    total_comments = sum(r.comments for r in ok)
    true_comments = sum(r.true_comments for r in ok)
    latencies = [r.latency_s for r in ok if r.latency_s > 0]
    return {
        "cases": len(ok),
        "errors": len(results) - len(ok),
        "recall": sum(r.caught for r in seeded) / len(seeded) if seeded else None,
        "precision": true_comments / total_comments if total_comments else None,
        "clean_flagged": sum(r.comments > 0 for r in clean) / len(clean) if clean else None,
        "fp_per_clean": sum(r.comments for r in clean) / len(clean) if clean else None,
        "comments": total_comments,
        "disputed": sum(len(r.disputed) for r in ok),
        "cost_per_case": sum(r.cost_usd for r in ok) / len(ok) if ok else 0.0,
        "p50_latency_s": statistics.median(latencies) if latencies else None,
    }


@app.command()
def run(
    lang: str = typer.Option("python"),
    model: str = typer.Option(None, help="Reviewer model. Defaults to $REDLINE_MODEL."),
    variants: str = typer.Option(",".join(VARIANTS), help="Comma-separated variants to run."),
    judges: str = typer.Option(None, help="Comma-separated judge models. Defaults to $REDLINE_JUDGES."),
    limit: int = typer.Option(0, help="Only run the first N cases (0 = all)."),
    workers: int = typer.Option(4, help="Cases reviewed in parallel."),
    rpm: int = typer.Option(15, help="Max requests per minute to the reviewer model."),
    judge_rpm: int = typer.Option(20, help="Max requests per minute to each judge model."),
) -> None:
    load_dotenv(find_dotenv(usecwd=True))
    model = model or os.environ.get("REDLINE_MODEL")
    if not model:
        raise typer.BadParameter("pass --model or set REDLINE_MODEL")
    judges = judges or os.environ.get("REDLINE_JUDGES") or DEFAULT_JUDGES
    chosen = [v.strip() for v in variants.split(",")]
    judge_llms = [LLM(m.strip(), rpm=judge_rpm) for m in judges.split(",")]
    labels = load_labels()

    cases = load_cases(lang)[: limit or None]
    console.print(f"Preparing {len(cases)} cases…")
    prepared = {c.id: materialize(c) for c in cases}  # sequential: clones and commits happen once

    started = time.time()
    results: list[CaseResult] = []
    errors_in_a_row = 0
    with Progress(console=console) as progress, ThreadPoolExecutor(workers) as pool:
        task = progress.add_task(f"Reviewing with {model}", total=len(cases) * len(chosen))
        futures = [
            pool.submit(score_case, c, v, model, judge_llms, labels, *prepared[c.id], rpm)
            for v in chosen
            for c in cases
        ]
        for future in as_completed(futures):
            r = future.result()
            results.append(r)
            progress.advance(task)
            errors_in_a_row = errors_in_a_row + 1 if r.error else 0
            if r.error:
                progress.console.print(f"[red]{r.case_id} ({r.variant}): {r.error}[/red]")
            if errors_in_a_row >= 6:
                progress.console.print("[bold red]Too many errors in a row (quota?). Stopping.[/bold red]")
                for f in futures:
                    f.cancel()
                break

    summary = {v: summarize([r for r in results if r.variant == v]) for v in chosen}
    print_table(model, summary)
    print_misses(results, chosen)
    disputed = [d for r in results for d in r.disputed]
    if disputed:
        console.print(f"\n[yellow]{len(disputed)} disputed judgement(s) need a tie-break (counted as misses for now).[/yellow]")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = RESULTS_DIR / f"{stamp}-{lang}-{model.replace('/', '_')}.json"
    out.write_text(
        __import__("json").dumps(
            {
                "lang": lang, "model": model, "judges": [j.model for j in judge_llms],
                "variants": chosen, "summary": summary, "elapsed_s": round(time.time() - started, 1),
                "results": [asdict(r) for r in sorted(results, key=lambda r: (r.variant, r.case_id))],
                "disputed": disputed,
            },
            indent=2,
        )
    )
    console.print(f"[dim]Saved {out}[/dim]")


def print_table(model: str, summary: dict) -> None:
    table = Table(title=f"Redline eval · {model}")
    for col in ("Variant", "Recall", "Precision", "Clean PRs flagged", "False alarms / clean PR", "Comments", "$/case", "p50 latency"):
        table.add_column(col, justify="right" if col != "Variant" else "left")
    pct = lambda x: "–" if x is None else f"{x:.0%}"  # noqa: E731
    for variant, s in summary.items():
        table.add_row(
            variant, pct(s["recall"]), pct(s["precision"]), pct(s["clean_flagged"]),
            "–" if s["fp_per_clean"] is None else f"{s['fp_per_clean']:.2f}",
            str(s["comments"]), f"${s['cost_per_case']:.4f}",
            "–" if s["p50_latency_s"] is None else f"{s['p50_latency_s']:.1f}s",
        )
    console.print(table)


def print_misses(results: list[CaseResult], variants: list[str]) -> None:
    for v in variants:
        missed = sorted(r.case_id for r in results if r.variant == v and r.kind == "seeded" and not r.caught and not r.error)
        console.print(f"[dim]{v}: missed {len(missed)} → {', '.join(missed) or 'none'}[/dim]")



@app.command()
def rescore(results_file: Path = typer.Argument(None, help="Defaults to the latest results file.")) -> None:
    """Re-apply labels.jsonl to saved results, without calling any model."""
    import json

    path = results_file or sorted(RESULTS_DIR.glob("*.json"))[-1]
    data = json.loads(path.read_text())
    labels = load_labels()
    results = []
    for raw in data["results"]:
        r = CaseResult(**raw)
        r.true_comments = 0
        r.disputed = []
        for entry in r.detail:
            if "key" not in entry:
                continue
            if entry["key"] in labels:
                entry["match"] = labels[entry["key"]]
            elif len(set(entry["votes"].values())) > 1:
                r.disputed.append({"key": entry["key"], "case": r.case_id, **entry})
            r.true_comments += bool(entry["match"])
        r.caught = r.true_comments > 0
        results.append(r)
    chosen = data["variants"]
    data["summary"] = {v: summarize([r for r in results if r.variant == v]) for v in chosen}
    data["results"] = [asdict(r) for r in results]
    data["disputed"] = [d for r in results for d in r.disputed]
    path.write_text(json.dumps(data, indent=2))
    print_table(data["model"], data["summary"])
    print_misses(results, chosen)
    console.print(f"[dim]{len(data['disputed'])} disputed left · updated {path.name}[/dim]")


if __name__ == "__main__":
    app()
