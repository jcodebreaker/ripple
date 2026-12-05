from pathlib import Path

import pytest

from ripple_testing.goldens.core import check_golden
from ripple_testing.goldens.research import research_golden
from ripple_testing.research import MSFT_QUESTION, NVDA_QUESTION

GOLDENS = Path(__file__).parent / "goldens"


@pytest.mark.golden
@pytest.mark.parametrize(("name", "question"), [("nvda", NVDA_QUESTION), ("msft", MSFT_QUESTION)])
async def test_offline_run_with_the_real_engine_matches_the_golden(
    name: str, question: str, tmp_path: Path, update_goldens: bool
) -> None:
    found = await research_golden(question, tmp_path)
    problems = check_golden(GOLDENS / f"offline_{name}.json", found, update_goldens)
    assert not problems, "\n".join(problems)
