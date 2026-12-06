import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date

XBRLI = "{http://www.xbrl.org/2003/instance}"
XBRLDI = "{http://xbrl.org/2006/xbrldi}"
UNSAFE = re.compile(r"<!(?:DOCTYPE|ENTITY)", re.IGNORECASE)
REVENUE_CONCEPTS = (
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "SalesRevenueNet",
    "Revenue",
)
SHARE_CONCEPT = "ConcentrationRiskPercentage1"
STANDARD_NAMESPACES = ("fasb.org/us-gaap", "xbrl.ifrs.org")
SEGMENT_AXIS = "StatementBusinessSegmentsAxis"
GEO_AXIS = "StatementGeographicalAxis"
CUSTOMER_AXIS = "MajorCustomersAxis"
QUALIFIER_MEMBERS = {
    "ConcentrationRiskByBenchmarkAxis": frozenset(
        {"RevenueFromContractWithCustomerMember", "SalesRevenueNetMember", "RevenueBenchmarkMember"}
    ),
    "ConcentrationRiskByTypeAxis": frozenset({"CustomerConcentrationRiskMember"}),
}
YEAR_DAYS = (350, 380)
QUARTER_DAYS = (80, 100)
MAX_INSTANCE_CHARS = 40_000_000
BENCHMARK_AXIS = "ConcentrationRiskByBenchmarkAxis"


@dataclass(frozen=True)
class XbrlFact:
    concept: str
    axis: str | None
    member: str | None
    end: date
    unit: str
    value: float
    span: tuple[int, int]


@dataclass(frozen=True)
class Context:
    members: tuple[tuple[str, str], ...]
    start: date | None
    end: date | None


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].rsplit(":", 1)[-1]


def _namespace(tag: str) -> str:
    return tag[1 : tag.index("}")] if tag.startswith("{") else ""


def _day(node: ET.Element | None) -> date | None:
    try:
        return date.fromisoformat((node.text or "").strip()) if node is not None else None
    except ValueError:
        return None


def _contexts(root: ET.Element) -> dict[str, Context]:
    found: dict[str, Context] = {}
    for node in root.iter(f"{XBRLI}context"):
        members = tuple(
            (local(m.get("dimension", "")), local((m.text or "").strip()))
            for m in node.iter(f"{XBRLDI}explicitMember")
        )
        typed = any(True for _ in node.iter(f"{XBRLDI}typedMember"))
        period = node.find(f"{XBRLI}period")
        start = _day(period.find(f"{XBRLI}startDate")) if period is not None else None
        end = _day(period.find(f"{XBRLI}endDate")) if period is not None else None
        if not typed:
            found[node.get("id", "")] = Context(members, start, end)
    return found


def _covers(context: Context, period_end: date, days: tuple[int, int]) -> bool:
    if context.start is None or context.end != period_end:
        return False
    return days[0] <= (context.end - context.start).days <= days[1]


def _dimension(context: Context) -> tuple[str | None, str | None] | None:
    main = [(a, m) for a, m in context.members if a not in QUALIFIER_MEMBERS]
    for axis, member in context.members:
        if axis in QUALIFIER_MEMBERS and member not in QUALIFIER_MEMBERS[axis]:
            return None
    if not main:
        return (None, None)
    if len(main) == 1 and main[0][0] in (SEGMENT_AXIS, GEO_AXIS, CUSTOMER_AXIS):
        return main[0]
    return None


def _value(node: ET.Element) -> float | None:
    raw = (node.text or "").strip()
    if re.fullmatch(r"-?\d+(?:\.\d+)?", raw) is None:
        return None
    scale = node.get("scale")
    return float(raw) * (10 ** int(scale) if scale and scale.lstrip("-").isdigit() else 1)


def _span(text: str, concept: str, context_id: str, raw: str) -> tuple[int, int] | None:
    pattern = (
        rf"<(?:[\w-]+:)?{concept}\b[^>]*\bcontextRef=\"{re.escape(context_id)}\"[^>]*>"
        rf"\s*{re.escape(raw)}\s*</(?:[\w-]+:)?{concept}>"
    )
    found = re.search(pattern, text)
    return (found.start(), found.end()) if found else None


def _benchmarked(concept: str, context: Context) -> bool:
    if concept != SHARE_CONCEPT:
        return True
    return any(
        axis == BENCHMARK_AXIS and member in QUALIFIER_MEMBERS[BENCHMARK_AXIS]
        for axis, member in context.members
    )


def _read(text: str, node: ET.Element, context: Context) -> XbrlFact | None:
    if not _benchmarked(local(node.tag), context):
        return None
    dimension = _dimension(context)
    value = _value(node)
    span = _span(text, local(node.tag), node.get("contextRef", ""), (node.text or "").strip())
    if dimension is None or value is None or span is None or context.end is None:
        return None
    return XbrlFact(
        concept=local(node.tag),
        axis=dimension[0],
        member=dimension[1],
        end=context.end,
        unit=node.get("unitRef", ""),
        value=value,
        span=span,
    )


def instance_facts(
    text: str, period_end: date, days: tuple[int, int] = YEAR_DAYS
) -> list[XbrlFact]:
    if len(text) > MAX_INSTANCE_CHARS or UNSAFE.search(text) is not None:
        return []
    try:
        root = ET.fromstring(text)  # noqa: S314
    except ET.ParseError:
        return []
    contexts = {k: c for k, c in _contexts(root).items() if _covers(c, period_end, days)}
    wanted = {*REVENUE_CONCEPTS, SHARE_CONCEPT}
    found: list[XbrlFact] = []
    for node in root:
        standard = any(ns in _namespace(node.tag) for ns in STANDARD_NAMESPACES)
        if local(node.tag) not in wanted or not standard:
            continue
        context = contexts.get(node.get("contextRef", ""))
        fact = _read(text, node, context) if context is not None else None
        if fact is not None:
            found.append(fact)
    return found
