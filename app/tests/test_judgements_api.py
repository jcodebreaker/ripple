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
    frame = next(f for f in runs.frames(run_id) if f["event"] == "judgement.added")
    sent = json.loads(frame["data"])["event"]
    assert sent["links"]
    assert all("effect" not in link for link in sent["links"])
    assert all("rationale" not in s for link in sent["links"] for s in link["samples"])
    assert "effect" not in sent["sector"]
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


def test_a_rationale_with_a_figure_or_an_unknown_name_is_hidden(
    client: TestClient, runs: Runs
) -> None:
    template = "The shock reaches {dst} through this link."
    figure: dict[str, str | None] = {"hub": "Nvidia", "dst": "3M"}
    unknown: dict[str, str | None] = {"hub": "Nvidia", "dst": None}
    assert shown_rationale(template, figure) == HIDDEN_REASON
    assert shown_rationale(template, unknown) == HIDDEN_REASON
    assert shown_rationale("Demand moves with {hub}.", unknown) == "Demand moves with Nvidia."
    assert shown_rationale(template, {"dst": "TSMC"}) == "The shock reaches TSMC through this link."
    run_id = runs.finished("What if the weather changed?")
    found = RunJudgements.model_validate(client.get(f"/api/runs/{run_id}/judgements").json())
    assert not found.available
    assert found.links == []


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
