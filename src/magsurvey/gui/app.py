"""GUI entry point: ``magsurvey-gui [project]`` or ``python -m magsurvey.gui.app``."""

from __future__ import annotations

import sys


def create_app(argv: list[str] | None = None):
    """The QApplication with the toolkit's style (theme, fonts, icon) applied."""
    import matplotlib

    matplotlib.use("QtAgg")
    from PySide6.QtWidgets import QApplication

    from magsurvey.gui import theme as th
    from magsurvey.gui.icons import app_icon

    app = QApplication.instance() or QApplication(list(argv or sys.argv[:1]))
    app.setApplicationName("Magnetic Survey Toolkit")
    app.setOrganizationName(th.SETTINGS_ORG)
    app.setStyle("Fusion")
    app.setWindowIcon(app_icon())
    th.apply(app, th.current())
    return app


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    app = create_app()
    from magsurvey.gui.main_window import MainWindow

    win = MainWindow()
    if argv:
        win.open_project(argv[0])
    win.show()
    return app.exec()


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
