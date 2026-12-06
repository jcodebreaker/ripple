from datetime import date
from typing import Annotated

from pydantic import Field, model_validator

from ripple_contracts.world.base import (
    Label,
    Name,
    Number,
    WorldModel,
    finite,
    require,
    sorted_unique,
)
from ripple_contracts.world.vocab import (
    CHANNEL_YARDSTICKS,
    YARDSTICK_CHANNEL,
    Basis,
    CatalogueKind,
    Channel,
    Depth,
    EventType,
    Horizon,
    Ring,
    features_problem,
)

QUOTE_MAX_WORDS = 25
SWING_UNITS = (
    "Units of the usual swing of the channel's series over that horizon: the yardstick's "
    "return, or for ^TNX its yield change in percentage points, after removing its regression "
    "on ^GSPC over the swing window; equity_risk uses the plain ^GSPC series."
)
SWING_SCALE = (
    "Usual swing of the channel's series over each horizon in the channel's own unit (log "
    "return, or percentage points of yield for ^TNX), market-orthogonalised as for moves; "
    "equity_risk uses the plain ^GSPC series."
)
RESIDUAL_SCALE = "Daily residual scale in log return; scale by the square root of h for h sessions."
MIN_OWN_SESSIONS = 250
OneLine = Annotated[str, Field(min_length=1, max_length=120, pattern=r"^[^\n\r]+$")]
EventName = Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[^\n\r]+$")]
HttpsUrl = Annotated[str, Field(pattern=r"^https://[^\s]+$")]
Symbol = Annotated[str, Field(min_length=1, max_length=20, pattern=r"^[A-Z0-9^=.\-]+$")]
Positive = Annotated[float, Field(gt=0.0, allow_inf_nan=False)]


class CatalogueRow(WorldModel):
    target_id: Name
    symbol: Symbol
    name: Label
    ring: Ring
    kind: CatalogueKind
    sector: Name | None = None
    yardstick_for: Channel | None = None
    depth: Depth | None = None

    @model_validator(mode="after")
    def _shape(self) -> "CatalogueRow":
        stock = self.kind is CatalogueKind.STOCK
        require((self.ring is Ring.STOCKS) == stock, "stocks, and only stocks, sit in ring two")
        require((self.depth is not None) == stock, "depth is set for stocks only")
        index_only = self.ring is not Ring.MARKET or self.kind is CatalogueKind.INDEX
        require(index_only, "ring zero holds market indices only")
        if self.yardstick_for is not None:
            ok = self.symbol in CHANNEL_YARDSTICKS[self.yardstick_for]
            require(ok, f"{self.symbol} is not a yardstick of {self.yardstick_for}")
        return self


class Catalogue(WorldModel):
    catalogue_version: Name
    rows: list[CatalogueRow] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> "Catalogue":
        ids = [r.target_id for r in self.rows]
        require(sorted_unique(ids), "catalogue rows must be sorted by target id and unique")
        symbols = [r.symbol for r in self.rows]
        require(len(set(symbols)) == len(symbols), "catalogue symbols must be unique")
        funds = {r.target_id for r in self.rows if r.kind is CatalogueKind.SECTOR_FUND}
        bad = sorted(
            r.target_id for r in self.rows if r.sector is not None and r.sector not in funds
        )
        require(not bad, f"sector must name a sector fund row: {bad}")
        covered = {r.yardstick_for for r in self.rows if r.yardstick_for is not None}
        missing = sorted(c.value for c in Channel if c not in covered)
        require(not missing, f"every channel needs a yardstick row: {missing}")
        return self

    def row(self, target_id: str) -> CatalogueRow:
        found = next((r for r in self.rows if r.target_id == target_id), None)
        if found is None:
            raise KeyError(target_id)
        return found


class AnalogueEvent(WorldModel):
    event_id: Name
    name: EventName
    event_type: EventType
    features: dict[str, str]
    first_session: date
    source_url: HttpsUrl
    publisher: OneLine
    quote: Annotated[str, Field(min_length=1, pattern=r"^[^\n\r]+$")]
    yardsticks_available: list[str]

    @model_validator(mode="after")
    def _checked(self) -> "AnalogueEvent":
        problem = features_problem(self.event_type, self.features)
        require(problem is None, problem or "")
        require(len(self.quote.split()) <= QUOTE_MAX_WORDS, "a quote has at most 25 words")
        require(self.first_session.weekday() < 5, "the first session must be a weekday")
        symbols = self.yardsticks_available
        require(sorted_unique(symbols), "yardsticks_available must be sorted and unique")
        unknown = [s for s in symbols if s not in YARDSTICK_CHANNEL]
        require(not unknown, f"not a channel yardstick: {unknown}")
        return self


class EventLibrary(WorldModel):
    library_version: Name
    events: list[AnalogueEvent] = Field(min_length=1)

    @model_validator(mode="after")
    def _ordered(self) -> "EventLibrary":
        ids = [e.event_id for e in self.events]
        require(sorted_unique(ids), "library events must be sorted by event id and unique")
        return self


class Horizons(WorldModel):
    h1: Number
    h5: Number
    h20: Number

    def at(self, horizon: Horizon) -> float:
        return {Horizon.H1: self.h1, Horizon.H5: self.h5, Horizon.H20: self.h20}[horizon]


class PositiveHorizons(WorldModel):
    h1: Positive
    h5: Positive
    h20: Positive

    def at(self, horizon: Horizon) -> float:
        return {Horizon.H1: self.h1, Horizon.H5: self.h5, Horizon.H20: self.h20}[horizon]


class ChannelMove(WorldModel):
    event_id: Name
    channel: Channel
    symbol: Symbol
    move: Horizons = Field(description=SWING_UNITS)
    end_session: date

    @model_validator(mode="after")
    def _yardstick(self) -> "ChannelMove":
        ok = self.symbol in CHANNEL_YARDSTICKS[self.channel]
        require(ok, f"{self.symbol} is not a yardstick of {self.channel}")
        return self


class ChannelPrior(WorldModel):
    channel: Channel
    symbol: Symbol
    swing: PositiveHorizons = Field(description=SWING_SCALE)
    news_mean: Horizons = Field(description=SWING_UNITS)
    news_sd: PositiveHorizons = Field(description=SWING_UNITS)
    n_days: int = Field(ge=1)

    @model_validator(mode="after")
    def _yardstick(self) -> "ChannelPrior":
        ok = self.symbol in CHANNEL_YARDSTICKS[self.channel]
        require(ok, f"{self.symbol} is not a yardstick of {self.channel}")
        return self


class RecordEntry(WorldModel):
    event_id: Name
    move: Horizons
    end_session: date


class EntityRecord(WorldModel):
    target_id: Name
    market_id: Name | None
    entries: list[RecordEntry] = Field(default_factory=list)

    @model_validator(mode="after")
    def _ordered(self) -> "EntityRecord":
        ids = [e.event_id for e in self.entries]
        require(sorted_unique(ids), "record entries must be sorted by event id and unique")
        return self


class Shrinkage(WorldModel):
    toward: Name | None
    ridge_lambda: float = Field(ge=0.0, allow_inf_nan=False)


class Residual(WorldModel):
    scale: Positive = Field(description=RESIDUAL_SCALE)
    df: float = Field(gt=2.0, allow_inf_nan=False)


class Sensitivity(WorldModel):
    target_id: Name
    basis: Basis
    coefficients: dict[Channel, float]
    window_start: date
    window_end: date
    n_sessions: int = Field(ge=1)
    shrinkage: Shrinkage
    residual: Residual
    swing: PositiveHorizons

    @model_validator(mode="after")
    def _checked(self) -> "Sensitivity":
        require(self.window_start < self.window_end, "the window must start before it ends")
        require(finite(list(self.coefficients.values())), "coefficients must be finite")
        require(Channel.EQUITY_RISK in self.coefficients, "the market enters through equity_risk")
        if self.basis is Basis.MARKET:
            only_market = set(self.coefficients) == {Channel.EQUITY_RISK}
            require(only_market, "a market-basis sensitivity has the equity_risk coefficient only")
        if self.basis is Basis.OWN:
            enough = self.n_sessions >= MIN_OWN_SESSIONS
            require(enough, "an own sensitivity needs at least 250 sessions")
        return self
