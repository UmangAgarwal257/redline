"""Real bugs from public benchmarks, turned into review cases.

SWE-bench Verified (Python) and Multi-SWE-bench (JS, TS, Go, Rust, Java) list
real GitHub issues with the commit that had the bug and the patch that fixed
it, all checked by people. We build a pull request that *undoes* the fix, so it
reintroduces the bug, and the lines the fix touched are the answer. No labels
needed from us.

    uv run python -m redline.evals.realbugs --lang go --count 10

Download the source files first (see agent/evals/README.md).
"""

import json
import random
import re
import subprocess
from collections import defaultdict

import typer
from rich.console import Console
from unidiff import PatchSet

from redline.core.lang import detect_language
from redline.evals.dataset import DATA_DIR, EVALS_DIR, Case, _skip_path, materialize

SOURCES = EVALS_DIR / "sources"
MAX_CHANGED_LINES = 25
MAX_HUNKS = 3

# SWE-bench repos small enough to fetch one commit of cheaply.
SWEBENCH_REPOS = {
    "psf/requests",
    "pallets/flask",
    "mwaskom/seaborn",
    "pylint-dev/pylint",
    "pytest-dev/pytest",
    "pydata/xarray",
    "sphinx-doc/sphinx",
}

MULTI_FILES = {
    "javascript": ["axios__axios", "expressjs__express", "iamkun__dayjs"],
    "typescript": ["darkreader__darkreader", "vuejs__core"],
    "go": ["grpc__grpc-go", "zeromicro__go-zero"],
    "java": [
        "google__gson",
        "fasterxml__jackson-core",
        "mockito__mockito",
        "apache__dubbo",
        "googlecontainertools__jib",
        "fasterxml__jackson-dataformat-xml",
    ],
    "rust": [
        "BurntSushi__ripgrep",
        "sharkdp__fd",
        "tokio-rs__bytes",
        "tokio-rs__tokio",
        "tokio-rs__tracing",
        "sharkdp__bat",
        "rayon-rs__rayon",
    ],
}

# Benchmarks also contain feature PRs. Reversed, those just remove a feature, which no reviewer
# could call a bug from the code alone. Rule (fixed before looking at results): drop a case if
# its title reads as a feature and has no bug word. It's a heuristic and imperfect both ways.
BUG_WORDS = re.compile(
    r"\b(fix(es|ed)?|bug|crash(es)?|error|exception|incorrect(ly)?|wrong|fail(s|ing|ure)?|broken|regression|"
    r"not work(ing)?|doesn'?t|does not|don'?t|cannot|can'?t|panic|leak|invalid|nan|infinite)\b",
    re.IGNORECASE,
)
FEATURE_WORDS = re.compile(r"\b(support|add(s|ed)?|implement|allow|feature|introduce|enable)\b", re.IGNORECASE)


def looks_like_feature(title: str) -> bool:
    return bool(FEATURE_WORDS.search(title)) and not BUG_WORDS.search(title)


console = Console()
app = typer.Typer(add_completion=False)


def load_records(lang: str) -> list[dict]:
    """Normalise both datasets to: repo, commit, patch, title, order (higher = newer)."""
    if lang == "python":
        import pyarrow.parquet as pq

        rows = pq.read_table(SOURCES / "swebench_verified.parquet").to_pylist()
        return [
            {
                "repo": r["repo"],
                "commit": r["base_commit"],
                "patch": r["patch"],
                "id": r["instance_id"],
                "title": r["problem_statement"].strip().splitlines()[0][:200],
                "order": r["created_at"],
                "source": "swe-bench-verified",
            }
            for r in rows
            if r["repo"] in SWEBENCH_REPOS
        ]
    records = []
    for stem in MULTI_FILES[lang]:
        path = SOURCES / f"{stem}.jsonl"
        if not path.exists():
            console.print(f"[yellow]missing {path.name}, skipping[/yellow]")
            continue
        with path.open() as f:
            for line in f:
                r = json.loads(line)
                records.append(
                    {
                        "repo": f"{r['org']}/{r['repo']}",
                        "commit": r["base"]["sha"],
                        "patch": r["fix_patch"],
                        "id": r["instance_id"],
                        "title": (r.get("title") or "")[:200],
                        "order": int(r["number"]),
                        "source": "multi-swe-bench",
                    }
                )
    return records


def reviewable(patch: str, lang: str) -> tuple[str, list[int]] | None:
    """If the fix is one small change to one existing source file, return (path, bug lines).

    Bug lines are positions in the *buggy* file: lines the fix removed or changed,
    or, where the fix only added code, the line where the missing code belongs.
    """
    try:
        files = [f for f in PatchSet(patch) if not _skip_path(f.path)]
    except Exception:  # noqa: BLE001 - malformed patches are just skipped
        return None
    if len(files) != 1:
        return None
    f = files[0]
    if f.is_added_file or f.is_removed_file or f.is_binary_file or detect_language(f.path) != lang:
        return None
    if lang == "typescript" and not f.path.endswith(".ts"):
        return None
    changed = f.added + f.removed
    if not 1 <= changed <= MAX_CHANGED_LINES or len(f) > MAX_HUNKS:
        return None
    lines: set[int] = set()
    for hunk in f:
        previous = hunk.source_start
        for line in hunk:
            if line.is_removed:
                lines.add(line.source_line_no)
            elif line.is_added:
                lines.add(max(previous, 1))
            if line.source_line_no:
                previous = line.source_line_no
    return f.path, sorted(lines)


def build_real_cases(lang: str, count: int, seed: int = 7) -> list[Case]:
    by_repo: dict[str, list[tuple[dict, str, list[int]]]] = defaultdict(list)
    for r in load_records(lang):
        if looks_like_feature(r["title"]):
            continue
        if (found := reviewable(r["patch"], lang)) is not None:
            by_repo[r["repo"]].append((r, *found))
    console.print("  candidates: " + ", ".join(f"{repo} {len(v)}" for repo, v in sorted(by_repo.items())))

    # Newest first within each repo (less likely to be in model training data), then take turns between repos.
    rng = random.Random(seed)
    queues = [sorted(v, key=lambda x: x[0]["order"], reverse=True) for v in by_repo.values()]
    rng.shuffle(queues)
    cases: list[Case] = []
    while len(cases) < count and any(queues):
        for q in queues:
            if not q or len(cases) >= count:
                continue
            r, path, lines = q.pop(0)
            case = Case(
                id=f"{lang}-real-{r['id']}",
                kind="real",
                lang=lang,
                repo=r["repo"].replace("/", "__"),
                url=f"https://github.com/{r['repo']}",
                commit=r["commit"],
                path=path,
                function="",
                start_line=0,
                end_line=0,
                source=r["source"],
                title=r["title"],
                fix_patch=r["patch"],
                bug_lines=lines,
            )
            try:
                materialize(case)  # check it builds: the commit can be fetched and the fix applies
            except subprocess.CalledProcessError as exc:
                console.print(f"  [yellow]skip {case.id}: {(exc.stderr or b'').decode()[:120].strip()}[/yellow]")
                continue
            cases.append(case)
            console.print(f"  + {case.id} ({path}, lines {lines[:5]})")
    return cases


@app.command()
def build(
    lang: str = typer.Option(..., help="python, javascript, typescript, go, rust or java"),
    count: int = typer.Option(10, help="How many real bugs to include."),
    seed: int = typer.Option(7),
) -> None:
    console.print(f"Building real-bug cases for {lang}…")
    cases = build_real_cases(lang, count, seed)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    out = DATA_DIR / f"{lang}-real.jsonl"
    out.write_text("".join(c.model_dump_json() + "\n" for c in cases))
    console.print(f"Wrote {len(cases)} cases to {out}")


if __name__ == "__main__":
    app()
