import pytest

from ripple_app.view.provenance import provenance
from ripple_contracts.errors import NotFoundError, ValidationFailed
from ripple_contracts.models import ScenarioSpec, Snapshot
from ripple_testing import InMemoryKB


def test_node_values(key_spec: ScenarioSpec, key_snapshot: Snapshot) -> None:
    kb = InMemoryKB()
    tsmc = next(n for n in key_snapshot.nodes if n.entity_id == "tsmc")
    found = provenance(key_spec, key_snapshot, "n:tsmc:e:p50:final", kb)
    assert found.value == tsmc.effect.p50[-1]
    assert found.unit == "pct"
    assert any(e.evidence_id == "clm_f1eb577fb7c4eaf6" for e in found.evidence)
    assert {"exposure_alpha", "tau_immediate_h", "phi_theme:nvda"} <= {p.name for p in found.params}
    total = provenance(key_spec, key_snapshot, "n:tsmc:t:p95:3", kb)
    assert total.value == tsmc.total.p95[3]
    assert "recalibration" in {p.name for p in total.params}
    assert (
        provenance(key_spec, key_snapshot, "n:tsmc:b:final", kb).value
        == tsmc.baseline.half_width_80[-1]
    )
    mcap = provenance(key_spec, key_snapshot, "n:tsmc:mcap", kb)
    assert (mcap.value, mcap.unit, mcap.params) == (tsmc.mcap_usd, "usd", [])


def test_slot_player_and_scenario_values(key_spec: ScenarioSpec, key_snapshot: Snapshot) -> None:
    kb = InMemoryKB()
    slot = provenance(key_spec, key_snapshot, "s:edge:nvda>tsmc:supplier:exposure", kb)
    assert slot.value == 0.12
    assert slot.evidence[0].quote
    share = provenance(key_spec, key_snapshot, "p:peer_buyers:hold", kb)
    assert share.value == key_snapshot.players[0].histogram[0].share
    scenario = provenance(key_spec, key_snapshot, "sc:hold:p", kb)
    assert scenario.value == key_snapshot.scenarios[0].probability
    hub = provenance(key_spec, key_snapshot, "sc:hold:hub", kb)
    assert (hub.value, hub.unit) == (key_snapshot.scenarios[0].hub_p50_final, "pct")


def test_driver_and_total_quantiles(key_spec: ScenarioSpec, key_snapshot: Snapshot) -> None:
    kb = InMemoryKB()
    tsmc = next(n for n in key_snapshot.nodes if n.entity_id == "tsmc")
    for k, driver in enumerate(tsmc.drivers):
        found = provenance(key_spec, key_snapshot, f"n:tsmc:d:{k}", kb)
        assert (found.value, found.unit, found.drivers, found.params) == (
            driver.share,
            "fraction",
            [driver],
            [],
        )
    for q in ("p05", "p10", "p50", "p90", "p95"):
        series = getattr(tsmc.total, q)
        assert provenance(key_spec, key_snapshot, f"n:tsmc:t:{q}:final", kb).value == series[-1]
        assert provenance(key_spec, key_snapshot, f"n:tsmc:t:{q}:4", kb).value == series[4]


CONTRACT_INVALID = [
    ("x:nvda", ValidationFailed),
    ("n:nope:e:p50:final", NotFoundError),
    ("n:tsmc:e:p51:final", ValidationFailed),
    ("n:tsmc:e:p50:99", ValidationFailed),
    ("n:tsmc:e:p50:x", ValidationFailed),
    ("s:shock:analogues", ValidationFailed),
    ("s:missing", ValidationFailed),
    ("n:tsmc:d:99", ValidationFailed),
    ("n:tsmc:t:p25:final", ValidationFailed),
    ("sc:trim:x", ValidationFailed),
    ("p:peer_buyers:dance", NotFoundError),
    ("sc:dance:p", NotFoundError),
]
NON_CANONICAL = [
    " n:tsmc:e:p50:final",
    "n:tsmc:e:p50:final ",
    "n:tsmc: e:p50:final",
    "N:tsmc:e:p50:final",
    "n:TSMC:e:p50:final",
    "n:tsmc:e:P50:final",
    "n:tsmc:e:p50:FINAL",
    "n:tsmc:e:p50:03",
    "n:tsmc:d:00",
    "n:tsmc:d:01",
    "n:tsmc:b:-1",
    "n:tsmc:e:p50",
    "n:tsmc:e:p50:final:x",
    "n:tsmc::p50:final",
    "sc:hold:P",
    "",
    "n",
]


@pytest.mark.parametrize(
    ("value_id", "error"),
    [
        *CONTRACT_INVALID,
        *[(v, ValidationFailed) for v in NON_CANONICAL],
        ("n:tsmc:e:p33:1", ValidationFailed),
        ("n:tsmc:d:x", ValidationFailed),
        ("sc:hold:x", ValidationFailed),
        ("q:what", ValidationFailed),
        ("n:nope:e:p50:03", ValidationFailed),
    ],
)
def test_bad_value_ids(
    key_spec: ScenarioSpec, key_snapshot: Snapshot, value_id: str, error: type[Exception]
) -> None:
    with pytest.raises(error):
        provenance(key_spec, key_snapshot, value_id, InMemoryKB())


def test_missing_mcap_and_evidence(key_spec: ScenarioSpec, key_snapshot: Snapshot) -> None:
    node = key_snapshot.nodes[1].model_copy(update={"mcap_usd": None})
    snapshot = key_snapshot.model_copy(update={"nodes": [key_snapshot.nodes[0], node]})
    with pytest.raises(ValidationFailed):
        provenance(key_spec, snapshot, f"n:{node.entity_id}:mcap", InMemoryKB())
    slots = [
        s.model_copy(update={"evidence_ids": ["clm_missing"]})
        if s.slot_id.endswith("tsmc:supplier:exposure")
        else s
        for s in key_spec.slots
    ]
    found = provenance(
        key_spec.model_copy(update={"slots": slots}),
        key_snapshot,
        "s:edge:nvda>tsmc:supplier:exposure",
        InMemoryKB(),
    )
    assert found.evidence == []
