"""Small GUI helpers."""

from __future__ import annotations

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QWidget


def fit_to_screen(widget: QWidget, width: int, height: int, fraction: float = 0.92) -> None:
    """Resize ``widget`` to (width, height) logical pixels, but never larger than
    ``fraction`` of the screen's available area (which excludes the taskbar).

    Windows display scaling (125–175 %) multiplies logical sizes, so a dialog that
    fits at 100 % can extend past the bottom of a 1080-pixel screen and hide its
    buttons behind the taskbar.
    """
    screen = widget.screen() or QGuiApplication.primaryScreen()
    if screen is None:
        widget.resize(width, height)
        return
    avail = screen.availableGeometry()
    w = min(width, int(avail.width() * fraction))
    h = min(height, int(avail.height() * fraction))
    widget.resize(w, h)
    # centre on the available area
    widget.move(avail.x() + (avail.width() - w) // 2, avail.y() + (avail.height() - h) // 2)
