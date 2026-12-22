import json
import os
import stat

import pytest

from redline import sandbox
from redline.sandbox import RunResult, run_tests
from redline.sandbox import test_command as command_for
from redline.tools import testgen


def test_detect_framework_from_repo_config():
    files = {"package.json": json.dumps({"devDependencies": {"vitest": "^3"}})}
    assert testgen.detect_framework("typescript", files.get) == "vitest"
    files = {"package.json": json.dumps({"devDependencies": {"jest": "^30"}})}
    assert testgen.detect_framework("javascript", files.get) == "jest"
    assert testgen.detect_framework("javascript", {}.get).startswith("node:test")
    assert testgen.detect_framework("java", {"pom.xml": "<artifactId>junit-jupiter</artifactId>"}.get) == "JUnit 5"
    assert testgen.detect_framework("java", {}.get) == "JUnit 4"
    assert testgen.detect_framework("python", {}.get) == "pytest"


@pytest.mark.parametrize(
    "src,lang,expected",
    [
        ("shop/pricing.py", "python", "tests/test_pricing_redline.py"),
        ("pkg/server/routes.go", "go", "pkg/server/routes_redline_test.go"),
        ("src/buf.rs", "rust", "tests/redline_buf.rs"),
        ("src/main/java/com/x/Gson.java", "java", "src/test/java/com/x/GsonRedlineTest.java"),
        ("src/utils/date.ts", "typescript", "src/utils/date.redline.test.ts"),
    ],
)
def test_default_test_paths(src, lang, expected):
    assert testgen.default_path(src, lang) == expected


def test_safe_path_keeps_tests_inside_the_repo():
    fallback = "tests/test_x_redline.py"
    assert testgen.safe_path("tests/test_pricing.py", fallback) == "tests/test_pricing.py"
    assert testgen.safe_path("../../etc/test_passwd.py", fallback) == fallback  # escapes the repo
    assert testgen.safe_path("shop/pricing.py", fallback) == fallback  # would overwrite source
    assert testgen.safe_path("/abs/tests/test_a.py", fallback) == "abs/tests/test_a.py"


def test_code_fences_are_stripped():
    assert testgen._strip_fences("```python\nimport x\n```") == "import x"
    assert testgen._strip_fences("import x") == "import x"


def test_render_reports_the_run():
    t = testgen.TestFile(path="tests/test_a.py", code="def test_a():\n    assert 1\n", covers=["total"])
    assert "Not run" in testgen.render(t, "python")
    assert "all tests passed" in testgen.render(t, "python", RunResult("passed"))
    failed = testgen.render(t, "python", RunResult("failed", "E   assert 3 == 4"))
    assert "some tests failed" in failed and "assert 3 == 4" in failed
    summary = "PASSED tests/test_a.py::test_ok\nFAILED tests/test_a.py::test_total - assert 3 == 4\n"
    detailed = testgen.render(t, "python", RunResult("failed", summary))
    assert "**1 passed, 1 failed** (`test_total`)" in detailed
    assert "```python\ndef test_a():" in failed


def test_commands_per_language():
    assert "pytest" in command_for("python", "tests/test_a.py")
    assert command_for("typescript", "a.test.ts", "vitest").endswith("npx vitest run a.test.ts")
    assert command_for("typescript", "a.test.ts").endswith("node --experimental-strip-types --test a.test.ts")
    assert command_for("javascript", "a.test.js", "jest").endswith("npx jest a.test.js")
    assert command_for("go", "pkg/a_redline_test.go") == "go test ./pkg/..."
    assert command_for("rust", "tests/redline_buf.rs") == "cargo test --quiet --test redline_buf"
    assert "-Dtest=GsonRedlineTest" in command_for("java", "src/test/java/com/x/GsonRedlineTest.java")


@pytest.fixture
def fake_docker(tmp_path, monkeypatch):
    """A stand-in `docker` that records its arguments and exits with $FAKE_EXIT."""
    script = tmp_path / "docker"
    log = tmp_path / "docker-args"
    script.write_text(f'#!/bin/sh\necho "$@" > {log}\necho "1 passed"\nexit ${{FAKE_EXIT:-0}}\n')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("REDLINE_DOCKER", str(script))
    monkeypatch.setenv("REDLINE_SANDBOX", "docker")
    return log


def test_run_tests_in_container(fake_docker, tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    assert sandbox.enabled()
    result = run_tests(work, "python", "tests/test_a.py", "def test_a():\n    assert True\n")
    assert result.status == "passed"
    assert (work / "tests/test_a.py").read_text().startswith("def test_a")
    args = fake_docker.read_text()
    assert "--memory 2g" in args and "--pids-limit 512" in args and "python:3.12-slim" in args
    assert ":/src:ro" in args and "cp -a /src /work" in args

    monkeypatch.setenv("FAKE_EXIT", "1")
    assert run_tests(work, "python", "tests/test_a.py", "x").status == "failed"
    monkeypatch.setenv("FAKE_EXIT", "125")
    assert run_tests(work, "python", "tests/test_a.py", "x").status == "error"


def test_sandbox_disabled_by_default(monkeypatch):
    monkeypatch.delenv("REDLINE_SANDBOX", raising=False)
    assert not sandbox.enabled()
    assert os.environ.get("REDLINE_SANDBOX") is None


def test_never_overwrites_an_existing_file():
    existing = {"tests/test_utils.py"}
    assert testgen.safe_path("tests/test_utils.py", "tests/test_utils_redline.py", exists=existing.__contains__) == (
        "tests/test_utils_redline.py"
    )
    assert testgen.safe_path("tests/test_new.py", "x", exists=existing.__contains__) == "tests/test_new.py"


def test_per_test_outcomes_from_pytest_summary():
    from redline.sandbox import test_outcomes

    out = "...F\nPASSED tests/t.py::test_a\nFAILED tests/t.py::test_b - assert 1 == 2\nERROR tests/t.py::test_c\n"
    assert test_outcomes(out) == {"tests/t.py::test_a": "passed", "tests/t.py::test_b": "failed", "tests/t.py::test_c": "error"}
