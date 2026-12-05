from pathlib import Path

import pytest

from ripple_data.build import SEED_DIR
from ripple_data.cli import REPORT_DIR
from ripple_testing.goldens.killtest import check_killtest, killtest_outputs

REPO = Path(__file__).resolve().parents[2]
LOCAL_COPY = REPO / "var" / "goldens" / "killtest.json"
GOLDEN = Path(__file__).parent / "goldens" / "killtest_sha256.json"


@pytest.mark.golden
def test_killtest_predictions_and_report_match_the_golden(
    frozen_database: Path, tmp_path: Path, update_goldens: bool
) -> None:
    outputs = killtest_outputs(frozen_database, SEED_DIR, REPORT_DIR, tmp_path)
    problems = check_killtest(GOLDEN, LOCAL_COPY, outputs, update_goldens)
    assert not problems, "\n".join(problems)
