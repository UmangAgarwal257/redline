"""Run the eval: review every case with each variant, score it, and print tables.

    uv run python -m redline.evals.run run --lang all --split test        # review, judge, score
    uv run python -m redline.evals.run rescore                              # re-apply labels, no model calls

Variants switch pipeline stages on and off, so the table shows what each
stage is worth:
    diff-only  the diff alone
    context    + related code found with tree-sitter
    full       + the critique pass (what users get)

Cases are planted bugs ("seeded"), real bugs from SWE-bench / Multi-SWE-bench
("real"), and untouched functions ("clean", where any comment is a false alarm).
"""

import json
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
from redline.core.llm import LLM, LLMError, PendingAnswer
from redline.evals.dataset import EVALS_DIR, Case, load_cases, materialize
from redline.evals.judge import judge_comment, load_labels

RESULTS_DIR = EVALS_DIR / "results"
LANGUAGES = ["python", "javascript", "typescript", "go", "rust", "java"]
LINE_WINDOW = 5  # a comment within this many lines of the bug is a candidate match
VARIANTS = {
    "diff-only": dict(use_context=False, use_critique=False),
    "context": dict(use_context=True, use_critique=False),
    "full": dict(use_context=True, use_critique=True),
}
# Two different judge models; both must agree. Override with REDLINE_JUDGES in .env.
DEFAULT_JUDGES = "anthropic/claude-sonnet-5-6,anthropic/claude-haiku-5-5"

console = Console()
app = typer.Typer(add_completion=False)


@dataclass
class CaseResult:
    case_id: str
    kind: str
    operator: str | None
    variant: str
    lang: str = ""
    split: str = ""
    comments: int = 0
    caught: bool = False
    true_comments: int = 0
    disputed: list[dict] = field(default_factory=list)
    cost_usd: float = 0.0
    latency_s: float = 0.0
    error: str | None = None
    pending: bool = False  # waiting for a manual answer (manual/ models)
    detail: list[dict] = field(default_factory=list)


def score_case(
    case: Case,
    variant: str,
    model: str,
    judges: list[LLM],
    labels,
    repo: Path,
    base: str,
    head: str,
    rpm,
    cached_only: bool = False,
):
    config = ReviewConfig(model=model, **VARIANTS[variant])
    llm = LLM(model, rpm=rpm, cache_only=cached_only)
    out = CaseResult(case.id, case.kind, case.operator, variant, case.lang, case.split)
    try:
        result = review(repo, base, head, config, llm)
    except PendingAnswer:
        out.pending = True
        out.error = "waiting for a manual answer"
        return out
    except LLMError as exc:
        out.error = str(exc)
        return out
    out.comments = len(result.comments)
    out.cost_usd = result.cost_usd
    out.latency_s = result.latency_s
    for c in result.comments:
        entry = {"path": c.path, "line": c.line, "title": c.title, "body": c.body, "confidence": c.confidence}
        if case.kind != "clean" and c.path == case.path and _near(c, case.target_lines):
            j = judge_comment(case, c, judges, labels)
            entry.update(match=j.match, votes=j.votes, reasons=j.reasons, key=j.key, missing=j.missing)
            out.true_comments += j.match
            if j.disputed:
                out.disputed.append(
                    {
                        "key": j.key,
                        "case": case.id,
                        "description": case.description or case.title,
                        "bug_lines": case.target_lines,
                        **entry,
                    }
                )
        else:
            entry["match"] = False
        out.detail.append(entry)
    out.caught = out.true_comments > 0
    return out


def _near(c, bug_lines: list[int]) -> bool:
    start = c.start_line or c.line
    return any(start - LINE_WINDOW <= n <= c.line + LINE_WINDOW for n in bug_lines)


def summarize(results: list[CaseResult]) -> dict:
    ok = [r for r in results if r.error is None]
    seeded = [r for r in ok if r.kind == "seeded"]
    real = [r for r in ok if r.kind == "real"]
    clean = [r for r in ok if r.kind == "clean"]
    total_comments = sum(r.comments for r in ok)
    latencies = [r.latency_s for r in ok if r.latency_s > 0]

    def rate(rs):
        return sum(r.caught for r in rs) / len(rs) if rs else None

    return {
        "cases": len(ok),
        "errors": sum(1 for r in results if r.error and not r.pending),
        "pending": sum(1 for r in results if r.pending),
        "recall_seeded": rate(seeded),
        "recall_real": rate(real),
        "n_seeded": len(seeded),
        "n_real": len(real),
        "precision": sum(r.true_comments for r in ok) / total_comments if total_comments else None,
        "clean_flagged": sum(r.comments > 0 for r in clean) / len(clean) if clean else None,
        "fp_per_clean": sum(r.comments for r in clean) / len(clean) if clean else None,
        "n_clean": len(clean),
        "comments": total_comments,
        "disputed": sum(len(r.disputed) for r in ok),
        "cost_per_case": sum(r.cost_usd for r in ok) / len(ok) if ok else 0.0,
        "p50_latency_s": statistics.median(latencies) if latencies else None,
    }


def summarize_all(results: list[CaseResult], variants: list[str]) -> dict:
    """{variant: {"all": summary, "<lang>": summary, ...}}"""
    out: dict = {}
    for v in variants:
        rs = [r for r in results if r.variant == v]
        out[v] = {"all": summarize(rs)}
        for lang in sorted({r.lang for r in rs}):
            out[v][lang] = summarize([r for r in rs if r.lang == lang])
    return out


def select_cases(lang: str, split: str, kinds: str, limit: int = 0) -> list[Case]:
    langs = LANGUAGES if lang == "all" else [x.strip() for x in lang.split(",")]
    wanted = {k.strip() for k in kinds.split(",")}
    cases = []
    for name in langs:
        chosen = [c for c in load_cases(name) if c.kind in wanted and (split == "all" or c.split == split)]
        cases += chosen[: limit or None]
    return cases


@app.command()
def run(
    lang: str = typer.Option("python", help="A language, a comma-separated list, or 'all'."),
    split: str = typer.Option("all", help="dev, test or all."),
    kinds: str = typer.Option("seeded,real,clean", help="Which case kinds to include."),
    model: str = typer.Option(None, help="Reviewer model. Defaults to $REDLINE_MODEL. 'manual/<name>' = answers from files."),
    variants: str = typer.Option("full", help="Comma-separated variants: diff-only, context, full."),
    judges: str = typer.Option(None, help="Comma-separated judge models. Defaults to $REDLINE_JUDGES."),
    limit: int = typer.Option(0, help="Only the first N cases per language (0 = all)."),
    workers: int = typer.Option(4, help="Cases reviewed in parallel."),
    rpm: int = typer.Option(15, help="Max requests per minute to the reviewer model."),
    judge_rpm: int = typer.Option(15, help="Max requests per minute to each judge model."),
    tag: str = typer.Option("", help="Label for this run, kept in the results file (e.g. 'prompt-v2')."),
    cached_only: bool = typer.Option(False, "--cached-only", help="Score only reviews already cached; the rest are pending."),
) -> None:
    load_dotenv(find_dotenv(usecwd=True))
    model = model or os.environ.get("REDLINE_MODEL")
    if not model:
        raise typer.BadParameter("pass --model or set REDLINE_MODEL")
    judges = judges or os.environ.get("REDLINE_JUDGES") or DEFAULT_JUDGES
    chosen = [v.strip() for v in variants.split(",")]
    judge_llms = [LLM(m.strip(), rpm=judge_rpm) for m in judges.split(",")]
    labels = load_labels()

    cases = select_cases(lang, split, kinds, limit)
    console.print(f"Preparing {len(cases)} cases…")
    prepared = {c.id: materialize(c) for c in cases}  # sequential: fetches and commits happen once

    started = time.time()
    results: list[CaseResult] = []
    errors_in_a_row = 0
    manual = model.startswith("manual/")
    with Progress(console=console) as progress, ThreadPoolExecutor(workers) as pool:
        task = progress.add_task(f"Reviewing with {model}", total=len(cases) * len(chosen))
        futures = [
            pool.submit(score_case, c, v, model, judge_llms, labels, *prepared[c.id], rpm, cached_only)
            for v in chosen
            for c in cases
        ]
        for future in as_completed(futures):
            r = future.result()
            results.append(r)
            progress.advance(task)
            real_error = bool(r.error) and not r.pending
            errors_in_a_row = errors_in_a_row + 1 if real_error else 0
            if real_error:
                progress.console.print(f"[red]{r.case_id} ({r.variant}): {r.error}[/red]")
            if errors_in_a_row >= 6 and not (manual or cached_only):
                progress.console.print("[bold red]Too many errors in a row (quota?). Stopping.[/bold red]")
                for f in futures:
                    f.cancel()
                break

    summary = summarize_all(results, chosen)
    print_tables(model, summary)
    print_misses(results, chosen)
    disputed = [d for r in results for d in r.disputed]
    pending = sum(r.pending for r in results)
    if pending:
        console.print(
            f"\n[yellow]{pending} case(s) are pending (not cached, or waiting for manual answers). "
            "Run again to fill them in.[/yellow]"
        )
    if disputed:
        console.print(f"\n[yellow]{len(disputed)} disputed judgement(s) need a tie-break (counted as misses for now).[/yellow]")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = RESULTS_DIR / f"{stamp}-{lang.replace(',', '+')}-{split}-{model.replace('/', '_')}.json"
    out.write_text(
        json.dumps(
            {
                "lang": lang,
                "split": split,
                "kinds": kinds,
                "model": model,
                "tag": tag,
                "judges": [j.model for j in judge_llms],
                "variants": chosen,
                "summary": summary,
                "elapsed_s": round(time.time() - started, 1),
                "results": [asdict(r) for r in sorted(results, key=lambda r: (r.variant, r.case_id))],
                "disputed": disputed,
            },
            indent=2,
        )
    )
    console.print(f"[dim]Saved {out}[/dim]")


def print_tables(model: str, summary: dict) -> None:
    def pct(x):
        return "–" if x is None else f"{x:.0%}"

    for variant, by_lang in summary.items():
        table = Table(title=f"Redline eval · {model} · {variant}")
        for col in (
            "Language",
            "Planted bugs caught",
            "Real bugs caught",
            "Precision",
            "Clean PRs flagged",
            "Comments",
            "$/case",
            "p50 latency",
        ):
            table.add_column(col, justify="left" if col == "Language" else "right")
        for lang, s in sorted(by_lang.items(), key=lambda kv: (kv[0] == "all", kv[0])):
            table.add_row(
                "[bold]all[/bold]" if lang == "all" else lang,
                f"{pct(s['recall_seeded'])} ({s['n_seeded']})",
                f"{pct(s['recall_real'])} ({s['n_real']})",
                pct(s["precision"]),
                f"{pct(s['clean_flagged'])} ({s['n_clean']})",
                str(s["comments"]),
                f"${s['cost_per_case']:.4f}",
                "–" if s["p50_latency_s"] is None else f"{s['p50_latency_s']:.1f}s",
            )
        console.print(table)


def print_misses(results: list[CaseResult], variants: list[str]) -> None:
    for v in variants:
        missed = sorted(r.case_id for r in results if r.variant == v and r.kind != "clean" and not r.caught and not r.error)
        console.print(f"[dim]{v}: missed {len(missed)}[/dim]")


@app.command()
def rescore(results_file: Path = typer.Argument(None, help="Defaults to the latest results file.")) -> None:
    """Re-apply labels.jsonl to saved results, without calling any model."""
    path = results_file or sorted(RESULTS_DIR.glob("[0-9]*.json"))[-1]
    data = json.loads(path.read_text())
    labels = load_labels()
    results = []
    for raw in data["results"]:
        r = CaseResult(**{k: v for k, v in raw.items() if k in CaseResult.__dataclass_fields__})
        r.true_comments = 0
        r.disputed = []
        for entry in r.detail:
            if "key" not in entry:
                continue
            votes, missing = entry.get("votes", {}), entry.get("missing", [])
            if entry["key"] in labels:
                entry["match"] = labels[entry["key"]]
            else:
                entry["match"] = bool(votes) and not missing and all(votes.values())
                if len(set(votes.values())) > 1 or (missing and (not votes or any(votes.values()))):
                    r.disputed.append({"key": entry["key"], "case": r.case_id, **entry})
            r.true_comments += bool(entry["match"])
        r.caught = r.true_comments > 0
        results.append(r)
    chosen = data["variants"]
    data["summary"] = summarize_all(results, chosen)
    data["results"] = [asdict(r) for r in results]
    data["disputed"] = [d for r in results for d in r.disputed]
    path.write_text(json.dumps(data, indent=2))
    print_tables(data["model"], data["summary"])
    print_misses(results, chosen)
    console.print(f"[dim]{len(data['disputed'])} disputed left · updated {path.name}[/dim]")


if __name__ == "__main__":
    app()
