import re
from ipaddress import IPv4Address

import pytest
from app_support import Runs, fake_app
from fastapi.testclient import TestClient

from ripple_app.api.app import TRUSTED_HOSTS
from ripple_app.api.server import BIND_HOSTS, is_loopback, require_loopback
from ripple_app.errors import ContainerError
from ripple_contracts.settings import Settings

HUGE = "9" * 25
ANY_V4 = str(IPv4Address(0))


@pytest.mark.parametrize("query", ["?after=-1", f"?after={HUGE}", "?after=²"])
def test_bad_after_is_400(client: TestClient, runs: Runs, query: str) -> None:
    run_id = runs.finished()
    response = client.get(f"/api/runs/{run_id}/events{query}")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_request"


@pytest.mark.parametrize("header", ["+3", "-4", HUGE, "1e3", "0x10"])
def test_bad_last_event_id_replays_from_the_start(runs: Runs, header: str) -> None:
    run_id = runs.finished()
    frames = runs.frames(run_id, headers={"Last-Event-ID": header})
    assert frames[0]["id"] == "1"


@pytest.mark.parametrize("version", ["²", "-1", HUGE])
def test_bad_snapshot_version_is_400(client: TestClient, runs: Runs, version: str) -> None:
    run_id = runs.finished()
    response = client.get(f"/api/runs/{run_id}/snapshots/{version}")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "bad_version"


@pytest.mark.parametrize("version", ["-1", HUGE])
def test_bad_value_version_is_400(client: TestClient, runs: Runs, version: str) -> None:
    run_id = runs.finished()
    response = client.get(f"/api/runs/{run_id}/values/n:nvda:mcap?version={version}")
    assert response.status_code == 400


def test_logged_snapshots_pick_the_requested_version(client: TestClient, runs: Runs) -> None:
    run_id = runs.finished()
    for version in (0, 1, 2):
        body = client.get(f"/api/runs/{run_id}/snapshots/{version}").json()
        assert body["version"] == version
    assert client.get(f"/api/runs/{run_id}/snapshots/9").status_code == 404


def test_fork_with_unknown_parent_is_404_even_with_a_question(client: TestClient) -> None:
    body = {"question": "What if Nvidia's CEO left?", "parent_run_id": "run_missing"}
    response = client.post("/api/runs", json=body)
    assert response.status_code == 404


def test_untrusted_host_is_refused(settings: Settings) -> None:
    with TestClient(fake_app(settings), base_url="http://evil.example") as client:
        assert client.get("/api/health").status_code == 400
    with TestClient(fake_app(settings), base_url="http://localhost:8787") as client:
        assert client.get("/api/health").status_code == 200


def test_only_loopback_hosts_may_be_bound() -> None:
    for host in ("127.0.0.1", "localhost", "::1"):
        assert is_loopback(host), host
    for host in (ANY_V4, "127.0.0.2", "[::1]", "192.168.1.4", "example.com", ""):
        assert not is_loopback(host), host
    with pytest.raises(ContainerError, match=re.escape(ANY_V4)):
        require_loopback(ANY_V4)


def test_bind_hosts_match_the_trusted_host_header_list() -> None:
    assert {host.strip("[]") for host in TRUSTED_HOSTS} == BIND_HOSTS


@pytest.mark.parametrize("raw", ["+1", "1_000", " 1", "1 ", "", "-0", "1.0"])
def test_after_and_version_must_be_plain_digits(client: TestClient, runs: Runs, raw: str) -> None:
    run_id = runs.finished()
    after = client.get(f"/api/runs/{run_id}/events", params={"after": raw})
    assert after.status_code == 400
    assert after.json()["error"]["code"] == "invalid_request"
    version = client.get(f"/api/runs/{run_id}/values/n:nvda:mcap", params={"version": raw})
    assert version.status_code == 400
    assert version.json()["error"]["code"] == "bad_version"


def test_plain_digit_after_and_version_are_accepted(client: TestClient, runs: Runs) -> None:
    run_id = runs.finished()
    assert runs.frames(run_id, "?after=0")[0]["id"] == "1"
    assert (
        client.get(f"/api/runs/{run_id}/values/n:nvda:mcap", params={"version": "2"}).status_code
        == 200
    )
