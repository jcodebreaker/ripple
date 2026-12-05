from datetime import UTC, date, datetime

import numpy as np
import pandas as pd

from ripple_contracts.dists import Point, PointParams
from ripple_contracts.enums import (
    DistKind,
    EdgeType,
    ExposureBasis,
    ExposureKind,
    LagClass,
    ParamSource,
    ResearchMode,
    SourceTier,
)
from ripple_contracts.models import (
    PIPELINE_VERSION,
    Edge,
    LedgerEntry,
    LedgerNode,
    ModelParam,
)
from ripple_data.kb.market import THEME_VOL_PARAM
from ripple_data.kb.store import SqliteKB
from ripple_data.market.factors import FACTOR_SYMBOLS
from ripple_data.market.frames import FloatSeries
from ripple_testing.mini_kb import MiniKBData

NOW = datetime(2026, 12, 4, tzinfo=UTC)


def load_mini_into(kb: SqliteKB, data: MiniKBData) -> None:
    for entity in data.entities:
        kb.graph.put_entity(entity)
    for stored in data.documents:
        kb.add_document(stored.document, stored.text)
    for evidence in data.evidence:
        kb.add_claim(evidence.claim)
    for edge in data.edges:
        kb.upsert_edge(edge)
    for state in data.market_states:
        kb.market.put_state(state)
    for event in data.events:
        kb.add_event(event)
    for param in data.model_params:
        kb.market.put_param(param, NOW.isoformat())
    if not any(p.name == THEME_VOL_PARAM for p in data.model_params):
        theme = ModelParam(
            name=THEME_VOL_PARAM,
            dist=Point(kind=DistKind.POINT, params=PointParams(value=data.theme_vol_daily)),
            source=ParamSource.FITTED,
            n_obs=250,
            note="synthetic",
            pipeline_version=PIPELINE_VERSION,
        )
        kb.market.put_param(theme, NOW.isoformat())


def make_entry(run_id: str) -> LedgerEntry:
    node = LedgerNode(
        entity_id="nvda",
        us_sessions=1,
        total_p05=-9.0,
        total_p10=-7.0,
        total_p50=-3.0,
        total_p90=1.0,
        total_p95=2.0,
        effect_p50=-3.0,
    )
    return LedgerEntry(
        ledger_id="",
        seq=0,
        created_at=NOW,
        run_id=run_id,
        snapshot_id=f"{run_id}:v3",
        question="q",
        pipeline_version="p1.0.0",
        engine_version="0.0.0-fake",
        model_ids={},
        model_cutoffs={},
        research_mode=ResearchMode.OFFLINE,
        spec_hash="h",
        seed=1,
        nodes=[node],
        branch_probs={"hold": 1.0},
        resolution_rule="hub_move_day:nvda:3sigma",
        prev_hash="",
        entry_hash="",
    )


def synthetic_closes(
    betas: dict[str, float], days: int = 700, seed: int = 7, start: str = "2021-01-04"
) -> dict[str, FloatSeries]:
    rng = np.random.default_rng(seed)
    index = pd.bdate_range(start, periods=days)
    market = rng.normal(0.0, 0.01, days)
    theme_noise = rng.normal(0.0, 0.006, days)
    closes: dict[str, FloatSeries] = {
        factor: pd.Series(100 * np.exp(np.cumsum(market)), index=index, dtype="float64")
        for factor in FACTOR_SYMBOLS
    }
    soxx = 100 * np.exp(np.cumsum(1.2 * market + theme_noise))
    closes["SOXX"] = pd.Series(soxx, index=index, dtype="float64")
    for symbol, beta in betas.items():
        noise = rng.normal(0.0, 0.008, days)
        path = 50 * np.exp(np.cumsum(beta * market + noise))
        closes[symbol] = pd.Series(path, index=index, dtype="float64")
    return closes


def make_edge(src: str, dst: str, kind: EdgeType, exposure: float, p_exists: float) -> Edge:
    sign = {EdgeType.SUPPLIER: 0.95, EdgeType.CUSTOMER: 0.85, EdgeType.RIVAL: 0.40}[kind]
    return Edge(
        edge_id=f"{src}>{dst}:{kind.value}",
        src_id=src,
        dst_id=dst,
        type=kind,
        exposure_kind=ExposureKind.REV_SHARE,
        exposure_basis=ExposureBasis.DISCLOSED,
        exposure_mean=exposure,
        exposure_n_eff=20.0,
        p_exists=p_exists,
        sign_prior=sign,
        lag_class=LagClass.IMMEDIATE,
        period="FY2025",
        confidence=0.9,
        tier=SourceTier.FILING,
        inferred=False,
        valid_from=date(2025, 1, 1),
        recorded_at=datetime(2026, 12, 4, tzinfo=UTC),
        pipeline_version=PIPELINE_VERSION,
    )
