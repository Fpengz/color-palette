import pytest

from app.errors import CodedError
from app.records.spectra import MAX_READINGS, parse_reflectance

GRID = list(range(400, 701, 10))


def tall(value="4.0", grid=GRID, delimiter=",") -> str:
    return "\n".join(delimiter.join([str(nm), value]) for nm in grid)


def code_of(text: str, unit: str = "percent") -> str:
    with pytest.raises(CodedError) as caught:
        parse_reflectance(text, unit)
    return caught.value.code


@pytest.mark.parametrize("delimiter", [",", "\t", ";", " ", "，"])
def test_reads_wavelengths_down_a_column(delimiter: str) -> None:
    [reading] = parse_reflectance(tall(delimiter=delimiter), "percent")
    assert reading["spectrum"]["wavelengths_nm"] == GRID
    assert reading["spectrum"]["reflectance"] == [0.04] * 31


def test_reads_several_labelled_columns_after_instrument_metadata() -> None:
    rows = "\n".join(f"{nm},4.1,4.3" for nm in GRID)
    readings = parse_reflectance("\ufeffInstrument,Example\n\n波长,读数1,读数2\n" + rows, "percent")
    assert [item["label"] for item in readings] == ["读数1", "读数2"]
    assert readings[1]["spectrum"]["reflectance"][0] == 0.043


def test_reads_wavelengths_across_a_header() -> None:
    header = "Name," + ",".join(f"{nm}nm" for nm in GRID)
    rows = [f"P{index}," + ",".join(["0.05"] * 31) for index in (1, 2)]
    readings = parse_reflectance("\n".join([header, *rows]), "fraction")
    assert [item["label"] for item in readings] == ["P1", "P2"]
    assert readings[0]["spectrum"]["reflectance"] == [0.05] * 31


def test_dark_samples_follow_the_selected_unit() -> None:
    """0.8 can mean 0.8% or 80%, so the parser never guesses."""
    percent = parse_reflectance(tall("0.8"), "percent")[0]["spectrum"]["reflectance"][0]
    fraction = parse_reflectance(tall("0.8"), "fraction")[0]["spectrum"]["reflectance"][0]
    assert (percent, fraction) == (0.008, 0.8)


def test_rejects_unusable_spectra() -> None:
    assert code_of("hello") == "spectrum_unreadable"
    assert code_of(tall(grid=GRID[1:])) == "spectrum_range"
    assert code_of(tall(grid=range(400, 701, 20))) == "spectrum_interval"
    assert code_of(tall(grid=GRID[::-1])) == "spectrum_order"
    assert code_of(tall("4.0"), "fraction") == "spectrum_values"
    assert code_of(tall("-1")) == "spectrum_values"
    assert code_of("\n".join(f"{nm}," + ",".join(["4"] * (MAX_READINGS + 1)) for nm in GRID)) == "spectrum_too_many"


def test_names_the_line_with_a_missing_value() -> None:
    lines = tall().split("\n")
    lines[5] = "450,"
    with pytest.raises(CodedError) as caught:
        parse_reflectance("\n".join(lines), "percent")
    assert (caught.value.code, caught.value.params) == ("spectrum_line", {"line": 6})
