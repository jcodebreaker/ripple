from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ripple_contracts.models import Bar, ImpliedVol
from ripple_contracts.world import MARKET_SYMBOL
from ripple_data import cli
from ripple_data.kb.store import SqliteKB
from ripple_data.world import NoMarketPricesError, StaleStoreError, read_tables, world_build
from ripple_data.world.prices import load_world_prices, open_world_store, world_symbols
from ripple_testing.world_fakes import FAKE_AS_OF, fake_catalogue, fake_library
from ripple_testing.world_fixture import fixture_panel

NOW = datetime(2026, 12, 7, tzinfo=UTC)
EARLIER = date(2026, 6, 30)


class PanelSource:
    name = "synthetic"

    def __init__(self) -> None:
        self.calls: list[tuple[date, date]] = []

    def daily_bars(self, symbols: list[str], start: date, end: date) -> list[Bar]:
        self.calls.append((start, end))
        panel = fixture_panel()
        return [
            Bar(symbol=s, day=d, close=float(c), adj_close=float(c), volume=0.0)
            for s in symbols
            if s in panel.closes
            for d, c in zip(panel.sessions, panel.closes[s], strict=True)
            if start <= d <= end
        ]

    def implied_vol(self, symbol: str, as_of: date) -> ImpliedVol:
        raise NotImplementedError

    def market_cap_usd(self, symbol: str) -> float | None:
        return None


def test_world_build_writes_only_inside_its_own_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work = tmp_path / "cwd"
    work.mkdir()
    monkeypatch.chdir(work)
    kb = SqliteKB(tmp_path / "kb" / "kb.db", tmp_path / "kb" / "docs")
    before = sorted(p.relative_to(tmp_path) for p in (tmp_path / "kb").rglob("*"))
    world = tmp_path / "world"
    built = world_build(world, FAKE_AS_OF, fake_catalogue(), fake_library(), PanelSource(), now=NOW)
    assert built.path.parent == world
    assert read_tables(built.path) == built.tables
    assert list(work.iterdir()) == []
    assert sorted(p.name for p in tmp_path.iterdir()) == ["cwd", "kb", "world"]
    assert sorted(p.relative_to(tmp_path) for p in (tmp_path / "kb").rglob("*")) == before
    assert kb.market.symbols() == []
    assert kb.list_entities() == []
    kb.close()


def test_a_later_build_fetches_only_the_new_days(tmp_path: Path) -> None:
    catalogue, library = fake_catalogue(), fake_library()
    source = PanelSource()
    first = world_build(tmp_path, EARLIER, catalogue, library, source, now=NOW)
    assert first.tables.last_session == EARLIER
    assert {start for start, _ in source.calls} == {date(2000, 1, 1)}
    source.calls.clear()
    second = world_build(tmp_path, FAKE_AS_OF, catalogue, library, source, now=NOW)
    assert {start for start, _ in source.calls} == {date(2026, 7, 1)}
    assert second.loaded is not None
    assert second.loaded.written > 0
    assert second.tables.last_session == FAKE_AS_OF
    store = open_world_store(tmp_path)
    assert store.last_days()[MARKET_SYMBOL] == FAKE_AS_OF
    store.close()


def test_stale_or_empty_stores_are_refused(tmp_path: Path) -> None:
    catalogue, library = fake_catalogue(), fake_library()
    with pytest.raises(NoMarketPricesError):
        world_build(tmp_path / "empty", FAKE_AS_OF, catalogue, library, None, now=NOW)
    store = open_world_store(tmp_path / "old")
    load_world_prices(store, PanelSource(), world_symbols(catalogue), EARLIER, now=NOW)
    store.close()
    with pytest.raises(StaleStoreError):
        world_build(tmp_path / "old", FAKE_AS_OF, catalogue, library, None, now=NOW)
    assert not list((tmp_path / "old").glob("tables_*.json"))


def test_cli_builds_offline_and_fails_cleanly(tmp_path: Path) -> None:
    store = open_world_store(tmp_path)
    load_world_prices(store, PanelSource(), world_symbols(fake_catalogue()), FAKE_AS_OF, now=NOW)
    store.close()
    runner = CliRunner()
    base = ["world-build", "--offline", "--world-dir", str(tmp_path)]
    done = runner.invoke(cli.app, [*base, "--as-of", FAKE_AS_OF.isoformat()])
    assert done.exit_code == 0, done.output
    assert f"last session: {FAKE_AS_OF}" in done.output
    assert (tmp_path / f"tables_{FAKE_AS_OF}.json").is_file()
    bad = runner.invoke(cli.app, [*base, "--as-of", "2026-13-01"])
    assert bad.exit_code == 1
    assert "--as-of must be a date" in bad.output
    assert bad.exception is None or isinstance(bad.exception, SystemExit)
    empty = runner.invoke(cli.app, ["world-build", "--offline", "--world-dir", str(tmp_path / "e")])
    assert empty.exit_code == 1
    assert "error: no ^GSPC prices" in empty.output
    again = runner.invoke(cli.app, ["world-catalogue", "--version", "catalogue-1"])
    assert again.exit_code == 1
    assert "append-only" in again.output
