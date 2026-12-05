import ast
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from ripple_contracts.enums import IvSource
from ripple_contracts.errors import ExternalSourceError
from ripple_data.sources.yfinance_source import YFinanceSource, parse_frame

FRAME = Path(__file__).parent / "fixtures" / "yfinance_frame.csv"
PACKAGE = Path(__file__).resolve().parent.parent / "ripple_data"


def recorded() -> pd.DataFrame:
    return pd.read_csv(FRAME, header=[0, 1], index_col=0, parse_dates=True)


def test_parses_a_recorded_frame() -> None:
    bars = parse_frame(recorded(), ["NVDA", "2330.TW", "SPY", "ABSENT"])
    symbols = {b.symbol for b in bars}
    assert symbols == {"NVDA", "2330.TW", "SPY"}
    nvda = [b for b in bars if b.symbol == "NVDA"]
    assert nvda[0].day == date(2026, 11, 17)
    assert nvda[0].close == pytest.approx(49.0, abs=1e-6)
    assert nvda[0].adj_close == nvda[0].close
    assert all(b.volume >= 0 for b in bars)
    assert parse_frame(None, ["NVDA"]) == []
    assert parse_frame(pd.DataFrame(), ["NVDA"]) == []
    with pytest.raises(ExternalSourceError):
        parse_frame(pd.DataFrame({"Close": [1.0]}), ["NVDA"])


def test_daily_bars_use_one_batched_call() -> None:
    calls: list[dict[str, object]] = []

    def download(**kwargs: object) -> pd.DataFrame:
        calls.append(kwargs)
        return recorded()

    source = YFinanceSource(download=download, quote=lambda s: {})
    bars = source.daily_bars(["NVDA", "SPY"], date(2026, 11, 17), date(2026, 11, 27))
    assert len(calls) == 1
    assert calls[0]["auto_adjust"] is True
    assert calls[0]["end"] == "2026-11-28"
    assert {b.symbol for b in bars} == {"NVDA", "SPY"}


def test_download_errors_become_source_errors() -> None:
    def download(**kwargs: object) -> pd.DataFrame:
        raise OSError("offline")

    with pytest.raises(ExternalSourceError):
        YFinanceSource(download=download).daily_bars(["NVDA"], date(2026, 1, 1), date(2026, 1, 2))


def test_implied_vol_is_the_ewma_proxy() -> None:
    source = YFinanceSource(download=lambda **_: recorded())
    vol = source.implied_vol("NVDA", date(2026, 11, 27))
    assert vol.source == IvSource.PROXY_EWMA_REALISED
    assert vol.value_annual > 0
    with pytest.raises(ExternalSourceError):
        source.implied_vol("ABSENT", date(2026, 11, 27))


def test_market_cap_conversion() -> None:
    quotes = {
        "NVDA": {"market_cap": 4e12, "currency": "USD"},
        "2330.TW": {"market_cap": 3.1e13, "currency": "TWD"},
        "BAD": {"market_cap": float("nan"), "currency": "USD"},
        "EUR": {"market_cap": 1e9, "currency": "EUR"},
    }
    fx = pd.DataFrame(
        {("Close", "TWD=X"): [31.0, 31.0]}, index=pd.DatetimeIndex(["2026-12-03", "2026-12-04"])
    )
    source = YFinanceSource(download=lambda **_: fx, quote=lambda s: quotes[s])
    assert source.market_cap_usd("NVDA") == 4e12
    assert source.market_cap_usd("2330.TW") == pytest.approx(1e12)
    assert source.market_cap_usd("2330.TW") == pytest.approx(1e12)
    assert source.market_cap_usd("BAD") is None
    assert source.market_cap_usd("EUR") is None
    assert source.market_cap_usd("UNKNOWN") is None
    empty = YFinanceSource(download=lambda **_: pd.DataFrame(), quote=lambda s: quotes[s])
    assert empty.market_cap_usd("2330.TW") is None


def test_only_the_adapter_imports_yfinance() -> None:
    importers = []
    for path in PACKAGE.rglob("*.py"):
        tree = ast.parse(path.read_text("utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            if any(n.split(".")[0] == "yfinance" for n in names):
                importers.append(path.name)
    assert sorted(set(importers)) == ["yfinance_source.py"]
