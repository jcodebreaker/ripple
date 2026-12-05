import json
import shutil
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from ripple_contracts.enums import IvSource, SourceTier
from ripple_contracts.errors import ExternalSourceError
from ripple_contracts.models import Bar, Document, ImpliedVol
from ripple_contracts.settings import Settings
from ripple_data import cli, open_filing_source, open_kb
from ripple_data.build import SEED_DIR, run_build
from ripple_data.documents import make_document
from ripple_data.errors import DataError
from ripple_data.factory import open_sqlite_kb
from ripple_data.killtest import runner as killtest_runner
from ripple_data.killtest.forward_runner import NOT_FROZEN, NOT_STARTED
from ripple_data.killtest.forward_store import FORWARD_FILE
from ripple_data.killtest.runner import (
    HOLDOUT_FILE,
    VERSION_1_FILE,
    HoldoutAlreadyScoredError,
    reserve_holdout,
    run_killtest,
)
from ripple_data.seeding.files import EDGES_FILE, SeedFiles
from ripple_testing.data import synthetic_closes

runner = CliRunner()


class FakeSource:
    name = "fake_prices"

    def __init__(self, fail: bool = False) -> None:
        self.calls = 0
        self.fail = fail

    def daily_bars(self, symbols: list[str], start: date, end: date) -> list[Bar]:
        self.calls += 1
        if self.fail:
            raise ExternalSourceError("no prices today")
        closes = synthetic_closes(dict.fromkeys(symbols, 1.0), days=650, start="2021-06-01")
        return [
            Bar(symbol=s, day=stamp.date(), close=float(v), adj_close=float(v), volume=1.0)
            for s in symbols
            for stamp, v in zip(
                pd.DatetimeIndex(closes[s].index), closes[s].to_numpy(), strict=True
            )
        ]

    def implied_vol(self, symbol: str, as_of: date) -> ImpliedVol:
        return ImpliedVol(
            symbol=symbol, as_of=as_of, value_annual=0.3, source=IvSource.PROXY_EWMA_REALISED
        )

    def market_cap_usd(self, symbol: str) -> float | None:
        return 1e9


class NoCapSource(FakeSource):
    def market_cap_usd(self, symbol: str) -> float | None:
        return None


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("RIPPLE_DB_PATH", str(tmp_path / "ripple.db"))
    monkeypatch.setenv("RIPPLE_DOCS_DIR", str(tmp_path / "docs"))
    return Settings()


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    root = tmp_path_factory.mktemp("built")
    settings = Settings(db_path=root / "ripple.db", docs_dir=root / "docs")
    summary = run_build(settings, source=FakeSource(), refresh=False)
    assert summary.market_states == 42
    return settings


def test_build_writes_states_reactions_and_caches_prices(built: Settings) -> None:
    source = FakeSource()
    again = run_build(built, source=source, refresh=False)
    assert source.calls == 0
    assert again.bars_written == 0
    assert again.seed.edges == 0
    offline = run_build(built, source=None, refresh=False)
    assert offline.market_states == 42
    kb = open_kb(built)
    states = kb.market_state(["nvda", "tsmc"])
    assert all(s.mcap_usd == 1e9 for s in states)
    assert kb.theme_vol_daily() > 0
    run_build(built, source=NoCapSource(), refresh=False)
    kept = open_kb(built).market_state(["nvda", "tsmc"])
    assert all(s.mcap_usd == 1e9 for s in kept)
    assert offline.events_with_reactions >= 1


def test_build_without_prices_skips_market_state(settings: Settings) -> None:
    summary = run_build(settings, source=None, refresh=False)
    assert summary.market_states == 0
    assert any("theme volatility" in s for s in summary.skipped)


def test_killtest_runner_scores_the_holdout_once(built: Settings, tmp_path: Path) -> None:
    reports = tmp_path / "reports"
    first = json.loads(json.dumps(run_killtest(built, SEED_DIR, reports, draws=20)))
    assert first["holdout"] is None
    assert first["forward"]["status"] == NOT_STARTED
    assert not (reports / FORWARD_FILE).exists()
    body = json.loads((reports / "kill_test.json").read_text("utf-8"))
    assert body["development_exploratory"]["set"] == "development"
    text = (reports / "kill_test.md").read_text("utf-8")
    assert text.startswith("# Kill test (version 2)\n\nThe holdout has not been scored yet")
    scored = json.loads(json.dumps(run_killtest(built, SEED_DIR, reports, holdout=True, draws=20)))
    assert isinstance(scored["holdout"], dict)
    assert (reports / HOLDOUT_FILE).is_file()
    assert scored["forward"]["status"] == NOT_FROZEN
    assert not (reports / FORWARD_FILE).exists()
    frozen = run_killtest(built, SEED_DIR, reports, draws=20, freeze_forward=True)
    header = str(as_json(frozen["forward"])["header_sha256"])
    store = json.loads((reports / FORWARD_FILE).read_text("utf-8"))
    assert store["days"] == []
    assert len(store["past_days"]) == len(first["development_exploratory"]["result"]["days"]) + len(
        scored["holdout"]["block"]["result"]["days"]
    )
    with pytest.raises(HoldoutAlreadyScoredError):
        run_killtest(built, SEED_DIR, reports, holdout=True, draws=20)
    with pytest.raises(DataError, match="not the pinned"):
        run_killtest(built, SEED_DIR, reports, draws=20)
    again = run_killtest(built, SEED_DIR, reports, draws=20, forward_header=header)
    assert again["holdout"] == scored["holdout"]
    assert "Holdout verdict" in (reports / "kill_test.md").read_text("utf-8")


def as_json(value: object) -> dict[str, object]:
    assert isinstance(value, dict)
    return value


def test_forward_refit_reads_the_holdout_days_from_the_stored_file(
    built: Settings, tmp_path: Path
) -> None:
    reports = tmp_path / "reports"
    first = json.loads(json.dumps(run_killtest(built, SEED_DIR, reports, draws=5)))
    development = first["development_exploratory"]["result"]["days"]
    chosen = development[0]
    stored = {"block": {"result": {"days": [{**chosen, "score": 9.5}]}}}
    (reports / HOLDOUT_FILE).write_text(json.dumps(stored), "utf-8")
    frozen = run_killtest(built, SEED_DIR, reports, draws=5, freeze_forward=True)
    store = json.loads((reports / FORWARD_FILE).read_text("utf-8"))
    expected = [{"hub": d["hub"], "date": d["date"]} for d in development]
    assert store["past_days"] == [*expected, {"hub": chosen["hub"], "date": chosen["date"]}]
    assert as_json(frozen["day_sets"])["holdout"] == 1


def test_killtest_refuses_development_days_that_differ_from_version_1(
    built: Settings, tmp_path: Path
) -> None:
    reports = tmp_path / "reports"
    reports.mkdir()
    fake = {"result": {"days": [{"hub": "nvda", "date": "2022-01-03"}]}}
    (reports / VERSION_1_FILE).write_text(json.dumps(fake), "utf-8")
    with pytest.raises(DataError):
        run_killtest(built, SEED_DIR, reports, draws=5)


def test_cli_commands(settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "REPORT_DIR", tmp_path / "reports")
    monkeypatch.setattr(cli, "YFinanceSource", FakeSource)
    monkeypatch.setattr(killtest_runner, "PLACEBO_DRAWS", 10)
    assert runner.invoke(cli.app, ["verify-seed"]).exit_code == 0
    result = runner.invoke(cli.app, ["build"])
    assert result.exit_code == 0, result.output
    assert "market states: 42" in result.output
    stats = runner.invoke(cli.app, ["stats"])
    assert "entities: 42" in stats.output
    assert "current_edges_by_basis" in stats.output
    killtest = runner.invoke(cli.app, ["killtest"])
    assert killtest.exit_code == 0
    assert "The holdout has not been scored yet" in killtest.output
    assert "development (exploratory) M vs B1" in killtest.output
    freeze = runner.invoke(cli.app, ["killtest", "--freeze-forward"])
    assert freeze.exit_code == 1
    assert "after the holdout" in freeze.output
    monkeypatch.setattr(cli, "YFinanceSource", lambda: FakeSource(fail=True))
    failed = runner.invoke(cli.app, ["build", "--refresh-prices"])
    assert failed.exit_code == 1


def test_cli_verify_seed_reports_problems(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    broken = tmp_path / "seed"
    shutil.copytree(SEED_DIR, broken)
    edges = broken / EDGES_FILE
    edges.write_text(edges.read_text("utf-8").replace("Taiwan Semiconductor", "Nobody"), "utf-8")
    monkeypatch.setattr(cli, "SEED_DIR", broken)
    result = runner.invoke(cli.app, ["verify-seed"])
    assert result.exit_code == 1


class FakeEdgar:
    def __init__(self, files: SeedFiles) -> None:
        self.texts = {d.url: files.text(d.sha256 or "") for d in files.documents()}

    async def fetch(self, url: str) -> tuple[Document, str]:
        text = self.texts[url]
        document = make_document(
            url=url,
            text=text,
            title="t",
            publisher="p",
            form_type=None,
            tier=SourceTier.FILING,
            published_at=None,
            fetched_at=datetime(2026, 12, 4, tzinfo=UTC),
            docs_dir=Path("x"),
        )
        return document, text

    async def aclose(self) -> None:
        return None


def test_cli_snapshot_seed(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = tmp_path / "seed"
    shutil.copytree(SEED_DIR, copy)
    monkeypatch.setattr(cli, "SEED_DIR", copy)
    monkeypatch.setattr(cli, "open_edgar", lambda s: FakeEdgar(SeedFiles(copy)))
    result = runner.invoke(cli.app, ["snapshot-seed"])
    assert result.exit_code == 0, result.output
    assert "snapshotted 85 documents" in result.output


def test_factories_open_the_configured_kb(settings: Settings) -> None:
    kb = open_sqlite_kb(settings)
    assert kb.event_store.reactions is not None
    kb.close()
    source = open_filing_source(settings)
    assert hasattr(source, "fetch")


def test_failed_holdout_run_releases_its_reservation(
    built: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reports = tmp_path / "reports"

    def broken(*args: object) -> dict[str, object]:
        raise DataError("scoring broke")

    monkeypatch.setattr(killtest_runner, "_holdout", broken)
    with pytest.raises(DataError, match="scoring broke"):
        run_killtest(built, SEED_DIR, reports, holdout=True, draws=5)
    assert not (reports / HOLDOUT_FILE).exists()
    running = reserve_holdout(reports / HOLDOUT_FILE)
    with pytest.raises(DataError, match="has not finished"):
        run_killtest(built, SEED_DIR, reports, draws=5)
    with pytest.raises(HoldoutAlreadyScoredError):
        reserve_holdout(reports / HOLDOUT_FILE)
    running.release()
    (reports / HOLDOUT_FILE).write_text("", "utf-8")
    body = run_killtest(built, SEED_DIR, reports, draws=5)
    assert body["holdout"] is None
    assert not (reports / HOLDOUT_FILE).exists()
    (reports / HOLDOUT_FILE).write_text("", "utf-8")
    reserve_holdout(reports / HOLDOUT_FILE).release()
    assert not (reports / HOLDOUT_FILE).exists()
