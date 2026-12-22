"""Build eval cases from real open-source code.

Every case is a pull request that *adds one function* taken from a real repo:
- seeded: the added function contains one planted bug at a known line.
- clean:  the added function is untouched, so any comment is a false alarm.

Cases are stored as JSONL (one JSON object per line) under agent/evals/data/,
and turned into real git commits on demand by `materialize`, using git's
low-level commands so nothing is checked out and cases can run in parallel.
"""

import hashlib
import os
import random
import subprocess
from pathlib import Path
from typing import Literal

import typer
from pydantic import BaseModel
from rich.console import Console

from redline.core.grammar import function_name, grammar, parse, walk
from redline.core.lang import detect_language, is_ignored
from redline.evals.mutate import OPERATORS, Mutation, find_mutations

EVALS_DIR = Path(__file__).resolve().parents[3] / "evals"
# Case files and labels live in a private, separately versioned folder (see evals/README.md).
PRIVATE_DIR = EVALS_DIR / "private"
DATA_DIR = PRIVATE_DIR / "data"
WORKSPACE = EVALS_DIR / "workspace"

# Small, well-tested projects with plenty of self-contained functions.
REPOS: dict[str, list[tuple[str, str]]] = {
    "python": [
        ("more-itertools", "https://github.com/more-itertools/more-itertools"),
        ("click", "https://github.com/pallets/click"),
        ("requests", "https://github.com/psf/requests"),
    ],
    "javascript": [
        ("express", "https://github.com/expressjs/express"),
        ("dayjs", "https://github.com/iamkun/dayjs"),
    ],
    "typescript": [
        ("zod", "https://github.com/colinhacks/zod"),
        ("ky", "https://github.com/sindresorhus/ky"),
    ],
    "go": [
        ("cobra", "https://github.com/spf13/cobra"),
        ("chi", "https://github.com/go-chi/chi"),
    ],
    "rust": [
        ("bytes", "https://github.com/tokio-rs/bytes"),
        ("fd", "https://github.com/sharkdp/fd"),
    ],
    "java": [
        ("gson", "https://github.com/google/gson"),
        ("jsoup", "https://github.com/jhy/jsoup"),
    ],
}

SKIP_DIRS = {
    "test",
    "tests",
    "testing",
    "__tests__",
    "__mocks__",
    "testdata",
    "e2e",
    "docs",
    "doc",
    "examples",
    "example",
    "benchmarks",
    "benches",
    "bench",
    "scripts",
    "fixtures",
    "vendor",
    "dist",
    "build",
}
MIN_LINES, MAX_LINES = 6, 60

console = Console()
app = typer.Typer(add_completion=False)


class Case(BaseModel):
    id: str
    kind: Literal["seeded", "clean", "real"]
    lang: str
    repo: str
    url: str
    commit: str
    path: str
    function: str
    start_line: int  # first line of the function (with decorators) in the original file
    end_line: int
    operator: str | None = None
    description: str | None = None
    bug_line: int | None = None  # line of the planted bug in the PR's version of the file
    original_line: str | None = None
    mutated_line: str | None = None
    # Real bugs (kind="real"): a PR that reverses a real fix, so it reintroduces the bug.
    source: str | None = None  # e.g. "swe-bench-verified", "multi-swe-bench"
    title: str | None = None  # the issue or fix PR title
    fix_patch: str | None = None  # the real fix; the case's PR is its reverse
    bug_lines: list[int] | None = None  # lines in the PR's version where the bug is

    @property
    def split(self) -> str:
        """Fixed half of the cases: tune prompts on "dev", report "test"."""
        return "test" if int(hashlib.sha1(self.id.encode()).hexdigest()[:8], 16) % 2 else "dev"

    @property
    def target_lines(self) -> list[int]:
        return self.bug_lines or ([self.bug_line] if self.bug_line else [])


# ---------------------------------------------------------------- repositories


def git(repo: Path, *args: str, input: bytes | None = None, env: dict | None = None) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        input=input,
        capture_output=True,
        check=True,
        env={**os.environ, **(env or {})},
    )
    return result.stdout.decode().strip()


def ensure_repo(name: str, url: str, commit: str | None = None) -> tuple[Path, str]:
    """Fetch one commit of a repo into the workspace (default: its latest). Returns (path, sha).

    Fetching single commits with --depth 1 keeps big projects (Django, Vue) cheap:
    no history and no other branches are downloaded.
    """
    path = WORKSPACE / name
    if not (path / ".git").exists():
        path.mkdir(parents=True, exist_ok=True)
        git(path, "init", "-q")
        git(path, "remote", "add", "origin", url)
    if commit:
        try:
            git(path, "cat-file", "-e", f"{commit}^{{commit}}")
        except subprocess.CalledProcessError:
            git(path, "fetch", "-q", "--depth", "1", "--no-tags", "origin", commit)
        return path, commit
    try:
        return path, git(path, "rev-parse", "refs/redline/latest")
    except subprocess.CalledProcessError:
        git(path, "fetch", "-q", "--depth", "1", "--no-tags", "origin", "HEAD")
        sha = git(path, "rev-parse", "FETCH_HEAD")
        git(path, "update-ref", "refs/redline/latest", sha)
        return path, sha


# ------------------------------------------------------------------- building


def _skip_path(path: str) -> bool:
    parts = Path(path).parts
    name = parts[-1]
    return (
        is_ignored(path)
        or any(p.lower() in SKIP_DIRS for p in parts[:-1])
        or name.startswith("test_")
        or name.endswith(
            (
                "_test.py",
                "_test.go",
                ".test.ts",
                ".test.js",
                ".spec.ts",
                ".spec.js",
                "Test.java",
                "Tests.java",
                ".d.ts",
                ".min.js",
            )
        )
        or name in {"setup.py", "conftest.py", "noxfile.py"}
    )


def candidate_functions(repo: Path, commit: str, lang: str):
    """Yield (path, name, start_line, end_line, source, mutations) for reviewable functions."""
    g = grammar(lang)
    for path in git(repo, "ls-tree", "-r", "--name-only", commit).splitlines():
        if detect_language(path) != lang or _skip_path(path):
            continue
        source = subprocess.run(["git", "-C", str(repo), "show", f"{commit}:{path}"], capture_output=True).stdout
        root = parse(lang, source)
        if root is None or root.has_error:
            continue
        for node in walk(root):
            if node.type not in g.functions or _inside_function(node, g):
                continue
            name = function_name(node)
            if not name or name.lower().startswith("test") or name.startswith("__") or _in_test_module(node):
                continue
            outer = node.parent if node.parent is not None and node.parent.type == "decorated_definition" else node
            start, end = outer.start_point[0] + 1, outer.end_point[0] + 1
            if not MIN_LINES <= end - start + 1 <= MAX_LINES:
                continue
            yield path, name, start, end, source, find_mutations(lang, source, node)


def _in_test_module(node) -> bool:
    """Rust keeps unit tests inside the source file, in `mod tests { ... }`."""
    parent = node.parent
    while parent is not None:
        if parent.type == "mod_item":
            name = parent.child_by_field_name("name")
            if name is not None and name.text in (b"tests", b"test"):
                return True
        parent = parent.parent
    return False


def _inside_function(node, g) -> bool:
    parent = node.parent
    while parent is not None:
        if parent.type in g.functions:
            return True
        parent = parent.parent
    return False


def build_cases(lang: str, seeded: int, clean: int, seed: int) -> list[Case]:
    rng = random.Random(seed)
    pool: list[tuple] = []  # (repo name, url, commit, path, func, start, end, source, mutations)
    for name, url in REPOS[lang]:
        repo, commit = ensure_repo(name, url)
        found = [(name, url, commit, *fn) for fn in candidate_functions(repo, commit, lang)]
        console.print(f"  {name}@{commit[:8]}: {len(found)} candidate functions")
        pool.extend(found)
    rng.shuffle(pool)

    cases: list[Case] = []
    used: set[tuple[str, str, str]] = set()

    # Seeded: cycle through operators so no single bug type dominates, and
    # alternate repos so no single project dominates.
    operators = [op for op in OPERATORS if any(m.operator == op for *_, ms in pool for m in ms)]
    rng.shuffle(operators)
    attempts = 0
    while sum(c.kind == "seeded" for c in cases) < seeded and attempts < seeded * 20:
        op = operators[attempts % len(operators)]
        attempts += 1
        for entry in pool:
            name, url, commit, path, func, start, end, source, mutations = entry
            if (name, path, func) in used:
                continue
            options = [m for m in mutations if m.operator == op]
            if not options:
                continue
            m = rng.choice(options)
            used.add((name, path, func))
            cases.append(_seeded_case(lang, len(cases), entry, m))
            break

    for entry in pool:
        if sum(c.kind == "clean" for c in cases) >= clean:
            break
        name, url, commit, path, func, start, end, *_ = entry
        if (name, path, func) in used:
            continue
        used.add((name, path, func))
        cases.append(
            Case(
                id=f"{lang}-{len(cases):03d}-clean",
                kind="clean",
                lang=lang,
                repo=name,
                url=url,
                commit=commit,
                path=path,
                function=func,
                start_line=start,
                end_line=end,
            )
        )
    return cases


def _seeded_case(lang: str, index: int, entry: tuple, m: Mutation) -> Case:
    name, url, commit, path, func, start, end, source, _ = entry
    original = source.decode(errors="replace").splitlines()
    mutated = m.apply(source).decode(errors="replace").splitlines()
    return Case(
        id=f"{lang}-{index:03d}-{m.operator}",
        kind="seeded",
        lang=lang,
        repo=name,
        url=url,
        commit=commit,
        path=path,
        function=func,
        start_line=start,
        end_line=end,
        operator=m.operator,
        description=m.description,
        bug_line=m.line,
        original_line=original[m.line - 1].strip(),
        mutated_line=mutated[m.line - 1].strip() if m.line - 1 < len(mutated) else "",
    )


# --------------------------------------------------------------- materializing


def materialize(case: Case) -> tuple[Path, str, str]:
    """Create the case's base and head commits in its repo. Returns (repo, base_sha, head_sha)."""
    if case.kind == "real":
        return _materialize_real(case)
    repo, commit = ensure_repo(case.repo, case.url, case.commit)
    source = subprocess.run(["git", "-C", str(repo), "show", f"{commit}:{case.path}"], capture_output=True, check=True).stdout
    lines = source.splitlines(keepends=True)
    base_content = b"".join(lines[: case.start_line - 1] + lines[case.end_line :])
    head_content = source
    if case.kind == "seeded":
        m = _find_mutation(case, source)
        head_content = m.apply(source)
    base = _commit_file(repo, commit, case.path, base_content, f"{case.id}: base")
    head = _commit_file(repo, base, case.path, head_content, f"Add {case.function}")
    return repo, base, head


def _materialize_real(case: Case) -> tuple[Path, str, str]:
    """base = the buggy commit with the real fix applied; head = the buggy code again.

    So the PR (base -> head) undoes the fix: it reintroduces the real bug.
    """
    repo, buggy = ensure_repo(case.repo, case.url, case.commit)
    env = _commit_env(repo, case.id)
    try:
        git(repo, "read-tree", buggy, env=env)
        git(repo, "apply", "--cached", "--whitespace=nowarn", "-", input=case.fix_patch.encode(), env=env)
        fixed_tree = git(repo, "write-tree", env=env)
    finally:
        Path(env["GIT_INDEX_FILE"]).unlink(missing_ok=True)
    fixed = git(repo, "commit-tree", fixed_tree, "-p", buggy, "-m", f"{case.id}: fixed", env=env)
    head = git(repo, "commit-tree", f"{buggy}^{{tree}}", "-p", fixed, "-m", case.title or case.id, env=env)
    return repo, fixed, head


def _commit_env(repo: Path, key: str) -> dict:
    return {
        "GIT_INDEX_FILE": str(repo / ".git" / f"redline-index-{os.getpid()}-{abs(hash(key))}"),
        "GIT_AUTHOR_NAME": "redline-eval",
        "GIT_AUTHOR_EMAIL": "eval@redline.invalid",
        "GIT_COMMITTER_NAME": "redline-eval",
        "GIT_COMMITTER_EMAIL": "eval@redline.invalid",
        "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z",
        "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z",
    }


def _find_mutation(case: Case, source: bytes) -> Mutation:
    for m in find_mutations(case.lang, source):
        if m.operator == case.operator and m.line == case.bug_line and m.description == case.description:
            return m
    raise ValueError(f"{case.id}: planted bug no longer applies to {case.path}@{case.commit[:8]}")


def _commit_file(repo: Path, parent: str, path: str, content: bytes, message: str) -> str:
    """Commit one changed file on top of `parent` without touching the working tree."""
    blob = git(repo, "hash-object", "-w", "--stdin", input=content)
    index = repo / ".git" / f"redline-index-{os.getpid()}-{abs(hash((parent, path, blob)))}"
    env = {
        "GIT_INDEX_FILE": str(index),
        "GIT_AUTHOR_NAME": "redline-eval",
        "GIT_AUTHOR_EMAIL": "eval@redline.invalid",
        "GIT_COMMITTER_NAME": "redline-eval",
        "GIT_COMMITTER_EMAIL": "eval@redline.invalid",
        "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z",
        "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z",
    }
    try:
        git(repo, "read-tree", parent, env=env)
        git(repo, "update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", env=env)
        tree = git(repo, "write-tree", env=env)
        return git(repo, "commit-tree", tree, "-p", parent, "-m", message, env=env)
    finally:
        index.unlink(missing_ok=True)


def load_cases(lang: str) -> list[Case]:
    """All cases for a language: planted bugs and clean PRs, plus real bugs if built."""
    cases = []
    for path in (DATA_DIR / f"{lang}.jsonl", DATA_DIR / f"{lang}-real.jsonl"):
        if path.exists():
            cases += [Case.model_validate_json(line) for line in path.read_text().splitlines() if line.strip()]
    return cases


@app.command()
def build(
    lang: str = typer.Option("python"),
    seeded: int = typer.Option(30, help="Cases with one planted bug."),
    clean: int = typer.Option(10, help="Cases with no bug."),
    seed: int = typer.Option(7, help="Random seed, so the dataset is reproducible."),
) -> None:
    """Build agent/evals/data/<lang>.jsonl from the repos listed in REPOS."""
    console.print(f"Building {lang} cases…")
    cases = build_cases(lang, seeded, clean, seed)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    out = DATA_DIR / f"{lang}.jsonl"
    out.write_text("".join(c.model_dump_json() + "\n" for c in cases))
    by_op: dict[str, int] = {}
    for c in cases:
        by_op[c.operator or "clean"] = by_op.get(c.operator or "clean", 0) + 1
    console.print(f"Wrote {len(cases)} cases to {out}")
    console.print("  " + ", ".join(f"{k}: {v}" for k, v in sorted(by_op.items())))


if __name__ == "__main__":
    app()
