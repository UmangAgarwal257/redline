"""Eval smoke test: the context-retrieval eval, end to end, on small public cases.

The real eval cases are kept private, so CI runs the same pipeline on tiny repos
written here, one per language: plant a bug with the mutation engine, build the
PR the way seeded cases are built (base without the function, head adds it with
the bug), then score what the reviewer would be shown. No network, no model.
"""

from pathlib import Path

import pytest

from redline.evals import context_eval
from redline.evals.dataset import Case
from redline.evals.mutate import find_mutations

# lang: (helper path, helper source, file path, text before the function, the function, text after it, callee)
CASES = {
    "python": (
        "helpers.py",
        "def normalize_score(raw):\n    return raw / 100\n",
        "game.py",
        "from helpers import normalize_score\n\n\n",
        "def rank_players(players, limit):\n    scores = []\n    for p in players:\n        if p.score >= 0:\n            scores.append(normalize_score(p.score))\n    return sorted(scores)[:limit]\n",
        "",
        "normalize_score",
    ),
    "javascript": (
        "helpers.js",
        "export function normalizeScore(raw) {\n  return raw / 100;\n}\n",
        "game.js",
        "import { normalizeScore } from './helpers.js';\n\n",
        "export function rankPlayers(players, limit) {\n  const scores = [];\n  for (const p of players) {\n    if (p.score !== null) {\n      scores.push(normalizeScore(p.score));\n    }\n  }\n  return scores.slice(0, limit);\n}\n",
        "",
        "normalizeScore",
    ),
    "typescript": (
        "helpers.ts",
        "export function normalizeScore(raw: number): number {\n  return raw / 100;\n}\n",
        "game.ts",
        "import { normalizeScore } from './helpers';\n\n",
        "export function rankPlayers(players: { score: number | null }[], limit: number): number[] {\n  const scores: number[] = [];\n  for (const p of players) {\n    if (p.score !== null) {\n      scores.push(normalizeScore(p.score));\n    }\n  }\n  return scores.slice(0, limit);\n}\n",
        "",
        "normalizeScore",
    ),
    "go": (
        "helpers.go",
        "package game\n\nfunc NormalizeScore(raw int) float64 {\n\treturn float64(raw) / 100\n}\n",
        "game.go",
        "package game\n\n",
        "func RankPlayers(players []int, limit int) []float64 {\n\tscores := []float64{}\n\tfor _, p := range players {\n\t\tif p >= 0 {\n\t\t\tscores = append(scores, NormalizeScore(p))\n\t\t}\n\t}\n\treturn scores[:limit]\n}\n",
        "",
        "NormalizeScore",
    ),
    "rust": (
        "helpers.rs",
        "pub fn normalize_score(raw: i32) -> f64 {\n    raw as f64 / 100.0\n}\n",
        "game.rs",
        "use crate::helpers::normalize_score;\n\n",
        "pub fn rank_players(players: &[i32], limit: usize) -> Vec<f64> {\n    let mut scores = Vec::new();\n    for p in players {\n        if *p >= 0 {\n            scores.push(normalize_score(*p));\n        }\n    }\n    scores.truncate(limit);\n    scores\n}\n",
        "",
        "normalize_score",
    ),
    "java": (
        "Helpers.java",
        "class Helpers {\n    static double normalizeScore(int raw) {\n        return raw / 100.0;\n    }\n}\n",
        "Game.java",
        "import java.util.*;\n\nclass Game {\n",
        "    static List<Double> rankPlayers(List<Integer> players, int limit) {\n        List<Double> scores = new ArrayList<>();\n        for (Integer p : players) {\n            if (p != null) {\n                scores.add(Helpers.normalizeScore(p));\n            }\n        }\n        return scores.subList(0, limit);\n    }\n",
        "}\n",
        "normalizeScore",
    ),
}


def _plant(lang: str, source: str, first: int, last: int, callee: str):
    """The planted bug closest to the helper call, inside lines first..last."""
    call_line = next(i for i, line in enumerate(source.splitlines(), 1) if f"{callee}(" in line)
    mutations = [m for m in find_mutations(lang, source.encode()) if first <= m.line <= last]
    assert mutations, f"no mutation found for {lang}"
    return min(mutations, key=lambda m: (abs(m.line - call_line), m.operator))


@pytest.mark.parametrize("lang", list(CASES))
def test_context_eval_on_planted_bug(make_repo, monkeypatch, lang):
    helper_path, helper, path, before, function, after, callee = CASES[lang]
    source = before + function + after
    first = before.count("\n") + 1
    last = first + function.count("\n") - 1
    m = _plant(lang, source, first, last, callee)

    repo, base, head = make_repo(
        {helper_path: helper, path: before + after},
        {path: m.apply(source.encode()).decode()},
    )
    case = Case(
        id=f"smoke-{lang}-{m.operator}",
        kind="seeded",
        lang=lang,
        repo="smoke",
        url=str(repo),
        commit=base,
        path=path,
        function="rank_players",
        start_line=first,
        end_line=last,
        operator=m.operator,
        bug_line=m.line,
    )
    monkeypatch.setattr(context_eval, "materialize", lambda _case: (Path(repo), base, head))

    check = context_eval.check_case(case)

    assert check.error is None
    assert check.enclosing_visible is True
    assert callee in check.needed, f"{m.operator} on line {m.line} should sit next to the {callee} call"
    assert check.found == check.needed
    summary = context_eval.summarize([check])
    assert summary["enclosing_visible"] == 1.0 and summary["definitions_found"] == 1.0
