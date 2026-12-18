"""Projects: raw-data preservation, history, lineage and reproducible replay."""

import json

import numpy as np
import pytest

from magsurvey.io import ImportSpec
from magsurvey.io.tabular import sha256_file
from magsurvey.project import Project, ProjectError


def airborne_spec(example_dir):
    return ImportSpec(path=str(example_dir / "airborne_lines.xyz"),
                      roles={"x": "X", "y": "Y", "field": "MAG", "elevation": "Z"},
                      crs="EPSG:32633", field_kind="anomaly")


def test_create_open_and_refuse_overwrite(tmp_path):
    Project.create(tmp_path / "p", "Test", description="d")
    assert (tmp_path / "p" / "project.json").exists()
    with pytest.raises(ProjectError):
        Project.create(tmp_path / "p", "again")
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "x.txt").write_text("x")
    with pytest.raises(ProjectError):
        Project.create(tmp_path / "full", "x")
    q = Project.open(tmp_path / "p")
    assert q.name == "Test"


def test_raw_file_preserved_and_processing_never_modifies_it(tmp_path, example_dir):
    src = example_dir / "airborne_lines.xyz"
    h0 = sha256_file(src)
    p = Project.create(tmp_path / "p", "air")
    imp = p.import_table(airborne_spec(example_dir))
    raw_rel = next(iter(p._data["raw_files"]))
    assert sha256_file(tmp_path / "p" / raw_rel) == h0
    g = p.run("gridding.grid", {"survey": imp.output.id}, {"cell_size": 50.0, "blank_distance": 250.0})
    p.run("transforms.vertical_derivative", {"grid": g.output.id}, {})
    assert p.verify_raw_files() == {raw_rel: True}
    assert sha256_file(src) == h0
    # the imported dataset on disk is unchanged too
    assert p.get(imp.output.id).content_hash() == p.dataset_entries()[imp.output.id]["content_hash"]


def test_history_and_lineage(tmp_path, example_dir):
    p = Project.create(tmp_path / "p", "air")
    imp = p.import_table(airborne_spec(example_dir))
    lev = p.run("corrections.tie_line_levelling", {"survey": imp.output.id}, {})
    g = p.run("gridding.grid", {"survey": lev.output.id}, {"cell_size": 50.0, "blank_distance": 250.0})
    p2 = Project.open(tmp_path / "p")
    ops = [s.operation for s in p2.lineage(g.output.id)]
    assert ops == ["io.import_table", "corrections.tie_line_levelling", "gridding.grid"]
    step = p2.history[1]
    # every parameter is recorded, defaults included, so a later change of a
    # default cannot change how a saved project replays
    assert step.parameters["method"] == "network_robust"
    assert set(step.parameters) == {"method", "tie_source", "tie_values", "direction_tolerance"}
    assert "tables" in p2._data["history"][1]
    assert (tmp_path / "p" / p2._data["history"][1]["tables"]["crossovers"]).exists()
    g2 = p2.get(g.output.id)
    np.testing.assert_array_equal(np.isnan(g2.values), np.isnan(g.output.values))


def test_recipe_replay_is_bit_identical(tmp_path, example_dir):
    p = Project.create(tmp_path / "p", "air")
    imp = p.import_table(airborne_spec(example_dir))
    lev = p.run("corrections.tie_line_levelling", {"survey": imp.output.id}, {"method": "network_least_squares"})
    g = p.run("gridding.grid", {"survey": lev.output.id}, {"cell_size": 50.0, "blank_distance": 250.0})
    rtp = p.run("transforms.reduce_to_pole", {"grid": g.output.id}, {"inclination": 63, "declination": 4})
    recipe_path = p.save_recipe(tmp_path / "recipe.json", [rtp.output.id])
    recipe = json.loads(recipe_path.read_text())
    assert [s["operation"] for s in recipe["steps"]] == [
        "io.import_table", "corrections.tie_line_levelling", "gridding.grid", "transforms.reduce_to_pole"]
    q = Project.create(tmp_path / "q", "replay")
    out = q.replay(recipe_path, raw_file_map={"raw/airborne_lines.xyz": str(example_dir / "airborne_lines.xyz")})
    assert out["all_identical"], out["checks"]
    assert len(out["id_map"]) == 4


def test_remove_dataset_protection(tmp_path, example_dir):
    p = Project.create(tmp_path / "p", "air")
    imp = p.import_table(airborne_spec(example_dir))
    g = p.run("gridding.grid", {"survey": imp.output.id}, {"cell_size": 100.0})
    with pytest.raises(ProjectError):
        p.remove_dataset(imp.output.id)  # raw import protected
    vd = p.run("transforms.vertical_derivative", {"grid": g.output.id}, {})
    with pytest.raises(ProjectError):
        p.remove_dataset(g.output.id)  # has a child
    p.remove_dataset(vd.output.id)
    assert vd.output.id not in p.dataset_entries()
    assert len(p.history) == 3  # history keeps the record


def test_dataset_cache_is_bounded_and_dropped_datasets_reload(tmp_path):
    """Large surveys: datasets loaded from disk are not all kept in memory."""
    import pandas as pd

    from magsurvey.io.tabular import dataframe_to_dataset

    p = Project.create(tmp_path / "p", "cache")
    n = 20_000
    ids = []
    for k in range(4):
        df = pd.DataFrame({"x": np.arange(n, dtype=float), "y": np.zeros(n), "f": np.full(n, float(k))})
        ids.append(p.add_external(dataframe_to_dataset(df, {"x": "x", "y": "y", "field": "f"}, name=f"d{k}",
                                                       field_kind="anomaly")))
    one = int(p.get(ids[0]).data.memory_usage(index=False).sum())
    p.cache_bytes = int(2.5 * one)  # room for two of them
    p.get(ids[1])
    assert len(p._cache) <= 2
    assert sum(int(d.data.memory_usage(index=False).sum()) for d in p._cache.values()) <= p.cache_bytes
    again = p.get(ids[0])  # read again from disk if it was dropped: same content
    assert float(again.data["f"].iloc[0]) == 0.0 and again.content_hash() == p._data["datasets"][ids[0]]["content_hash"]
    p.cache_bytes = 1  # even with no room, the dataset just used stays
    assert p.get(ids[3]) is p._cache[ids[3]] and len(p._cache) == 1
