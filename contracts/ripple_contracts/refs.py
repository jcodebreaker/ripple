import re
from dataclasses import dataclass
from typing import Annotated, Literal, get_args

from pydantic import PlainSerializer, PlainValidator, WithJsonSchema

type ShockField = Literal["priced_in", "magnitude", "analogues"]
type EdgeField = Literal["exposure", "exists", "sign", "reach", "gain"]
type ThemeField = Literal["gain"]

SHOCK_FIELDS: tuple[ShockField, ...] = get_args(ShockField.__value__)
EDGE_FIELDS: tuple[EdgeField, ...] = get_args(EdgeField.__value__)
THEME_FIELDS: tuple[ThemeField, ...] = get_args(ThemeField.__value__)
NAME = re.compile(r"[a-z0-9_.-]+")
EDGE_ID = re.compile(r"([a-z0-9_.-]+)>([a-z0-9_.-]+):([a-z0-9_.-]+)")


def is_name(text: object) -> bool:
    return isinstance(text, str) and NAME.fullmatch(text) is not None


def require(ok: bool, what: str) -> None:
    if not ok:
        raise ValueError(f"not a valid {what}")


@dataclass(frozen=True)
class EdgeId:
    src_id: str
    dst_id: str
    type: str

    def __post_init__(self) -> None:
        ends = is_name(self.src_id) and is_name(self.dst_id)
        require(ends and is_name(self.type), "edge id")

    def __str__(self) -> str:
        return f"{self.src_id}>{self.dst_id}:{self.type}"


@dataclass(frozen=True)
class ShockSlot:
    field: ShockField

    def __post_init__(self) -> None:
        require(self.field in SHOCK_FIELDS, "shock slot")

    def __str__(self) -> str:
        return f"shock:{self.field}"


@dataclass(frozen=True)
class EdgeSlot:
    edge: EdgeId
    field: EdgeField

    def __post_init__(self) -> None:
        require(isinstance(self.edge, EdgeId) and self.field in EDGE_FIELDS, "edge slot")

    def __str__(self) -> str:
        return f"edge:{self.edge}:{self.field}"


@dataclass(frozen=True)
class PolicySlot:
    player_id: str

    def __post_init__(self) -> None:
        require(is_name(self.player_id), "policy slot")

    def __str__(self) -> str:
        return f"player:{self.player_id}:policy"


@dataclass(frozen=True)
class ThemeSlot:
    field: ThemeField

    def __post_init__(self) -> None:
        require(self.field in THEME_FIELDS, "theme slot")

    def __str__(self) -> str:
        return f"theme:{self.field}"


type SlotRef = ShockSlot | EdgeSlot | PolicySlot | ThemeSlot

PRICED_IN = ShockSlot("priced_in")
MAGNITUDE = ShockSlot("magnitude")
ANALOGUES = ShockSlot("analogues")
THEME_GAIN = ThemeSlot("gain")


def parse_edge_id(text: str) -> EdgeId | None:
    match = EDGE_ID.fullmatch(text)
    if match is None:
        return None
    return EdgeId(match[1], match[2], match[3])


def parse_slot_ref(text: str) -> SlotRef | None:
    head, _, rest = text.partition(":")
    match head, rest.rpartition(":"):
        case "shock", ("", "", "priced_in" | "magnitude" | "analogues" as field):
            return ShockSlot(field)
        case "edge", (edge_text, ":", "exposure" | "exists" | "sign" | "reach" | "gain" as field):
            edge = parse_edge_id(edge_text)
            return None if edge is None else EdgeSlot(edge, field)
        case "player", (player_id, ":", "policy") if is_name(player_id):
            return PolicySlot(player_id)
        case "theme", ("", "", "gain" as field):
            return ThemeSlot(field)
    return None


def _slot_input(value: object) -> SlotRef:
    if isinstance(value, ShockSlot | EdgeSlot | PolicySlot | ThemeSlot):
        return value
    ref = parse_slot_ref(value) if isinstance(value, str) else None
    if ref is None:
        raise ValueError(f"not a slot id: {value!r}")
    return ref


def _edge_input(value: object) -> EdgeId:
    if isinstance(value, EdgeId):
        return value
    edge = parse_edge_id(value) if isinstance(value, str) else None
    if edge is None:
        raise ValueError(f"not an edge id: {value!r}")
    return edge


type SlotRefText = Annotated[
    SlotRef,
    PlainValidator(_slot_input),
    PlainSerializer(str, return_type=str),
    WithJsonSchema({"type": "string"}),
]
type EdgeIdText = Annotated[
    EdgeId,
    PlainValidator(_edge_input),
    PlainSerializer(str, return_type=str),
    WithJsonSchema({"type": "string"}),
]
