import json
from pathlib import Path

import pytest

from ripple_contracts.enums import Calendar, RoleClass
from ripple_contracts.models import Entity
from ripple_data.build import SEED_DIR
from ripple_data.killtest.dataset import HubDayBuilder
from ripple_data.market.factors import PricePanel
from ripple_data.seeding.files import SeedFiles
from ripple_data.seeding.light_names import GRANDFATHERED
from ripple_data.seeding.verify import verify_seed
from ripple_data.world import (
    LightNameInCompanyArmError,
    check_company_arms,
    load_light_names,
)
from ripple_testing.data import synthetic_closes
from ripple_testing.data_seed import copy_seed


def _entity(symbol: str, cik: str | None = None, hub: bool = False) -> Entity:
    return Entity(
        entity_id=symbol.lower(),
        name=symbol,
        short_name=symbol,
        ticker=symbol,
        yf_symbol=symbol,
        country="US",
        calendar=Calendar.US,
        currency="USD",
        role="test",
        role_class=RoleClass.COMPONENTS,
        is_hub=hub,
        cik=cik,
    )


def _light_problems(files: SeedFiles) -> list[str]:
    return [p for p in verify_seed(files).problems if "light name" in p]


def test_light_names_never_enter_the_company_arms(tmp_path: Path) -> None:
    light = load_light_names()
    seed = SeedFiles(SEED_DIR)
    events = seed.events()
    assert {e.yf_symbol for e in events} & light.symbols() == GRANDFATHERED
    check_company_arms(seed.entities(), events, light)
    assert _light_problems(seed) == []
    stray = next(n for n in light.names if n.symbol not in GRANDFATHERED)
    with pytest.raises(LightNameInCompanyArmError):
        check_company_arms([_entity(stray.symbol)], [], light)
    with pytest.raises(LightNameInCompanyArmError):
        check_company_arms([_entity("ZZZZ", cik=stray.cik)], [], light)
    files = copy_seed(tmp_path)
    path = files.root / "events.jsonl"
    lines = path.read_text("utf-8").splitlines()
    first = json.loads(lines[0])
    first["yf_symbol"] = stray.symbol
    path.write_text("\n".join([json.dumps(first), *lines[1:]]) + "\n", "utf-8")
    assert _light_problems(files) == [
        f"light name in a company arm (v2.1, v2.2 or later): event {first['event_id']}"
    ]
    extra = [n.symbol for n in light.names[:3]]
    closes = synthetic_closes(dict.fromkeys(["HA", "U1", *extra], 1.0), days=600)
    builder = HubDayBuilder(PricePanel(closes), [_entity("HA", hub=True), _entity("U1")], {})
    assert set(builder.names) == {"ha", "u1"}
    assert builder.hubs == ["ha"]
