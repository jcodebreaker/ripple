import ast
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
RUNTIME = ("contracts", "data", "engine", "research", "app")
DYNAMIC = frozenset({"__import__", "import_module"})


def dynamic_imports(source: str) -> list[int]:
    found = []
    for node in ast.walk(ast.parse(source)):
        name = node.id if isinstance(node, ast.Name) else None
        name = node.attr if isinstance(node, ast.Attribute) else name
        name = node.name if isinstance(node, ast.alias) else name
        if name in DYNAMIC and isinstance(node, ast.expr | ast.alias):
            found.append(node.lineno)
    return found


@pytest.mark.parametrize(
    "source",
    [
        "m = __import__('ripple_data')",
        "import importlib\nm = importlib.import_module('ripple_data')",
        "from importlib import import_module",
        "import builtins\nm = builtins.__import__('ripple_data')",
    ],
)
def test_a_dynamic_import_is_found(source: str) -> None:
    assert dynamic_imports(source)


def test_a_static_import_is_not_flagged() -> None:
    assert dynamic_imports("import ripple_contracts\nfrom importlib import resources") == []


@pytest.mark.parametrize("package", RUNTIME)
def test_runtime_packages_import_only_statically(package: str) -> None:
    root = REPO / package / f"ripple_{package}"
    found = [
        f"{path.relative_to(REPO)}:{line}"
        for path in sorted(root.rglob("*.py"))
        for line in dynamic_imports(path.read_text("utf-8"))
    ]
    assert found == []
