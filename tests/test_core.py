"""Data model, parameters, units and the operation runner."""

import numpy as np
import pandas as pd
import pytest

from magsurvey.core.dataset import ColumnRoles, DatasetMeta, FieldKind, GridDataset, Provenance, SurveyDataset
from magsurvey.core.errors import ParameterError, PreconditionError
from magsurvey.core.operations import Param, list_operations, run_operation
from magsurvey.core.units import field_unit_factor, to_nanotesla


def make_grid(values=None, **meta):
    v = np.arange(12.0).reshape(3, 4) if values is None else values
    return GridDataset(v, 0.0, 0.0, 1.0, 1.0, DatasetMeta(name="g", **meta))


def test_grid_is_immutable_and_copied():
    src = np.zeros((3, 3))
    g = make_grid(src)
    src[0, 0] = 99
    assert g.values[0, 0] == 0  # copied
    with pytest.raises(ValueError):
        g.values[0, 0] = 1  # read-only


def test_grid_geometry_and_sampling():
    g = make_grid()
    assert g.nx == 4 and g.ny == 3
    assert g.extent == (0.0, 3.0, 0.0, 2.0)
    # bilinear: values = 4*i + j  -> exact for a plane
    assert g.sample([1.5], [0.5])[0] == pytest.approx(4 * 0.5 + 1.5)
    assert np.isnan(g.sample([10.0], [0.0])[0])


def test_sampling_at_node_next_to_gap():
    v = np.arange(12.0).reshape(3, 4)
    v[1, 2] = np.nan
    g = make_grid(v)
    assert g.sample([1.0], [1.0])[0] == 5.0  # exact node beside the gap is still valid
    assert np.isnan(g.sample([1.5], [1.0])[0])  # but interpolating towards the gap is not


def test_derive_creates_new_id_and_provenance():
    g = make_grid()
    prov = Provenance(operation="test.op", parameters={"a": 1}, parents=(g.id,))
    c = g.derive(g.values * 2, name="child", provenance=prov, field_kind=FieldKind.DERIVED)
    assert c.id != g.id
    assert c.meta.provenance.parents == (g.id,)
    assert c.meta.field_kind == FieldKind.DERIVED
    assert g.meta.field_kind == FieldKind.UNKNOWN  # parent unchanged


def test_survey_dataset_role_validation():
    df = pd.DataFrame({"a": [1.0], "b": [2.0]})
    with pytest.raises(ParameterError):
        SurveyDataset(df, ColumnRoles(x="missing"), DatasetMeta(name="s"))
    ds = SurveyDataset(df, ColumnRoles(x="a", y="b"), DatasetMeta(name="s"))
    with pytest.raises(Exception):
        ds.column("field")


def test_meta_roundtrip():
    m = DatasetMeta(name="x", field_kind=FieldKind.ANOMALY, corrections=("diurnal",), crs="EPSG:32631",
                    provenance=Provenance(operation="op", parameters={"v": np.float64(1.5)}))
    m2 = DatasetMeta.from_dict(m.to_dict())
    assert m2.field_kind == FieldKind.ANOMALY and m2.corrections == ("diurnal",)
    assert m2.provenance.parameters == {"v": 1.5}


@pytest.mark.parametrize("unit,factor", [("nT", 1), ("gamma", 1), ("uT", 1e3), ("µT", 1e3), ("T", 1e9), ("G", 1e5)])
def test_units(unit, factor):
    assert field_unit_factor(unit) == factor
    assert to_nanotesla([2.0], unit)[0] == 2.0 * factor


def test_unknown_unit_rejected():
    with pytest.raises(ParameterError):
        field_unit_factor("furlongs")


def test_param_validation():
    p = Param("h", "float", 1.0, minimum=0.0)
    assert p.validate("2.5") == 2.5
    with pytest.raises(ParameterError):
        p.validate(-1)
    with pytest.raises(ParameterError):
        Param("c", "choice", "a", choices=("a", "b")).validate("z")
    assert Param("o", "float", None, allow_none=True).validate(None) is None
    with pytest.raises(ParameterError):
        Param("r", "float", None).validate(None)


def test_registry_populated_and_documented():
    specs = list_operations()
    assert len(specs) >= 40
    for s in specs:
        assert s.description, f"{s.name} lacks a description"
        assert s.title


def test_runner_records_provenance_and_rejects_unknown_params(sphere_model, field_i60):
    from magsurvey.modelling import synthetic_grid

    src, geo = sphere_model
    g = synthetic_grid(src, field_i60, **geo)
    res = run_operation("transforms.upward_continuation", {"grid": g}, {"height": 50.0})
    out = res.output
    assert out.meta.provenance.operation == "transforms.upward_continuation"
    assert out.meta.provenance.parents == (g.id,)
    assert out.meta.provenance.parameters["height"] == 50.0
    assert res.step.outputs == [out.id]
    with pytest.raises(ParameterError):
        run_operation("transforms.upward_continuation", {"grid": g}, {"heigth": 50.0})
    survey = SurveyDataset(pd.DataFrame({"x": [0.0]}), ColumnRoles(x="x"), DatasetMeta(name="s"))
    with pytest.raises(PreconditionError):
        run_operation("transforms.upward_continuation", {"grid": survey}, {"height": 50.0})
