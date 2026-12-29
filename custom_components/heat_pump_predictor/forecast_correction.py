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