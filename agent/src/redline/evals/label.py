"""Tie-break disputed judgements.

    uv run python -m redline.evals.label show          # list disputes from the latest run
    uv run python -m redline.evals.label set KEY yes "reason"

Decisions are appended to agent/evals/labels.jsonl, which is committed, so
anyone re-running the eval gets the same answers.
"""

import json
from datetime import date

import typer
from rich.console import Console
from rich.panel import Panel

from redline.evals.judge import LABELS_FILE, load_labels
from redline.evals.run import RESULTS_DIR

console = Console()
app = typer.Typer(add_completion=False)


@app.command()
def show() -> None:
    """Print every disputed judgement from the most recent review run (files named <date>-...json)."""
    files = sorted(RESULTS_DIR.glob("[0-9]*.json"))
    if not files:
        console.print("No results yet.")
        raise typer.Exit()
    data = json.loads(files[-1].read_text())
    labels = load_labels()
    pending = [d for d in data["disputed"] if d["key"] not in labels]
    console.print(f"{files[-1].name}: {len(pending)} disputed judgement(s) without a label")
    for d in pending:
        votes = ", ".join(f"{m.split('/')[-1]}={'yes' if v else 'no'}" for m, v in d["votes"].items())
        reasons = "\n".join(f"[dim]{m.split('/')[-1]}: {r}[/dim]" for m, r in d["reasons"].items())
        console.print(
            Panel(
                f"[bold]Planted:[/bold] {d['description']} (line {d.get('bug_line', '?')})\n"
                f"[bold]Comment[/bold] at line {d['line']}: {d['title']}\n{d['body']}\n\n{votes}\n{reasons}",
                title=f"{d['case']} · key {d['key']}",
                title_align="left",
            )
        )


@app.command("set")
def set_label(key: str, verdict: str, note: str = typer.Argument("")) -> None:
    """Record whether comment KEY identifies the planted bug (yes/no)."""
    same_bug = verdict.lower() in {"yes", "y", "true", "1"}
    with LABELS_FILE.open("a") as f:
        f.write(json.dumps({"key": key, "same_bug": same_bug, "note": note, "date": date.today().isoformat()}) + "\n")
    console.print(f"Labelled {key}: {'yes' if same_bug else 'no'}")


if __name__ == "__main__":
    app()
