"""Grids delivered as X,Y,Z points: sniffing, lattice detection, exact gridding."""

import numpy as np
import pandas as pd
import pytest

from magsurvey.core.dataset import ColumnRoles, DatasetMeta, FieldKind, SurveyDataset
from magsurvey.core.errors import PreconditionError
from magsurvey.core.operations import run_operation
from magsurvey.gridding.lattice import regular_lattice
from magsurvey.io import ImportSpec, read_table, sniff_text


def lattice_points(nx=40, ny=30, d=100.0, x0=260800.0, y0=774300.0, drop=0, seed=0):
    X, Y = np.meshgrid(x0 + d * np.arange(nx), y0 + d * np.arange(ny))
    Z = np.sin(X / 900.0) + np.cos(Y / 700.0)
    df = pd.DataFrame({"X": X.ravel(), "Y": Y.ravel(), "Z": Z.ravel()})
    if drop:
        df = df.drop(np.random.default_rng(seed).choice(len(df), drop, replace=False))
    return df


def test_three_column_xyz_suggests_z_as_field():
    text = lattice_points().head(30).to_csv(index=False)
    s = sniff_text(text)
    assert s.suggested_roles == {"x": "X", "y": "Y", "field": "Z"}
    assert any("grid exported as XYZ" in n for n in s.notes)


def test_z_stays_elevation_when_a_magnetic_column_exists():
    s = sniff_text("X,Y,Z,MAG\n" + "\n".join(f"{i},{i},80,{i}.5" for i in range(10)))
    assert s.suggested_roles["field"] == "MAG" and s.suggested_roles["elevation"] == "Z"


def test_lattice_detection():
    df = lattice_points(drop=50)
    lat = regular_lattice(df.X, df.Y)
    assert (lat["nx"], lat["ny"], lat["dx"], lat["dy"]) == (40, 30, 100.0, 100.0)
    assert lat["square"] and lat["filled_fraction"] == pytest.approx(1 - 50 / 1200)
    rng = np.random.default_rng(1)
    assert regular_lattice(rng.uniform(0, 1000, 500), rng.uniform(0, 1000, 500)) is None
    # jitter within tolerance (0.5 m = 0.005 of the spacing) is accepted, beyond it refused
    assert regular_lattice(df.X + rng.uniform(-0.5, 0.5, len(df)), df.Y, tolerance=0.01) is not None
    jit = df.X + rng.normal(0, 5.0, len(df))
    assert regular_lattice(jit, df.Y, tolerance=0.01) is None


def test_exact_lattice_gridding_operation():
    df = lattice_points(drop=50)
    df.loc[df.index[0], "Z"] = np.nan
    ds = SurveyDataset(df.reset_index(drop=True), ColumnRoles(x="X", y="Y", field="Z"),
                       DatasetMeta(name="grid as xyz", field_kind=FieldKind.ANOMALY, xy_unit="metre", crs="EPSG:32632"))
    res = run_operation("gridding.from_lattice", {"survey": ds}, {})
    g = res.output
    assert (g.nx, g.ny, g.dx, g.x0, g.y0) == (40, 30, 100.0, 260800.0, 774300.0)
    # every point reproduced exactly at its node (no interpolation)
    np.testing.assert_array_equal(g.sample(df.X.to_numpy()[1:], df.Y.to_numpy()[1:]), df.Z.to_numpy()[1:])
    assert np.isnan(g.values).sum() == 51  # 50 dropped nodes + 1 NaN value
    assert g.meta.field_kind == FieldKind.ANOMALY and g.meta.crs == "EPSG:32632"


def test_lattice_operation_refuses_scattered_points():
    rng = np.random.default_rng(2)
    df = pd.DataFrame({"x": rng.uniform(0, 1000, 300), "y": rng.uniform(0, 1000, 300), "f": rng.normal(size=300)})
    ds = SurveyDataset(df, ColumnRoles(x="x", y="y", field="f"), DatasetMeta(name="s", xy_unit="metre"))
    with pytest.raises(PreconditionError, match="not on a regular lattice"):
        run_operation("gridding.from_lattice", {"survey": ds}, {})


def test_import_report_notes_gridded_product(tmp_path):
    p = tmp_path / "g.csv"
    lattice_points().to_csv(p, index=False)
    ds, rep = read_table(ImportSpec(path=str(p), roles={"x": "X", "y": "Y", "field": "Z"}, crs="EPSG:32632",
                                    field_kind="anomaly"))
    assert any("looks like a GRID" in n for n in rep.notes)
    res = run_operation("gridding.grid", {"survey": ds}, {"cell_size": 100.0, "method": "linear"})
    assert any("already lie on a regular" in w for w in res.warnings)


def test_survey_map_is_thinned_for_display_only():
    from matplotlib.figure import Figure

    from magsurvey.viz.maps import plot_survey

    n = 400_000
    df = pd.DataFrame({"x": np.arange(n) % 1000 * 1.0, "y": np.arange(n) // 1000 * 1.0, "f": np.arange(n) * 1.0})
    ds = SurveyDataset(df, ColumnRoles(x="x", y="y", field="f"), DatasetMeta(name="big", xy_unit="metre"))
    ax = Figure().add_subplot(111)
    m = plot_survey(ax, ds)
    assert len(m.get_offsets()) == 133_334  # 1 in 3
    assert "1 in 3 of 400,000" in ax.get_title()
    # the colour scale uses ALL values (full range, like published equalised maps), not just the displayed ones
    assert m.norm.vmin == pytest.approx(df.f.min()) and m.norm.vmax == pytest.approx(df.f.max(), rel=1e-6)


def test_declaration_conflicts_are_reported(tmp_path):
    p = tmp_path / "g.csv"
    lattice_points().to_csv(p, index=False)  # values near 0 nT
    _, rep = read_table(ImportSpec(path=str(p), roles={"x": "X", "y": "Y", "field": "Z"}, field_kind="total_field"))
    assert rep.declaration_conflicts and "ABSOLUTE" in rep.declaration_conflicts[0]
    _, rep = read_table(ImportSpec(path=str(p), roles={"x": "X", "y": "Y", "field": "Z"}, field_kind="anomaly"))
    assert rep.declaration_conflicts == []
    df = lattice_points()
    df["Z"] += 33000.0  # absolute readings declared as anomaly
    df.to_csv(p, index=False)
    _, rep = read_table(ImportSpec(path=str(p), roles={"x": "X", "y": "Y", "field": "Z"}, field_kind="anomaly"))
    assert rep.declaration_conflicts and "absolute readings" in rep.declaration_conflicts[0]


def test_declare_metadata_warns_on_implausible_kind():
    df = lattice_points()
    ds = SurveyDataset(df, ColumnRoles(x="X", y="Y", field="Z"), DatasetMeta(name="g", xy_unit="metre"))
    res = run_operation("io.declare_metadata", {"dataset": ds}, {"field_kind": "total_field", "crs": "EPSG:32632"})
    assert any("ABSOLUTE" in w for w in res.warnings)
    assert res.output.meta.crs == "EPSG:32632" and res.output.meta.xy_unit == "metre"


def test_graticule_matches_published_frame():
    """Sheets 266-267 lattice corners in UTM 32N are exactly 6-7 E, 7-7.5 N: the
    graticule must place 6.2 E ... and 7.1 N ... lines inside the map."""
    from matplotlib.figure import Figure

    from magsurvey.viz.maps import add_graticule

    ax = Figure().add_subplot(111)
    ax.set_xlim(168500, 279200)
    ax.set_ylim(774300, 830100)
    assert add_graticule(ax, "EPSG:32632")
    labels = {t.get_text() for t in ax.texts}
    assert {"6.2°E", "6.4°E", "6.6°E", "6.8°E", "7.2°N", "7.3°N", "7.4°N"} <= labels
    assert not add_graticule(Figure().add_subplot(111), None)  # undeclared CRS: nothing drawn
