"""The four steps, read like the numbered sections of a printed form (DESIGN.md "Layout"):
number and words in a row, the step on screen underlined in the primary ink, finished steps with
a check mark. The steps are a real sequence, so they are numbered.

Every step is a button: click it (or Tab to it and press Enter or Space) to open that step's page
at any time, before a file is open as well as after. A step with nothing to show yet opens an
empty page that says what to do first. The check marks follow what has been done (a file
opened, comments analyzed, results saved), not which page is on screen."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QSizePolicy, QWidget

from app.theme import tokens as T
from app.theme.theme import theme

GAP = 24          # between steps (each step also pads itself)
PAD = 6           # inside a step, left and right
NUM_GAP = 8       # between a step's number and its words
CHECK = 14        # finished-step check mark


class StepButton(QAbstractButton):
    def __init__(self, index: int, label: str, parent=None):
        super().__init__(parent)
        self.index, self.label = index, label
        self.current = False
        self.done = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self._describe()

    def _describe(self):
        state = (self.tr("on screen") if self.current else
                 self.tr("done") if self.done else self.tr("not done yet"))
        self.setAccessibleName(self.tr("Step %1 of 4: %2").replace("%1", str(self.index + 1))
                               .replace("%2", self.label))
        self.setAccessibleDescription(state)

    def set_state(self, current: bool, done: bool):
        self.current, self.done = current, done
        self._describe()
        self.updateGeometry()
        self.update()

    def _fonts(self):
        return (theme.ui_font(T.TYPE["body"], 600),
                theme.ui_font(T.TYPE["body"], 500 if self.current else 400))

    def sizeHint(self):
        nf, tf = self._fonts()
        w = (PAD + QFontMetricsF(nf).horizontalAdvance(str(self.index + 1)) + NUM_GAP
             + QFontMetricsF(theme.ui_font(T.TYPE["body"], 500)).horizontalAdvance(self.label)
             + 4 + CHECK + PAD)
        return QSize(int(w) + 1, theme.px(40))

    def paintEvent(self, _):
        t = theme.t
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        h = self.height()
        nf, tf = self._fonts()
        hover = self.underMouse()
        colour = QColor(t["ink"] if (self.current or self.done or hover) else t["ink_2"])
        x = PAD
        p.setFont(nf)
        p.setPen(colour)
        num = str(self.index + 1)
        nw = QFontMetricsF(nf).horizontalAdvance(num)
        p.drawText(QRectF(x, 0, nw + 1, h), Qt.AlignmentFlag.AlignVCenter, num)
        lx = x + nw + NUM_GAP
        p.setFont(tf)
        lw = QFontMetricsF(tf).horizontalAdvance(self.label)
        p.drawText(QRectF(lx, 0, lw + 1, h), Qt.AlignmentFlag.AlignVCenter, self.label)
        end = lx + lw
        if self.done:
            pm = theme.icon_pixmap("check", t["ink_2"], CHECK)
            p.drawPixmap(int(end + 4), int((h - CHECK) / 2), pm)
            end += 4 + CHECK
        if self.current:
            p.fillRect(QRectF(x, h - 3, end - x, 2), QColor(t["primary"]))
        elif hover:
            p.fillRect(QRectF(x, h - 2, end - x, 1), QColor(t["rule_strong"]))
        p.end()


class StepIndicator(QWidget):
    stepClicked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.labels = [self.tr("Choose a file"), self.tr("Check the column"),
                       self.tr("Analyze"), self.tr("Review and save")]
        self.current = 0
        self.done: set[int] = set()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)          # the shell's margin allows for PAD
        lay.setSpacing(GAP - 2 * PAD)
        self.buttons = []
        for i, label in enumerate(self.labels):
            b = StepButton(i, label)
            b.clicked.connect(lambda _=False, i=i: self.stepClicked.emit(i))
            lay.addWidget(b)
            self.buttons.append(b)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(self.tr("Steps"))
        theme.changed.connect(self._refresh)
        self._refresh()

    def _refresh(self):
        for i, b in enumerate(self.buttons):
            b.set_state(i == self.current, i in self.done)

    def set_current(self, i: int):
        self.current = i
        self.setAccessibleDescription(self.tr("Step %1 of 4: %2").replace("%1", str(i + 1))
                                      .replace("%2", self.labels[i]))
        self._refresh()

    def set_done(self, done):
        self.done = set(done)
        self._refresh()
