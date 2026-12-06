from collections.abc import Callable

import pytest
from pydantic import ValidationError

from ripple_contracts.enums import SeverityBucket, ShockClass
from ripple_contracts.registry import BaseRate, DemandChannel, SpecRegistry, Template
from ripple_engine.params.registry import SHIPPED_REGISTRY, Registry

KEY = SHIPPED_REGISTRY.template(ShockClass.KEY_PERSON_DEPARTURE)
CUT = SHIPPED_REGISTRY.template(ShockClass.CUSTOMER_SPEND_CUT)


def _player(template: Template, **update: object) -> Template:
    assert template.player is not None
    return template.model_copy(update={"player": template.player.model_copy(update=update)})


def _templates(*templates: Template) -> Registry:
    return SHIPPED_REGISTRY.model_copy(update={"templates": templates})


def _reworded(**update: object) -> Registry:
    words = SHIPPED_REGISTRY.words().model_copy(update=update)
    return SHIPPED_REGISTRY.model_copy(update={"wording": words})


def _typo_in_demand() -> Registry:
    channels = (*CUT.channels[:-1], DemandChannel(through=("suplier",)))
    return _templates(KEY, CUT.model_copy(update={"channels": channels}))


def _same_rate_twice() -> Registry:
    assert KEY.player is not None
    mild = KEY.player.base_rates[0]
    return _templates(_player(KEY, base_rates=(mild, mild, mild)), CUT)


BROKEN: dict[str, tuple[Callable[[], Registry], str]] = {
    "demand typo": (_typo_in_demand, "unknown link kinds suplier"),
    "buyer typo": (lambda: _templates(_player(KEY, buys_through="supplyer"), CUT), "supplyer"),
    "kind twice": (
        lambda: SHIPPED_REGISTRY.model_copy(
            update={"link_kinds": (*SHIPPED_REGISTRY.link_kinds, SHIPPED_REGISTRY.link_kinds[0])}
        ),
        "repeats the link kind supplier",
    ),
    "template twice": (lambda: _templates(KEY, CUT, KEY), "repeats the template"),
    "bucket missing": (_same_rate_twice, "one base rate per severity bucket"),
    "bad placeholder": (
        lambda: _reworded(exposure={**SHIPPED_REGISTRY.words().exposure, "rival": "{source}"}),
        "bad placeholder",
    ),
    "rationale missing": (
        lambda: _reworded(rationales={SeverityBucket.MILD: "Calm."}),
        "one rationale per severity bucket",
    ),
}


@pytest.mark.parametrize("name", BROKEN)
def test_a_broken_registry_is_refused_at_load(name: str) -> None:
    build, message = BROKEN[name]
    with pytest.raises(ValidationError, match=message):
        Registry.model_validate(build().model_dump())


def test_base_rates_must_sum_to_one() -> None:
    with pytest.raises(ValidationError, match="do not sum to 1"):
        BaseRate(bucket=SeverityBucket.MILD, probs=(0.5, 0.1, 0.1))


def test_a_spec_registry_must_know_its_template_link_kinds() -> None:
    with pytest.raises(ValidationError, match="unknown link kinds"):
        SpecRegistry(link_kinds=(), template=KEY, hops=3)
