from redline.core.diff import load_diff
from redline.core.lang import detect_language, is_ignored

BASE = """def total(items):
    result = 0
    for i in range(len(items)):
        result += items[i]
    return result


def mean(items):
    return total(items) / len(items)
"""

HEAD = BASE.replace("range(len(items))", "range(len(items) + 1)")


def test_modified_line_is_added_and_commentable(make_repo):
    repo, base, head = make_repo({"stats.py": BASE}, {"stats.py": HEAD})
    [fd] = load_diff(repo, base, head)
    assert fd.path == "stats.py"
    assert fd.language == "python"
    assert fd.added_lines == {3}
    # Context lines around the change can take comments too.
    assert {1, 2, 3, 4, 5, 6} <= fd.commentable_lines
    # Line 9 is outside the diff, so GitHub would reject a comment there.
    assert 9 not in fd.commentable_lines


def test_render_shows_new_line_numbers(make_repo):
    repo, base, head = make_repo({"stats.py": BASE}, {"stats.py": HEAD})
    [fd] = load_diff(repo, base, head)
    text = fd.render()
    assert "    3 +     for i in range(len(items) + 1):" in text
    assert "      -     for i in range(len(items)):" in text


def test_new_file_and_skips(make_repo):
    repo, base, head = make_repo(
        {"a.py": "x = 1\n", "old.go": "package main\n"},
        {
            "b.ts": "export const y = 2;\n",
            "package-lock.json": "{}\n",
            "old.go": None,  # deleted: nothing to review
        },
    )
    files = load_diff(repo, base, head)
    assert [f.path for f in files] == ["b.ts"]
    assert files[0].is_new
    assert files[0].language == "typescript"


def test_language_and_ignore_rules():
    assert detect_language("src/main.rs") == "rust"
    assert detect_language("App.java") == "java"
    assert detect_language("README.md") is None
    assert is_ignored("web/node_modules/x/index.js")
    assert is_ignored("api/user.pb.go")
    assert not is_ignored("src/app.py")
