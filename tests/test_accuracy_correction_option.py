from types import SimpleNamespace
from unittest.mock import Mock

from custom_components.heat_pump_predictor.config_flow import HeatPumpPredictorOptionsFlow
from custom_components.heat_pump_predictor.const import CONF_ACCURACY_CORRECTION


def _flow(options=None, data=None):
    flow = HeatPumpPredictorOptionsFlow.__new__(HeatPumpPredictorOptionsFlow)
    flow._config_entry = SimpleNamespace(options=options or {}, data=data or {})
    return flow


def test_accuracy_correction_defaults_to_disabled():
    flow = _flow()
    defaults = flow._get_default_values(None)
    assert defaults[CONF_ACCURACY_CORRECTION] is False


def test_accuracy_correction_respects_stored_option():
    flow = _flow(options={CONF_ACCURACY_CORRECTION: True})
    defaults = flow._get_default_values(None)
    assert defaults[CONF_ACCURACY_CORRECTION] is True


def test_options_schema_includes_accuracy_correction():
    flow = _flow()
    schema = flow._get_options_schema(flow._get_default_values(None))
    assert CONF_ACCURACY_CORRECTION in schema.schema