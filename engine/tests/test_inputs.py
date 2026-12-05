import pytest

from ripple_contracts.models import ScenarioSpec
from ripple_engine.errors import InvalidSpecError
from ripple_engine.sensitivity.inputs import value_params

SHARED = {
    "action_counter_raise",
    "action_trim_cut",
    "delta_hop",
    "exposure_alpha",
    "kappa_customer",
    "kappa_rev",
    "kappa_rival",
    "kappa_supplier",
    "kernel_gamma",
    "lambda_policy",
    "shrink_kappa0",
}


def test_key_person_value_reads_the_hub_link_and_lag_params(key_spec: ScenarioSpec) -> None:
    found = value_params(key_spec, "amd", False)
    lag = {"k_drift", "tau_drift_h"}
    assert set(found) == SHARED | lag | {"phi_theme:nvda", "phi_theme_pooled"}
    assert list(found) == sorted(found)
    assert set(value_params(key_spec, "amd", True)) - set(found) == {"recalibration"}


def test_spend_cut_value_reads_its_own_sector_params(cut_spec: ScenarioSpec) -> None:
    found = set(value_params(cut_spec, "amd", False))
    lag = {"k_immediate", "tau_immediate_h"}
    assert found == SHARED | lag | {"m_ref", "theme_vol_daily", "phi_theme:msft"}


def test_unknown_company_is_refused(key_spec: ScenarioSpec) -> None:
    with pytest.raises(InvalidSpecError):
        value_params(key_spec, "absent", False)


def test_missing_params_are_left_out_not_refused(key_spec: ScenarioSpec) -> None:
    params = [p for p in key_spec.params if p.name not in {"kappa_rival", "phi_theme_pooled"}]
    spec = key_spec.model_copy(update={"params": params})
    found = set(value_params(spec, "amd", False))
    assert found == SHARED - {"kappa_rival"} | {"k_drift", "tau_drift_h", "phi_theme:nvda"}
