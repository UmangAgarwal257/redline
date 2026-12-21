"""Command-line entry point: `redline review --repo PATH --base main --head my-branch`."""

import os
from pathlib import Path

import typer
from dotenv import find_dotenv, load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax

from redline.core.engine import ReviewConfig, review
from redline.core.llm import LLMError
from redline.core.models import ReviewResult

app = typer.Typer(add_completion=False, help="Redline: an AI pull request reviewer.")
console = Console()

SEVERITY_STYLE = {"critical": "bold red", "major": "yellow", "minor": "cyan"}


@app.callback()
def _load_env() -> None:
    load_dotenv(find_dotenv(usecwd=True))


@app.command("review")
def review_cmd(
    repo: Path = typer.Option(Path("."), help="Path to the git repository."),
    base: str = typer.Option("main", help="Branch or commit the PR merges into."),
    head: str = typer.Option("HEAD", help="Branch or commit with the changes."),
    model: str = typer.Option(None, help="LiteLLM model id, e.g. gemini/gemini-3.5-flash-lite. Defaults to $REDLINE_MODEL."),
    context: bool = typer.Option(True, help="Pull in related code from the repo."),
    critique: bool = typer.Option(True, help="Run the second pass that drops weak comments."),
    min_confidence: float = typer.Option(0.6, help="Drop comments less confident than this."),
    max_comments: int = typer.Option(5, help="Post at most this many comments."),
    as_json: bool = typer.Option(False, "--json", help="Print the raw result as JSON."),
    show_dropped: bool = typer.Option(False, help="Also list comments that were filtered out."),
) -> None:
    """Review the changes between BASE and HEAD."""
    model = model or os.environ.get("REDLINE_MODEL")
    if not model:
        raise typer.BadParameter("pass --model or set REDLINE_MODEL in .env")
    config = ReviewConfig(
        model=model,
        use_context=context,
        use_critique=critique,
        min_confidence=min_confidence,
        max_comments=max_comments,
    )
    try:
        result = review(repo.resolve(), base, head, config)
    except LLMError as exc:
        console.print(f"[bold red]Model call failed:[/bold red] {exc}")
        raise typer.Exit(1) from None
    if as_json:
        print(result.model_dump_json(indent=2))
    else:
        print_result(result, show_dropped)


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8000) -> None:
    """Run the webhook server that GitHub sends pull request events to."""
    import uvicorn

    from redline.api import create_app

    uvicorn.run(create_app(), host=host, port=port)


@app.command()
def worker() -> None:
    """Run a worker that reviews queued pull requests."""
    from redline.worker import main as worker_main

    worker_main()


def print_result(result: ReviewResult, show_dropped: bool) -> None:
    if not result.comments:
        console.print("[green]No problems found.[/green]")
    for c in result.comments:
        where = f"{c.path}:{c.start_line}-{c.line}" if c.start_line else f"{c.path}:{c.line}"
        style = SEVERITY_STYLE[c.severity]
        body = f"{c.body}\n\n[dim]{c.category} · confidence {c.confidence:.2f}[/dim]"
        console.print(Panel(body, title=f"[{style}]{c.severity}[/{style}] {c.title}", subtitle=where, title_align="left"))
        if c.suggested_fix:
            console.print(Syntax(c.suggested_fix, _lexer(c.path), theme="ansi_dark", line_numbers=False))
    if show_dropped and result.dropped:
        console.rule("[dim]dropped[/dim]")
        for d in result.dropped:
            console.print(f"[dim]- {d.comment.path}:{d.comment.line} {d.comment.title} ({d.reason})[/dim]")
    cached = f", {result.cached_calls} cached" if result.cached_calls else ""
    console.print(
        f"[dim]{result.model} · {result.calls} calls{cached} · "
        f"${result.cost_usd:.4f} · {result.latency_s:.1f}s[/dim]"
    )


def _lexer(path: str) -> str:
    return {"py": "python", "js": "javascript", "ts": "typescript", "tsx": "tsx", "go": "go", "rs": "rust", "java": "java"}.get(
        path.rsplit(".", 1)[-1], "text"
    )


def main() -> None:
    app()
