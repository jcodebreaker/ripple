import hashlib
from collections.abc import Sequence
from datetime import date

from pydantic import Field, model_validator

from ripple_contracts.world.base import (
    Name,
    Sha256,
    WorldModel,
    latest_date,
    require,
    sorted_unique,
)
from ripple_contracts.world.library import (
    ChannelMove,
    ChannelPrior,
    EntityRecord,
    EventLibrary,
    Sensitivity,
)
from ripple_contracts.world.vocab import CHANNEL_YARDSTICKS, Channel


def library_sha256(library: EventLibrary) -> str:
    return hashlib.sha256(library.model_dump_json().encode("utf-8")).hexdigest()


def preferred_priors(priors: Sequence[ChannelPrior]) -> dict[Channel, ChannelPrior]:
    chosen: dict[Channel, ChannelPrior] = {}
    for channel in sorted(Channel, key=lambda c: c.value):
        for symbol in CHANNEL_YARDSTICKS[channel]:
            found = next((p for p in priors if p.channel is channel and p.symbol == symbol), None)
            if found is not None:
                chosen[channel] = found
                break
    return chosen


class WorldTables(WorldModel):
    as_of: date
    last_session: date
    catalogue_version: Name
    library_version: Name
    library_sha256: Sha256
    channel_moves: list[ChannelMove]
    channel_priors: list[ChannelPrior]
    sensitivities: list[Sensitivity]
    records: list[EntityRecord]
    without_prices: list[Name] = Field(default_factory=list)

    @model_validator(mode="after")
    def _checked(self) -> "WorldTables":
        moves = [(m.event_id, m.channel.value) for m in self.channel_moves]
        require(sorted_unique(moves), "channel moves sorted by event then channel")
        priors = [(p.channel.value, p.symbol) for p in self.channel_priors]
        require(sorted_unique(priors), "channel priors sorted by channel then symbol")
        require(sorted_unique([s.target_id for s in self.sensitivities]), "sensitivities sorted")
        require(sorted_unique([r.target_id for r in self.records]), "records sorted")
        require(sorted_unique(self.without_prices), "without_prices sorted")
        latest = latest_date(self)
        require(latest is None or latest <= self.as_of, "no date may fall after the as-of day")
        return self

    def preferred_priors(self) -> list[ChannelPrior]:
        return [p for _, p in sorted(preferred_priors(self.channel_priors).items())]
