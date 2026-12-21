"""Find the code a reviewer needs beyond the diff itself.

A diff shows a few lines around each change. Many bugs only show up with more:
the rest of the function, what a called helper actually returns, or how
callers use a function whose behaviour just changed. We collect, in priority
order and within a character budget:

1. The whole function each change sits in.
2. Definitions of functions called on changed lines (found with `git grep`,
   confirmed with tree-sitter so a comment or string match doesn't count).
3. A few call sites of functions the PR changed.
"""

import subprocess
from dataclasses import dataclass
from pathlib import Path

from tree_sitter import Node

from redline.core.diff import FileDiff
from redline.core.grammar import callee_name, function_name, grammar, parse, walk
from redline.core.lang import EXTENSIONS, detect_language

DEFAULT_BUDGET = 24_000  # characters (~6k tokens)
MAX_SNIPPET_LINES = 80
MAX_DEFINITIONS_PER_NAME = 2
MAX_CALLERS = 6

# Names so common that looking them up adds noise, not insight.
SKIP_NAMES = {
    "print", "len", "str", "int", "float", "bool", "list", "dict", "set", "tuple", "range", "isinstance",
    "get", "set", "has", "add", "map", "filter", "push", "pop", "append", "extend", "join", "split", "format",
    "log", "info", "debug", "warn", "error", "then", "catch", "toString", "equals", "hashCode",
    "Println", "Printf", "Sprintf", "Errorf", "New", "make", "new", "unwrap", "expect", "clone", "into",
    "to_string", "println", "format", "vec", "require", "constructor", "super", "self", "this",
}


@dataclass
class Snippet:
    path: str
    start: int  # 1-based, inclusive
    end: int
    reason: str
    lines: list[str]

    def render(self) -> str:
        width = len(str(self.end))
        body = "\n".join(f"{self.start + i:>{width}}  {text}" for i, text in enumerate(self.lines))
        return f"### {self.path} lines {self.start}-{self.end} ({self.reason})\n{body}"


class Repo:
    """Read-only access to files at one commit, with parse caching."""

    def __init__(self, path: Path, ref: str):
        self.path = path
        self.ref = ref
        self._sources: dict[str, bytes | None] = {}
        self._trees: dict[str, Node | None] = {}

    def source(self, file: str) -> bytes | None:
        if file not in self._sources:
            result = subprocess.run(
                ["git", "-C", str(self.path), "show", f"{self.ref}:{file}"], capture_output=True
            )
            self._sources[file] = result.stdout if result.returncode == 0 else None
        return self._sources[file]

    def tree(self, file: str) -> Node | None:
        if file not in self._trees:
            lang = detect_language(file)
            src = self.source(file)
            self._trees[file] = parse(lang, src) if lang and src is not None else None
        return self._trees[file]

    def lines(self, file: str, start: int, end: int) -> list[str]:
        src = self.source(file) or b""
        return src.decode(errors="replace").splitlines()[start - 1 : end]

    def grep(self, name: str, lang: str) -> list[tuple[str, int]]:
        """(path, line) of whole-word matches for `name` in files of the same language family."""
        family = {"tsx": "typescript", "javascript": "typescript"}.get(lang, lang)
        exts = [e for e, l in EXTENSIONS.items() if {"tsx": "typescript", "javascript": "typescript"}.get(l, l) == family]
        cmd = ["git", "-C", str(self.path), "grep", "-n", "-w", "-I", "--full-name", "-e", name, self.ref, "--"]
        cmd += [f"*{e}" for e in exts]
        result = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
        hits = []
        for row in result.stdout.splitlines()[:200]:
            # Format: <ref>:<path>:<line>:<text>
            rest = row[len(self.ref) + 1 :]
            path, line, _ = rest.split(":", 2)
            hits.append((path, int(line)))
        return hits


def gather_context(repo_path: Path, head: str, files: list[FileDiff], budget: int = DEFAULT_BUDGET) -> str:
    repo = Repo(repo_path, head)
    enclosing: list[Snippet] = []
    definitions: list[Snippet] = []
    callers: list[Snippet] = []
    called: dict[str, str] = {}  # name -> language of the file it was called from
    changed_functions: dict[str, str] = {}
    changed_paths = {f.path for f in files}

    for fd in files:
        if not fd.language or (g := grammar(fd.language)) is None:
            continue
        root = repo.tree(fd.path)
        if root is None:
            continue
        for node in walk(root):
            first, last = node.start_point[0] + 1, node.end_point[0] + 1
            touched = any(first <= n <= last for n in fd.changed_lines)
            if not touched:
                continue
            if node.type in g.functions and (name := function_name(node)) and _is_outermost_named(node, g):
                enclosing.append(_snippet(repo, fd.path, first, last, f"function `{name}` containing changes"))
                changed_functions.setdefault(name, fd.language)
            elif node.type in g.calls and first in fd.changed_lines:
                if (name := callee_name(node, g)) and name not in SKIP_NAMES and len(name) > 2:
                    called.setdefault(name, fd.language)

    for name, lang in called.items():
        if name in changed_functions:
            continue  # its body is already included
        found = 0
        for path, line in repo.grep(name, lang):
            if found >= MAX_DEFINITIONS_PER_NAME:
                break
            if (node := _definition_at(repo, path, line, name)) is not None:
                first, last = node.start_point[0] + 1, node.end_point[0] + 1
                definitions.append(_snippet(repo, path, first, last, f"definition of `{name}`"))
                found += 1

    for name, lang in changed_functions.items():
        for path, line in repo.grep(name, lang):
            if len(callers) >= MAX_CALLERS:
                break
            if path in changed_paths or _definition_at(repo, path, line, name) is not None:
                continue
            callers.append(_snippet(repo, path, max(1, line - 3), line + 3, f"call site of `{name}`"))

    return _fit_budget(enclosing + definitions + callers, budget)


def _is_outermost_named(node: Node, g) -> bool:
    """Prefer the outermost named function, so nested closures don't repeat their parent."""
    parent = node.parent
    while parent is not None:
        if parent.type in g.functions and function_name(parent):
            return False
        parent = parent.parent
    return True


def _definition_at(repo: Repo, path: str, line: int, name: str) -> Node | None:
    lang = detect_language(path)
    g = grammar(lang) if lang else None
    root = repo.tree(path)
    if g is None or root is None:
        return None
    for node in walk(root):
        if node.start_point[0] + 1 > line:
            break
        if node.type in g.functions and function_name(node) == name:
            name_node = node.child_by_field_name("name") or node
            if name_node.start_point[0] + 1 == line or node.start_point[0] + 1 == line:
                return node
    return None


def _snippet(repo: Repo, path: str, start: int, end: int, reason: str) -> Snippet:
    if end - start + 1 > MAX_SNIPPET_LINES:
        end = start + MAX_SNIPPET_LINES - 1
        reason += ", truncated"
    lines = repo.lines(path, start, end)
    return Snippet(path, start, start + len(lines) - 1, reason, lines)


def _fit_budget(snippets: list[Snippet], budget: int) -> str:
    """Drop duplicates and snippets inside ones already chosen, then stop at the budget."""
    chosen: list[Snippet] = []
    used = 0
    for s in snippets:
        if not s.lines:
            continue
        if any(c.path == s.path and c.start <= s.start and s.end <= c.end for c in chosen):
            continue
        text = s.render()
        if used + len(text) > budget:
            continue
        chosen.append(s)
        used += len(text)
    return "\n\n".join(s.render() for s in chosen)
