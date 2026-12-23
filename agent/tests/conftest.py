import subprocess
from pathlib import Path

import pytest


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture(autouse=True)
def isolated_spend_ledger(tmp_path, monkeypatch):
    """Tests must never add to the real spending ledger or hit a real cap."""
    monkeypatch.setenv("REDLINE_SPEND_LEDGER", str(tmp_path / "spend.json"))
    monkeypatch.delenv("REDLINE_MAX_SPEND_USD", raising=False)


@pytest.fixture
def make_repo(tmp_path: Path):
    """Build a tiny git repo: a base commit on main, then a 'PR' branch with changes.

    Returns (repo_path, base_ref, head_ref).
    """

    def _make(base_files: dict[str, str], head_files: dict[str, str | None]):
        repo = tmp_path / "repo"
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        git(repo, "config", "user.email", "test@example.com")
        git(repo, "config", "user.name", "Test")
        for name, content in base_files.items():
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_text(content)
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "base")
        git(repo, "checkout", "-q", "-b", "pr")
        for name, content in head_files.items():
            if content is None:
                (repo / name).unlink()
            else:
                (repo / name).parent.mkdir(parents=True, exist_ok=True)
                (repo / name).write_text(content)
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "change")
        return repo, "main", "pr"

    return _make
