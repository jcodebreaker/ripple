from pathlib import Path

from pydantic import Field, model_validator

from ripple_contracts.registry import (
    DemandChannel,
    FollowHub,
    LinkKind,
    LinksChannel,
    OwnDraws,
    Rule,
    SectorChannel,
    SpecRegistry,
    Template,
    check_registry,
)
from ripple_engine.errors import InvalidSpecError
from ripple_engine.params.wording import TemplateWording, Wording

REGISTRY_FILE = Path(__file__).with_name("registry.json")


def link_kind(kinds: tuple[LinkKind, ...], kind: str) -> LinkKind:
    for found in kinds:
        if found.id == kind:
            return found
    raise InvalidSpecError(f"the registry has no link kind {kind}")


def _wording_gaps(template: Template, wording: TemplateWording | None) -> list[str]:
    if wording is None:
        return [f"template {template.id}"]
    gaps = []
    if template.size == "relative" and wording.magnitude is None:
        gaps.append(f"the size of {template.id}")
    if template.player is not None and wording.player is None:
        gaps.append(f"the player of {template.id}")
    return gaps


class Registry(Rule):
    link_kinds: tuple[LinkKind, ...]
    templates: tuple[Template, ...]
    hops: int = Field(ge=1)
    wording: Wording | None = None

    @model_validator(mode="after")
    def _worded(self) -> "Registry":
        check_registry(self.link_kinds, self.templates)
        if self.wording is None:
            return self
        gaps = [f"link kind {k.id}" for k in self.link_kinds if k.id not in self.wording.exposure]
        for template in self.templates:
            gaps.extend(_wording_gaps(template, self.wording.templates.get(template.id)))
        if gaps:
            raise ValueError(f"the registry has no wording for {', '.join(gaps)}")
        return self

    def link_kind(self, kind: str) -> LinkKind:
        return link_kind(self.link_kinds, kind)

    def template(self, template_id: str) -> Template:
        for found in self.templates:
            if found.id == template_id:
                return found
        raise InvalidSpecError(f"the registry has no template for {template_id}")

    def for_shock(self, template_id: str) -> SpecRegistry:
        template = self.template(template_id)
        return SpecRegistry(link_kinds=self.link_kinds, template=template, hops=self.hops)

    def words(self) -> Wording:
        if self.wording is None:
            raise InvalidSpecError("this registry has no wording, so its specs cannot be labelled")
        return self.wording


def load_registry(path: Path) -> Registry:
    return Registry.model_validate_json(path.read_text("utf-8"))


SHIPPED_REGISTRY = load_registry(REGISTRY_FILE)


def sector_rule(template: Template) -> FollowHub | OwnDraws | None:
    found = [c.rule for c in template.channels if isinstance(c, SectorChannel)]
    return found[0] if found else None


def has_links(template: Template) -> bool:
    return any(isinstance(c, LinksChannel) for c in template.channels)


def demand_kinds(template: Template) -> tuple[str, ...]:
    return tuple(k for c in template.channels if isinstance(c, DemandChannel) for k in c.through)
