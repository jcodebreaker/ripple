import json
from pathlib import Path

import pytest

from ripple_data.build import SEED_DIR
from ripple_data.cli import REPORT_DIR
from ripple_testing.goldens.core import Json, differences
from ripple_testing.goldens.killtest import killtest_outputs
from ripple_testing.goldens.killtest_recording import prediction_sections, recording_digest

REPO = Path(__file__).resolve().parents[2]
PRESWITCH = REPO / "var" / "goldens" / "killtest_preswitch.json"
PRESWITCH_RECORD = Path(__file__).parent / "goldens" / "killtest_preswitch_sha256.json"


@pytest.mark.golden
def test_the_core_reproduces_the_pre_switch_kill_test_on_every_dataset(
    frozen_database: Path, tmp_path: Path
) -> None:
    if not PRESWITCH.is_file():
        pytest.skip("var/goldens/killtest_preswitch.json is absent: local-only")
    text = PRESWITCH.read_text("utf-8")
    assert recording_digest(text) == json.loads(PRESWITCH_RECORD.read_text("utf-8"))["sha256"]
    recorded: Json = json.loads(text)
    core = prediction_sections(
        killtest_outputs(frozen_database, SEED_DIR, REPORT_DIR, tmp_path, report=False)
    )
    assert isinstance(core, dict)
    assert isinstance(recorded, dict)
    assert core["forward"] == recorded["forward"] == {"arms": {}, "variants": {}}
    problems = differences(recorded, core)
    assert not problems, "\n".join(problems[:25])
