import json

import pytest
from app_support import Runs, client_for, fake_app
from fastapi.testclient import TestClient
from pydantic import SecretStr

from ripple_app.api.models import Health
from ripple_app.api.routes.system import search_provider
from ripple_app.view.judgements import HIDDEN_REASON, RunJudgements, shown_rationale
from ripple_contracts.enums import JudgementFlag, ResearchMode
from ripple_contracts.settings import Settings

KEY = "test-parallel-key"
ID_FIELDS = {"edge_id", "src_id", "dst_id", "run_id", "judgement_set_key"}


def _texts(body: object, key: str = "") -> list[str]:
    if isinstance(body, dict):
        return [t for k, v in body.items() if k != "effect" for t in _texts(v, k)]
    if isinstance(body, list):
        return [t for item in body for t in _texts(item, key)]
    if isinstance(body, str) and key not in ID_FIELDS and not key.endswith("_ids"):
        return [body]
    return []


def test_judgements_follow_the_run_and_carry_no_digit_in_any_text(
    client: TestClient, runs: Runs
) -> None:
    run_id = runs.finished()
    assert "judgement.added" in runs.types(runs.frames(run_id))
    body = client.get(f"/api/runs/{run_id}/judgements").json()
    judged = RunJudgements.model_validate(body)
    assert judged.available
    assert judged.links
    assert judged.sector is not None
    texts = _texts(body)
    assert texts
    assert not [t for t in texts if any(ch.isdigit() for ch in t)]
    assert all("{" not in link.rationale for link in judged.links)
    assert "Nvidia" in judged.sector.rationale
    tsmc = next(link for link in judged.links if link.dst_id == "tsmc")
    assert (
        tsmc.rationale == "The shock reaches Taiwan Semiconductor Manufacturing through this link."
    )
    fork = client.post(
        "/api/runs", json={"parent_run_id": run_id, "assumption_overrides": {"onset": "planned"}}
    ).json()["run_id"]
    runs.wait(fork)
    forked = RunJudgements.model_validate(client.get(f"/api/runs/{fork}/judgements").json())
    assert JudgementFlag.FROM_PARENT_RUN in forked.flags
    assert forked.judgement_set_key == judged.judgement_set_key
    assert client.get("/api/runs/run_missing/judgements").status_code == 404


def test_a_rationale_that_would_show_a_figure_is_hidden() -> None:
    words = {"hub": "Nvidia", "dst": "3M"}
    assert shown_rationale("The shock reaches {dst} through this link.", words) == HIDDEN_REASON
    shown = shown_rationale("The shock reaches {dst} through this link.", {"dst": "TSMC"})
    assert shown == "The shock reaches TSMC through this link."


def test_health_names_the_search_provider_and_limits_never_the_key(settings: Settings) -> None:
    keyed = settings.model_copy(
        update={
            "parallel_api_key": SecretStr(KEY),
            "cost_cap_usd": 2.5,
            "judge_reserve_usd": 0.75,
        }
    )
    with client_for(fake_app(keyed)) as client:
        text = client.get("/api/health").text
    health = Health.model_validate(json.loads(text))
    assert health.search_provider == "off"
    assert (health.cost_cap_usd, health.max_searches_per_agent, health.judge_reserve_usd) == (
        2.5,
        keyed.max_searches_per_agent,
        0.75,
    )
    assert KEY not in text


@pytest.mark.parametrize(
    ("choice", "key", "mode", "expected"),
    [
        ("auto", "k", ResearchMode.LIVE, "parallel"),
        ("auto", " ", ResearchMode.LIVE, "anthropic"),
        ("anthropic", "k", ResearchMode.LIVE, "anthropic"),
        ("parallel", None, ResearchMode.LIVE, "anthropic"),
        ("auto", "k", ResearchMode.OFFLINE, "off"),
        ("off", "k", ResearchMode.LIVE, "off"),
    ],
)
def test_search_provider_follows_the_research_order(
    choice: str, key: str | None, mode: ResearchMode, expected: str
) -> None:
    settings = Settings.model_validate(
        {"search_provider": choice, "PARALLEL_API_KEY": None if key is None else SecretStr(key)}
    )
    assert search_provider(settings, mode) == expected
