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
    model: str = typer.Option(None, help="LiteLLM model id, e.g. anthropic/claude-sonnet-5-6. Defaults to $REDLINE_MODEL."),
    context: bool = typer.Option(True, help="Pull in related code from the repo."),
    critique: bool = typer.Option(False, help="Run the second pass that drops weak comments. Off by default."),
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
def run(host: str = "0.0.0.0", port: int = typer.Option(None, help="Defaults to $PORT, then 8000.")) -> None:
    """Run the webhook server and a worker together, for hosting on a single web service."""
    from redline.server import main as server_main

    server_main(host=host, port=port)


@app.command()
def worker() -> None:
    """Run a worker that reviews queued pull requests."""
    from redline.worker import main as worker_main

    worker_main()


keys_app = typer.Typer(help="Each account's own AI model and API key (bring your own key).")
app.add_typer(keys_app, name="keys")


def _find_installation(account: str) -> tuple[int, str]:
    """An installation id and account login from either one, using the GitHub App's credentials."""
    from redline.github.auth import AppCredentials, list_installations

    found = list_installations(AppCredentials.from_env())
    for inst in found:
        login = inst.get("account", {}).get("login", "")
        if str(inst["id"]) == account or login.lower() == account.lower():
            return inst["id"], login
    known = ", ".join(f"{i.get('account', {}).get('login', '?')} ({i['id']})" for i in found) or "none"
    raise typer.BadParameter(f"Redline isn't installed on {account!r}. Installed on: {known}")


def _check_key(model: str, api_key: str) -> None:
    """One tiny request, so a wrong key or model name fails now instead of on someone's PR."""
    import litellm

    try:
        litellm.completion(model=model, api_key=api_key, messages=[{"role": "user", "content": "Reply with OK."}], max_tokens=16)
    except Exception as exc:  # noqa: BLE001  any provider error means the key or model doesn't work
        console.print(f"[red]The key didn't work with {model}:[/red] {type(exc).__name__}: {str(exc)[:300]}")
        raise typer.Exit(1) from exc


@keys_app.command("set")
def keys_set(
    account: str = typer.Argument(..., help="The GitHub account or organization (or installation id)."),
    model: str = typer.Option(..., help="LiteLLM model id, e.g. anthropic/claude-sonnet-5-6."),
    check: bool = typer.Option(True, help="Make one tiny request first to check the key works."),
) -> None:
    """Store an account's model and API key. The key is asked for, never passed on the command line."""
    from redline import db, installations

    try:
        model = installations.validate_model(model)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    installation_id, login = _find_installation(account)
    api_key = typer.prompt(f"API key for {model}", hide_input=True).strip()
    if check:
        _check_key(model, api_key)
    conn = db.connect()
    db.init_schema(conn)
    installations.save(conn, installation_id, login, model, api_key)
    console.print(f"[green]Saved.[/green] Reviews for {login} now use {model} with its own key.")


@keys_app.command("list")
def keys_list() -> None:
    """Accounts with their own model and key. Keys are never shown."""
    from redline import db

    conn = db.connect()
    db.init_schema(conn)
    rows = db.list_installations(conn)
    if not rows:
        fallback = os.environ.get("REDLINE_MODEL")
        console.print(f"No accounts have their own key. Everyone uses {fallback or 'nothing: set REDLINE_MODEL or add a key'}.")
    for r in rows:
        console.print(
            f"{r['account'] or '?'} (installation {r['installation_id']}): {r['model']}, "
            f"key stored, updated {r['updated_at']:%Y-%m-%d}"
        )


@keys_app.command("remove")
def keys_remove(account: str = typer.Argument(..., help="The GitHub account or organization (or installation id).")) -> None:
    """Delete an account's stored model and key."""
    from redline import db

    conn = db.connect()
    db.init_schema(conn)
    target = next(
        (
            r
            for r in db.list_installations(conn)
            if str(r["installation_id"]) == account or r["account"].lower() == account.lower()
        ),
        None,
    )
    if target is None or not db.delete_installation(conn, target["installation_id"]):
        console.print(f"No stored key for {account}.")
        raise typer.Exit(1)
    console.print(f"Deleted the stored key for {target['account'] or account}.")


@app.command("feedback")
def feedback_cmd() -> None:
    """How people reacted to Redline's comments, per model (collected when pull requests close)."""
    from rich.table import Table

    from redline import db

    conn = db.connect()
    db.init_schema(conn)
    rows = db.feedback_summary(conn)
    if not rows:
        console.print("No feedback yet. It's collected when a pull request with Redline comments closes.")
        return
    table = Table(title="Feedback on Redline's comments")
    for col in ("Model", "Kind", "Comments", "👍", "👎", "Fixes suggested", "Fixes committed"):
        table.add_column(col, justify="left" if col in ("Model", "Kind") else "right")
    for r in rows:
        rate = f" ({r['applied'] / r['suggestions']:.0%})" if r["suggestions"] else ""
        table.add_row(
            r["model"],
            r["kind"],
            str(r["comments"]),
            str(r["thumbs_up"]),
            str(r["thumbs_down"]),
            str(r["suggestions"]),
            f"{r['applied']}{rate}",
        )
    console.print(table)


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
    console.print(f"[dim]{result.model} · {result.calls} calls{cached} · ${result.cost_usd:.4f} · {result.latency_s:.1f}s[/dim]")


def _lexer(path: str) -> str:
    return {"py": "python", "js": "javascript", "ts": "typescript", "tsx": "tsx", "go": "go", "rs": "rust", "java": "java"}.get(
        path.rsplit(".", 1)[-1], "text"
    )


def main() -> None:
    app()
