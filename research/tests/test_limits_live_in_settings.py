import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ("contracts", "data", "engine", "research", "app")
SETTINGS = ROOT / "contracts" / "ripple_contracts" / "settings.py"
LIMITS = frozenset({"cost_cap_usd", "max_searches_per_agent"})
LIMIT_KEYWORDS = LIMITS | {"cap_usd", "max_searches"}
LIMIT_NAMES = ("COST_CAP", "SEARCHES_PER_AGENT", "WEB_SEARCH_MAX_USES")
LIMIT_ARGS = {"RunBudget": 0, "AgentSearch": 2}


def literal(node: ast.expr | None) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, int | float)


def callee(node: ast.Call) -> str:
    func = node.func
    return func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")


def target_names(node: ast.AST) -> list[str]:
    targets = node.targets if isinstance(node, ast.Assign) else [getattr(node, "target", None)]
    return [t.id for t in targets if isinstance(t, ast.Name)]


def stray_limits(source: str) -> list[str]:
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.keyword) and node.arg in LIMIT_KEYWORDS and literal(node.value):
            found.append(f"{node.arg}=")
        if isinstance(node, ast.Call) and callee(node) in LIMIT_ARGS:
            index = LIMIT_ARGS[callee(node)]
            if len(node.args) > index and literal(node.args[index]):
                found.append(f"{callee(node)}(literal)")
        if isinstance(node, ast.Assign | ast.AnnAssign):
            names = target_names(node)
            if any(n in LIMITS for n in names) and literal(node.value):
                found.extend(names)
            found.extend(n for n in names if n.isupper() and any(p in n for p in LIMIT_NAMES))
    return found


def runtime_modules() -> list[Path]:
    packages = [ROOT / name / f"ripple_{name}" for name in RUNTIME]
    return sorted(p for package in packages for p in package.rglob("*.py") if p != SETTINGS)


@pytest.mark.parametrize(
    "source",
    [
        "RunBudget(5.0)",
        "AgentSearch(service, scope, 3)",
        "Budget(cost_cap_usd=5.0)",
        "run_bakeoff(questions, providers, cap_usd=10.0, clock=clock)",
        "AgentSearch(service, scope, max_searches=3)",
        "MAX_SEARCHES_PER_AGENT = 3",
        "WEB_SEARCH_MAX_USES: int = 3",
        "class Limits:\n    cost_cap_usd: float = 5.0",
    ],
)
def test_the_scan_catches_a_copied_limit(source: str) -> None:
    assert stray_limits(source)


def test_no_runtime_module_holds_a_copy_of_the_spending_limits() -> None:
    modules = runtime_modules()
    assert len(modules) > 100
    assert not stray_limits("RunBudget(settings.cost_cap_usd)")
    found = {str(p.relative_to(ROOT)): stray_limits(p.read_text("utf-8")) for p in modules}
    assert {path: hits for path, hits in found.items() if hits} == {}
