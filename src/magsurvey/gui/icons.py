"""Icons drawn from small inline SVGs (24 × 24 grid, 1.8 px strokes), coloured
from the current theme, and the brand mark: a bar magnet with its dipole field
lines r = L·sin²θ, drawn analytically."""

from __future__ import annotations

import math

from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer

_S = 'fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"'

PATHS: dict[str, str] = {
    "import": '<path d="M12 3.5v11"/><path d="M7.5 10l4.5 4.5 4.5-4.5"/><path d="M4.5 16.5v3h15v-3"/>',
    "qc": '<path d="M3 12h4l2.5-6 5 12 2.5-6H21"/>',
    "correct": '<path d="M3 9c2-3 4-3 6 0s4 3 6 0 4-3 6 0"/><path d="M3 16.5h18"/>',
    "grid": '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M4 9.3h16M4 14.7h16M9.3 4v16M14.7 4v16"/>',
    "enhance": '<path d="M12 3.5l1.9 5.1 5.1 1.9-5.1 1.9L12 17.5l-1.9-5.1L5 10.5l5.1-1.9z"/><path d="M18.5 16v4M16.5 18h4"/>',
    "interpret": '<circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2.4"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3"/>',
    "model": '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M4 7.5l8 4.5 8-4.5M12 12v9"/>',
    "section": '<path d="M3 9h18"/><path d="M8 13l7-1 2.5 6.5-6 1z"/><path d="M3 5.5c3 0 4-2.5 6.5-2.5S13 7 21 5"/>',
    "report": '<path d="M7 3h7l5 5v13H7z"/><path d="M14 3v5h5"/><path d="M9.5 13h7M9.5 16.5h7"/>',
    "search": '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/>',
    "moon": '<path d="M19.5 14.5A7.8 7.8 0 0 1 9.5 4.5a7.8 7.8 0 1 0 10 10z"/>',
    "home": '<path d="M4 11l8-7 8 7"/><path d="M6.5 9.5V20h11V9.5"/>',
    "pan": '<path d="M12 3v18M3 12h18"/><path d="M9 6l3-3 3 3M9 18l3 3 3-3M6 9l-3 3 3 3M18 9l3 3-3 3"/>',
    "zoom": '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5M8.3 11h5.4M11 8.3v5.4"/>',
    "profile": '<path d="M5 18.5L19 5.5"/><circle cx="4.5" cy="19" r="1.8"/><circle cx="19.5" cy="5" r="1.8"/>',
    "save": '<path d="M12 4v11M7.5 10.5L12 15l4.5-4.5"/><path d="M5 19.5h14"/>',
    "crop": '<path d="M7 2.5V17h14.5"/><path d="M2.5 7H17v14.5"/>',
    "compare": '<rect x="3.5" y="5" width="17" height="14" rx="2"/><path d="M12 3v18"/>',
    "layers": '<path d="M12 4l9 5-9 5-9-5z"/><path d="M3 14l9 5 9-5"/>',
    "play": '<path d="M8 5.5l10.5 6.5L8 18.5z" fill="{c}"/>',
    "back": '<path d="M15 5l-7 7 7 7"/>',
    "chevron-down": '<path d="M6 9l6 6 6-6"/>',
    "chevron-right": '<path d="M9 6l6 6-6 6"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5.5M12 7.6v.4"/>',
    "warn": '<path d="M12 3.8L21 19.5H3z"/><path d="M12 10v4.2M12 17v.4"/>',
    "error": '<circle cx="12" cy="12" r="9"/><path d="M9 9l6 6M15 9l-6 6"/>',
    "ok": '<circle cx="12" cy="12" r="9"/><path d="M8 12.5l2.8 2.8L16.3 9.8"/>',
    "check": '<path d="M5 12.5l4.2 4.2L19 7"/>',
    "folder": '<path d="M3.5 7a2 2 0 0 1 2-2h4l2 2.5h7a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "flask": '<path d="M9 3h6M10 3v6L4.6 18.4A1.7 1.7 0 0 0 6 21h12a1.7 1.7 0 0 0 1.4-2.6L14 9V3"/><path d="M7.4 14.5h9.2"/>',
    "book": '<path d="M5 4.5A1.5 1.5 0 0 1 6.5 3H19v14H6.5A1.5 1.5 0 0 0 5 18.5z"/><path d="M5 18.5A1.5 1.5 0 0 0 6.5 20H19"/>',
    "history": '<path d="M3.5 12a8.5 8.5 0 1 0 2.6-6.1"/><path d="M3.5 4.5v3.8h3.8"/><path d="M12 7.5V12l3 2"/>',
    "table": '<rect x="3.5" y="5" width="17" height="14" rx="1.5"/><path d="M3.5 10h17M3.5 14.5h17M9 5v14"/>',
    "map": '<path d="M3 6.5l6-2.5 6 2.5 6-2.5v13.5l-6 2.5-6-2.5-6 2.5z"/><path d="M9 4v13.5M15 6.5V20"/>',
    "chart": '<path d="M3 16.5l5-6 4 3 5-8 4 5"/><path d="M3 20.5h18"/>',
    "close": '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
    "external": '<path d="M14 4h6v6"/><path d="M20 4l-8.5 8.5"/><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
    "trash": '<path d="M4.5 7h15M9.5 7V4.5h5V7M6.5 7l1 13h9l1-13"/>',
    "points": ('<circle cx="5" cy="7" r="1.6" fill="{c}"/><circle cx="12" cy="7" r="1.6" fill="{c}"/>'
               '<circle cx="19" cy="7" r="1.6" fill="{c}"/><circle cx="5" cy="12" r="1.6" fill="{c}"/>'
               '<circle cx="12" cy="12" r="1.6" fill="{c}"/><circle cx="19" cy="12" r="1.6" fill="{c}"/>'
               '<circle cx="5" cy="17" r="1.6" fill="{c}"/><circle cx="12" cy="17" r="1.6" fill="{c}"/>'
               '<circle cx="19" cy="17" r="1.6" fill="{c}"/>'),
    "activity": '<path d="M4 6.5h16M4 12h10M4 17.5h13"/>',
    "keyboard": '<rect x="3" y="6" width="18" height="12" rx="2"/><path d="M7 10h.01M10.5 10h.01M14 10h.01M17.5 10h.01M8 14h8"/>',
    "reset": '<path d="M4 12a8 8 0 1 0 2.4-5.7"/><path d="M4 4.5v4h4"/>',
    "sliders": '<path d="M4 7h10M18 7h2M4 17h4M12 17h8"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>',
    "relief": '<path d="M3 18l5.5-8 3.5 5 2.5-3.5L21 18z"/><path d="M3 21h18"/>',
}


def svg(name: str, color: str) -> str:
    body = PATHS[name].replace("{c}", color)
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" {_S.format(c=color)}>{body}</svg>'


_cache: dict[tuple, QIcon] = {}


def pixmap(name: str, color: str, size: int = 18, ratio: float = 2.0) -> QPixmap:
    px = QPixmap(int(size * ratio), int(size * ratio))
    px.fill(Qt.transparent)
    r = QSvgRenderer(QByteArray(svg(name, color).encode()))
    p = QPainter(px)
    p.setRenderHint(QPainter.Antialiasing)
    r.render(p)
    p.end()
    px.setDevicePixelRatio(ratio)
    return px


def icon(name: str, color: str, size: int = 18, disabled: str | None = None) -> QIcon:
    key = (name, color, size, disabled)
    ic = _cache.get(key)
    if ic is None:
        ic = QIcon()
        ic.addPixmap(pixmap(name, color, size), QIcon.Normal)
        if disabled:
            ic.addPixmap(pixmap(name, disabled, size), QIcon.Disabled)
        _cache[key] = ic
    return ic


def themed(name: str, size: int = 18, role: str = "muted") -> QIcon:
    from magsurvey.gui.theme import current

    t = current()
    col = {"muted": t.text_muted, "text": t.text, "accent": t.accent, "on_accent": t.accent_text,
           "warn": t.warn, "danger": t.danger, "ok": t.ok, "faint": t.text_faint}[role]
    return icon(name, col, size, disabled=t.text_faint)


def dot_icon(color: str, size: int = 12) -> QIcon:
    """A small filled circle, e.g. to show a field kind in a combo box."""
    px = QPixmap(size * 2, size * 2)
    px.fill(Qt.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QRectF(size * 0.5, size * 0.5, size, size))
    p.end()
    px.setDevicePixelRatio(2.0)
    return QIcon(px)


# ---------------------------------------------------------------------------- brand mark
#: Half-length of the bar magnet in units of the outermost field line's L.
BAR_HALF = 0.25
LINE_L = (0.42, 0.66, 0.88, 1.05)


def _field_line(L: float, start: float = BAR_HALF, n: int = 64) -> list[tuple[float, float]]:
    """Upper half of a dipole field line r = L sin²θ (θ from the dipole axis, along x),
    starting and ending where it leaves the bar magnet's ends (r = ``start``)."""
    th0 = math.asin(math.sqrt(min(1.0, start / L)))
    pts = []
    for k in range(n + 1):
        th = th0 + (math.pi - 2 * th0) * k / n
        r = L * math.sin(th) ** 2
        pts.append((r * math.cos(th), r * math.sin(th)))
    return pts


def paint_brand(p: QPainter, rect: QRectF, accent: str, ink: str, lines: str | None = None,
                n_lines: int = 4, width: float = 1.6, badge: bool = False) -> None:
    """Bar magnet (N half in the accent colour) with its dipole field lines.

    The whole figure is scaled to fit ``rect``; with ``badge`` the magnet spans
    about half the width and the outer field lines are clipped by ``rect`` (icons)."""
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    cx, cy = rect.center().x(), rect.center().y()
    if badge:
        p.setClipRect(rect)
        scale = 0.56 * rect.width() / (2 * BAR_HALF)
    else:
        L_max = LINE_L[min(n_lines, len(LINE_L)) - 1]
        half_w = max(BAR_HALF, 0.385 * L_max) * 1.05
        scale = min(rect.width() / (2 * half_w), rect.height() / (2 * L_max * 1.03))
    col = QColor(lines or accent)
    for i, L in enumerate(LINE_L[:n_lines]):
        c = QColor(col)
        c.setAlphaF(0.95 - 0.17 * i)
        p.setPen(QPen(c, width, Qt.SolidLine, Qt.RoundCap))
        for sgn in (1, -1):
            path = QPainterPath()
            for k, (x, y) in enumerate(_field_line(L)):
                pt = QPointF(cx + x * scale, cy - sgn * y * scale)
                path.moveTo(pt) if k == 0 else path.lineTo(pt)
            p.drawPath(path)
    bw, bh = 2 * BAR_HALF * scale, 0.17 * scale
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(accent))
    p.drawRoundedRect(QRectF(cx, cy - bh / 2, bw / 2, bh), bh * 0.25, bh * 0.25)
    p.setBrush(QColor(ink))
    p.drawRoundedRect(QRectF(cx - bw / 2, cy - bh / 2, bw / 2, bh), bh * 0.25, bh * 0.25)
    p.restore()


def brand_pixmap(size: int, accent: str, ink: str, background: str | None = None, ratio: float = 2.0) -> QPixmap:
    px = QPixmap(int(size * ratio), int(size * ratio))
    px.fill(Qt.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.Antialiasing)
    s = size * ratio
    if background:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(background))
        p.drawRoundedRect(QRectF(0, 0, s, s), s * 0.24, s * 0.24)
    inner = QRectF(s * 0.06, s * 0.06, s * 0.88, s * 0.88)
    paint_brand(p, inner, accent, ink, n_lines=3, width=max(1.0, s / 22), badge=True)
    p.end()
    px.setDevicePixelRatio(ratio)
    return px


def app_icon() -> QIcon:
    ic = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(brand_pixmap(s, "#38BFC4", "#E4E9EE", background="#0E1318", ratio=1.0))
    return ic
