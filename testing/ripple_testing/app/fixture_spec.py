from datetime import datetime

from ripple_contracts.dists import Beta, Point, PointParams
from ripple_contracts.enums import DistKind, Onset, ShockClass, Successor
from ripple_contracts.hashing import spec_input_hash
from ripple_contracts.models import ScenarioSpec, Shock, Slot
from ripple_contracts.refs import MAGNITUDE, PRICED_IN

KEY_PERSON_PRICED_IN = {
    (Onset.SUDDEN, Successor.INSIDER): 0.05,
    (Onset.SUDDEN, Successor.OUTSIDER): 0.0,
    (Onset.SUDDEN, Successor.UNNAMED): 0.05,
    (Onset.PLANNED, Successor.INSIDER): 0.5,
    (Onset.PLANNED, Successor.OUTSIDER): 0.35,
    (Onset.PLANNED, Successor.UNNAMED): 0.4,
}
SPEND_CUT_PRICED_IN = {Onset.SUDDEN: 0.05, Onset.PLANNED: 0.4}


def priced_in_for(shock: Shock) -> float:
    if shock.shock_class == ShockClass.KEY_PERSON_DEPARTURE:
        return KEY_PERSON_PRICED_IN[(shock.onset, shock.successor or Successor.INSIDER)]
    return SPEND_CUT_PRICED_IN[shock.onset]


def _hooked(slot: Slot, shock: Shock) -> Slot:
    if slot.slot_id == str(PRICED_IN) and isinstance(slot.dist, Beta):
        params = slot.dist.params.model_copy(update={"mean": priced_in_for(shock)})
        return slot.model_copy(update={"dist": Beta(kind=DistKind.BETA, params=params)})
    if slot.slot_id == str(MAGNITUDE) and shock.magnitude is not None:
        dist = Point(kind=DistKind.POINT, params=PointParams(value=shock.magnitude))
        return slot.model_copy(update={"dist": dist})
    return slot


def with_assumptions(spec: ScenarioSpec, shock: Shock) -> ScenarioSpec:
    slots = [_hooked(s, shock) for s in spec.slots]
    return spec.model_copy(update={"shock": shock, "slots": slots})


def restamp(spec: ScenarioSpec, run_id: str, version: int, created_at: datetime) -> ScenarioSpec:
    staged = spec.model_copy(
        update={
            "run_id": run_id,
            "spec_version": version,
            "spec_id": f"{run_id}:s{version}",
            "created_at": created_at,
            "input_hash": "",
        }
    )
    return staged.model_copy(update={"input_hash": spec_input_hash(staged)})
