from dataclasses import dataclass
from typing import Annotated, cast

from fastapi import Depends, Request

from ripple_app.container import Container
from ripple_app.runs.manager import RunManager
from ripple_app.runs.store import RunStore


@dataclass(frozen=True)
class Services:
    container: Container
    runs: RunManager
    store: RunStore
    heartbeat_s: float


async def services(request: Request) -> Services:
    return cast(Services, request.app.state.services)


ServicesDep = Annotated[Services, Depends(services)]
