"""Which language a file is written in, decided by its extension."""

from pathlib import PurePosixPath

EXTENSIONS: dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".tsx": "tsx",
    ".go": "go",
    ".rs": "rust",
    ".java": "java",
}

# Files that are generated or vendored: reviewing them wastes tokens and finds nothing useful.
IGNORED_NAMES = {
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "Cargo.lock",
    "go.sum",
    "poetry.lock",
    "uv.lock",
}
IGNORED_PARTS = {"node_modules", "vendor", "dist", "build", "__generated__"}
IGNORED_SUFFIXES = (".min.js", ".pb.go", "_pb2.py", ".snap")


def detect_language(path: str) -> str | None:
    """Return the language name for a path, or None if Redline doesn't support it."""
    return EXTENSIONS.get(PurePosixPath(path).suffix.lower())


def is_ignored(path: str) -> bool:
    """True for lock files, build output and generated code."""
    p = PurePosixPath(path)
    if p.name in IGNORED_NAMES or p.name.endswith(IGNORED_SUFFIXES):
        return True
    return any(part in IGNORED_PARTS for part in p.parts)
