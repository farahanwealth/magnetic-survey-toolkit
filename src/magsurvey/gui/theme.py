"""Design system of the desktop interface: colour tokens, typography, the Qt
style sheet, and matching matplotlib styling.

Two themes share one structure: **Paper** (light, the default; warm neutral
surfaces suit long sessions and printed-map colours) and **Night** (dark). The
accent is a deep magnetite teal. Each *field kind* has its own colour, used
consistently for chips in the dataset list, the passport strip and the import
dialog, so the state of the data is visible at a glance.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QObject, QSettings, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QPalette

SETTINGS_ORG = "magsurvey"
SETTINGS_APP = "Magnetic Survey Toolkit"


def settings() -> QSettings:
    """User preferences (theme, recent projects, panel sizes).

    Stored in the platform's usual place (the registry on Windows). If the
    environment variable ``MAGSURVEY_SETTINGS`` names a file, an INI file is used
    instead: tests, screenshots and portable installations never touch the
    user's real preferences."""
    import os

    path = os.environ.get("MAGSURVEY_SETTINGS")
    if path:
        return QSettings(path, QSettings.IniFormat)
    return QSettings(SETTINGS_ORG, SETTINGS_APP)


#: Short labels of the field kinds, used on chips.
KIND_LABELS = {
    "total_field": "Total field",
    "anomaly": "Anomaly",
    "residual": "Residual",
    "model": "Model",
    "regional": "Regional",
    "derived": "Derived",
    "unknown": "Unknown",
}


@dataclass(frozen=True)
class Theme:
    name: str
    bg: str
    surface: str
    surface_alt: str
    sunken: str
    border: str
    border_strong: str
    text: str
    text_muted: str
    text_faint: str
    accent: str
    accent_hover: str
    accent_pressed: str
    accent_text: str
    accent_soft: str
    ok: str
    ok_soft: str
    warn: str
    warn_soft: str
    danger: str
    danger_soft: str
    selection_text: str
    kind_fg: dict = field(default_factory=dict)
    kind_bg: dict = field(default_factory=dict)

    @property
    def dark(self) -> bool:
        return self.name == "dark"

    def kind_colors(self, kind: str) -> tuple[str, str]:
        return self.kind_fg.get(kind, self.text_muted), self.kind_bg.get(kind, self.surface_alt)


LIGHT = Theme(
    name="light",
    bg="#F3F2EE", surface="#FFFFFF", surface_alt="#F7F6F2", sunken="#ECEAE4",
    border="#E0DDD5", border_strong="#C9C5BB",
    text="#1B232C", text_muted="#5A6573", text_faint="#8A939E",
    accent="#0B7A83", accent_hover="#09676F", accent_pressed="#07555C", accent_text="#FFFFFF",
    accent_soft="#DDEFEF",
    ok="#1A7F4B", ok_soft="#DFF3E7", warn="#A85A00", warn_soft="#FCEBD3", danger="#B3261E", danger_soft="#FBE3E1",
    selection_text="#0B3D42",
    kind_fg={"total_field": "#9A3412", "anomaly": "#0F6E66", "residual": "#6D28D9", "regional": "#1D4ED8",
             "derived": "#B0185A", "model": "#55660A", "unknown": "#4B5563"},
    kind_bg={"total_field": "#FFEAD5", "anomaly": "#D2F4EE", "residual": "#ECE7FE", "regional": "#DCE8FE",
             "derived": "#FCE4F0", "model": "#EDF3CF", "unknown": "#E5E7EB"},
)

DARK = Theme(
    name="dark",
    bg="#0E1318", surface="#151C23", surface_alt="#1B242D", sunken="#0B0F13",
    border="#26313C", border_strong="#34414E",
    text="#E4E9EE", text_muted="#9AA7B4", text_faint="#6C7986",
    accent="#38BFC4", accent_hover="#52CDD1", accent_pressed="#2AA3A8", accent_text="#06292B",
    accent_soft="#143B40",
    ok="#4CC98A", ok_soft="#14362A", warn="#F2B14C", warn_soft="#3A2C12", danger="#F2766B", danger_soft="#3D1A18",
    selection_text="#D8F6F7",
    kind_fg={"total_field": "#FDBA74", "anomaly": "#5EE0D0", "residual": "#C4B5FD", "regional": "#93C5FD",
             "derived": "#F9A8D4", "model": "#C5D86D", "unknown": "#CBD5E1"},
    kind_bg={"total_field": "#3A2414", "anomaly": "#0F302D", "residual": "#261D45", "regional": "#16244A",
             "derived": "#3B1229", "model": "#2B3110", "unknown": "#232B36"},
)

THEMES = {"light": LIGHT, "dark": DARK}

# ---------------------------------------------------------------------------- typography
UI_FAMILIES = ("Segoe UI Variable", "Segoe UI", "Inter", "Helvetica Neue", "Arial")
DISPLAY_FAMILIES = ("Bahnschrift", "Segoe UI Variable", "Segoe UI", "DIN Alternate", "Arial")
MONO_FAMILIES = ("Cascadia Mono", "Consolas", "Menlo", "DejaVu Sans Mono", "Courier New")
BASE_PT = 9.5


def _pick(families: tuple[str, ...]) -> str:
    available = set(QFontDatabase.families())
    for f in families:
        if f in available:
            return f
    return QGuiApplication.font().family()


class Fonts:
    """Resolved font families (after a QGuiApplication exists)."""

    _ui = _display = _mono = None

    @classmethod
    def ui(cls) -> str:
        if cls._ui is None:
            cls._ui = _pick(UI_FAMILIES)
        return cls._ui

    @classmethod
    def display(cls) -> str:
        if cls._display is None:
            cls._display = _pick(DISPLAY_FAMILIES)
        return cls._display

    @classmethod
    def mono(cls) -> str:
        if cls._mono is None:
            cls._mono = _pick(MONO_FAMILIES)
        return cls._mono


def font(kind: str = "ui", size: float = BASE_PT, weight: QFont.Weight = QFont.Normal) -> QFont:
    fam = {"ui": Fonts.ui, "display": Fonts.display, "mono": Fonts.mono}[kind]()
    f = QFont(fam)
    f.setPointSizeF(size)
    f.setWeight(weight)
    return f


# ---------------------------------------------------------------------------- manager
class ThemeManager(QObject):
    """Holds the current theme; widgets connect to ``changed`` to restyle."""

    changed = Signal(object)

    def __init__(self):
        super().__init__()
        name = str(settings().value("theme", "light"))
        self._theme = THEMES.get(name, LIGHT)

    @property
    def theme(self) -> Theme:
        return self._theme

    def set(self, name: str) -> None:
        self._theme = THEMES.get(name, LIGHT)
        settings().setValue("theme", self._theme.name)
        app = QGuiApplication.instance()
        if app is not None:
            apply(app, self._theme)
        self.changed.emit(self._theme)

    def toggle(self) -> None:
        self.set("light" if self._theme.dark else "dark")


_MANAGER: ThemeManager | None = None


def manager() -> ThemeManager:
    global _MANAGER
    if _MANAGER is None:
        _MANAGER = ThemeManager()
    return _MANAGER


def current() -> Theme:
    return manager().theme


# ---------------------------------------------------------------------------- Qt styling
def palette(t: Theme) -> QPalette:
    p = QPalette()
    c = QColor
    p.setColor(QPalette.Window, c(t.bg))
    p.setColor(QPalette.WindowText, c(t.text))
    p.setColor(QPalette.Base, c(t.surface))
    p.setColor(QPalette.AlternateBase, c(t.surface_alt))
    p.setColor(QPalette.Text, c(t.text))
    p.setColor(QPalette.PlaceholderText, c(t.text_faint))
    p.setColor(QPalette.Button, c(t.surface))
    p.setColor(QPalette.ButtonText, c(t.text))
    p.setColor(QPalette.BrightText, c(t.danger))
    p.setColor(QPalette.Highlight, c(t.accent))
    p.setColor(QPalette.HighlightedText, c(t.accent_text))
    p.setColor(QPalette.ToolTipBase, c(t.text))
    p.setColor(QPalette.ToolTipText, c(t.surface))
    p.setColor(QPalette.Link, c(t.accent))
    p.setColor(QPalette.Mid, c(t.border))
    p.setColor(QPalette.Dark, c(t.border_strong))
    p.setColor(QPalette.Light, c(t.surface))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, c(t.text_faint))
    return p


def stylesheet(t: Theme) -> str:
    ui, disp, mono = Fonts.ui(), Fonts.display(), Fonts.mono()
    return f"""
* {{ font-family: "{ui}"; font-size: {BASE_PT}pt; }}
QWidget {{ color: {t.text}; }}
QMainWindow, QDialog {{ background: {t.bg}; }}
QToolTip {{ background: {t.text}; color: {t.surface}; border: none; padding: 5px 8px; border-radius: 4px; }}

/* ---- surfaces */
QFrame#Panel {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 10px; }}
QFrame#Header {{ background: {t.surface}; border-bottom: 1px solid {t.border}; }}
QFrame#Card {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 8px; }}
QFrame#Card:hover {{ border-color: {t.border_strong}; }}
QFrame#Sunken {{ background: {t.surface_alt}; border: 1px solid {t.border}; border-radius: 8px; }}
QFrame#Note {{ background: {t.surface_alt}; border: none; border-left: 3px solid {t.accent}; border-radius: 4px; }}
QFrame#NoteWarn {{ background: {t.warn_soft}; border: none; border-left: 3px solid {t.warn}; border-radius: 4px; }}
QFrame#NoteDanger {{ background: {t.danger_soft}; border: none; border-left: 3px solid {t.danger}; border-radius: 4px; }}
QFrame#NoteOk {{ background: {t.ok_soft}; border: none; border-left: 3px solid {t.ok}; border-radius: 4px; }}
QFrame#Divider {{ background: {t.border}; max-height: 1px; min-height: 1px; border: none; }}
QFrame#Toast {{ background: {t.text}; border-radius: 8px; }}
QFrame#Toast QLabel {{ color: {t.surface}; }}
QWidget#Transparent {{ background: transparent; }}

/* ---- text roles */
QLabel[role="display"] {{ font-family: "{disp}"; font-size: 22pt; font-weight: 600; color: {t.text}; }}
QLabel[role="title"] {{ font-family: "{disp}"; font-size: 14pt; font-weight: 600; color: {t.text}; }}
QLabel[role="subtitle"] {{ font-size: {BASE_PT + 0.5}pt; color: {t.text_muted}; }}
QLabel[role="section"] {{ font-family: "{disp}"; font-size: 8.5pt; font-weight: 600; color: {t.text_faint}; }}
QLabel[role="muted"] {{ color: {t.text_muted}; }}
QLabel[role="faint"] {{ color: {t.text_faint}; font-size: {BASE_PT - 0.5}pt; }}
QLabel[role="mono"] {{ font-family: "{mono}"; color: {t.text_muted}; font-size: {BASE_PT - 0.5}pt; }}
QLabel[role="error"] {{ color: {t.danger}; font-size: {BASE_PT - 0.5}pt; }}
QLabel[role="cardtitle"] {{ font-weight: 600; color: {t.text}; }}
QLabel a {{ color: {t.accent}; }}

/* ---- buttons */
QPushButton {{ background: {t.surface}; border: 1px solid {t.border_strong}; border-radius: 6px;
    padding: 5px 12px; min-height: 18px; }}
QPushButton:hover {{ background: {t.surface_alt}; border-color: {t.text_faint}; }}
QPushButton:pressed {{ background: {t.sunken}; }}
QPushButton:disabled {{ color: {t.text_faint}; border-color: {t.border}; background: {t.surface_alt}; }}
QPushButton:focus {{ border-color: {t.accent}; }}
QPushButton[variant="primary"] {{ background: {t.accent}; color: {t.accent_text}; border: 1px solid {t.accent};
    font-weight: 600; }}
QPushButton[variant="primary"]:hover {{ background: {t.accent_hover}; border-color: {t.accent_hover}; }}
QPushButton[variant="primary"]:pressed {{ background: {t.accent_pressed}; }}
QPushButton[variant="primary"]:disabled {{ background: {t.border}; border-color: {t.border}; color: {t.text_faint}; }}
QPushButton[variant="ghost"] {{ background: transparent; border: 1px solid transparent; color: {t.text_muted}; }}
QPushButton[variant="ghost"]:hover {{ background: {t.surface_alt}; color: {t.text}; }}
QPushButton[variant="link"] {{ background: transparent; border: none; color: {t.accent}; padding: 0; font-weight: 600; }}
QPushButton[variant="link"]:hover {{ text-decoration: underline; }}
QPushButton[variant="large"] {{ padding: 9px 16px; font-size: {BASE_PT + 1}pt; }}
QPushButton[variant="search"] {{ background: {t.surface_alt}; border: 1px solid {t.border}; color: {t.text_faint};
    text-align: left; padding: 5px 10px; border-radius: 7px; }}
QPushButton[variant="search"]:hover {{ border-color: {t.border_strong}; color: {t.text_muted}; }}
QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 4px; }}
QToolButton:hover {{ background: {t.surface_alt}; border-color: {t.border}; }}
QToolButton:pressed {{ background: {t.sunken}; }}
QToolButton:checked {{ background: {t.accent_soft}; border-color: {t.accent}; color: {t.selection_text}; }}
QToolButton:disabled {{ color: {t.text_faint}; }}
QToolButton[variant="segment"] {{ padding: 5px 10px; border-radius: 6px; color: {t.text_muted}; font-weight: 600; }}
QToolButton[variant="segment"]:checked {{ background: {t.surface}; color: {t.text}; border: 1px solid {t.border_strong}; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}
QFrame#Segmented {{ background: {t.sunken}; border-radius: 8px; border: none; }}

/* ---- inputs */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {{
    background: {t.surface}; border: 1px solid {t.border_strong}; border-radius: 6px; padding: 4px 7px;
    selection-background-color: {t.accent}; selection-color: {t.accent_text}; }}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{ border-color: {t.text_faint}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {{
    border: 1px solid {t.accent}; }}
QLineEdit:disabled, QComboBox:disabled {{ background: {t.surface_alt}; color: {t.text_faint}; border-color: {t.border}; }}
QLineEdit[invalid="true"], QComboBox[invalid="true"] {{ border: 1px solid {t.danger}; background: {t.danger_soft}; }}
QLineEdit[required="true"] {{ border: 1px solid {t.warn}; }}
QLineEdit[variant="search"] {{ background: {t.surface_alt}; border: 1px solid {t.border}; border-radius: 7px;
    padding: 6px 9px; }}
QLineEdit[variant="search"]:focus {{ background: {t.surface}; border-color: {t.accent}; }}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox QAbstractItemView {{ background: {t.surface}; border: 1px solid {t.border_strong}; border-radius: 6px;
    selection-background-color: {t.accent_soft}; selection-color: {t.selection_text}; outline: none; padding: 3px; }}
QPlainTextEdit[role="code"], QTextBrowser[role="code"] {{ font-family: "{mono}"; font-size: {BASE_PT - 0.5}pt; }}
QCheckBox, QRadioButton {{ spacing: 7px; background: transparent; }}
QRadioButton::indicator {{ width: 12px; height: 12px; border-radius: 8px; border: 2px solid {t.border_strong};
    background: {t.surface}; }}
QRadioButton::indicator:hover {{ border-color: {t.accent}; }}
QRadioButton::indicator:checked {{ border: 2px solid {t.accent}; background: qradialgradient(cx:0.5, cy:0.5,
    radius:0.5, fx:0.5, fy:0.5, stop:0 {t.accent}, stop:0.55 {t.accent}, stop:0.62 {t.surface}, stop:1 {t.surface}); }}
QCheckBox::indicator {{ width: 15px; height: 15px; border-radius: 4px; border: 1.5px solid {t.border_strong};
    background: {t.surface}; }}
QCheckBox::indicator:hover {{ border-color: {t.accent}; }}
QCheckBox::indicator:checked {{ background: {t.accent}; border-color: {t.accent}; image: url("{_check_image(t)}"); }}
QCheckBox::indicator:disabled, QRadioButton::indicator:disabled {{ background: {t.surface_alt}; border-color: {t.border}; }}

/* ---- lists, trees, tables */
QTreeView, QListView, QTableView, QTreeWidget, QListWidget, QTableWidget {{
    background: {t.surface}; border: none; outline: none; alternate-background-color: {t.surface_alt};
    selection-background-color: {t.accent_soft}; selection-color: {t.selection_text}; }}
QTableView {{ gridline-color: {t.border}; }}
QTableView::item:selected {{ background: {t.accent_soft}; color: {t.selection_text}; }}
QTreeView::item {{ padding: 3px 2px; border-radius: 4px; }}
QTreeView::item:hover, QListView::item:hover {{ background: {t.surface_alt}; }}
QTreeView::item:selected, QListView::item:selected {{ background: {t.accent_soft}; color: {t.selection_text}; }}
QHeaderView {{ background: {t.surface}; border: none; }}
QHeaderView::section {{ background: {t.surface_alt}; color: {t.text_muted}; border: none;
    border-bottom: 1px solid {t.border}; border-right: 1px solid {t.border}; padding: 4px 7px; font-weight: 600; }}
QTableCornerButton::section {{ background: {t.surface_alt}; border: none; }}

/* ---- tabs, splitters, scroll bars, menus */
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; color: {t.text_muted}; padding: 7px 14px; border: none;
    border-bottom: 2px solid transparent; font-weight: 600; }}
QTabBar::tab:selected {{ color: {t.text}; border-bottom: 2px solid {t.accent}; }}
QTabBar::tab:hover {{ color: {t.text}; }}
QSplitter::handle {{ background: transparent; }}
QSplitter::handle:horizontal {{ width: 6px; }}
QSplitter::handle:vertical {{ height: 6px; }}
QSplitter::handle:hover {{ background: {t.accent_soft}; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {t.border_strong}; border-radius: 3px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: {t.text_faint}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {t.border_strong}; border-radius: 3px; min-width: 28px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QMenuBar {{ background: {t.surface}; border-bottom: 1px solid {t.border}; padding: 1px 4px; }}
QMenuBar::item {{ padding: 4px 9px; border-radius: 5px; background: transparent; }}
QMenuBar::item:selected {{ background: {t.surface_alt}; }}
QMenu {{ background: {t.surface}; border: 1px solid {t.border_strong}; border-radius: 8px; padding: 5px; }}
QMenu::item {{ padding: 6px 26px 6px 12px; border-radius: 5px; }}
QMenu::item:selected {{ background: {t.accent_soft}; color: {t.selection_text}; }}
QMenu::item:disabled {{ color: {t.text_faint}; }}
QMenu::separator {{ height: 1px; background: {t.border}; margin: 5px 8px; }}
QStatusBar {{ background: {t.surface}; border-top: 1px solid {t.border}; color: {t.text_muted}; }}
QStatusBar::item {{ border: none; }}
QProgressBar {{ background: {t.sunken}; border: none; border-radius: 3px; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ background: {t.accent}; border-radius: 3px; }}
QGroupBox {{ border: 1px solid {t.border}; border-radius: 8px; margin-top: 14px; padding: 10px 8px 8px 8px;
    background: {t.surface}; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {t.text_muted};
    font-weight: 600; }}
QMessageBox {{ background: {t.surface}; }}
"""


def _check_image(t: Theme) -> str:
    """A check-mark image for checked check boxes (style sheets need a file)."""
    import tempfile
    from pathlib import Path

    d = Path(tempfile.gettempdir()) / "magsurvey_ui"
    d.mkdir(exist_ok=True)
    f = d / f"check_{t.name}.svg"
    if not f.exists():
        f.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{t.accent_text}" '
                     'stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.2 4.2L19 7"/>'
                     '</svg>', encoding="utf-8")
    return f.as_posix()


def apply(app, t: Theme | None = None) -> None:
    """Apply palette, application font and style sheet to the application."""
    t = t or current()
    app.setPalette(palette(t))
    app.setFont(font("ui", BASE_PT))
    app.setStyleSheet(stylesheet(t))


def repolish(widget) -> None:
    """Re-evaluate the style sheet after changing a dynamic property."""
    st = widget.style()
    st.unpolish(widget)
    st.polish(widget)
    widget.update()


# ---------------------------------------------------------------------------- matplotlib
def mpl_rc(t: Theme | None = None) -> dict:
    """rcParams so that figures embedded in the interface match the theme."""
    t = t or current()
    return {
        "figure.facecolor": t.surface, "axes.facecolor": t.surface_alt if t.dark else "#FFFFFF",
        "savefig.facecolor": "white", "axes.edgecolor": t.border_strong, "axes.labelcolor": t.text_muted,
        "axes.titlecolor": t.text, "text.color": t.text, "xtick.color": t.text_muted, "ytick.color": t.text_muted,
        "grid.color": t.border, "font.family": _mpl_family(), "font.size": 8.5,
        "axes.titlesize": 9.5, "axes.titleweight": "600", "axes.labelsize": 8.5, "legend.frameon": False,
        "legend.fontsize": 8, "axes.spines.top": True, "axes.spines.right": True,
    }


def _mpl_family() -> list[str]:
    """Static (non-variable) fonts matplotlib can use with real weights."""
    from matplotlib import font_manager

    names = {f.name for f in font_manager.fontManager.ttflist}
    return [f for f in ("Segoe UI", "Helvetica Neue", "Arial") if f in names][:1] + ["DejaVu Sans"]


def style_figure(fig, t: Theme | None = None) -> None:
    t = t or current()
    fig.set_facecolor(t.surface)
