import json
import sqlite3
from datetime import date

from pydantic import TypeAdapter

from ripple_contracts.dists import Dist
from ripple_contracts.enums import (
    Calendar,
    ClaimUnit,
    EdgeType,
    EventSeries,
    EventWindow,
    ExposureBasis,
    ExposureKind,
    IvSource,
    LagClass,
    ParamSource,
    ReviewStatus,
    RoleClass,
    ShockClass,
    SlotKind,
    SourceTier,
    VerifierResult,
)
from ripple_contracts.models import (
    Claim,
    Document,
    Edge,
    Entity,
    EventReaction,
    EventRecord,
    MarketState,
    ModelParam,
)
from ripple_data.kb.timefmt import dt_parse, opt_date_parse, opt_dt_parse

DIST: TypeAdapter[Dist] = TypeAdapter(Dist)

type Row = sqlite3.Row


def entity_values(e: Entity) -> tuple[object, ...]:
    return (
        e.entity_id,
        e.name,
        e.short_name,
        e.ticker,
        e.yf_symbol,
        e.alt_yf_symbol,
        e.country,
        e.calendar.value,
        e.currency,
        e.role,
        e.role_class.value,
        int(e.is_hub),
        int(e.founder_led),
        e.cik,
        json.dumps(e.aliases),
    )


def entity_from(row: Row) -> Entity:
    return Entity(
        entity_id=row["entity_id"],
        name=row["name"],
        short_name=row["short_name"],
        ticker=row["ticker"],
        yf_symbol=row["yf_symbol"],
        alt_yf_symbol=row["alt_yf_symbol"],
        country=row["country"],
        calendar=Calendar(row["calendar"]),
        currency=row["currency"],
        role=row["role"],
        role_class=RoleClass(row["role_class"]),
        is_hub=bool(row["is_hub"]),
        founder_led=bool(row["founder_led"]),
        cik=row["cik"],
        aliases=[str(a) for a in json.loads(row["aliases_json"])],
    )


def document_from(row: Row) -> Document:
    return Document(
        doc_id=row["doc_id"],
        url=row["url"],
        title=row["title"],
        publisher=row["publisher"],
        form_type=row["form_type"],
        tier=SourceTier(row["tier"]),
        published_at=opt_date_parse(row["published_at"]),
        fetched_at=dt_parse(row["fetched_at"]),
        sha256=row["sha256"],
        storage_path=row["storage_path"],
    )


def claim_from(row: Row) -> Claim:
    return Claim(
        claim_id=row["claim_id"],
        doc_id=row["doc_id"],
        span_start=row["span_start"],
        span_end=row["span_end"],
        quote=row["quote"],
        slot_kind=SlotKind(row["slot_kind"]),
        subject_id=row["subject_id"],
        object_id=row["object_id"],
        value=row["value"],
        unit=ClaimUnit(row["unit"]),
        period=row["period"],
        extractor_model=row["extractor_model"],
        verifier_result=VerifierResult(row["verifier_result"]),
        created_at=dt_parse(row["created_at"]),
    )


def edge_from(row: Row, evidence_ids: list[str]) -> Edge:
    return Edge(
        edge_id=row["edge_id"],
        src_id=row["src_id"],
        dst_id=row["dst_id"],
        type=EdgeType(row["type"]),
        exposure_kind=ExposureKind(row["exposure_kind"]),
        exposure_basis=ExposureBasis(row["exposure_basis"]),
        exposure_mean=row["exposure_mean"],
        exposure_n_eff=row["exposure_n_eff"],
        p_exists=row["p_exists"],
        sign_prior=row["sign_prior"],
        lag_class=LagClass(row["lag_class"]),
        period=row["period"],
        confidence=row["confidence"],
        tier=SourceTier(row["tier"]),
        review_status=ReviewStatus(row["review_status"]),
        inferred=bool(row["inferred"]),
        derivation=row["derivation"],
        valid_from=date.fromisoformat(row["valid_from"]),
        valid_to=opt_date_parse(row["valid_to"]),
        recorded_at=dt_parse(row["recorded_at"]),
        superseded_at=opt_dt_parse(row["superseded_at"]),
        pipeline_version=row["pipeline_version"],
        evidence_ids=evidence_ids,
    )


def market_state_from(row: Row) -> MarketState:
    return MarketState(
        entity_id=row["entity_id"],
        as_of=date.fromisoformat(row["as_of"]),
        last_close=row["last_close"],
        mcap_usd=row["mcap_usd"],
        vol_ewma_annual=row["vol_ewma_annual"],
        idio_vol_daily=row["idio_vol_daily"],
        beta_market=row["beta_market"],
        beta_theme=row["beta_theme"],
        implied_vol_annual=row["implied_vol_annual"],
        iv_source=IvSource(row["iv_source"]),
        price_source=row["price_source"],
    )


def reaction_from(row: Row) -> EventReaction:
    return EventReaction(
        window=EventWindow(row["window_name"]),
        series=EventSeries(row["series"]),
        car_pct=row["car_pct"],
        z=row["z"],
        sigma_daily=row["sigma_daily"],
    )


def event_from(row: Row, reactions: list[EventReaction]) -> EventRecord:
    features = json.loads(row["features_json"])
    return EventRecord(
        event_id=row["event_id"],
        shock_class=ShockClass(row["shock_class"]),
        entity_id=row["entity_id"],
        yf_symbol=row["yf_symbol"],
        name=row["name"],
        event_date=date.fromisoformat(row["event_date"]),
        features={str(k): str(v) for k, v in features.items()},
        magnitude=row["magnitude"],
        source_url=row["source_url"],
        quote=row["quote"],
        reactions=reactions,
    )


def param_from(row: Row) -> ModelParam:
    params = json.loads(row["params_json"])
    return ModelParam(
        name=row["name"],
        dist=DIST.validate_python(
            {"kind": row["dist_kind"], "params": {k: float(v) for k, v in params.items()}}
        ),
        source=ParamSource(row["source"]),
        n_obs=row["n_obs"],
        note=row["note"],
        pipeline_version=row["pipeline_version"],
    )
