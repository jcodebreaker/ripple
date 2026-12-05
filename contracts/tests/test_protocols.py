from pathlib import Path

from ripple_contracts.enums import ShockClass, Stage
from ripple_contracts.protocols import Engine, FilingSource, KnowledgeBase
from ripple_contracts.testing import (
    FakeEngine,
    FakeFilingSource,
    InMemoryKB,
    make_shock,
    make_snapshot,
)


def test_fakes_satisfy_their_protocols(tmp_path: Path) -> None:
    kb: KnowledgeBase = InMemoryKB()
    engine: Engine = FakeEngine()
    filings: FilingSource = FakeFilingSource(tmp_path)
    for shock_class in ShockClass:
        spec = engine.build_spec(make_shock(shock_class), kb, "run_000000000002")
        snapshot = engine.simulate(spec, Stage.FINAL, 1, 100)
        assert snapshot.hub_id == spec.shock.target_id
    assert engine.version
    assert filings is not None


def test_factories_have_working_defaults() -> None:
    snapshot = make_snapshot()
    assert snapshot.run_id == "run_000000000001"
    assert snapshot.hub_id == "nvda"
    cut = make_shock(ShockClass.CUSTOMER_SPEND_CUT, magnitude=0.1)
    assert cut.question == "What if Microsoft cut data-center spending by 10%?"
    assert cut.features["size"] == "small"
    assert make_shock(ShockClass.CUSTOMER_SPEND_CUT).magnitude == 0.2
