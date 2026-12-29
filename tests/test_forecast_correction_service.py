"""Service-level tests for accuracy-based forecast energy correction."""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

from custom_components.heat_pump_predictor.const import (
    ATTR_HOURS_AHEAD,
    ATTR_STARTING_HOUR,
    CONF_ACCURACY_CORRECTION,
    DOMAIN,
    SERVICE_CALCULATE_FORECAST_ENERGY,
)
from custom_components.heat_pump_predictor import async_setup_services

UTC = timezone.utc


def _coordinator(accuracy, correction_enabled=True):
    hour1 = datetime(2026, 1, 1, 10, tzinfo=UTC)
    result = SimpleNamespace(
        total_energy_kwh=2.0,
        hours=[
            SimpleNamespace(datetime=hour1, energy_kwh=1.0),
            SimpleNamespace(datetime=hour1 + timedelta(hours=1), energy_kwh=1.0),
        ],
    )
    result.as_response = Mock(return_value={
        "total_energy_kwh": 2.0,
        "hours": [
            {"datetime": hour1.isoformat(), "energy_kwh": 1.0},
            {"datetime": (hour1 + timedelta(hours=1)).isoformat(), "energy_kwh": 1.0},
        ],
        "hours_requested": 2,
        "hours_returned": 2,
        "approximated_hours": 0,
        "starting_hour": 10,
    })
    coordinator = Mock()
    coordinator.async_calculate_forecast_energy_result = AsyncMock(return_value=result)
    coordinator.forecast_validation.energy_accuracy.return_value = {"accuracy": accuracy}
    coordinator.config_entry = SimpleNamespace(
        options={CONF_ACCURACY_CORRECTION: correction_enabled},
        data={},
    )
    return coordinator


def _service_call(coordinator):
    hass = Mock()
    hass.data = {DOMAIN: {"entry-1": coordinator}}
    return hass, {"starting_hour": 10, "hours_ahead": 2}


def _setup_services_with_capture(hass, register):
    """Register the real services so the forecast handler can be captured."""
    async_setup_services(hass)


def _call_handler(hass, data):
    """Invoke the registered forecast handler captured by the register mock."""
    calls = [
        call
        for call in hass.services.async_register.call_args_list
        if call[0][1] == SERVICE_CALCULATE_FORECAST_ENERGY
    ]
    handler = calls[0][0][2]
    return asyncio.run(handler(SimpleNamespace(data=data)))


def test_correction_boosts_under_prediction():
    coordinator = _coordinator(accuracy=76.0)
    hass, data = _service_call(coordinator)
    with patch.object(hass.services, "async_register") as register:
        _setup_services_with_capture(hass, register)
        response = _call_handler(hass, data)
    assert response["correction_applied"] == pytest.approx(1.12)
    assert response["total_energy_kwh"] == pytest.approx(2.24)
    assert [hour["energy_kwh"] for hour in response["hours"]] == [
        pytest.approx(1.12), pytest.approx(1.12)
    ]


def test_correction_is_null_without_accuracy():
    coordinator = _coordinator(accuracy=None)
    hass, data = _service_call(coordinator)
    with patch.object(hass.services, "async_register") as register:
        _setup_services_with_capture(hass, register)
        response = _call_handler(hass, data)
    assert response["correction_applied"] is None
    assert response["total_energy_kwh"] == 2.0


def test_correction_respects_disabled_option():
    coordinator = _coordinator(accuracy=76.0, correction_enabled=False)
    hass, data = _service_call(coordinator)
    with patch.object(hass.services, "async_register") as register:
        _setup_services_with_capture(hass, register)
        response = _call_handler(hass, data)
    assert response["correction_applied"] is None
    assert response["total_energy_kwh"] == 2.0


def test_correction_defaults_to_disabled_without_option_key():
    coordinator = _coordinator(accuracy=76.0)
    coordinator.config_entry = SimpleNamespace(options={}, data={})
    hass, data = _service_call(coordinator)
    with patch.object(hass.services, "async_register") as register:
        _setup_services_with_capture(hass, register)
        response = _call_handler(hass, data)
    assert response["correction_applied"] is None
    assert response["total_energy_kwh"] == 2.0


def test_correction_records_corrected_observation():
    coordinator = _coordinator(accuracy=76.0)
    hass, data = _service_call(coordinator)
    with patch.object(hass.services, "async_register") as register:
        _setup_services_with_capture(hass, register)
        _call_handler(hass, data)
    recorded = coordinator.forecast_validation.async_record_energy_forecast.call_args
    result = recorded[0][1]
    assert result.total_energy_kwh == pytest.approx(2.24)


def test_correction_identity_at_hundred_percent():
    coordinator = _coordinator(accuracy=100.0)
    hass, data = _service_call(coordinator)
    with patch.object(hass.services, "async_register") as register:
        _setup_services_with_capture(hass, register)
        response = _call_handler(hass, data)
    assert response["correction_applied"] == 1.0
    assert response["total_energy_kwh"] == 2.0


def test_correction_clamps_upper():
    coordinator = _coordinator(accuracy=40.0)
    hass, data = _service_call(coordinator)
    with patch.object(hass.services, "async_register") as register:
        _setup_services_with_capture(hass, register)
        response = _call_handler(hass, data)
    assert response["correction_applied"] == 1.2
    assert response["total_energy_kwh"] == pytest.approx(2.4)


def test_correction_clamps_lower():
    coordinator = _coordinator(accuracy=200.0)
    hass, data = _service_call(coordinator)
    with patch.object(hass.services, "async_register") as register:
        _setup_services_with_capture(hass, register)
        response = _call_handler(hass, data)
    assert response["correction_applied"] == 0.8
    assert response["total_energy_kwh"] == pytest.approx(1.6)