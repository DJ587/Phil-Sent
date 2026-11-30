"""Applies the design (docs/DESIGN.md): bundled fonts, the Fusion base style, a palette and the
QSS generated from app/theme/tokens.py, icons coloured from the tokens, and a focus ring.
The scheme follows the Windows light/dark setting unless one is forced (screenshots, tests).
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from string import Template

from PySide6.QtCore import QByteArray, QEvent, QObject, QRectF, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QGuiApplication, QIcon, QPainter,
                           QPalette, QPen, QPixmap)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QWidget

from app.theme import tokens as T

HERE = Path(__file__).resolve().parent


def resource_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "app" / "resources"
    return HERE.parent / "resources"


class Theme(QObject):
    """The active tokens. Painted widgets read `theme.t[...]` and repaint on `changed`."""
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.scheme = "light"
        self.accent = "ledger"            # approved at D0: teal
        self.t: dict = dict(T.LIGHT)
        self.forced: str | None = None
        self.text_scale = 1.0             # Windows' text size times the program's (Settings)
        self._icon_cache: dict = {}
        self._tmp = Path(tempfile.mkdtemp(prefix="sl_theme_"))

    # ------------------------------------------------------------ text size
    def set_text_scale(self, setting: str = "normal") -> float:
        """Windows' "Make text bigger" (Settings > Accessibility > Text size) times the program's
        own Text size. Qt follows Windows' display scaling by itself, but not that text-only
        setting, so it is read here. Set once, before the window is built."""
        self.text_scale = max(1.0, min(2.25, windows_text_scale() * T.TEXT_SIZES.get(setting, 1.0)))
        return self.text_scale

    def px(self, n: float) -> int:
        """A size that holds text (a row, a bar, a button's height), grown with the text."""
        return int(round(n * self.text_scale))

    def pt(self, name_or_size) -> float:
        size = T.TYPE[name_or_size] if isinstance(name_or_size, str) else name_or_size
        return size * self.text_scale

    # ------------------------------------------------------------ fonts
    def load_fonts(self) -> list[str]:
        loaded = []
        for f in sorted((resource_dir() / "fonts").rglob("*.ttf")):
            if QFontDatabase.addApplicationFont(str(f)) >= 0:
                loaded.append(f.name)
        return loaded

    def ui_font(self, size: float | None = None, weight: int = 400) -> QFont:
        f = QFont(T.FONT_UI)
        f.setPointSizeF((size or T.TYPE["body"]) * self.text_scale)
        f.setWeight(QFont.Weight(weight))
        return f

    def text_font(self, size: float | None = None, weight: int = 400) -> QFont:
        f = QFont(T.FONT_TEXT)
        f.setPointSizeF((size or T.TYPE["comment"]) * self.text_scale)
        f.setWeight(QFont.Weight(weight))
        return f

    # ------------------------------------------------------------ icons
    def icon_pixmap(self, name: str, colour: str, size: int = 20) -> QPixmap:
        key = (name, colour, size)
        if key not in self._icon_cache:
            svg = (resource_dir() / "icons" / f"{name}.svg").read_text(encoding="utf-8")
            svg = svg.replace("currentColor", colour)
            r = QSvgRenderer(QByteArray(svg.encode("utf-8")))
            dpr = QGuiApplication.primaryScreen().devicePixelRatio() if QGuiApplication.primaryScreen() else 1.0
            pm = QPixmap(int(size * dpr), int(size * dpr))
            pm.setDevicePixelRatio(dpr)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            r.render(p, QRectF(0, 0, size, size))
            p.end()
            self._icon_cache[key] = pm
        return self._icon_cache[key]

    def icon(self, name: str, role: str = "ink", size: int = 20) -> QIcon:
        ic = QIcon(self.icon_pixmap(name, self.t[role], size))
        ic.addPixmap(self.icon_pixmap(name, self.t["ink_2"], size), QIcon.Mode.Disabled)
        return ic

    def _icon_file(self, name: str, role: str) -> str:
        """An icon as a file, for QSS url(...)."""
        svg = (resource_dir() / "icons" / f"{name}.svg").read_text(encoding="utf-8")
        out = self._tmp / f"{name}-{self.t[role].lstrip('#')}.svg"
        out.write_text(svg.replace("currentColor", self.t[role]), encoding="utf-8")
        return out.as_posix()

    # ------------------------------------------------------------ apply
    def tokens_for(self, scheme: str, accent: str) -> dict:
        t = dict(T.SCHEMES[scheme])
        if accent == "stamp":             # the unchosen D0 alternative, for comparison only
            t.update(T.ALT_ACCENT[scheme])
        return t

    def detect_scheme(self) -> str:
        cs = QGuiApplication.styleHints().colorScheme()
        return "dark" if cs == Qt.ColorScheme.Dark else "light"

    def apply(self, app: QApplication, scheme: str | None = None, accent: str | None = None):
        self.scheme = scheme or self.forced or self.detect_scheme()
        self.accent = accent or self.accent
        self.t = self.tokens_for(self.scheme, self.accent)
        self._icon_cache.clear()
        app.setStyle("Fusion")
        app.setFont(self.ui_font())
        app.setPalette(self.palette())
        values = {**self.t, **{k: f"{v * self.text_scale:.2f}".rstrip("0").rstrip(".")
                               for k, v in T.TYPE.items()},
                  "font_ui": T.FONT_UI, "font_text": T.FONT_TEXT,
                  **{f"r_{k}": v for k, v in T.RADIUS.items()},
                  "icon_chevron": self._icon_file("chevron-down", "ink_2"),
                  "icon_sort_down": self._icon_file("chevron-down", "ink_2"),
                  "icon_sort_up": self._icon_file("chevron-up", "ink_2"),
                  "icon_check": self._icon_file("check", "on_primary")}
        qss = Template((HERE / "style.qss.tmpl").read_text(encoding="utf-8")).substitute(values)
        app.setStyleSheet(qss)
        self.changed.emit()

    def palette(self) -> QPalette:
        t, p = self.t, QPalette()
        roles = {QPalette.ColorRole.Window: "paper", QPalette.ColorRole.Base: "sheet",
                 QPalette.ColorRole.AlternateBase: "sheet", QPalette.ColorRole.Text: "ink",
                 QPalette.ColorRole.WindowText: "ink", QPalette.ColorRole.Button: "paper",
                 QPalette.ColorRole.ButtonText: "ink", QPalette.ColorRole.Highlight: "selected",
                 QPalette.ColorRole.HighlightedText: "ink", QPalette.ColorRole.ToolTipBase: "sheet",
                 QPalette.ColorRole.ToolTipText: "ink", QPalette.ColorRole.PlaceholderText: "ink_2",
                 QPalette.ColorRole.Mid: "rule", QPalette.ColorRole.Dark: "rule_strong",
                 QPalette.ColorRole.Link: "primary"}
        for role, name in roles.items():
            p.setColor(role, QColor(t[name]))
        p.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(t["ink_2"]))
        p.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(t["ink_2"]))
        p.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, QColor(t["ink_2"]))
        return p

    def follow_system(self, app: QApplication):
        """Re-apply when the Windows light/dark setting changes (unless forced)."""
        def on_change(*_):
            if self.forced is None:
                self.apply(app)
        QGuiApplication.styleHints().colorSchemeChanged.connect(on_change)


def windows_text_scale() -> float:
    """Windows' text-size setting (100 to 225 per cent), read-only; 1.0 elsewhere or if unset."""
    if sys.platform != "win32":
        return 1.0
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Accessibility") as k:
            value, _ = winreg.QueryValueEx(k, "TextScaleFactor")
        return max(1.0, min(2.25, int(value) / 100))
    except (OSError, ValueError, TypeError):
        return 1.0


theme = Theme()


class FocusRing(QWidget):
    """A 2 px stamp-ink ring, offset 2 px, around whichever control has keyboard focus
    (DESIGN.md "Spacing and shape"). One overlay per window, so every control gets the same
    visible focus without per-widget styling. Shown only for keyboard focus changes."""

    PAD = 4

    def __init__(self, window: QWidget):
        super().__init__(window)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._target: QWidget | None = None
        self._by_mouse = True             # hidden until the keyboard is used
        self.hide()
        app = QApplication.instance()
        app.installEventFilter(self)            # to tell keyboard focus from mouse focus
        app.focusChanged.connect(self._focus_changed)
        theme.changed.connect(self.update)

    def _focus_changed(self, old, new):
        if self._target is not None:
            try:
                self._target.removeEventFilter(self)
            except RuntimeError:              # the control was deleted (a closed tip, a dialog)
                pass
        self._target = None
        if new is None or new.window() is not self.window() or not new.focusPolicy() & Qt.FocusPolicy.TabFocus:
            self.hide()
            return
        self._target = new
        new.installEventFilter(self)
        self._place()
        self.setVisible(not self._by_mouse)

    def eventFilter(self, obj, ev):
        et = ev.type()
        if et == QEvent.Type.MouseButtonPress:
            self._by_mouse = True
        elif et == QEvent.Type.KeyPress:
            self._by_mouse = False
            if self._target is not None and not self.isVisible():
                self._place()
                self.show()
        if obj is self._target and ev.type() in (QEvent.Type.Move, QEvent.Type.Resize,
                                                 QEvent.Type.Show, QEvent.Type.Hide):
            self._place()
        return False

    def _place(self):
        w = self._target
        try:
            alive = w is not None and w.isVisible()
        except RuntimeError:
            self._target, alive = None, False
        if not alive:
            self.hide()
            return
        top_left = w.mapTo(self.window(), w.rect().topLeft())
        self.setGeometry(top_left.x() - self.PAD, top_left.y() - self.PAD,
                         w.width() + 2 * self.PAD, w.height() + 2 * self.PAD)
        self.raise_()
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(theme.t["focus"]), 2)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 8, 8)
        p.end()
