"""/test: write unit tests for the functions a PR changes, in the repo's own framework.

Redline detects the test framework, shows the model an existing test file from the
repo as a style example, and asks for one complete test file. If a sandbox is
configured (see redline.sandbox), the file is run there and the result is posted
with it; otherwise it's posted as a suggestion marked "not run".
"""

import json
import re
from pathlib import PurePosixPath

from pydantic import BaseModel, Field

from redline.core.llm import LLM
from redline.sandbox import test_outcomes
from redline.tools import PRContext

PROMPT = """You write unit tests for the code a pull request adds or changes.
Use the {framework} framework, in the same style as the example test file if one is shown.
Test behaviour through the public functions, with concrete expected values: normal cases plus edge
cases (empty, zero, one, negative, None/null, exact boundaries). Expected values must follow from
what the code is documented or clearly intended to do, not from re-running its logic in your head.
Don't test private internals. Tests must be deterministic and need no network or external services.
Return one complete, runnable test file, including its imports. Respond with JSON only."""


class TestFile(BaseModel):
    __test__ = False  # not a pytest test class
    path: str = Field(description="Where the file should live in the repo, e.g. tests/test_pricing.py")
    code: str = Field(description="The complete test file.")
    covers: list[str] = Field(description="Names of the functions the tests exercise.")


FRAMEWORKS = {
    "python": "pytest",
    "go": "Go's testing package (go test)",
    "rust": "Rust's built-in #[test] (cargo test), as an integration test in tests/",
    "java": "JUnit 5",
    "javascript": "the repo's JavaScript test runner",
    "typescript": "the repo's TypeScript test runner",
}


def detect_framework(lang: str, read) -> str:
    """Pick the test framework from the repo's config files. `read(path)` returns text or None."""
    if lang in ("javascript", "typescript"):
        pkg = read("package.json")
        try:
            deps = {**json.loads(pkg or "{}").get("devDependencies", {}), **json.loads(pkg or "{}").get("dependencies", {})}
        except json.JSONDecodeError:
            deps = {}
        for name in ("vitest", "jest", "mocha"):
            if name in deps:
                return name
        return "node:test (Node's built-in test runner)"
    if lang == "java":
        build = (read("pom.xml") or "") + (read("build.gradle") or "") + (read("build.gradle.kts") or "")
        return "JUnit 5" if "junit-jupiter" in build or "junit5" in build else "JUnit 4"
    return FRAMEWORKS.get(lang, "the repo's test framework")


def default_path(src: str, lang: str) -> str:
    """A sensible place for the generated tests if the model's choice isn't usable."""
    p = PurePosixPath(src)
    stem = p.stem
    if lang == "python":
        return f"tests/test_{stem}_redline.py"
    if lang == "go":
        return str(p.with_name(f"{stem}_redline_test.go"))
    if lang == "rust":
        return f"tests/redline_{stem}.rs"
    if lang == "java":
        parts = list(p.parts)
        if "main" in parts:
            parts[parts.index("main")] = "test"
        return str(PurePosixPath(*parts).with_name(f"{stem}RedlineTest.java"))
    ext = ".ts" if lang == "typescript" else ".js"
    return str(p.with_name(f"{stem}.redline.test{ext}"))


def run(llm: LLM, pr: PRContext, lang: str, framework: str, example: str | None) -> TestFile:
    task = f"Write tests for the changed functions in: {', '.join(f.path for f in pr.files)}."
    if example:
        task += f"\n\nAn existing test file from this repo, to match its style and imports:\n```\n{example}\n```"
    out = llm.structured(pr.messages(PROMPT.format(framework=framework), task), TestFile)
    out.code = _strip_fences(out.code)
    return out


def _strip_fences(code: str) -> str:
    m = re.match(r"^```[\w+-]*\n(.*)\n```\s*$", code.strip(), re.DOTALL)
    return m.group(1) if m else code


def safe_path(path: str, fallback: str, exists=lambda _: False) -> str:
    """Never let a generated path escape the repo or overwrite any existing file.

    `exists(path)` says whether the repo already has that file; if so the tests go to
    `fallback` (a `_redline` name) instead of replacing the project's own tests.
    """
    p = PurePosixPath(path.strip().lstrip("/"))
    if not path.strip() or ".." in p.parts or not re.search(r"(test|spec)", p.name, re.IGNORECASE):
        return fallback
    if exists(str(p)):
        return fallback
    return str(p)


def render(t: TestFile, lang: str, result=None) -> str:
    fence = {"python": "python", "go": "go", "rust": "rust", "java": "java", "javascript": "js", "typescript": "ts"}[lang]
    covers = ", ".join(f"`{c}`" for c in t.covers) or "the changed code"
    if result is None:
        status = "⚪ Not run (no sandbox configured). Run them locally before committing."
    elif result.status == "passed":
        status = "✅ Ran in a sandbox: all tests passed."
    elif result.status == "failed":
        status = "❌ Ran in a sandbox: some tests failed. Either the code or a test is wrong; check before committing."
        outcomes = test_outcomes(result.output)
        if outcomes:
            failing = [name.split("::")[-1] for name, st in outcomes.items() if st != "passed"]
            passed = len(outcomes) - len(failing)
            status = (
                f"❌ Ran in a sandbox: **{passed} passed, {len(failing)} failed** "
                f"({', '.join(f'`{n}`' for n in failing[:5])}{', ...' if len(failing) > 5 else ''}). "
                "Either the code or the test is wrong; generated tests are wrong about 1 time in 10, so check before committing."
            )
    else:
        status = f"⚠️ Couldn't run the tests in the sandbox ({result.status})."
    out = f"**Redline wrote tests for {covers}.** Suggested file: `{t.path}`\n\n{status}\n\n"
    if result is not None and result.status != "passed" and result.output:
        out += f"<details><summary>Test output</summary>\n\n```\n{result.output[-3000:]}\n```\n</details>\n\n"
    out += f"<details><summary>{t.path}</summary>\n\n```{fence}\n{t.code.rstrip()}\n```\n</details>"
    return out
