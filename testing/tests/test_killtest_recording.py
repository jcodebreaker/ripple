import json
from pathlib import Path

import pytest

from ripple_data.errors import DataError
from ripple_testing.goldens.core import Json, render
from ripple_testing.goldens.killtest import digests
from ripple_testing.goldens.killtest_recording import freeze_recording, recording_digest

PREDICTIONS: Json = {
    "development": {"arms": {"M": [[{"hub": "h"}, ["a"], [0.5]]]}, "variants": {}},
    "holdout": {"arms": {}, "variants": {"theme_off": {"M": []}}},
    "forward": {"arms": {}, "variants": {}},
}


def _files(tmp_path: Path, golden: Json) -> tuple[Path, Path, Path, Path]:
    recording, pinned = tmp_path / "killtest.json", tmp_path / "golden.json"
    assert isinstance(PREDICTIONS, dict)
    recording.write_text(json.dumps({**PREDICTIONS, "report": {"rules": 1}}), "utf-8")
    pinned.write_text(json.dumps(golden), "utf-8")
    return recording, pinned, tmp_path / "frozen.json", tmp_path / "record.json"


def test_the_recording_is_frozen_once_with_its_digest(tmp_path: Path) -> None:
    recording, golden, target, record = _files(tmp_path, digests(PREDICTIONS))
    found = freeze_recording(recording, golden, target, record)
    assert target.read_text("utf-8") == render(PREDICTIONS)
    assert found == recording_digest(target.read_text("utf-8"))
    assert json.loads(record.read_text("utf-8")) == {"sha256": found}
    with pytest.raises(DataError, match="frozen once"):
        freeze_recording(recording, golden, target, record)


def test_a_recording_that_differs_from_the_goldens_is_refused(tmp_path: Path) -> None:
    recording, golden, target, record = _files(tmp_path, {"development": {"arms": {"M": "0"}}})
    with pytest.raises(DataError, match="does not match"):
        freeze_recording(recording, golden, target, record)
    assert not target.exists()
