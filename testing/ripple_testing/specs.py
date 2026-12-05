from pathlib import Path

from ripple_contracts.enums import ShockClass
from ripple_contracts.models import ScenarioSpec

SPEC_DIR = Path(__file__).parent
SPEC_FILES = {
    ShockClass.KEY_PERSON_DEPARTURE: "spec_key_person_nvda.json",
    ShockClass.CUSTOMER_SPEND_CUT: "spec_spend_cut_msft.json",
}


def load_spec(shock_class: ShockClass) -> ScenarioSpec:
    text = (SPEC_DIR / SPEC_FILES[shock_class]).read_text(encoding="utf-8")
    return ScenarioSpec.model_validate_json(text)
