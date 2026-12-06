from datetime import date

import httpx

from ripple_contracts.errors import ExternalSourceError
from ripple_contracts.models import Entity
from ripple_contracts.settings import Settings
from ripple_contracts.world import Catalogue
from ripple_data.world.files import LightNames
from ripple_data.world.roster import (
    ROSTER_URL,
    SEC_TICKERS_URL,
    build_catalogue,
    parse_roster,
    parse_sec_tickers,
)

TIMEOUT_S = 60.0


def _get(client: httpx.Client, url: str) -> str:
    try:
        response = client.get(url)
        response.raise_for_status()
    except httpx.HTTPError as error:
        raise ExternalSourceError(f"could not fetch {url}: {error}") from error
    return response.text


def fetch_catalogue(
    settings: Settings, deep: list[Entity], today: date, version: str
) -> tuple[Catalogue, LightNames]:
    headers = {"User-Agent": settings.sec_user_agent}
    with httpx.Client(headers=headers, timeout=TIMEOUT_S, follow_redirects=True) as client:
        roster = parse_roster(_get(client, ROSTER_URL))
        sec = parse_sec_tickers(_get(client, SEC_TICKERS_URL))
    return build_catalogue(roster, sec, deep, today, version)
