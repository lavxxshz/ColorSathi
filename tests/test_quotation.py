from app.services.quotation import litres_needed, paintable_area


def test_paintable_area_subtracts_openings():
    assert paintable_area([100, 120, 80], openings_sqft=30) == 270


def test_paintable_area_never_negative():
    assert paintable_area([10], openings_sqft=50) == 0


def test_litres_needed_two_coats():
    assert litres_needed(500, coats=2, coverage_sqft_per_litre=100) == 10.0
