import json
from datetime import date
from pathlib import Path

import pandas as pd

from ripple_contracts.models import Entity
from ripple_data.errors import DataError
from ripple_data.killtest.dataset import Candidate, HubDayBuilder
from ripple_data.killtest.forward_store import Json, write_atomic
from ripple_data.market.factors import PricePanel

LARGE, VERY_LARGE = 4.0, 6.0


def hub_builder(
    panel: PricePanel, entities: list[Entity], earnings: dict[str, list[date]]
) -> HubDayBuilder:
    return HubDayBuilder(panel, [e for e in entities if e.is_hub], earnings)


def score_bucket(score: float) -> str:
    if score >= VERY_LARGE:
        return "extreme"
    return "very large" if score >= LARGE else "large"


def ticket(builder: HubDayBuilder, candidate: Candidate) -> Json:
    score, hub, day = candidate
    move = float(builder.hub_series[hub].ar.loc[pd.Timestamp(day)])
    return {
        "hub": hub,
        "date": day.isoformat(),
        "direction": "up" if move > 0 else "down",
        "earnings": day in builder.earnings.get(hub, set()),
        "score_bucket": score_bucket(score),
    }


def write_tickets(directory: Path, tickets: list[Json]) -> list[Path]:
    written = []
    for body in tickets:
        path = directory / f"{body['date']}_{body['hub']}.json"
        text = json.dumps(body, indent=1, sort_keys=True) + "\n"
        if path.is_file():
            if path.read_text("utf-8") != text:
                raise DataError(
                    f"{path} exists with a different ticket; tickets are never rewritten"
                )
            continue
        write_atomic(path, text)
        written.append(path)
    return written
