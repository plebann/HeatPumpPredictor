from custom_components.heat_pump_predictor.forecast_correction import (
    accuracy_multiplier,
)


def test_multiplier_is_none_without_accuracy():
    assert accuracy_multiplier(None) is None


def test_multiplier_under_prediction_boosts():
    # 76% accuracy -> 1 + 24/200 = 1.12
    assert accuracy_multiplier(76.0) == 1.12


def test_multiplier_over_prediction_reduces():
    # 105% accuracy -> 1 - 5/200 = 0.975
    assert accuracy_multiplier(105.0) == 0.975


def test_multiplier_identity_at_hundred_percent():
    assert accuracy_multiplier(100.0) == 1.0


def test_multiplier_clamps_upper():
    # 40% accuracy would give 1.3, clamped to 1.2
    assert accuracy_multiplier(40.0) == 1.2


def test_multiplier_clamps_lower():
    # 200% accuracy would give 0.5, clamped to 0.8
    assert accuracy_multiplier(200.0) == 0.8