"""The first-run tour (UI_SPEC.md "The window"): three short tips, each in a small bubble beside
what it points at, shown once on the first launch and again from Settings:

    1  the drop area: where to start;
    2  the step bar: every step can be opened at any time;
    3  the Settings cog: text size, language, appearance.

Next, Got it and Skip the tour; Esc skips. Nothing else waits on it: the window works
underneath, and the tour never comes back by itself once finished or skipped."""
from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from app.theme import tokens as T
from app.theme.theme import theme


class TourBubble(QFrame):
    finished = Signal()

    def __init__(self, window, steps):
        """steps: [(widget, title, text, where)] with where "below" or "below-left"."""
        super().__init__(window)
        self.setObjectName("TourBubble")
        self.window_, self.steps, self.i = window, steps, 0
        self.setFixedWidth(theme.px(320))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(T.SPACE["l"], T.SPACE["m"], T.SPACE["l"], T.SPACE["m"])
        lay.setSpacing(T.SPACE["s"])
        self.count = QLabel()
        self.count.setObjectName("TourCount")
        self.title = QLabel()
        self.title.setObjectName("TourTitle")
        self.title.setWordWrap(True)
        self.text = QLabel()
        self.text.setObjectName("TourText")
        self.text.setWordWrap(True)
        lay.addWidget(self.count)
        lay.addWidget(self.title)
        lay.addWidget(self.text)
        row = QHBoxLayout()
        self.skip = QPushButton(self.tr("Skip the tour"))
        self.skip.setProperty("role", "link")
        self.next_btn = QPushButton(self.tr("Next"))
        self.next_btn.setProperty("role", "primary")
        row.addWidget(self.skip)
        row.addStretch(1)
        row.addWidget(self.next_btn)
        lay.addLayout(row)
        self.skip.clicked.connect(self.close_tour)
        self.next_btn.clicked.connect(self.advance)
        self.show_step()

    def show_step(self):
        target, title, text, where = self.steps[self.i]
        last = self.i == len(self.steps) - 1
        self.count.setText(self.tr("Tip %1 of %2").replace("%1", str(self.i + 1))
                           .replace("%2", str(len(self.steps))))
        self.title.setText(title)
        self.text.setText(text)
        self.next_btn.setText(self.tr("Got it") if last else self.tr("Next"))
        self.skip.setVisible(not last)
        self.adjustSize()
        self.place(target, where)
        self.show()
        self.raise_()
        self.next_btn.setFocus()

    def place(self, target, where):
        w = self.window_
        r = target.rect()
        if where == "below-left":                      # right-aligned under a corner control
            pt = target.mapTo(w, QPoint(r.right(), r.bottom()))
            x = pt.x() - self.width()
        else:
            pt = target.mapTo(w, QPoint(r.left(), r.bottom()))
            x = pt.x()
        y = pt.y() + T.SPACE["s"]
        x = max(T.SPACE["s"], min(x, w.width() - self.width() - T.SPACE["s"]))
        y = max(T.SPACE["s"], min(y, w.height() - self.height() - T.SPACE["s"]))
        self.move(x, y)

    def advance(self):
        if self.i >= len(self.steps) - 1:
            self.close_tour()
            return
        self.i += 1
        self.show_step()

    def close_tour(self):
        self.hide()
        self.finished.emit()
        self.deleteLater()

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            self.close_tour()
        else:
            super().keyPressEvent(ev)
