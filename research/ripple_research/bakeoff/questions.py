import hashlib
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import Field

from ripple_contracts.enums import EdgeType, ExposureBasis
from ripple_contracts.evidence import COMPANY_DOMAINS, FILING_DOMAINS
from ripple_contracts.models import Edge, Model
from ripple_contracts.protocols import KnowledgeBase
from ripple_contracts.search import MAX_QUERIES, short_query

type Group = Literal["disclosed", "undisclosed", "rival"]
GROUPS: tuple[Group, ...] = ("disclosed", "undisclosed", "rival")
GROUP_SIZE = 10
SEED = "ripple-search-bakeoff-1"


class BakeoffQuestion(Model):
    question_id: str
    group: Group
    edge_id: str
    relation: EdgeType
    objective: str
    queries: list[str] = Field(min_length=1, max_length=MAX_QUERIES)
    include_domains: list[str]


def group_of(edge: Edge) -> Group | None:
    if edge.type == EdgeType.RIVAL:
        return "rival"
    if edge.type not in (EdgeType.SUPPLIER, EdgeType.CUSTOMER):
        return None
    return "disclosed" if edge.exposure_basis == ExposureBasis.DISCLOSED else "undisclosed"


def wording(relation: EdgeType, src: str, dst: str) -> tuple[str, list[str]]:
    if relation == EdgeType.SUPPLIER:
        return f"Evidence that {dst} sells to {src}", [
            f"{dst} customer {src}",
            f"{src} supplier {dst}",
        ]
    if relation == EdgeType.CUSTOMER:
        return f"Evidence that {dst} buys from {src}", [
            f"{src} customer {dst}",
            f"{dst} supplier {src}",
        ]
    return f"Evidence that {src} and {dst} compete", [
        f"{src} {dst} competitor",
        f"{src} competition {dst}",
    ]


def question_for(edge: Edge, group: Group, names: dict[str, str]) -> BakeoffQuestion:
    src, dst = names[edge.src_id], names[edge.dst_id]
    objective, queries = wording(EdgeType(edge.type), src, dst)
    owners = (edge.src_id, edge.dst_id)
    domains = sorted({d for owner in owners for d in COMPANY_DOMAINS.get(owner, ())})
    return BakeoffQuestion(
        question_id=f"{group}:{edge.edge_id}",
        group=group,
        edge_id=edge.edge_id,
        relation=EdgeType(edge.type),
        objective=objective,
        queries=[short_query(q) for q in queries],
        include_domains=[*sorted(FILING_DOMAINS), *domains],
    )


def draw_rank(edge_id: str) -> str:
    return hashlib.sha256(f"{SEED}:{edge_id}".encode()).hexdigest()


def build_questions(kb: KnowledgeBase, size: int = GROUP_SIZE) -> list[BakeoffQuestion]:
    names = {e.entity_id: e.short_name for e in kb.list_entities()}
    edges = kb.edges_between(sorted(names))
    chosen: list[BakeoffQuestion] = []
    for group in GROUPS:
        members = [e for e in edges if group_of(e) == group]
        drawn = sorted(members, key=lambda e: draw_rank(e.edge_id))[:size]
        chosen.extend(question_for(e, group, names) for e in sorted(drawn, key=lambda e: e.edge_id))
    return chosen


def save_questions(path: Path, questions: Sequence[BakeoffQuestion]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(q.model_dump_json() + "\n" for q in questions), "utf-8")


def load_questions(path: Path) -> list[BakeoffQuestion]:
    lines = path.read_text("utf-8").splitlines()
    return [BakeoffQuestion.model_validate_json(line) for line in lines if line.strip()]
