"""Accuracy-based correction of forecast energy results."""
from __future__ import annotations

from typing import Any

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


def apply_correction(
    response: dict[str, Any], result: Any, multiplier: float | None
) -> tuple[dict[str, Any], Any]:
    """Scale a forecast response by the multiplier and build the recorded result.

    Returns the response dict (with ``correction_applied`` set) and the result
    object to record: the corrected values when a non-identity multiplier
    applies, otherwise the original result.
    """
    correction_applied: float | None = None
    recorded_result = result
    if multiplier is not None:
        correction_applied = multiplier
        if abs(multiplier - 1.0) > 1e-9:
            response["total_energy_kwh"] = round(
                response["total_energy_kwh"] * multiplier, 3
            )
            for hour in response["hours"]:
                hour["energy_kwh"] = round(hour["energy_kwh"] * multiplier, 3)
            recorded_result = _scaled_result(result, multiplier)
    response["correction_applied"] = correction_applied
    return response, recorded_result


def _scaled_result(result: Any, multiplier: float) -> Any:
    """Return a lightweight result carrying corrected energy values."""
    from types import SimpleNamespace

    return SimpleNamespace(
        total_energy_kwh=result.total_energy_kwh * multiplier,
        hours=[
            SimpleNamespace(
                datetime=hour.datetime,
                energy_kwh=hour.energy_kwh * multiplier,
            )
            for hour in result.hours
        ],
    )