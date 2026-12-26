"""Quotation maths. Pure functions, no web or database code, so they are easy to test."""


def paintable_area(wall_areas_sqft: list[float], openings_sqft: float = 0.0) -> float:
    """Total wall area minus doors and windows."""
    return max(sum(wall_areas_sqft) - openings_sqft, 0.0)


def litres_needed(
    area_sqft: float,
    coats: int = 2,
    coverage_sqft_per_litre: float = 100.0,
) -> float:
    """Paint needed in litres. Coverage differs per product, so 100 is only a placeholder."""
    if coverage_sqft_per_litre <= 0:
        raise ValueError("coverage must be positive")
    return round(area_sqft * coats / coverage_sqft_per_litre, 2)
