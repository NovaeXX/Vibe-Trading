"""Shared numeric helpers for bounded NOVAE scoring functions."""


def clamp(value: float, low: float, high: float) -> float:
    """Clamp a numeric value to an inclusive range.

    Args:
        value: Value to constrain.
        low: Inclusive lower bound.
        high: Inclusive upper bound.

    Returns:
        The constrained value.
    """

    return min(high, max(low, value))


def scale(value: float, low: float, high: float, points: float) -> float:
    """Linearly map a value into a bounded point allocation.

    Args:
        value: Raw input value.
        low: Input value that maps to zero points.
        high: Input value that maps to the full point allocation.
        points: Maximum points available.

    Returns:
        A score between zero and ``points``.

    Raises:
        ValueError: If the input range does not increase.
    """

    if high <= low:
        raise ValueError("score range must increase")
    return clamp((value - low) / (high - low), 0, 1) * points
