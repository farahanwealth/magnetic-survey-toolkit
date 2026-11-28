"""Shared fixtures. Tolerances are justified in docs/VALIDATION.md."""

from __future__ import annotations

import importlib.util
import os
import tempfile
from pathlib import Path

# GUI tests must never read or write the user's real preferences (recent projects, theme).
os.environ["MAGSURVEY_SETTINGS"] = str(Path(tempfile.mkdtemp(prefix="magsurvey_test_")) / "settings.ini")

import numpy as np
import pytest

from magsurvey.modelling import InducingField, Magnetization, Sphere

ROOT = Path(__file__).resolve().parents[1]

HAS_HARMONICA = importlib.util.find_spec("harmonica") is not None
HAS_PPIGRF = importlib.util.find_spec("ppigrf") is not None
HAS_RASTERIO = importlib.util.find_spec("rasterio") is not None
HAS_PYOGRIO = importlib.util.find_spec("pyogrio") is not None

needs_harmonica = pytest.mark.skipif(not HAS_HARMONICA, reason="harmonica not installed (oracle test)")
needs_ppigrf = pytest.mark.skipif(not HAS_PPIGRF, reason="ppigrf not installed (oracle test)")
needs_rasterio = pytest.mark.skipif(not HAS_RASTERIO, reason="rasterio not installed")
needs_pyogrio = pytest.mark.skipif(not HAS_PYOGRIO, reason="pyogrio not installed")


@pytest.fixture(scope="session")
def example_dir(tmp_path_factory) -> Path:
    from magsurvey.modelling.examples import make_all_examples

    d = tmp_path_factory.mktemp("examples")
    make_all_examples(d)
    return d


@pytest.fixture
def sphere_model():
    """A buried sphere on a 201 x 201 grid of 20 m cells (centred source)."""
    src = [Sphere(east=2000.0, north=2000.0, depth=300.0, radius=80.0, magnetization=Magnetization(0.05))]
    return src, dict(x0=0.0, y0=0.0, nx=201, ny=201, dx=20.0)


def interior(shape, width):
    m = np.zeros(shape, dtype=bool)
    m[width:-width, width:-width] = True
    return m


def rel_max_error(a, b, mask):
    """max|a-b| / max|b| over mask — error relative to the anomaly amplitude."""
    return float(np.max(np.abs(a - b)[mask]) / np.max(np.abs(b)[mask]))


@pytest.fixture
def field_i60():
    return InducingField(50000.0, 60.0, 10.0)
