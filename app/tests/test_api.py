from pathlib import Path

from app_support import Runs, client_for
from fastapi.testclient import TestClient

from ripple_app.api_models import AppConfig, EntityDetail, Excerpt, Health, LedgerView
from ripple_app.main import create_app
from ripple_contracts.models import (
    CONTRACT_VERSION,
    Entity,
    Evidence,
    RunSummary,
    Snapshot,
    ValueProvenance,
)
from ripple_contracts.settings import Settings


def test_health_reports_offline_fakes(client: TestClient) -> None:
    body = Health.model_validate(client.get("/api/health").json())
    assert body.research_mode == "offline"
    assert body.entities == 13
    assert body.edges == 16
    assert body.contract_version == CONTRACT_VERSION
    assert body.prices_as_of is not None


def test_config_lists_examples(client: TestClient) -> None:
    body = AppConfig.model_validate(client.get("/api/config").json())
    assert body.example_questions[0] == "What if Nvidia's CEO left?"
    assert body.universe_size == 13
    assert body.iv_source == "proxy_ewma_realised"
    assert body.uses_fakes


def test_entities_and_detail(client: TestClient) -> None:
    listed = [Entity.model_validate(e) for e in client.get("/api/entities").json()]
    assert len(listed) == 13
    detail = EntityDetail.model_validate(client.get("/api/entities/tsmc").json())
    assert detail.entity.entity_id == "tsmc"
    assert detail.state is not None
    assert any(e.edge_id == "nvda>tsmc:supplier" for e in detail.edges)
    assert detail.evidence


def test_unknown_entity_is_404_with_error_shape(client: TestClient) -> None:
    response = client.get("/api/entities/nope")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_unknown_path_is_json_404(client: TestClient) -> None:
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert set(response.json()["error"]) == {"code", "message"}


def test_bad_body_is_400(client: TestClient) -> None:
    response = client.post("/api/runs", json={"question": 5, "extra": True})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_request"


def test_empty_question_is_400(client: TestClient) -> None:
    response = client.post("/api/runs", json={"question": "   "})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "empty_question"


def test_run_lifecycle_endpoints(client: TestClient, runs: Runs) -> None:
    run_id = runs.finished()
    summary = RunSummary.model_validate(client.get(f"/api/runs/{run_id}").json())
    assert summary.status == "done"
    assert summary.stage == "final"
    assert summary.title == "What if Nvidia's CEO left?"
    listed = [RunSummary.model_validate(r) for r in client.get("/api/runs?limit=5").json()]
    assert listed[0].run_id == run_id
    latest = Snapshot.model_validate(client.get(f"/api/runs/{run_id}/snapshots/latest").json())
    assert latest.stage == "final"
    first = Snapshot.model_validate(client.get(f"/api/runs/{run_id}/snapshots/0").json())
    assert first.preliminary


def test_bad_snapshot_version(client: TestClient, runs: Runs) -> None:
    run_id = runs.finished()
    assert client.get(f"/api/runs/{run_id}/snapshots/abc").status_code == 400
    assert client.get(f"/api/runs/{run_id}/snapshots/9").status_code == 404
    assert client.get("/api/runs/run_missing/snapshots/latest").status_code == 404


def test_value_provenance_resolves_every_form(client: TestClient, runs: Runs) -> None:
    run_id = runs.finished()
    for vid in (
        "n:tsmc:e:p50:final",
        "n:nvda:b:31",
        "n:tsmc:mcap",
        "s:edge:nvda>tsmc:supplier:exposure",
        "p:peer_buyers:hold",
        "sc:hold:p",
    ):
        response = client.get(f"/api/runs/{run_id}/values/{vid.replace('>', '%3E')}")
        assert response.status_code == 200, vid
        assert ValueProvenance.model_validate(response.json()).value_id == vid
    tsmc = ValueProvenance.model_validate(
        client.get(f"/api/runs/{run_id}/values/n:tsmc:e:p50:final?version=1").json()
    )
    assert tsmc.evidence[0].url.startswith("https://")


def test_unknown_value_id_is_400(client: TestClient, runs: Runs) -> None:
    run_id = runs.finished()
    response = client.get(f"/api/runs/{run_id}/values/x:nothing")
    assert response.status_code == 400


def test_evidence_and_excerpt(client: TestClient) -> None:
    evidence = Evidence.model_validate(client.get("/api/evidence/clm_f1eb577fb7c4eaf6").json())
    claim = evidence.claim
    url = f"/api/documents/{claim.doc_id}/excerpt?start={claim.span_start}&end={claim.span_end}"
    excerpt = Excerpt.model_validate(client.get(url).json())
    assert excerpt.quote == claim.quote
    assert excerpt.document.doc_id == claim.doc_id
    bad = client.get(f"/api/documents/{claim.doc_id}/excerpt?start=10&end=5")
    assert bad.status_code == 400
    assert client.get("/api/evidence/clm_missing").status_code == 404


def test_ledger_has_entry_per_finished_run(client: TestClient, runs: Runs) -> None:
    runs.finished()
    runs.finished()
    ledger = LedgerView.model_validate(client.get("/api/ledger?limit=10").json())
    assert ledger.chain_ok
    assert len(ledger.entries) == 2
    assert ledger.entries[0].seq == 2


def test_killtest_missing_then_present(settings: Settings, tmp_path: Path) -> None:
    app = create_app(settings)
    with client_for(app) as test_client:
        container = app.state.services.container
        reports = tmp_path / "reports"
        reports.mkdir()
        object.__setattr__(container, "reports_dir", reports)
        assert test_client.get("/api/killtest").status_code == 404
        (reports / "kill_test.json").write_text('{"verdict": "PASS"}', "utf-8")
        assert test_client.get("/api/killtest").json() == {"verdict": "PASS"}
        assert test_client.get("/api/config").json()["killtest_verdict"] == "PASS"


def test_static_index_is_served(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
