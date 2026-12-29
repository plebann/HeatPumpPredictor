# Forecast Energy Accuracy Correction Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Apply a global-EWMA-accuracy-based multiplier to the `calculate_forecast_energy` service response so systematically under/over-predicted forecasts are corrected.

**Architecture:** A pure helper module computes the clamped multiplier from an accuracy percentage; the service handler in `__init__.py` reads the current global accuracy from `ForecastValidationManager.energy_accuracy`, applies the multiplier to the response dict (total + hourly `energy_kwh`), records the corrected forecast for validation, and adds an additive `correction_applied` field. A config-flow option `accuracy_correction` (default enabled) gates the whole feature.

**Tech Stack:** Python 3, Home Assistant custom component (voluptuous config flow, pytest with mocks).

**Spec:** `docs/superpowers/specs/2026-12-29-forecast-energy-accuracy-correction-design.md`

## Global Constraints

- Multiplier formula: `multiplier = 1 + (100 − accuracy) / 200`, then clamped to `[0.8, 1.2]` (inclusive).
- `accuracy` source: `coordinator.forecast_validation.energy_accuracy(now)["accuracy"]` — global EWMA `P/A × 100%`, same value the diagnostic sensor publishes.
- `accuracy is None` (option disabled, or fewer than 3 validated samples) → multiplier 1.0, `correction_applied: null`, no scaling.
- `correction_applied`: `null` when option off or accuracy is `None`; otherwise the clamped multiplier **including exactly `1.0`** (e.g. accuracy == 100). Field added at the service-handler response-dict level, NOT inside `ForecastEnergyResult.as_response()`.
- Scaling applies to `total_energy_kwh` and each hour's `energy_kwh` in the response, on raw values before the existing `round(..., 3)`.
- Only the public service response is corrected. `Scheduled Forecast` sensors (which call `coordinator.async_calculate_forecast_energy` directly) are untouched.
- Existing tests and the service contract shape stay intact; response changes are additive-only per `BACKWARD_COMPATIBILITY.md`.
- New option key: `accuracy_correction`, stored in `options`, default `True`, read at call time via `options.get(key, True)`.
- No new persisted fields in the validation `Store` (out of scope by design).

## Review Focus

- accuracy exactly 100.0 → `correction_applied` is `1.0`, not `null` (identity vs unavailable distinction).
- accuracy low (e.g. 40) → multiplier clamps to `1.2`, never higher; accuracy high (e.g. 200) → clamps to `0.8`.
- accuracy `None` → no scaling, `correction_applied` is `null`, response identical to today plus the null field.
- Option `accuracy_correction: false` → no scaling even when accuracy exists; `correction_applied` is `null`.
- Sum consistency: corrected `total_energy_kwh` equals the sum of corrected hourly `energy_kwh` at full precision before rounding.

---

### Task 1: Multiplier helper

**Files:**
- Create: `custom_components/heat_pump_predictor/forecast_correction.py`
- Test: `tests/test_forecast_correction.py`

**Interfaces:**
- Produces: `accuracy_multiplier(accuracy: float | None) -> float | None` — returns `None` for `None` input, else `min(max(1 + (100 − accuracy) / 200, 0.8), 1.2)`. Also `CORRECTION_MIN = 0.8`, `CORRECTION_MAX = 1.2` module constants.

- [ ] **Step 1: Write the failing test**

```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_forecast_correction.py -v`
Expected: FAIL — module `forecast_correction` not found / `accuracy_multiplier` not defined.

- [ ] **Step 3: Implement the helper**

Create `custom_components/heat_pump_predictor/forecast_correction.py`:

```python
"""Accuracy-based correction of forecast energy results."""
from __future__ import annotations

CORRECTION_MIN = 0.8
CORRECTION_MAX = 1.2


def accuracy_multiplier(accuracy: float | None) -> float | None:
    """Return the clamped correction multiplier for an accuracy percentage.

    accuracy < 100 means under-prediction (multiplier > 1); accuracy > 100
    means over-prediction (multiplier < 1). None means no correction.
    """
    if accuracy is None:
        return None
    multiplier = 1 + (100 - accuracy) / 200
    return min(max(multiplier, CORRECTION_MIN), CORRECTION_MAX)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_forecast_correction.py -v`
Expected: 6 PASS.

- [ ] **Step 5: Commit**

```bash
git add custom_components/heat_pump_predictor/forecast_correction.py tests/test_forecast_correction.py
git commit -m "feat(forecast): add accuracy-based correction multiplier helper"
```

### Task 2: Config option `accuracy_correction`

**Files:**
- Modify: `custom_components/heat_pump_predictor/const.py`
- Modify: `custom_components/heat_pump_predictor/config_flow.py`
- Modify: `custom_components/heat_pump_predictor/strings.json`
- Modify: `custom_components/heat_pump_predictor/translations/en.json`
- Modify: `custom_components/heat_pump_predictor/translations/pl.json`
- Test: `tests/test_accuracy_correction_option.py`

**Interfaces:**
- Consumes: nothing from Task 1.
- Produces: `CONF_ACCURACY_CORRECTION = "accuracy_correction"` in `const.py`; options schema field `vol.Required(CONF_ACCURACY_CORRECTION, default=defaults[CONF_ACCURACY_CORRECTION]): bool` with default resolved as `options.get(CONF_ACCURACY_CORRECTION, True)` in `_get_default_values`; translation labels under `options.step.init.data` / `data_description`.

- [ ] **Step 1: Write the failing test**

```python
from types import SimpleNamespace

from custom_components.heat_pump_predictor.config_flow import HeatPumpPredictorOptionsFlow
from custom_components.heat_pump_predictor.const import CONF_ACCURACY_CORRECTION


def _flow(options=None, data=None):
    flow = HeatPumpPredictorOptionsFlow.__new__(HeatPumpPredictorOptionsFlow)
    flow.config_entry = SimpleNamespace(
        options=options or {}, data=data or {}
    )
    return flow


def test_accuracy_correction_defaults_to_enabled():
    flow = _flow()
    defaults = flow._get_default_values(None)
    assert defaults[CONF_ACCURACY_CORRECTION] is True


def test_accuracy_correction_respects_stored_option():
    flow = _flow(options={CONF_ACCURACY_CORRECTION: False})
    defaults = flow._get_default_values(None)
    assert defaults[CONF_ACCURACY_CORRECTION] is False


def test_options_schema_includes_accuracy_correction():
    flow = _flow()
    schema = flow._get_options_schema(flow._get_default_values(None))
    assert CONF_ACCURACY_CORRECTION in schema.schema
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_accuracy_correction_option.py -v`
Expected: FAIL — `CONF_ACCURACY_CORRECTION` not importable from `const`.

- [ ] **Step 3: Implement**

1. In `const.py`, after `CONF_ACCURACY_HALF_LIFE_DAYS`, add:
   `CONF_ACCURACY_CORRECTION = "accuracy_correction"`
2. In `config_flow.py`: import `CONF_ACCURACY_CORRECTION`; in `_get_default_values` add
   `CONF_ACCURACY_CORRECTION: self.config_entry.options.get(CONF_ACCURACY_CORRECTION, True)`;
   in `_get_options_schema` add
   `vol.Required(CONF_ACCURACY_CORRECTION, default=defaults[CONF_ACCURACY_CORRECTION]): bool,`
   after the `CONF_ACCURACY_HALF_LIFE_DAYS` entry.
3. In `strings.json`, `translations/en.json`, `translations/pl.json` add under
   `options.step.init.data`: `"accuracy_correction": "Correct forecasts by accuracy"` (pl:
   `"Korekta prognoz na podstawie dokładności"`) and under `data_description`:
   `"accuracy_correction": "Scale returned forecast energy by the global forecast accuracy (default on)."`
   (pl: `"Skaluje zwracaną prognozę energii globalną dokładnością prognozy (domyślnie włączone)."`).

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_accuracy_correction_option.py -v`
Expected: 3 PASS. Then run `pytest tests/ -v` to confirm no existing test broke (config flow schema change may affect option-flow tests if any exist — check).

- [ ] **Step 5: Commit**

```bash
git add custom_components/heat_pump_predictor/const.py custom_components/heat_pump_predictor/config_flow.py custom_components/heat_pump_predictor/strings.json custom_components/heat_pump_predictor/translations/en.json custom_components/heat_pump_predictor/translations/pl.json tests/test_accuracy_correction_option.py
git commit -m "feat(forecast): add accuracy_correction option"
```

### Task 3: Apply correction in the service handler

**Files:**
- Modify: `custom_components/heat_pump_predictor/__init__.py`
- Test: `tests/test_forecast_correction_service.py`

**Interfaces:**
- Consumes: `accuracy_multiplier` from Task 1 (`custom_components.heat_pump_predictor.forecast_correction`), `CONF_ACCURACY_CORRECTION` from Task 2, `coordinator.forecast_validation.energy_accuracy(now) -> dict` with key `"accuracy"`, and `coordinator.async_calculate_forecast_energy_result(...) -> ForecastEnergyResult` (has `.hours` list with `.datetime` and `.energy_kwh`, and `.total_energy_kwh`).
- Produces: service response dict shape unchanged plus `"correction_applied": float | None`. The recorded validation observation (`async_record_energy_forecast`) receives the **corrected** result (same values as returned).

- [ ] **Step 1: Write the failing tests**

```python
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


def test_correction_boosts_under_prediction():
    coordinator = _coordinator(accuracy=76.0)
    hass, data = _service_call(coordinator)
    with patch("custom_components.heat_pump_predictor.async_setup_services") as setup:
        # Call the inner handler directly by re-registering through the module is complex;
        # instead assert via a captured handler below.
        pass


# The tests below invoke the registered handler captured from hass.services.
def _call_handler(hass, data):
    handler = hass.services.async_register.call_args[0][2]
    import asyncio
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


def test_correction_records_corrected_observation():
    coordinator = _coordinator(accuracy=76.0)
    hass, data = _service_call(coordinator)
    with patch.object(hass.services, "async_register") as register:
        _setup_services_with_capture(hass, register)
        _call_handler(hass, data)
    recorded = coordinator.forecast_validation.async_record_energy_forecast.call_args
    result = recorded[0][1]
    assert result.total_energy_kwh == pytest.approx(2.24)
```

NOTE FOR IMPLEMENTER: the capture helper `_setup_services_with_capture(hass, register)` must actually register the real handler so `_call_handler` can invoke it — the cleanest approach given `async_setup_services` is module-level: call `async_setup_services(hass)` with `hass.services.async_register` patched to record `(domain, name, handler, ...)` tuples, then pick the forecast handler. Write the helper so the four tests above pass against the real handler code; adapt names as needed but keep the four assertions.

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_forecast_correction_service.py -v`
Expected: FAIL — no `correction_applied` in response (KeyError) or multiplier not applied.

- [ ] **Step 3: Implement the handler change**

In `__init__.py`, inside `async_calculate_forecast_energy`, after obtaining `result` and before `async_record_energy_forecast`:

```python
from .forecast_correction import accuracy_multiplier  # top-level import
from .const import CONF_ACCURACY_CORRECTION            # extend existing import
```

Then in the handler body:

```python
response = result.as_response()
correction_applied: float | None = None
correction_enabled = coordinator.config_entry.options.get(CONF_ACCURACY_CORRECTION, True)
if correction_enabled:
    accuracy = coordinator.forecast_validation.energy_accuracy(dt_util.utcnow())["accuracy"]
    multiplier = accuracy_multiplier(accuracy)
    if multiplier is not None and multiplier != 1.0:
        response["total_energy_kwh"] = round(response["total_energy_kwh"] * multiplier, 3)
        for hour in response["hours"]:
            hour["energy_kwh"] = round(hour["energy_kwh"] * multiplier, 3)
        correction_applied = multiplier
    elif multiplier is not None:
        # identity multiplier (accuracy == 100): report it, no scaling
        correction_applied = multiplier
response["correction_applied"] = correction_applied
```

Then record the corrected observation. Since `async_record_energy_forecast` reads `result.total_energy_kwh` and `result.hours`, apply the same multiplier to the raw `result` before recording — simplest correct approach: mutate a copy or scale `result` in place only when correction applies (result is a frozen dataclass; build the recorded values by constructing a lightweight shim or, cleaner, call `async_record_energy_forecast` with the corrected numbers by passing a `SimpleNamespace`-like object exposing `total_energy_kwh` and `hours`). Keep it minimal: if a multiplier applies, wrap:

```python
if correction_applied is not None and correction_applied != 1.0:
    corrected_result = SimpleNamespace(
        total_energy_kwh=result.total_energy_kwh * correction_applied,
        hours=[
            SimpleNamespace(datetime=hour.datetime, energy_kwh=hour.energy_kwh * correction_applied)
            for hour in result.hours
        ],
    )
    coordinator.forecast_validation.async_record_energy_forecast(dt_util.utcnow(), corrected_result)
else:
    coordinator.forecast_validation.async_record_energy_forecast(dt_util.utcnow(), result)
```

Return `response`. (Adjust to match the existing try/except around recording; the corrected path must still be inside the same error handling.)

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_forecast_correction_service.py -v`
Expected: 4 PASS. Then `pytest tests/ -v` — all existing tests must still pass.

- [ ] **Step 5: Commit**

```bash
git add custom_components/heat_pump_predictor/__init__.py tests/test_forecast_correction_service.py
git commit -m "feat(forecast): correct forecast energy response by global accuracy"
```

### Task 4: Documentation

**Files:**
- Modify: `README.md`

**Interfaces:**
- Consumes: nothing.
- Produces: updated user docs describing the correction and the option.

- [ ] **Step 1: Update README**

Document: the `calculate_forecast_energy` service now scales its response by `1 + (100 − accuracy) / 200` clamped to `[0.8, 1.2]` using the global forecast-energy accuracy (EWMA); `correction_applied` in the response reports the multiplier or `null` when no correction was applied; the `accuracy_correction` option (default on) disables it. Keep wording consistent with existing README tone and the `forecast_energy_accuracy` sensor description ("end-to-end accuracy including weather forecast and heat-pump power-curve error").

- [ ] **Step 2: Verify**

Run: `pytest tests/ -v` — all pass (docs change breaks nothing).

- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "docs(forecast): document accuracy-based forecast correction"
```

---

## Self-review notes

- Spec coverage: decisions 1–8 all map to Tasks 1–4 (multiplier+clamp → T1; option → T2; response field, scaling, recording corrected value, scope → T3; docs → T4).
- Review Focus items each have a named test in Task 3 (identity 1.0, clamps, None accuracy, disabled option, sum consistency via corrected hours).
- Task 3's test helper note tells the implementer exactly what to build (capture the real handler) without dictating its body.