"""One rounding rule for every number the API shows (JSON fields and GeoJSON properties)."""


def round_half_up(value: float, decimals: int) -> float:
    """Round for display. The tiny epsilon keeps 2.675 -> 2.68 (binary floats round half-down)."""
    return round(float(value) + 1e-9, decimals)
