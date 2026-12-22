"""Commands people type in pull request comments, like `/ask why is this cached?`."""

from dataclasses import dataclass

COMMANDS = {
    "review": "Review the PR for bugs (inline comments with fixes).",
    "describe": "Write a summary and a table of changes into the PR description.",
    "ask": "Answer a question about the PR: `/ask why is the retry needed?`",
    "improve": "Suggest improvements that aren't bugs: readability, performance, idioms.",
    "docs": "Suggest docstrings and doc comments for changed functions.",
    "changelog": "Draft a CHANGELOG entry for this PR.",
    "test": "Write unit tests for the changed code (and run them, if a sandbox is set up).",
    "help": "List the commands.",
}


@dataclass(frozen=True)
class Command:
    name: str
    args: str = ""


def parse_command(body: str | None) -> Command | None:
    """A comment is a command only if its first line starts with a known `/command`."""
    if not body:
        return None
    first, _, rest = body.strip().partition("\n")
    if not first.startswith("/"):
        return None
    word, _, args = first[1:].partition(" ")
    name = word.strip().lower()
    if name not in COMMANDS:
        return None
    args = (args.strip() + ("\n" + rest.strip() if rest.strip() else "")).strip()
    return Command(name, args)


def help_text() -> str:
    rows = "\n".join(f"| `/{name}` | {text} |" for name, text in COMMANDS.items())
    return (
        f"**Redline commands**\n\n| Command | What it does |\n|---|---|\n{rows}\n\n"
        "Reply `/ask <question>` on one of Redline's inline comments to ask about that line."
    )
