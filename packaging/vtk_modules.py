"""List the VTK modules the 3D view loads, to refresh VTK_USED in magsurvey.spec
after upgrading VTK or PyVista. Needs a screen and OpenGL 3.2:

    python packaging/vtk_modules.py
"""

import os
import sys
import tempfile
import time
from pathlib import Path


def main() -> None:
    os.environ["MAGSURVEY_SETTINGS"] = str(Path(tempfile.mkdtemp()) / "settings.ini")
    from magsurvey.gui.app import create_app
    from magsurvey.gui.main_window import MainWindow
    from magsurvey.gui.widgets.view3d import RELIEF, SCENE
    from magsurvey.modelling.examples import make_example_project
    from magsurvey.project import Project

    app = create_app()

    def pump(s=0.3):
        end = time.time() + s
        while time.time() < end:
            app.processEvents()
            time.sleep(0.01)

    pdir = Path(tempfile.mkdtemp()) / "p"
    p = make_example_project(pdir)
    ids = {e["name"]: i for i, e in p.dataset_entries().items()}
    dc = p.run("corrections.diurnal", {"survey": ids["ground raw"], "base": ids["base station"]}, {}).output
    an = p.run("corrections.igrf_removal", {"survey": dc.id}, {"height_reference": "mean_sea_level"}).output
    g = p.run("gridding.grid", {"survey": an.id}, {"cell_size": 2.5, "blank_distance": 15.0}).output
    for si in (3.0, 1.0):
        p.run("interpretation.euler", {"grid": g.id}, {"structural_index": si, "window": 12, "observation_height": 2.0})
    vol = p.run("modelling.invert_susceptibility", {"grid": g.id}, dict(
        field_intensity=48735.0, field_inclination=63.7, field_declination=5.0, height=2.0, cell_size=20.0,
        noise=5.0, depth=80.0)).output
    w = MainWindow()
    w.resize(1200, 800)
    w.set_project(Project.open(pdir))
    w.show()
    pump(0.6)
    v = w.view3d
    for did, mode, contours in ((g.id, RELIEF, True), (g.id, SCENE, False), (an.id, None, False), (vol.id, None, False)):
        w.tree.setCurrentItem(w.datasets.items[did])
        pump(0.3)
        w.show_tab(5)
        pump(0.6)
        if v.engine != "gpu":
            sys.exit(f"The GPU 3D view is not available here: {getattr(v, '_simple_reason', '')}")
        if mode:
            v.mode.setCurrentText(mode)
            pump(0.5)
        if contours:
            v.contours.setChecked(True)
            pump(0.5)
        for preset in ("top", "south", "west", "oblique"):
            v.set_camera(preset)
        rw = v.gpu.render_window.GetSize()
        for fx in (0.3, 0.42, 0.5, 0.6):
            v.gpu.iren.interactor.SetEventPosition(int(rw[0] * fx), rw[1] // 2)
            v._last_pick = 0
            v._on_mouse_move()
        v.export(str(Path(tempfile.mkdtemp()) / "view.png"))
    w.close()
    pump(0.3)
    print(sorted(m.split(".", 1)[1] for m in sys.modules if m.startswith("vtkmodules.vtk")))


if __name__ == "__main__":
    main()
