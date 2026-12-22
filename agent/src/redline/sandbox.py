"""Run generated tests in a throwaway Docker container.

Tests come from a pull request plus a model, so they're untrusted code. They run
in a fresh container per run, with CPU, memory and process limits and a time
limit. The checkout is mounted read-only and copied inside the container, so
the tests can't modify the host. Dependencies are installed inside the
container, so it needs network access for that step.

Enable with REDLINE_SANDBOX=docker. Without it, /test posts tests marked "not run".
"""

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

IMAGES = {
    "python": "python:3.12-slim",
    "javascript": "node:22-slim",
    "typescript": "node:22-slim",
    "go": "golang:1",  # latest stable: real repos often need a recent toolchain
    "rust": "rust:1-slim",
    "java": "maven:3.9-eclipse-temurin-21",
}


def test_command(lang: str, test_path: str, framework: str = "") -> str:
    """The shell command that installs what's needed and runs one test file."""
    p = PurePosixPath(test_path)
    if lang == "python":
        return (
            "pip install -q pytest >/dev/null 2>&1; "
            "(pip install -q -e . >/dev/null 2>&1 || pip install -q . >/dev/null 2>&1 || true); "
            f"python -m pytest -q -rA -p no:cacheprovider {test_path}"
        )
    if lang in ("javascript", "typescript"):
        install = "(npm ci --silent --no-audit --no-fund || npm install --silent --no-audit --no-fund) >/dev/null 2>&1; "
        if framework == "vitest":
            return install + f"npx vitest run {test_path}"
        if framework == "jest":
            return install + f"npx jest {test_path}"
        if framework == "mocha":
            return install + f"npx mocha {test_path}"
        # Node's built-in runner; TypeScript needs type stripping (Node 22+).
        strip = "--experimental-strip-types " if lang == "typescript" else ""
        return install + f"node {strip}--test {test_path}"
    if lang == "go":
        return f"go test ./{p.parent}/..."
    if lang == "rust":
        return f"cargo test --quiet --test {p.stem}"
    if lang == "java":
        return f"mvn -q -B -Dtest={p.stem} -Dsurefire.failIfNoSpecifiedTests=false test"
    raise ValueError(f"no test command for {lang}")


@dataclass
class RunResult:
    status: str  # passed | failed | timeout | error
    output: str = ""


def test_outcomes(output: str) -> dict[str, str]:
    """Per-test results from pytest's -rA summary: {test id: "passed" | "failed" | "error"}."""
    out = {}
    for line in output.splitlines():
        parts = line.split(" ", 2)
        if len(parts) >= 2 and parts[0] in ("PASSED", "FAILED", "ERROR"):
            out[parts[1]] = parts[0].lower()
    return out


def enabled() -> bool:
    return os.environ.get("REDLINE_SANDBOX") == "docker" and shutil.which(os.environ.get("REDLINE_DOCKER", "docker")) is not None


def run_tests(workdir: Path, lang: str, test_path: str, code: str, timeout: int = 600, framework: str = "") -> RunResult:
    """Write `code` to `test_path` inside a copy of `workdir` and run it in a container."""
    docker = os.environ.get("REDLINE_DOCKER", "docker")
    target = workdir / test_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(code)
    cmd = [
        docker,
        "run",
        "--rm",
        "--cpus",
        "2",
        "--memory",
        "2g",
        "--pids-limit",
        "512",
        "--security-opt",
        "no-new-privileges",
        # Mount the code read-only and copy it inside, so nothing the tests do (as root, in the
        # container) can write to or leave undeletable files on the host.
        "-v",
        f"{workdir.resolve()}:/src:ro",
        IMAGES[lang],
        "sh",
        "-c",
        f"cp -a /src /work && cd /work && {test_command(lang, test_path, framework)}",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return RunResult("timeout", f"tests didn't finish within {timeout}s")
    except OSError as exc:
        return RunResult("error", str(exc))
    output = (proc.stdout + proc.stderr)[-8000:]
    if proc.returncode == 0:
        return RunResult("passed", output)
    if proc.returncode == 125:  # docker itself failed (image pull, daemon down)
        return RunResult("error", output)
    return RunResult("failed", output)
