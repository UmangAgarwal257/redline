import pytest

from redline.core.grammar import parse
from redline.evals.mutate import find_mutations

SAMPLES = {
    "python": (
        "async def f(a, b, xs):\n"
        "    if a is None:\n"
        "        return 0\n"
        "    if not b and a < 3 or a == b:\n"
        "        x = await g(a, b)\n"
        "    return xs[0] + (a - 1), True\n",
        {"boundary", "equality", "logic", "boolean", "arithmetic", "negation", "guard", "await", "index", "swap_args"},
    ),
    "typescript": (
        "async function f(a: number, b: number, xs: number[]) {\n"
        "  if (a === null) return 0;\n"
        "  if (!b && a < 3 || a == b) { const x = await g(a, b); }\n"
        "  return xs[0] + (a - 1) > 2 ? true : false;\n"
        "}\n",
        {"boundary", "equality", "logic", "boolean", "arithmetic", "negation", "guard", "await", "index", "swap_args"},
    ),
    "javascript": (
        "function f(a, xs) {\n  if (!a) {\n    return null;\n  }\n  return xs[xs.length - 1] >= a;\n}\n",
        {"boundary", "arithmetic", "negation", "guard"},
    ),
    "go": (
        "package m\n\n"
        "func f(a int, b bool, xs []int) (int, error) {\n"
        "\tv, err := g(a, b)\n"
        "\tif err != nil {\n"
        "\t\treturn 0, err\n"
        "\t}\n"
        "\tif !b && a < 3 || a == v {\n"
        "\t\treturn xs[0] + (a - 1), nil\n"
        "\t}\n"
        "\treturn 0, nil\n"
        "}\n",
        {"boundary", "equality", "logic", "arithmetic", "negation", "guard", "index", "swap_args"},
    ),
    "rust": (
        "async fn f(a: i32, b: bool, xs: &[i32]) -> i32 {\n"
        "    if a < 0 {\n"
        "        return 0;\n"
        "    }\n"
        "    let v = g(a, b).await;\n"
        "    if !b && a <= 3 || a == v { return xs[0] + (a - 1); }\n"
        "    0\n"
        "}\n",
        {"boundary", "equality", "logic", "arithmetic", "negation", "guard", "await", "index", "swap_args"},
    ),
    "java": (
        "class C {\n"
        "    int f(int a, boolean b, int[] xs, String s) {\n"
        "        if (s == null) {\n"
        "            return 0;\n"
        "        }\n"
        "        if (!b && a < 3 || s.equals(\"x\")) { return xs[0] + (a - 1); }\n"
        "        return g(a, b) ? 1 : 0;\n"
        "    }\n"
        "}\n",
        {"boundary", "equality", "logic", "arithmetic", "negation", "guard", "index", "swap_args", "java_equals"},
    ),
}


@pytest.mark.parametrize("lang", list(SAMPLES))
def test_operators_found_and_results_parse(lang):
    source, expected = SAMPLES[lang]
    mutations = find_mutations(lang, source.encode())
    assert {m.operator for m in mutations} == expected
    for m in mutations:
        mutated = m.apply(source.encode())
        assert mutated != source.encode()
        assert not parse(lang, mutated).has_error


def test_guard_removal_deletes_whole_lines_and_keeps_bug_line():
    source, _ = SAMPLES["python"]
    [guard] = [m for m in find_mutations("python", source.encode()) if m.operator == "guard"]
    mutated = guard.apply(source.encode()).decode()
    assert "is None" not in mutated
    assert guard.line == 2
    # The code that followed the guard now sits on the guard's old line.
    assert mutated.splitlines()[1] == "    if not b and a < 3 or a == b:"
    assert guard.description == "removed the guard clause `if a is None`"


def test_specific_edits():
    source = "def f(a, b):\n    return h(a, b)[0] if a < b else None\n"
    by_op = {m.operator: m for m in find_mutations("python", source.encode())}
    assert by_op["boundary"].apply(source.encode()).decode().endswith("if a <= b else None\n")
    assert "h(b, a)" in by_op["swap_args"].apply(source.encode()).decode()
    assert "[1]" in by_op["index"].apply(source.encode()).decode()
    assert all(m.line == 2 for m in by_op.values())


def test_java_equals_becomes_reference_comparison():
    source = 'class C { boolean f(String s) { return s.equals("x"); } }'
    [m] = [m for m in find_mutations("java", source.encode()) if m.operator == "java_equals"]
    assert 'return s == "x";' in m.apply(source.encode()).decode()


def test_never_empties_a_block():
    # The inner guard is the only statement of the outer `if`; removing it would be invalid Python.
    source = "def f(xs):\n    for x in xs:\n        if x:\n            if x > 3:\n                return x\n    return None\n"
    guards = [m for m in find_mutations("python", source.encode()) if m.operator == "guard"]
    assert guards == []
