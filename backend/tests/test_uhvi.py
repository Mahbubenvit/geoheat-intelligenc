"""Unit tests for the pure UHVI functions (no database)."""

import pytest

from app.gis import uhvi


def test_default_formula():
    assert uhvi.compute_uhvi({"H": 100, "P": 50, "G": 0, "B": 20}, uhvi.DEFAULT_WEIGHTS) == pytest.approx(57.0)


def test_missing_component_gives_none_not_zero():
    assert uhvi.compute_uhvi({"H": 80, "P": None, "G": 10, "B": 10}, uhvi.DEFAULT_WEIGHTS) is None


def test_missing_component_ignored_when_weight_is_zero():
    w = {"H": 0.5, "P": 0.0, "G": 0.5, "B": 0.0}
    assert uhvi.compute_uhvi({"H": 80, "P": None, "G": 20, "B": None}, w) == pytest.approx(50.0)


def test_out_of_range_component_raises():
    with pytest.raises(ValueError):
        uhvi.compute_uhvi({"H": 120, "P": 0, "G": 0, "B": 0}, uhvi.DEFAULT_WEIGHTS)


@pytest.mark.parametrize("weights", [{"H": 1}, {"H": 0.5, "P": 0.5, "G": 0.5, "B": -0.5},
                                     {"H": 0.3, "P": 0.3, "G": 0.3, "B": 0.3}])
def test_weight_validation(weights):
    with pytest.raises(ValueError):
        uhvi.validate_weights(weights)


@pytest.mark.parametrize("value,label", [(0, "Very Low"), (19.99, "Very Low"), (20, "Low"), (59.9, "Moderate"),
                                         (60, "High"), (80, "Very High"), (100, "Very High"), (None, None)])
def test_classify(value, label):
    assert uhvi.classify(value) == label


def test_minmax_normalise_keeps_missing_and_handles_constants():
    assert uhvi.minmax_normalise([10, None, 30]) == [0.0, None, 100.0]
    assert uhvi.minmax_normalise([10, None, 30], invert=True) == [100.0, None, 0.0]
    assert uhvi.minmax_normalise([5, 5]) == [50.0, 50.0]
    assert uhvi.minmax_normalise([None, None]) == [None, None]
