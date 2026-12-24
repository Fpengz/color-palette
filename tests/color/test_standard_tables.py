import pytest

from app.color.spectrum import (
    SpectralGrid,
    standard_illuminant_a,
    standard_illuminant_d65,
    standard_observer_2deg,
    standard_observer_10deg,
)

@pytest.mark.parametrize(("illuminant", "observer", "white"), [
    (standard_illuminant_d65, standard_observer_2deg, (95.047, 108.883)),
    (standard_illuminant_d65, standard_observer_10deg, (94.811, 107.304)),
    (standard_illuminant_a, standard_observer_2deg, (109.850, 35.585)),
    (standard_illuminant_a, standard_observer_10deg, (111.144, 35.200)),
])
def test_standard_tables_reproduce_published_white_points(illuminant, observer, white) -> None:
    """Catches a shifted or mistyped row. 400-700 nm truncation explains the tolerance."""
    power = illuminant().spectrum.array()
    x, y, z = observer().arrays()
    scale = 100 / (power * y).sum()
    assert (scale * (power * x).sum(), scale * (power * z).sum()) == pytest.approx(white, abs=0.2)


def test_d65_table_matches_published_values() -> None:
    d65 = dict(zip(SpectralGrid.standard().wavelengths_nm, standard_illuminant_d65().spectrum.values, strict=True))
    assert (d65[560], d65[620], d65[630], d65[700]) == (100, 87.699, 83.289, 71.609)
