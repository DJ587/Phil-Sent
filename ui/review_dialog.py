"""Review one by one (UI_SPEC.md step 4): the comments set aside for review, one at a time,
with big buttons. The comment is shown large in the reading face with what the program said;
the user answers with a button or a key and goes on to the next:

    1  Positive      2  Neutral      3  Negative      Enter or Space  Keep it and go on
    Left arrow or Backspace  Back           Esc  Stop

Every answer goes through the results page's own set_correction, so the "changed" marks, the
count, Undo (Ctrl+Z), the autosave and the unsaved-changes question all behave as for a label
changed in the row detail panel."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from app.theme import tokens as T
from app.theme.theme import theme
from app.ui.dialogs import Dialog
from app.ui.results import KEYS, SENTIMENT_KEY, Words, confidence_word, pct


class ReviewDialog(Dialog):
    def __init__(self, parent, page, rows: list[int]):
        super().__init__(parent, self.tr("Review one by one"), self.tr(
            "Keys: 1 Positive, 2 Neutral, 3 Negative, Enter to keep, Left arrow to go back."))
        scr = parent.screen().availableGeometry() if parent is not None and parent.screen() else None
        self.resize(820 if scr is None else min(820, scr.width() - 80),
                    560 if scr is None else min(560, scr.height() - 80))
        self.page, self.rows, self.i = page, list(rows), 0
        self.changed_here: set[int] = set()
        self.words = Words.get()
        self.progress = QLabel()
        self.progress.setObjectName("Heading")
        self.body.addWidget(self.progress)
        sheet = QFrame()
        sheet.setObjectName("Sheet")
        sl = QVBoxLayout(sheet)
        sl.setContentsMargins(T.SPACE["xl"], T.SPACE["l"], T.SPACE["xl"], T.SPACE["l"])
        self.comment = QLabel()
        self.comment.setObjectName("ReviewComment")
        self.comment.setWordWrap(True)
        self.comment.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        sl.addWidget(self.comment)
        self.body.addWidget(sheet, 1)
        self.said = QLabel()
        self.said.setObjectName("Lead")
        self.said.setWordWrap(True)
        self.body.addWidget(self.said)
        row = QHBoxLayout()
        row.setSpacing(T.SPACE["m"])
        self.choice_buttons = {}
        for n, k in enumerate(KEYS, start=1):
            b = QPushButton(f"{self.words[k]}  ({n})")
            b.setProperty("role", "choice")
            b.setProperty("tone", k)
            b.setMinimumHeight(theme.px(48))
            b.clicked.connect(lambda _=False, k=k: self.choose(k))
            row.addWidget(b, 1)
            self.choice_buttons[k] = b
        self.body.addLayout(row)
        self.back_btn = self.add_button(self.tr("Back"), left=True)
        self.back_btn.setToolTip(self.tr("Left arrow"))
        self.back_btn.clicked.connect(self.back)
        self.done_btn = self.add_button(self.tr("Stop"))
        self.done_btn.setToolTip(self.tr("Your choices are kept (Esc)"))
        self.done_btn.clicked.connect(self.accept)
        self.keep_btn = self.add_button(self.tr("Keep and continue"), "primary")
        self.keep_btn.setToolTip(self.tr("Keep the current label (Enter)"))
        self.keep_btn.clicked.connect(self.keep)
        self.keep_btn.setDefault(True)
        self.show_current()

    # ---- moving
    def current(self):
        return self.rows[self.i] if 0 <= self.i < len(self.rows) else None

    def show_current(self):
        row = self.current()
        n = len(self.rows)
        if row is None:
            changed = len(self.changed_here)
            self.progress.setText(self.tr("All %1 checked").replace("%1", f"{n:,}"))
            self.comment.setText(self.tr("All comments marked for review are checked."))
            self.said.setText(self.tr("You changed 1 label.") if changed == 1 else
                              self.tr("You changed %1 labels.").replace("%1", f"{changed:,}"))
            for b in self.choice_buttons.values():
                b.setEnabled(False)
            self.keep_btn.setText(self.tr("Close"))
            return
        for b in self.choice_buttons.values():
            b.setEnabled(True)
        self.keep_btn.setText(self.tr("Keep and continue"))
        self.back_btn.setEnabled(self.i > 0)
        rec = self.page.records[row]
        text = self.page.texts[row].strip()
        self.progress.setText(self.tr("Comment %1 of %2").replace("%1", f"{self.i + 1:,}")
                              .replace("%2", f"{n:,}"))
        self.comment.setText(f"“{text}”" if text else self.tr("(empty comment)"))
        key = SENTIMENT_KEY.get(rec["sentiment"])
        flagged = self.page.model.review_flags[row]
        word = self.words[confidence_word(rec["confidence"], flagged)].lower()
        said = (self.tr("Current label: %1 (%2 confidence, %3).")
                .replace("%1", self.words[key].lower()).replace("%2", word)
                .replace("%3", pct(rec["confidence"])))
        chosen = self.page.model.corrections.get(row)
        if chosen:
            said += " " + self.tr("You changed it to %1.").replace("%1", self.words[chosen].lower())
        self.said.setText(said)
        for k, b in self.choice_buttons.items():
            b.setProperty("current", k == (chosen or key))
            b.style().unpolish(b)
            b.style().polish(b)

    def choose(self, k: str):
        row = self.current()
        if row is None:
            return
        program = SENTIMENT_KEY.get(self.page.records[row]["sentiment"])
        self.page.set_correction(row, None if k == program else k)
        if k != program:
            self.changed_here.add(row)
        else:
            self.changed_here.discard(row)
        self.next()

    def keep(self):
        if self.current() is None:
            self.accept()
            return
        self.next()

    def next(self):
        self.i += 1
        self.show_current()

    def back(self):
        if self.i > 0:
            self.i -= 1
            self.show_current()

    def keyPressEvent(self, ev):
        k = ev.key()
        keys = {Qt.Key.Key_1: "pos", Qt.Key.Key_2: "neu", Qt.Key.Key_3: "neg"}
        if k in keys:
            self.choose(keys[k])
        elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space, Qt.Key.Key_Right):
            self.keep()
        elif k in (Qt.Key.Key_Left, Qt.Key.Key_Backspace):
            self.back()
        else:
            super().keyPressEvent(ev)
