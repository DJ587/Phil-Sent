"""Step 1, Welcome and file selection (UI_SPEC.md; DESIGN.md "Layout", "1. Welcome").

The main path is the drop tray, the program's one soft shape. The sample is a quieter block
behind a vertical rule: unequal weight for unequal importance, not two identical cards."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QPushButton, QSizePolicy, QStyledItemDelegate, QVBoxLayout, QWidget)

from app import constants as C
from app import settings
from app.theme import tokens as T
from app.theme.theme import theme
from app.ui.layout import page_frame

ACCEPTED = (".csv", ".xlsx")


def _when(ts: float) -> str:
    d = dt.date.fromtimestamp(ts)
    today = dt.date.today()
    if d == today:
        return QCoreApplication.translate("Welcome", "today")
    if d == today - dt.timedelta(days=1):
        return QCoreApplication.translate("Welcome", "yesterday")
    return f"{d.day} {d.strftime('%B')}" + ("" if d.year == today.year else f" {d.year}")


class DropTray(QFrame):
    dropped = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("DropTray")
        self.setAcceptDrops(True)
        self.setProperty("dragging", False)

    def _set_dragging(self, on: bool):
        self.setProperty("dragging", on)
        self.style().unpolish(self)
        self.style().polish(self)

    def _path(self, ev):
        urls = ev.mimeData().urls() if ev.mimeData().hasUrls() else []
        for u in urls:
            if u.isLocalFile() and u.toLocalFile().lower().endswith(ACCEPTED):
                return u.toLocalFile()
        return None

    def dragEnterEvent(self, ev):
        if self._path(ev):
            ev.acceptProposedAction()
            self._set_dragging(True)

    def dragLeaveEvent(self, ev):
        self._set_dragging(False)

    def dropEvent(self, ev):
        self._set_dragging(False)
        p = self._path(ev)
        if p:
            ev.acceptProposedAction()
            self.dropped.emit(p)


class RecentDelegate(QStyledItemDelegate):
    """One recent file per ruled line: name, when, folder."""

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), theme.px(44))

    def paint(self, p, option, index):
        t = theme.t
        data = index.data(Qt.ItemDataRole.UserRole)
        r = QRectF(option.rect)
        if option.state & option.state.State_MouseOver:
            p.fillRect(r, QColor(t["hover"]))
        p.setPen(QColor(t["rule"]))
        p.drawLine(r.bottomLeft(), r.bottomRight())
        name_f = theme.ui_font(T.TYPE["body"], 500)
        small_f = theme.ui_font(T.TYPE["small"])
        p.setFont(name_f)
        p.setPen(QColor(t["ink"]))
        name = Path(data["path"]).name
        p.drawText(r.adjusted(4, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, name)
        p.setFont(small_f)
        p.setPen(QColor(t["ink_2"]))
        col2 = r.left() + max(320.0, QFontMetricsF(name_f).horizontalAdvance(name) + 32)
        p.drawText(QRectF(col2, r.top(), 140, r.height()), Qt.AlignmentFlag.AlignVCenter,
                   _when(data["opened"]))
        folder = str(Path(data["path"]).parent)
        p.drawText(QRectF(col2 + 150, r.top(), r.right() - col2 - 150, r.height()),
                   Qt.AlignmentFlag.AlignVCenter,
                   QFontMetricsF(small_f).elidedText(folder, Qt.TextElideMode.ElideMiddle,
                                                     r.right() - col2 - 150))


class WelcomePage(QWidget):
    openRequested = Signal(str)      # a path
    browseRequested = Signal()
    sampleRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        # a readable column, left-aligned, that scrolls rather than squeezes (app/ui/layout.py)
        outer, _, self.scroll = page_frame(self, bar=False)

        title = QLabel(self.tr("Analyze a file of comments"))
        title.setObjectName("Title")
        lead = QLabel(self.tr("Label each comment as positive, neutral or negative. Works with "
                              "English, Filipino and Taglish."))
        lead.setObjectName("Lead")
        lead.setWordWrap(True)
        lead.setMaximumWidth(620)
        outer.addWidget(title)
        outer.addSpacing(T.SPACE["s"])
        outer.addWidget(lead)
        outer.addSpacing(T.SPACE["xl"])

        # ---- the two ways in: the tray (main) and the sample (quiet)
        row = QHBoxLayout()
        row.setSpacing(T.SPACE["xl"])
        tray = DropTray()
        self.tray = tray
        tray.setFixedHeight(theme.px(112))
        tray.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        tl = QHBoxLayout(tray)                 # one row: a single, deliberate file input
        tl.setContentsMargins(T.SPACE["xl"], 0, T.SPACE["xl"], 0)
        tl.setSpacing(T.SPACE["l"])
        self.tray_icon = QLabel()
        words_w = QWidget()
        words_w.setObjectName("TrayWords")
        words = QVBoxLayout(words_w)
        words.setContentsMargins(0, 0, 0, 0)
        words.setSpacing(2)
        tray_text = QLabel(self.tr("Drop a CSV or Excel file here"))
        tray_text.setObjectName("TrayText")
        tray_hint = QLabel(self.tr("or"))
        tray_hint.setObjectName("TrayHint")
        words.addWidget(tray_text)
        words.addWidget(tray_hint)
        self.open_btn = QPushButton(self.tr("Open a file…"))
        self.open_btn.setProperty("role", "primary")
        self.open_btn.setToolTip(self.tr("Open a file (Ctrl+O)"))
        self.open_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        tl.addWidget(self.tray_icon, 0, Qt.AlignmentFlag.AlignVCenter)
        tl.addWidget(words_w, 0, Qt.AlignmentFlag.AlignVCenter)
        tl.addStretch(1)
        tl.addWidget(self.open_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        vrule = QFrame()
        vrule.setObjectName("VRule")
        vrule.setFixedWidth(1)

        sample = QWidget()
        sample.setFixedWidth(300)
        sl = QVBoxLayout(sample)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(T.SPACE["s"])
        sh = QLabel(self.tr("Try the sample"))
        sh.setObjectName("Heading")
        st = QLabel(self.tr("150 example comments in English, Filipino and Taglish."))
        st.setWordWrap(True)
        st.setObjectName("Lead")
        self.sample_btn = QPushButton(self.tr("Open the sample"))
        self.sample_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        sl.addWidget(sh)
        sl.addWidget(st)
        sl.addSpacing(T.SPACE["xs"])
        sl.addWidget(self.sample_btn)
        sl.addStretch(1)

        row.addWidget(tray, 1, Qt.AlignmentFlag.AlignTop)
        row.addWidget(vrule)
        row.addWidget(sample, 0, Qt.AlignmentFlag.AlignTop)
        outer.addLayout(row)
        outer.addSpacing(T.SPACE["xxl"])

        # ---- recent files
        rh = QLabel(self.tr("Recent files"))
        rh.setObjectName("Heading")
        outer.addWidget(rh)
        outer.addSpacing(T.SPACE["s"])
        self.recent = QListWidget()
        self.recent.setObjectName("RecentList")
        self.recent.setItemDelegate(RecentDelegate(self.recent))
        self.recent.setMouseTracking(True)
        self.recent.setToolTip(self.tr("Double-click to open"))
        self.recent.setFrameShape(QFrame.Shape.NoFrame)
        self.recent.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.empty = QLabel(self.tr("No recent files yet."))
        self.empty.setObjectName("Empty")
        outer.addWidget(self.recent)
        outer.addWidget(self.empty)
        outer.addStretch(1)

        self.open_btn.clicked.connect(self.browseRequested)
        self.sample_btn.clicked.connect(self.sampleRequested)
        tray.dropped.connect(self.openRequested)
        self.recent.itemActivated.connect(lambda it: self.openRequested.emit(
            it.data(Qt.ItemDataRole.UserRole)["path"]))
        theme.changed.connect(self._restyle)
        self._restyle()
        self.refresh_recent()

    def _restyle(self):
        self.tray_icon.setPixmap(theme.icon_pixmap("tray", theme.t["ink_2"], 32))
        self.sample_btn.setIcon(theme.icon("cards", "ink", 18))

    def refresh_recent(self):
        self.recent.clear()
        items = [i for i in settings.recent_files() if Path(i["path"]).exists()]
        for i in items:
            it = QListWidgetItem()
            it.setData(Qt.ItemDataRole.UserRole, i)
            it.setData(Qt.ItemDataRole.AccessibleTextRole, Path(i["path"]).name)
            self.recent.addItem(it)
        self.recent.setVisible(bool(items))
        self.empty.setVisible(not items)
        self.recent.setFixedHeight(max(theme.px(44), theme.px(44) * min(len(items), 4) + 2))
