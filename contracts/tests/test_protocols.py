from pathlib import Path

from ripple_contracts.enums import ShockClass, Stage
from ripple_contracts.protocols import (
    Engine,
    FilingSource,
    FilingWindow,
    JudgementStore,
    KnowledgeBase,
)
from ripple_engine import create_engine
from ripple_testing import FakeFilingSource, InMemoryKB, make_shock


def test_fakes_satisfy_their_protocols(tmp_path: Path) -> None:
    kb: KnowledgeBase = InMemoryKB()
    engine: Engine = create_engine()
    filings: FilingSource = FakeFilingSource(tmp_path)
    window: FilingWindow = FakeFilingSource(tmp_path)
    judgements: JudgementStore = InMemoryKB()
    for shock_class in ShockClass:
        spec = engine.build_spec(make_shock(shock_class), kb, "run_000000000002")
        result = engine.simulate(spec, Stage.FINAL, 100)
        assert result.spec_hash == spec.input_hash
    assert filings is not None
    assert window is not None
    assert judgements is not None
