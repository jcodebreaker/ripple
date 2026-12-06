from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ripple_contracts.enums import RoleClass, SeverityBucket, Window

KindId = Annotated[str, Field(pattern=r"^[a-z0-9_.-]+$")]
Share = Annotated[float, Field(ge=0.0, le=1.0)]
SUM_TOLERANCE = 1e-9


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class LinkKind(Rule):
    id: KindId
    kappa: str
    sign: Literal["same", "from_input"]


class Windows(Rule):
    reaction: Window
    drift: Window


class FollowHub(Rule):
    rule: Literal["follow_hub"] = "follow_hub"


class OwnDraws(Rule):
    rule: Literal["own_draws"] = "own_draws"
    windows: Windows


SectorRule = Annotated[FollowHub | OwnDraws, Field(discriminator="rule")]


class SectorChannel(Rule):
    kind: Literal["sector"] = "sector"
    rule: SectorRule


class LinksChannel(Rule):
    kind: Literal["links"] = "links"


class DemandChannel(Rule):
    kind: Literal["demand"] = "demand"
    through: tuple[KindId, ...]


Channel = Annotated[SectorChannel | LinksChannel | DemandChannel, Field(discriminator="kind")]


class Lift(Rule):
    rule: Literal["lift"] = "lift"


class RivalBonus(Rule):
    rule: Literal["rival_bonus"] = "rival_bonus"
    through: KindId


Counter = Annotated[Lift | RivalBonus, Field(discriminator="rule")]


class BaseRate(Rule):
    bucket: SeverityBucket
    probs: tuple[Share, Share, Share]

    @model_validator(mode="after")
    def _sums_to_one(self) -> "BaseRate":
        if abs(sum(self.probs) - 1.0) > SUM_TOLERANCE:
            raise ValueError(f"the {self.bucket} base rates do not sum to 1")
        return self


class PlayerRule(Rule):
    id: KindId
    member_roles: tuple[RoleClass, ...] = Field(min_length=1)
    buys_through: KindId
    into_origin: bool
    counter: Counter
    base_rates: tuple[BaseRate, BaseRate, BaseRate]
    decision_hours: float = Field(gt=0.0)

    @model_validator(mode="after")
    def _every_bucket(self) -> "PlayerRule":
        if {r.bucket for r in self.base_rates} != set(SeverityBucket):
            raise ValueError(f"player {self.id} needs one base rate per severity bucket")
        return self


class Template(Rule):
    id: KindId
    hub: Windows
    severity: Window
    size: Literal["unsized", "relative"]
    multiplier: str
    channels: tuple[Channel, ...] = Field(min_length=1)
    player: PlayerRule | None

    @model_validator(mode="after")
    def _one_channel_each(self) -> "Template":
        kinds = [c.kind for c in self.channels]
        if len(set(kinds)) != len(kinds):
            raise ValueError(f"template {self.id} repeats a channel")
        return self


def named_kinds(template: Template) -> set[str]:
    named = {k for c in template.channels if isinstance(c, DemandChannel) for k in c.through}
    if template.player is not None:
        named.add(template.player.buys_through)
        if isinstance(template.player.counter, RivalBonus):
            named.add(template.player.counter.through)
    return named


def _unique(what: str, ids: list[str]) -> None:
    repeated = sorted({i for i in ids if ids.count(i) > 1})
    if repeated:
        raise ValueError(f"the registry repeats the {what} {', '.join(repeated)}")


def check_registry(kinds: tuple[LinkKind, ...], templates: tuple[Template, ...]) -> None:
    _unique("link kind", [k.id for k in kinds])
    _unique("template", [t.id for t in templates])
    known = {k.id for k in kinds}
    for template in templates:
        unknown = sorted(named_kinds(template) - known)
        if unknown:
            raise ValueError(
                f"template {template.id} names unknown link kinds {', '.join(unknown)}"
            )


class SpecRegistry(Rule):
    link_kinds: tuple[LinkKind, ...]
    template: Template
    hops: int = Field(ge=1)

    @model_validator(mode="after")
    def _consistent(self) -> "SpecRegistry":
        check_registry(self.link_kinds, (self.template,))
        return self
