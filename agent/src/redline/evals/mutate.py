"""Plant realistic bugs in real code, in any supported language.

Each operator looks for one kind of syntax node with tree-sitter and proposes
a small edit that changes behaviour but still compiles: a `<` that becomes
`<=`, a guard clause that disappears, an `await` that is dropped. Because we
make the edit ourselves, we know exactly which line is buggy and why, so the
eval needs no human labels.

A mutation is only kept if the mutated file still parses without errors.
"""

from dataclasses import dataclass

from tree_sitter import Node

from redline.core.grammar import parse, walk

FLIP_BOUNDARY = {"<": "<=", "<=": "<", ">": ">=", ">=": ">"}
FLIP_EQUALITY = {"==": "!=", "!=": "==", "===": "!==", "!==": "==="}
FLIP_LOGIC = {"and": "or", "or": "and", "&&": "||", "||": "&&"}
FLIP_BOOL = {"true": "false", "false": "true", "True": "False", "False": "True"}
COMPARISON_PARENTS = {"comparison_operator", "binary_expression"}
ARITHMETIC_PARENTS = {"binary_operator", "binary_expression"}
INT_LITERALS = {"integer", "number", "int_literal", "integer_literal", "decimal_integer_literal"}
INDEX_NODES = {"subscript", "subscript_expression", "index_expression", "array_access"}
IF_NODES = {"if_statement", "if_expression"}
EXIT_NODES = {
    "return_statement",
    "return_expression",
    "raise_statement",
    "throw_statement",
    "continue_statement",
    "break_statement",
    "continue_expression",
    "break_expression",
}
ARGUMENT_LISTS = {"argument_list", "arguments"}
CALL_NODES = {"call", "call_expression", "method_invocation"}

OPERATORS = (
    "boundary",  # off-by-one in a comparison: < vs <=
    "equality",  # == vs !=
    "logic",  # and vs or
    "boolean",  # true vs false
    "arithmetic",  # n - 1 vs n + 1
    "negation",  # drop a `not` / `!`
    "guard",  # delete an early-return / raise guard clause
    "await",  # drop an await
    "index",  # xs[0] vs xs[1]
    "swap_args",  # f(a, b) vs f(b, a)
    "java_equals",  # a.equals(b) vs a == b
)


@dataclass(frozen=True)
class Mutation:
    operator: str
    start_byte: int
    end_byte: int
    replacement: bytes
    line: int  # 1-based line of the bug, in both the original and the mutated file
    description: str

    def apply(self, source: bytes) -> bytes:
        return source[: self.start_byte] + self.replacement + source[self.end_byte :]


def find_mutations(lang: str, source: bytes, scope: Node | None = None) -> list[Mutation]:
    """All valid mutations inside `scope` (default: the whole file)."""
    root = parse(lang, source)
    if root is None:
        return []
    scope = scope or root
    candidates: list[Mutation] = []
    for node in walk(scope):
        candidates.extend(_mutations_for(node, source))
    return [m for m in candidates if _still_parses(lang, m.apply(source))]


def _mutations_for(node: Node, src: bytes) -> list[Mutation]:
    parent = node.parent
    ptype = parent.type if parent else ""
    out: list[Mutation] = []

    if not node.is_named and ptype in COMPARISON_PARENTS and node.type in FLIP_BOUNDARY:
        out.append(_replace("boundary", node, FLIP_BOUNDARY[node.type], f"changed `{node.type}` to `{FLIP_BOUNDARY[node.type]}`"))
    if not node.is_named and ptype in COMPARISON_PARENTS and node.type in FLIP_EQUALITY:
        out.append(_replace("equality", node, FLIP_EQUALITY[node.type], f"changed `{node.type}` to `{FLIP_EQUALITY[node.type]}`"))
    if not node.is_named and ptype in {"boolean_operator", "binary_expression"} and node.type in FLIP_LOGIC:
        out.append(_replace("logic", node, FLIP_LOGIC[node.type], f"changed `{node.type}` to `{FLIP_LOGIC[node.type]}`"))
    if node.type in {"true", "false"} and node.text.decode() in FLIP_BOOL:
        text = node.text.decode()
        out.append(_replace("boolean", node, FLIP_BOOL[text], f"changed `{text}` to `{FLIP_BOOL[text]}`"))
    if not node.is_named and node.type in {"+", "-"} and ptype in ARITHMETIC_PARENTS and parent is not None:
        right = parent.child_by_field_name("right")
        if right is not None and right.type in INT_LITERALS:
            new = "-" if node.type == "+" else "+"
            out.append(
                _replace("arithmetic", node, new, f"changed `{node.type} {right.text.decode()}` to `{new} {right.text.decode()}`")
            )
    if node.type == "not_operator" or (node.type == "unary_expression" and node.children and node.children[0].type == "!"):
        operand = node.child_by_field_name("argument") or node.child_by_field_name("operand") or node.named_children[-1]
        out.append(
            Mutation(
                "negation",
                node.start_byte,
                node.end_byte,
                operand.text,
                _line(node),
                f"removed the negation from `{node.text.decode()}`",
            )
        )
    if node.type in IF_NODES and _is_guard(node):
        out.extend(_remove_guard(node, src))
    if node.type in {"await", "await_expression"} and node.named_children:
        inner = node.named_children[0]
        out.append(
            Mutation(
                "await", node.start_byte, node.end_byte, inner.text, _line(node), f"dropped the await on `{inner.text.decode()}`"
            )
        )
    if node.type in INT_LITERALS and ptype in INDEX_NODES and node.text.decode() in {"0", "1", "-1"}:
        new = {"0": "1", "1": "0", "-1": "-2"}[node.text.decode()]
        out.append(_replace("index", node, new, f"changed index `{node.text.decode()}` to `{new}`"))
    if node.type in ARGUMENT_LISTS and ptype in CALL_NODES:
        args = [c for c in node.named_children if c.type != "comment"]
        if len(args) == 2 and all(a.type == "identifier" for a in args) and args[0].text != args[1].text:
            a, b = args
            swapped = (
                src[node.start_byte : a.start_byte]
                + b.text
                + src[a.end_byte : b.start_byte]
                + a.text
                + src[b.end_byte : node.end_byte]
            )
            out.append(
                Mutation(
                    "swap_args",
                    node.start_byte,
                    node.end_byte,
                    swapped,
                    _line(node),
                    f"swapped arguments `{a.text.decode()}` and `{b.text.decode()}`",
                )
            )
    if node.type == "method_invocation" and (name := node.child_by_field_name("name")) is not None and name.text == b"equals":
        obj = node.child_by_field_name("object")
        args = node.child_by_field_name("arguments")
        if obj is not None and args is not None and len(args.named_children) == 1:
            new = obj.text + b" == " + args.named_children[0].text
            out.append(
                Mutation(
                    "java_equals",
                    node.start_byte,
                    node.end_byte,
                    new,
                    _line(node),
                    f"replaced `{node.text.decode()}` with `{new.decode()}`",
                )
            )
    return out


def _is_guard(node: Node) -> bool:
    """An `if` with no else whose body only exits: return, raise, throw, continue or break."""
    if node.child_by_field_name("alternative") is not None:
        return False
    body = node.child_by_field_name("consequence")
    if body is None:
        return False
    statements = [c for c in body.named_children if c.type != "comment"] if body.type in {"block", "statement_block"} else [body]
    if len(statements) == 1 and statements[0].type == "statement_list":  # Go wraps block contents
        statements = [c for c in statements[0].named_children if c.type != "comment"]
    if len(statements) != 1:
        return False
    stmt = statements[0]
    if stmt.type == "expression_statement" and stmt.named_children:
        stmt = stmt.named_children[0]
    return stmt.type in EXIT_NODES


def _remove_guard(node: Node, src: bytes) -> list[Mutation]:
    # In Rust the `if` sits inside an expression statement; remove that whole statement.
    target = node.parent if node.parent is not None and node.parent.type == "expression_statement" else node
    # Removing the only statement in a block would leave it empty, which most languages reject.
    container = target.parent
    if container is None or len([c for c in container.named_children if c.type != "comment"]) < 2:
        return []
    line_start = src.rfind(b"\n", 0, target.start_byte) + 1
    line_end = src.find(b"\n", target.end_byte)
    line_end = len(src) if line_end == -1 else line_end + 1
    # Only remove guards that occupy whole lines, so the result stays tidy.
    if src[line_start : target.start_byte].strip() or src[target.end_byte : line_end].strip():
        return []
    condition = node.child_by_field_name("condition")
    cond_text = condition.text.decode() if condition is not None else "?"
    return [Mutation("guard", line_start, line_end, b"", _line(target), f"removed the guard clause `if {cond_text.strip('()')}`")]


def _replace(operator: str, node: Node, text: str, description: str) -> Mutation:
    return Mutation(operator, node.start_byte, node.end_byte, text.encode(), _line(node), description)


def _line(node: Node) -> int:
    return node.start_point[0] + 1


def _still_parses(lang: str, source: bytes) -> bool:
    root = parse(lang, source)
    if root is None or root.has_error:
        return False
    if lang == "python":
        # tree-sitter is lenient (it accepts an empty `if` body); Python's own compiler is not.
        try:
            compile(source, "<mutant>", "exec", dont_inherit=True)
        except (SyntaxError, ValueError):
            return False
    return True
