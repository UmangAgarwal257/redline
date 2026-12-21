"""Per-language knowledge for tree-sitter: what a function and a call look like.

tree-sitter turns source code into a syntax tree. Each language names its nodes
differently (Python's `function_definition` is Go's `function_declaration`), so
this table is the only place the rest of Redline needs to know about that.
"""

from dataclasses import dataclass
from functools import cache

import tree_sitter_go
import tree_sitter_java
import tree_sitter_javascript
import tree_sitter_python
import tree_sitter_rust
import tree_sitter_typescript
from tree_sitter import Language, Node, Parser

_JS_FUNCTIONS = frozenset(
    {"function_declaration", "generator_function_declaration", "method_definition", "function_expression", "arrow_function"}
)


@dataclass(frozen=True)
class Grammar:
    language: Language
    functions: frozenset[str]  # node types that are functions or methods
    calls: frozenset[str]  # node types that are calls
    callee_field: str = "function"  # field on a call node holding what is called


@cache
def grammar(lang: str) -> Grammar | None:
    match lang:
        case "python":
            return Grammar(Language(tree_sitter_python.language()), frozenset({"function_definition"}), frozenset({"call"}))
        case "javascript":
            return Grammar(
                Language(tree_sitter_javascript.language()), _JS_FUNCTIONS, frozenset({"call_expression", "new_expression"})
            )
        case "typescript":
            return Grammar(
                Language(tree_sitter_typescript.language_typescript()),
                _JS_FUNCTIONS,
                frozenset({"call_expression", "new_expression"}),
            )
        case "tsx":
            return Grammar(
                Language(tree_sitter_typescript.language_tsx()), _JS_FUNCTIONS, frozenset({"call_expression", "new_expression"})
            )
        case "go":
            return Grammar(
                Language(tree_sitter_go.language()),
                frozenset({"function_declaration", "method_declaration", "func_literal"}),
                frozenset({"call_expression"}),
            )
        case "rust":
            return Grammar(
                Language(tree_sitter_rust.language()),
                frozenset({"function_item", "closure_expression"}),
                frozenset({"call_expression", "macro_invocation"}),
            )
        case "java":
            return Grammar(
                Language(tree_sitter_java.language()),
                frozenset({"method_declaration", "constructor_declaration", "lambda_expression"}),
                frozenset({"method_invocation", "object_creation_expression"}),
                callee_field="name",
            )
    return None


def parse(lang: str, source: bytes) -> Node | None:
    g = grammar(lang)
    if g is None:
        return None
    return Parser(g.language).parse(source).root_node


def function_name(node: Node) -> str | None:
    """Name of a function node. Anonymous functions take the name of the variable they're assigned to."""
    name = node.child_by_field_name("name")
    if name is not None:
        return name.text.decode()
    parent = node.parent
    if parent is not None and parent.type in {"variable_declarator", "assignment_expression", "pair", "public_field_definition"}:
        target = parent.child_by_field_name("name") or parent.child_by_field_name("left") or parent.child_by_field_name("key")
        if target is not None:
            return target.text.decode().split(".")[-1]
    return None


def callee_name(call: Node, g: Grammar) -> str | None:
    """The bare name being called: `foo` for foo(), obj.foo(), pkg.foo(), Foo::foo(), new Foo()."""
    target = call.child_by_field_name(g.callee_field) or call.child_by_field_name("macro") or call.child_by_field_name("type")
    if target is None:
        return None
    for field in ("attribute", "property", "field", "name"):
        inner = target.child_by_field_name(field)
        if inner is not None:
            target = inner
            break
    text = target.text.decode()
    # Fall back to the last segment of dotted, scoped or generic names.
    for sep in ("::", "."):
        text = text.split(sep)[-1]
    text = text.split("<")[0]
    return text if text.isidentifier() else None


def walk(node: Node):
    """Every node under `node`, depth first."""
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        stack.extend(reversed(current.children))
