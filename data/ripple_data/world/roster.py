import csv
import io
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from ripple_contracts.models import Entity
from ripple_contracts.world import Catalogue, CatalogueKind, CatalogueRow, Channel, Depth, Ring
from ripple_data.errors import DataError
from ripple_data.world.files import LightName, LightNames

ROSTER_URL = (
    "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
)
SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
DEEP_DEFAULT_SECTOR = "sec_technology"

type Spec = tuple[str, str, str, CatalogueKind, str | None, Channel | None]

RING_ZERO: tuple[Spec, ...] = (
    ("idx_nasdaq100", "^NDX", "Nasdaq 100", CatalogueKind.INDEX, None, None),
    ("idx_nyse", "^NYA", "NYSE Composite", CatalogueKind.INDEX, None, None),
    ("idx_russell2000", "^RUT", "Russell 2000", CatalogueKind.INDEX, None, None),
    ("idx_sp500", "^GSPC", "S&P 500", CatalogueKind.INDEX, None, Channel.EQUITY_RISK),
    ("idx_vix", "^VIX", "Volatility index", CatalogueKind.INDEX, None, Channel.EQUITY_RISK),
)

SECTOR_FUNDS: dict[str, tuple[str, str, str]] = {
    "Communication Services": ("sec_communication", "XLC", "Communication services sector"),
    "Consumer Discretionary": (
        "sec_consumer_discretionary",
        "XLY",
        "Consumer discretionary sector",
    ),
    "Consumer Staples": ("sec_consumer_staples", "XLP", "Consumer staples sector"),
    "Energy": ("sec_energy", "XLE", "Energy sector"),
    "Financials": ("sec_financials", "XLF", "Financials sector"),
    "Health Care": ("sec_health_care", "XLV", "Health care sector"),
    "Industrials": ("sec_industrials", "XLI", "Industrials sector"),
    "Information Technology": ("sec_technology", "XLK", "Technology sector"),
    "Materials": ("sec_materials", "XLB", "Materials sector"),
    "Real Estate": ("sec_real_estate", "XLRE", "Real estate sector"),
    "Utilities": ("sec_utilities", "XLU", "Utilities sector"),
}

_IND = CatalogueKind.INDUSTRY_FUND
RING_ONE: tuple[Spec, ...] = (
    ("ind_agribusiness", "MOO", "Agribusiness", _IND, None, None),
    ("ind_airlines", "JETS", "Airlines", _IND, "sec_industrials", None),
    ("ind_banks", "KBE", "Banks", _IND, "sec_financials", None),
    ("ind_biotech", "XBI", "Biotechnology", _IND, "sec_health_care", None),
    ("ind_defence", "ITA", "Aerospace and defence", _IND, None, Channel.DEFENCE),
    ("ind_gold_miners", "GDX", "Gold miners", _IND, "sec_materials", None),
    ("ind_homebuilders", "XHB", "Homebuilders", _IND, "sec_consumer_discretionary", None),
    ("ind_insurance", "KIE", "Insurance", _IND, "sec_financials", None),
    ("ind_metals_mining", "XME", "Metals and mining", _IND, "sec_materials", None),
    ("ind_oil_producers", "XOP", "Oil and gas producers", _IND, "sec_energy", None),
    ("ind_oil_services", "OIH", "Oil services", _IND, "sec_energy", None),
    ("ind_regional_banks", "KRE", "Regional banks", _IND, "sec_financials", None),
    ("ind_retail", "XRT", "Retail", _IND, "sec_consumer_discretionary", None),
    ("ind_semiconductors", "SOXX", "Semiconductors", _IND, None, Channel.CHIPS),
    ("ind_software", "IGV", "Software", _IND, "sec_technology", None),
    ("ind_transports", "IYT", "Transportation", _IND, "sec_industrials", None),
    ("yd_brent", "BZ=F", "Brent crude", CatalogueKind.COMMODITY, None, Channel.OIL),
    ("yd_china", "FXI", "China large caps", CatalogueKind.ASSET_FUND, None, Channel.CHINA_EQUITY),
    ("yd_copper", "HG=F", "Copper", CatalogueKind.COMMODITY, None, Channel.INDUSTRIAL_METALS),
    ("yd_dollar", "DX-Y.NYB", "US dollar index", CatalogueKind.CURRENCY, None, Channel.DOLLAR),
    ("yd_emerging", "EEM", "Emerging markets", CatalogueKind.ASSET_FUND, None, Channel.EMERGING),
    ("yd_gold", "GC=F", "Gold", CatalogueKind.COMMODITY, None, Channel.GOLD_HAVEN),
    ("yd_high_yield", "HYG", "High-yield bonds", CatalogueKind.ASSET_FUND, None, Channel.CREDIT),
    ("yd_natgas", "NG=F", "Natural gas", CatalogueKind.COMMODITY, None, Channel.NATURAL_GAS),
    ("yd_shipping", "BDRY", "Dry bulk shipping", CatalogueKind.ASSET_FUND, None, Channel.SHIPPING),
    ("yd_us10y", "^TNX", "US ten-year yield", CatalogueKind.RATE, None, Channel.RATES),
    ("yd_wheat", "ZW=F", "Wheat", CatalogueKind.COMMODITY, None, Channel.GRAINS),
    ("yd_wti", "CL=F", "WTI crude", CatalogueKind.COMMODITY, None, Channel.OIL),
)


class UnknownSectorError(DataError):
    pass


@dataclass(frozen=True)
class RosterRow:
    ticker: str
    name: str
    gics_sector: str
    cik: str


def yf_symbol(ticker: str) -> str:
    return ticker.strip().upper().replace(".", "-")


def stock_id(symbol: str) -> str:
    return "stk_" + symbol.lower()


def parse_roster(text: str) -> list[RosterRow]:
    reader = csv.DictReader(io.StringIO(text))
    return [
        RosterRow(
            ticker=row["Symbol"].strip().upper(),
            name=row["Security"].strip(),
            gics_sector=row["GICS Sector"].strip(),
            cik=row["CIK"].strip().zfill(10),
        )
        for row in reader
    ]


def parse_sec_tickers(text: str) -> dict[str, tuple[str, str]]:
    body = json.loads(text)
    return {
        yf_symbol(str(item["ticker"])): (str(item["cik_str"]).zfill(10), str(item["title"]))
        for item in body.values()
    }


def _row(spec: Spec, ring: Ring) -> CatalogueRow:
    target_id, symbol, name, kind, sector, channel = spec
    return CatalogueRow(
        target_id=target_id,
        symbol=symbol,
        name=name,
        ring=ring,
        kind=kind,
        sector=sector,
        yardstick_for=channel,
    )


def _stock(target_id: str, symbol: str, name: str, sector: str, depth: Depth) -> CatalogueRow:
    return CatalogueRow(
        target_id=target_id,
        symbol=symbol,
        name=name,
        ring=Ring.STOCKS,
        kind=CatalogueKind.STOCK,
        sector=sector,
        depth=depth,
    )


def _light(
    roster: Sequence[RosterRow], sec: Mapping[str, tuple[str, str]], deep: Sequence[Entity]
) -> list[LightName]:
    deep_symbols = {e.yf_symbol for e in deep}
    deep_ciks = {e.cik for e in deep if e.cik}
    names = []
    for row in roster:
        symbol = yf_symbol(row.ticker)
        cik, title = sec.get(symbol, (row.cik, row.name))
        if symbol in deep_symbols or cik in deep_ciks:
            continue
        if row.gics_sector not in SECTOR_FUNDS:
            raise UnknownSectorError(f"{row.ticker}: unknown GICS sector {row.gics_sector!r}")
        names.append(
            LightName(
                target_id=stock_id(symbol),
                symbol=symbol,
                ticker=row.ticker,
                name=row.name or title,
                cik=cik,
                gics_sector=row.gics_sector,
                sector=SECTOR_FUNDS[row.gics_sector][0],
            )
        )
    return sorted(names, key=lambda n: n.target_id)


def build_catalogue(
    roster: Sequence[RosterRow],
    sec: Mapping[str, tuple[str, str]],
    deep: Sequence[Entity],
    fetched: date,
    version: str,
) -> tuple[Catalogue, LightNames]:
    rows = [_row(spec, Ring.MARKET) for spec in RING_ZERO]
    rows += [_row(spec, Ring.GROUPS) for spec in RING_ONE]
    rows += [
        _row((tid, sym, name, CatalogueKind.SECTOR_FUND, None, None), Ring.GROUPS)
        for tid, sym, name in SECTOR_FUNDS.values()
    ]
    gics = {yf_symbol(r.ticker): r.gics_sector for r in roster if r.gics_sector in SECTOR_FUNDS}
    for entity in deep:
        sector = SECTOR_FUNDS[gics[entity.yf_symbol]][0] if entity.yf_symbol in gics else None
        rows.append(
            _stock(
                stock_id(entity.yf_symbol),
                entity.yf_symbol,
                entity.name,
                sector or DEEP_DEFAULT_SECTOR,
                Depth.DEEP,
            )
        )
    light = _light(roster, sec, deep)
    rows += [_stock(n.target_id, n.symbol, n.name, n.sector, Depth.LIGHT) for n in light]
    catalogue = Catalogue(catalogue_version=version, rows=sorted(rows, key=lambda r: r.target_id))
    names = LightNames(
        catalogue_version=version,
        roster_url=ROSTER_URL,
        roster_fetched=fetched,
        sec_url=SEC_TICKERS_URL,
        sec_fetched=fetched,
        names=light,
    )
    return catalogue, names
