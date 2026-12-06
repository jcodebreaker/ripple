import ast
from pathlib import Path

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


def test_the_scanner_catches_every_dynamic_import() -> None:
    assert dynamic_imports("import ripple_contracts\nm = __import__('x')") == [2]
    assert dynamic_imports("import importlib\nm = importlib.import_module('x')") == [2]
    assert dynamic_imports("from importlib import import_module") == [1]
    assert dynamic_imports("import builtins\nm = builtins.__import__('x')") == [2]
    assert dynamic_imports("import ripple_contracts\nfrom importlib import resources") == []


def test_runtime_packages_import_only_statically() -> None:
    roots = [REPO / package / f"ripple_{package}" for package in RUNTIME]
    paths = [path for root in roots for path in sorted(root.rglob("*.py"))]
    assert all(root.is_dir() for root in roots)
    assert paths
    found = [
        f"{path.relative_to(REPO)}:{line}"
        for path in paths
        for line in dynamic_imports(path.read_text("utf-8"))
    ]
    assert found == []


def imported_modules(source: str) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        if isinstance(node, ast.ImportFrom) and node.module is not None:
            found.add(node.module)
    return found


def test_tests_below_the_app_do_not_import_it() -> None:
    paths = [
        path
        for package in ("contracts", "data", "engine", "research")
        for path in sorted((REPO / package / "tests").rglob("*.py"))
    ]
    assert paths
    found = [
        f"{path.relative_to(REPO)}: {module}"
        for path in paths
        for module in sorted(imported_modules(path.read_text("utf-8")))
        if module == "ripple_app" or module.startswith("ripple_app.")
    ]
    assert found == []
