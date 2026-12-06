import csv
from pathlib import Path

from ripple_contracts.world import CatalogueKind, Depth, Ring
from ripple_data.world import load_catalogue, load_light_names

SEED = Path(__file__).resolve().parents[1] / "seed"


def test_catalogue_validates_and_matches_the_roster_and_the_deep_names() -> None:
    catalogue = load_catalogue()
    light = load_light_names()
    rows = {r.target_id: r for r in catalogue.rows}
    with (SEED / "entities.csv").open(encoding="utf-8") as handle:
        deep_symbols = {row["yf_symbol"] for row in csv.DictReader(handle)}
    deep = {r.symbol for r in catalogue.rows if r.depth is Depth.DEEP}
    lights = {r.target_id for r in catalogue.rows if r.depth is Depth.LIGHT}
    ring0 = sorted(r.symbol for r in catalogue.rows if r.ring is Ring.MARKET)
    sector_funds = [r for r in catalogue.rows if r.kind is CatalogueKind.SECTOR_FUND]
    assert light.catalogue_version == catalogue.catalogue_version
    assert ring0 == ["^GSPC", "^NDX", "^NYA", "^RUT", "^VIX"]
    assert len(sector_funds) == 11
    assert deep == deep_symbols
    assert lights == {n.target_id for n in light.names}
    assert not deep & light.symbols()
    assert all(rows[n.target_id].sector == n.sector for n in light.names)
    assert len(light.names) > 450
