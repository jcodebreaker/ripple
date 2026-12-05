import json
import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ripple_app.api.app import create_app
from ripple_contracts.settings import Settings
from ripple_testing.app.container import build_fake_container

NVDA_QUESTION = "What if Nvidia's CEO left?"
BASE_URL = "http://127.0.0.1"


def client_for(app: FastAPI) -> TestClient:
    return TestClient(app, base_url=BASE_URL)


def fake_app(settings: Settings) -> FastAPI:
    return create_app(settings, build=build_fake_container)


def fake_settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        replay_speed=0.0,
        db_path=tmp_path / "ripple.db",
        log_level="WARNING",
    )


class Runs:
    def __init__(self, client: TestClient) -> None:
        self.client = client

    def wait(self, run_id: str, timeout_s: float = 10.0) -> str:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            status = str(self.client.get(f"/api/runs/{run_id}").json()["status"])
            if status != "running":
                return status
            time.sleep(0.02)
        raise AssertionError(f"run {run_id} did not finish")

    def start(self, question: str = NVDA_QUESTION) -> str:
        response = self.client.post("/api/runs", json={"question": question})
        assert response.status_code == 202
        return str(response.json()["run_id"])

    def finished(self, question: str = NVDA_QUESTION) -> str:
        run_id = self.start(question)
        assert self.wait(run_id) in {"done", "error"}
        return run_id

    def frames(
        self, run_id: str, query: str = "", headers: dict[str, str] | None = None
    ) -> list[dict[str, str]]:
        url = f"/api/runs/{run_id}/events{query}"
        with self.client.stream("GET", url, headers=headers or {}) as response:
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            return parse_sse(response.read().decode("utf-8"))

    @staticmethod
    def types(frames: list[dict[str, str]]) -> list[str]:
        return event_types(frames)


def parse_sse(text: str) -> list[dict[str, str]]:
    frames = []
    for block in text.strip().split("\n\n"):
        fields = {}
        for line in block.splitlines():
            key, _, value = line.partition(": ")
            fields[key] = value
        if fields:
            frames.append(fields)
    return frames


def event_types(frames: list[dict[str, str]]) -> list[str]:
    return [json.loads(f["data"])["event"]["type"] for f in frames if f.get("event") != "ping"]
