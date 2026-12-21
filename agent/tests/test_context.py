"""Context retrieval must work the same way in every supported language."""

import pytest

from redline.core.context import gather_context
from redline.core.diff import load_diff

# For each language: a helper file defining `normalize_score`, a caller file
# defining `rank_players` that calls it, and an edited version of the caller.
# A third file calls `rank_players`, so it should appear as a call site.
CASES = {
    "python": (
        "helpers.py",
        "def normalize_score(raw):\n    if raw is None:\n        return 0\n    return raw / 100\n",
        "game.py",
        "from helpers import normalize_score\n\n\ndef rank_players(players):\n    scores = []\n    for p in players:\n        scores.append(normalize_score(p.score))\n    return sorted(scores)\n",
        "main.py",
        "from game import rank_players\n\nprint(rank_players([]))\n",
    ),
    "typescript": (
        "helpers.ts",
        "export function normalizeScore(raw: number | null): number {\n  if (raw === null) return 0;\n  return raw / 100;\n}\n",
        "game.ts",
        "import { normalizeScore } from './helpers';\n\nexport const rankPlayers = (players: { score: number }[]) => {\n  const scores: number[] = [];\n  for (const p of players) {\n    scores.push(normalizeScore(p.score));\n  }\n  return scores.sort();\n};\n",
        "main.ts",
        "import { rankPlayers } from './game';\n\nconsole.log(rankPlayers([]));\n",
    ),
    "go": (
        "helpers.go",
        "package game\n\nfunc NormalizeScore(raw int) float64 {\n\tif raw < 0 {\n\t\treturn 0\n\t}\n\treturn float64(raw) / 100\n}\n",
        "game.go",
        "package game\n\nfunc RankPlayers(players []int) []float64 {\n\tscores := []float64{}\n\tfor _, p := range players {\n\t\tscores = append(scores, NormalizeScore(p))\n\t}\n\treturn scores\n}\n",
        "main.go",
        "package game\n\nfunc Run() {\n\t_ = RankPlayers(nil)\n}\n",
    ),
    "rust": (
        "helpers.rs",
        "pub fn normalize_score(raw: Option<i32>) -> f64 {\n    match raw {\n        Some(v) => v as f64 / 100.0,\n        None => 0.0,\n    }\n}\n",
        "game.rs",
        "use crate::helpers::normalize_score;\n\npub fn rank_players(players: &[Option<i32>]) -> Vec<f64> {\n    let mut scores = Vec::new();\n    for p in players {\n        scores.push(normalize_score(*p));\n    }\n    scores\n}\n",
        "main.rs",
        'fn main() {\n    let r = game::rank_players(&[]);\n    println!("{:?}", r);\n}\n',
    ),
    "java": (
        "Helpers.java",
        "class Helpers {\n    static double normalizeScore(Integer raw) {\n        if (raw == null) {\n            return 0;\n        }\n        return raw / 100.0;\n    }\n}\n",
        "Game.java",
        "import java.util.*;\n\nclass Game {\n    static List<Double> rankPlayers(List<Integer> players) {\n        List<Double> scores = new ArrayList<>();\n        for (Integer p : players) {\n            scores.add(Helpers.normalizeScore(p));\n        }\n        return scores;\n    }\n}\n",
        "Main.java",
        "class Main {\n    public static void main(String[] args) {\n        System.out.println(Game.rankPlayers(List.of()));\n    }\n}\n",
    ),
}

CALLEE = {
    "python": "normalize_score",
    "typescript": "normalizeScore",
    "go": "NormalizeScore",
    "rust": "normalize_score",
    "java": "normalizeScore",
}
CHANGED = {
    "python": "rank_players",
    "typescript": "rankPlayers",
    "go": "RankPlayers",
    "rust": "rank_players",
    "java": "rankPlayers",
}


@pytest.mark.parametrize("lang", list(CASES))
def test_context_finds_function_definition_and_callers(make_repo, lang):
    helper_path, helper, caller_path, caller, user_path, user = CASES[lang]
    callee, changed = CALLEE[lang], CHANGED[lang]
    # The PR edits the line that calls the helper (a whitespace change keeps every language valid).
    edited = caller.replace(f"{callee}(", f"{callee}( ")
    assert edited != caller

    repo, base, head = make_repo(
        {helper_path: helper, caller_path: caller, user_path: user},
        {caller_path: edited},
    )
    files = load_diff(repo, base, head)
    context = gather_context(repo, head, files)

    assert f"function `{changed}` containing changes" in context
    assert f"definition of `{callee}`" in context
    assert f"call site of `{changed}`" in context
    assert helper_path in context and user_path in context


def test_skips_unsupported_files_and_respects_budget(make_repo):
    helper_path, helper, caller_path, caller, _, _ = CASES["python"]
    repo, base, head = make_repo(
        {helper_path: helper, caller_path: caller, "notes.md": "hi\n"},
        {caller_path: caller.replace("sorted(scores)", "sorted(scores, reverse=True)"), "notes.md": "hello\n"},
    )
    files = load_diff(repo, base, head)
    assert gather_context(repo, head, files, budget=10) == ""
    assert "notes.md" not in gather_context(repo, head, files)


def test_long_function_shows_signature_and_window_around_change(make_repo):
    body = "".join(f"    total += {i}\n" for i in range(120))
    source = f"def long_one(items):\n    total = 0\n{body}    return total\n"
    edited = source.replace("    total += 110\n", "    total += 111\n")
    repo, base, head = make_repo({"big.py": source}, {"big.py": edited})
    files = load_diff(repo, base, head)
    context = gather_context(repo, head, files)
    assert "signature of `long_one`" in context and "1  def long_one(items):" in context
    assert "total += 111" in context  # the change, near the end of a 123-line function, is shown


def test_definitions_skip_tests_and_build_output(make_repo):
    helper = "def normalize_score(raw):\n    return raw / 100\n"
    caller = "from helpers import normalize_score\n\n\ndef rank(ps):\n    out = []\n    for p in ps:\n        out.append(normalize_score(p))\n    return out\n"
    repo, base, head = make_repo(
        {
            "src/helpers.py": helper,
            "tests/test_helpers.py": "def normalize_score(raw):\n    return 0\n",
            "build/helpers.py": helper,
            "src/game.py": caller,
        },
        {"src/game.py": caller.replace("normalize_score(p)", "normalize_score(p) * 2")},
    )
    context = gather_context(repo, head, load_diff(repo, base, head))
    assert "src/helpers.py" in context
    assert "tests/test_helpers.py" not in context and "build/helpers.py" not in context
