import socket

import uvicorn
from fastapi import FastAPI

from ripple_app.api.app import TRUSTED_HOSTS
from ripple_app.api.deps import Services
from ripple_app.errors import ContainerError

GRACEFUL_SHUTDOWN_S = 3
BIND_HOSTS = frozenset(host.strip("[]") for host in TRUSTED_HOSTS)


def is_loopback(host: str) -> bool:
    return host in BIND_HOSTS


def require_loopback(host: str) -> None:
    if not is_loopback(host):
        raise ContainerError(
            f"RIPPLE_HOST is {host!r}. Ripple only listens on 127.0.0.1, localhost or ::1."
        )


class RippleServer(uvicorn.Server):
    def __init__(self, config: uvicorn.Config, app: FastAPI) -> None:
        super().__init__(config)
        self._app = app

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        services = getattr(self._app.state, "services", None)
        if isinstance(services, Services):
            services.runs.interrupt_all()
        await super().shutdown(sockets)


def build_server(app: FastAPI, host: str, port: int) -> RippleServer:
    require_loopback(host)
    config = uvicorn.Config(
        app,
        host=host,
        port=port,
        log_config=None,
        access_log=False,
        timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_S,
    )
    return RippleServer(config, app)
