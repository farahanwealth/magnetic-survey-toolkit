"""Reports and command-line interface."""

import json

import pytest

from magsurvey.cli import main
from magsurvey.io import ImportSpec
from magsurvey.project import Project
from magsurvey.references import REFERENCES, register_markdown
from magsurvey.reporting import render_html, write_pdf_report


@pytest.fixture
def small_project(tmp_path, example_dir):
    p = Project.create(tmp_path / "p", "Report test", survey={"survey_type": "airborne (synthetic)",
                                                             "line_spacing_m": 200.0, "legacy_key": "kept"})
    imp = p.import_table(ImportSpec(path=str(example_dir / "airborne_lines.xyz"),
                                    roles={"x": "X", "y": "Y", "field": "MAG"}, crs="EPSG:32633",
                                    field_kind="anomaly"))
    g = p.run("gridding.grid", {"survey": imp.output.id}, {"cell_size": 100.0, "blank_distance": 300.0})
    p.run("transforms.reduce_to_pole", {"grid": g.output.id}, {"inclination": 63, "declination": 4})
    p.notes = "Possible NW-trending dyke (hypothesis)."
    return p


def test_html_report_contents(small_project):
    h = render_html(small_project)
    for needle in ("Report test", "Processing steps", "Reduction to the pole", "SHA-256", "data:image/png;base64",
                   "Possible NW-trending dyke", "non-unique", "Baranov"):
        assert needle in h, needle
    assert "interpreter's own text" in h
    # survey details under readable labels; unknown keys from older projects are kept
    assert "<th>Survey type</th><td>airborne (synthetic)</td>" in h and "<th>Line spacing (m)</th><td>200</td>" in h
    assert "<th>legacy key</th><td>kept</td>" in h


def test_pdf_text_is_readable(small_project, monkeypatch):
    """The PDF's text pages: numbered sections, labelled survey details, parameters
    written as 'name = value', not JSON."""
    import magsurvey.reporting.report as R

    pages = []
    monkeypatch.setattr(R, "_text_pages", lambda lines, title: pages.append(lines) or [])
    R.write_pdf_report(small_project, small_project.root / "reports" / "t.pdf")
    text = "\n".join(pages[0])
    for n in range(1, 9):
        assert f"\n{n}. " in "\n" + text, f"section {n} missing"
    assert "Line spacing (m): 200" in text and "cell_size = 100" in text
    assert '{"' not in text  # no JSON


def test_pdf_report(small_project, tmp_path):
    p = write_pdf_report(small_project, tmp_path / "r.pdf")
    assert p.read_bytes()[:4] == b"%PDF" and p.stat().st_size > 20000


def test_every_cited_reference_exists():
    from magsurvey.core.operations import list_operations

    for spec in list_operations():
        for r in spec.references:
            assert r in REFERENCES, f"{spec.name} cites unknown reference {r}"
    assert "| Beggan2026 |" in register_markdown()


def test_cli_workflow(tmp_path, example_dir, capsys):
    proj = str(tmp_path / "cli")
    assert main(["new", proj, "--name", "CLI"]) == 0
    assert main(["import", proj, str(example_dir / "airborne_lines.xyz"), "--roles", "x=X,y=Y,field=MAG",
                 "--crs", "EPSG:32633", "--kind", "anomaly", "--name", "air"]) == 0
    assert main(["run", proj, "gridding.grid", "--input", "survey=air", "--param", "cell_size=100"]) == 0
    assert main(["list", proj]) == 0
    out = capsys.readouterr().out
    assert "gridding.grid" in out and "air | grid minimum_curvature" in out
    assert main(["recipe", proj, str(tmp_path / "r.json")]) == 0
    rec = json.loads((tmp_path / "r.json").read_text())
    assert len(rec["steps"]) == 2
    assert main(["replay", str(tmp_path / "r.json"), str(tmp_path / "re"), "--raw",
                 f"raw/airborne_lines.xyz={example_dir / 'airborne_lines.xyz'}"]) == 0
    assert "bit-identical" in capsys.readouterr().out
    # scientific guardrail surfaces as a clean error, not a traceback
    assert main(["run", proj, "corrections.igrf_removal", "--input", "survey=air"]) == 2


def test_selftest_command_checks_an_installation(capsys):
    from magsurvey.cli import main

    assert main(["selftest", "--no-gui"]) == 0
    out = capsys.readouterr().out
    assert "9 of 9 checks passed." in out and "FAIL" not in out
