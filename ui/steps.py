"""Steps 2 and 3 (UI_SPEC.md; DESIGN.md "2. Check the column", "3. Analyze").

Step 2 shows the file and picks out the proposed comments column. By default every column is
shown (the first rows of the file, the comments column tinted and marked; click another column
to choose it); the other view shows three comments from the chosen column on ruled lines in the
reading face. Step 3 shows the comment drawer filling in as each batch finishes: the motion
answers the user's own action, and never happens in a table.

Every step can be opened from the step bar at any time. With nothing to show yet, a page says
what it is for and what to do first, and its buttons are greyed out."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton,
                               QSizePolicy, QSpinBox, QToolButton, QVBoxLayout, QWidget)

from app.theme import tokens as T
from app.theme.theme import theme
from app.ui.layout import page_frame
from app.ui.preview import TablePreview
from app.ui.results import CommentDrawer, EmptyState

PREVIEW_ROWS = 6


class Notice(QFrame):
    """A quiet line with an info mark: encoding, sheets, one-column files, a cancelled run."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Notice")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(T.SPACE["m"], T.SPACE["s"], T.SPACE["m"], T.SPACE["s"])
        lay.setSpacing(T.SPACE["s"])
        self.icon = QLabel()
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setObjectName("NoticeText")
        lay.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(self.text, 1)
        theme.changed.connect(self._restyle)
        self._restyle()
        self.hide()

    def _restyle(self):
        self.icon.setPixmap(theme.icon_pixmap("info", theme.t["ink_2"], 16))

    def show_lines(self, lines: list[str]):
        self.text.setText("\n".join(lines))
        self.setVisible(bool(lines))


class ColumnPage(QWidget):
    back = Signal()
    analyze = Signal()
    browseRequested = Signal()
    sampleRequested = Signal()
    sheetChanged = Signal(str)
    columnChanged = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        lay, bar, self.scroll = page_frame(self)
        title = QLabel(self.tr("Which column holds the comments?"))
        title.setObjectName("Title")
        self.why = QLabel()
        self.why.setObjectName("Lead")
        self.why.setWordWrap(True)
        lay.addWidget(title)
        lay.addSpacing(T.SPACE["s"])
        lay.addWidget(self.why)
        lay.addSpacing(T.SPACE["l"])

        pick = QHBoxLayout()
        pick.setSpacing(T.SPACE["s"])
        col_l = QLabel(self.tr("Comments column"))
        col_l.setObjectName("FieldLabel")
        self.column = QComboBox()
        self.column.setMinimumWidth(280)
        self.column.setAccessibleName(self.tr("Comments column"))
        col_l.setBuddy(self.column)
        self.sheet_l = QLabel(self.tr("Sheet"))
        self.sheet_l.setObjectName("FieldLabel")
        self.sheet = QComboBox()
        self.sheet.setMinimumWidth(200)
        self.sheet.setAccessibleName(self.tr("Sheet"))
        self.sheet_l.setBuddy(self.sheet)
        pick.addWidget(col_l)
        pick.addWidget(self.column)
        pick.addSpacing(T.SPACE["xl"])
        pick.addWidget(self.sheet_l)
        pick.addWidget(self.sheet)
        pick.addStretch(1)
        lay.addLayout(pick)
        lay.addSpacing(T.SPACE["m"])
        self.notice = Notice()
        lay.addWidget(self.notice)
        lay.addSpacing(T.SPACE["m"])

        # ---- two views of the file: every column (the default), or the comments column alone
        tabs_w = QWidget()
        tabs_w.setObjectName("TabBar")
        tabs = QHBoxLayout(tabs_w)
        tabs.setContentsMargins(0, 0, 0, 0)
        tabs.setSpacing(0)
        self.view_group = QButtonGroup(self)
        self.view_tabs = []
        for i, text in enumerate((self.tr("All columns"), self.tr("Comments column only"))):
            b = QPushButton(text)
            b.setProperty("role", "filter")
            b.setCheckable(True)
            self.view_group.addButton(b, i)
            tabs.addWidget(b)
            self.view_tabs.append(b)
        tabs.addStretch(1)
        lay.addWidget(tabs_w)
        lay.addSpacing(T.SPACE["s"])
        self.caption = QLabel()
        self.caption.setObjectName("Secondary")
        self.caption.setWordWrap(True)
        lay.addWidget(self.caption)
        lay.addSpacing(T.SPACE["xs"])
        self.preview = TablePreview(PREVIEW_ROWS)
        self.preview.columnClicked.connect(self._column_clicked)
        self.samples_sheet = QFrame()
        self.samples_sheet.setObjectName("Sheet")
        sl = QVBoxLayout(self.samples_sheet)
        sl.setContentsMargins(T.SPACE["xl"], T.SPACE["xs"], T.SPACE["xl"], T.SPACE["xs"])
        sl.setSpacing(0)
        self.samples = []
        for i in range(3):
            lbl = QLabel()
            lbl.setObjectName("SampleComment")
            lbl.setWordWrap(True)
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.samples.append(lbl)
            sl.addWidget(lbl)
            if i < 2:
                rule = QFrame()
                rule.setObjectName("HRule")
                rule.setFixedHeight(1)
                sl.addWidget(rule)
        self.empty_sheet = EmptyState(self.tr("No file is open yet."))
        self.empty_sheet.setMinimumHeight(theme.px(200))
        self.empty_sheet.browse.clicked.connect(self.browseRequested)
        self.empty_sheet.sample.clicked.connect(self.sampleRequested)
        self.views = [self.preview, self.samples_sheet, self.empty_sheet]
        for v in self.views:
            lay.addWidget(v)
            v.setVisible(False)
        self.view_group.idClicked.connect(self.set_view)
        lay.addSpacing(T.SPACE["l"])

        # ---- more options (UI_SPEC.md "Advanced panel, collapsed")
        self.more = QToolButton()
        self.more.setObjectName("Disclosure")
        self.more.setText(self.tr("More options"))
        self.more.setCheckable(True)
        self.more.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        lay.addWidget(self.more, 0, Qt.AlignmentFlag.AlignLeft)
        self.options = QWidget()
        og = QGridLayout(self.options)
        og.setContentsMargins(T.SPACE["l"], T.SPACE["s"], 0, 0)
        og.setHorizontalSpacing(T.SPACE["m"])
        og.setVerticalSpacing(T.SPACE["xs"])
        self.threshold = QSpinBox()
        self.threshold.setRange(1, 99)
        self.threshold.setSuffix(" %")
        self.threshold.setAccessibleName(self.tr("Review comments below this confidence"))
        self.prefix = QLineEdit()
        self.prefix.setPlaceholderText(self.tr("none"))
        self.prefix.setMaximumWidth(200)
        self.prefix.setAccessibleName(self.tr("Column name prefix"))
        self.technical = QCheckBox(self.tr("Add technical columns for researchers"))
        rows = [
            (self.tr("Review comments below this confidence"), self.threshold,
             self.tr("Comments below this confidence are marked for review.")),
            (self.tr("Column name prefix"), self.prefix,
             self.tr("Optional. For example, “survey_” gives survey_sentiment_label.")),
            (None, self.technical,
             self.tr("Technical columns for research.")),
        ]
        r = 0
        self.technical_help = None
        for label, w, help_text in rows:
            if label:
                lab = QLabel(label)
                lab.setObjectName("FieldLabel")
                lab.setBuddy(w)
                og.addWidget(lab, r, 0, Qt.AlignmentFlag.AlignTop)
            og.addWidget(w, r, 1, Qt.AlignmentFlag.AlignLeft)
            h = QLabel(help_text)
            h.setObjectName("Secondary")
            h.setWordWrap(True)
            og.addWidget(h, r + 1, 1)
            self.technical_help = h              # the last row's help: the technical columns
            r += 2
        og.setColumnStretch(1, 1)
        self.options.setVisible(False)
        lay.addWidget(self.options)
        lay.addStretch(1)

        self.back_btn = QPushButton(self.tr("Back"))
        self.go_btn = QPushButton(self.tr("Analyze comments"))
        self.go_btn.setProperty("role", "primary")
        self.go_btn.setDefault(True)
        self.estimate = QLabel()                      # "About 15 seconds."
        self.estimate.setObjectName("Secondary")
        bar.addWidget(self.back_btn)
        bar.addStretch(1)
        bar.addWidget(self.estimate)
        bar.addSpacing(T.SPACE["m"])
        bar.addWidget(self.go_btn)

        self.more.toggled.connect(self._toggle)
        self.back_btn.clicked.connect(self.back)
        self.go_btn.clicked.connect(self.analyze)
        self.sheet.currentTextChanged.connect(lambda s: s and self.sheetChanged.emit(s))
        self.column.currentTextChanged.connect(lambda c: c and self.columnChanged.emit(c))
        theme.changed.connect(self._restyle)
        self._restyle()
        self.set_advanced(False)
        self.view_tabs[0].setChecked(True)
        self.set_empty()

    def _restyle(self):
        self.more.setIcon(theme.icon("chevron-down" if self.more.isChecked() else "chevron-right",
                                     "ink_2", 16))

    def _toggle(self, on):
        self.options.setVisible(on)
        self._restyle()
        if on:                       # bring the options into view once they are laid out
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, lambda: self.scroll.ensureWidgetVisible(self.options, 0, 24))

    def set_advanced(self, on: bool):
        """Technical columns are a researcher feature: shown only in advanced mode."""
        self.technical.setVisible(on)
        self.technical_help.setVisible(on)
        if not on:
            self.technical.setChecked(False)

    # ---- the file
    def set_empty(self):
        """No file open: say what this step is for, grey out what cannot be used yet."""
        self.has_file = False
        self.why.setText(self.tr("No file is open yet."))
        for combo in (self.column, self.sheet):
            combo.blockSignals(True)
            combo.clear()
            combo.blockSignals(False)
        self.sheet.setVisible(False)
        self.sheet_l.setVisible(False)
        self.notice.show_lines([])
        for w in (self.column, self.go_btn, self.more, *self.view_tabs):
            w.setEnabled(False)
        self.more.setChecked(False)
        self.caption.setText("")
        self.estimate.setText("")
        self._show_view(2)

    def set_table(self, df):
        self.has_file = True
        for w in (self.column, self.go_btn, self.more, *self.view_tabs):
            w.setEnabled(True)
        head = df.head(PREVIEW_ROWS)
        self.preview.set_frame(list(df.columns), head.values.tolist())
        self.set_view(self.view_group.checkedId())

    def set_view(self, i: int):
        if not self.has_file:
            return
        self.view_tabs[i].setChecked(True)
        self._show_view(i)
        self.caption.setText(
            self.tr("Click a column to choose it.") if i == 0 else
            self.tr("Examples from this column."))

    def _show_view(self, i: int):
        for j, v in enumerate(self.views):
            v.setVisible(j == i)

    def _column_clicked(self, c: int):
        if 0 <= c < self.column.count():
            self.column.setCurrentIndex(c)

    def show_column(self, col: str):
        i = self.column.findText(col)
        self.preview.model.marker = self.tr("comments")
        self.preview.set_picked([i] if i >= 0 else [])

    def set_estimate(self, n: int, rate: float):
        """Before a long analysis: about how long it will take on this computer."""
        secs = n / max(rate, 1.0)
        if n < 1000 or secs < 5:
            text = self.tr("Takes a few seconds.")
        elif secs < 90:
            text = self.tr("About %1 seconds.").replace(
                "%1", f"{max(5, int(round(secs / 5.0)) * 5):,}").replace("%2", f"{n:,}")
        else:
            text = self.tr("About %1 minutes.").replace(
                "%1", f"{max(2, round(secs / 60)):,}").replace("%2", f"{n:,}")
        self.estimate.setText(text)

    def set_samples(self, values: list[str]):
        for lbl, v in zip(self.samples, values + ["", "", ""]):
            lbl.setText(f"“{v}”" if v else "")
            lbl.setVisible(bool(v))


class AnalyzePage(QWidget):
    cancel = Signal()
    resultsRequested = Signal()
    browseRequested = Signal()
    columnRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        lay, bar, _ = page_frame(self)
        self.title = QLabel()
        self.title.setObjectName("Title")
        self.file_line = QLabel()
        self.file_line.setObjectName("Lead")
        self.file_line.setWordWrap(True)
        lay.addWidget(self.title)
        lay.addSpacing(T.SPACE["s"])
        lay.addWidget(self.file_line)
        lay.addSpacing(T.SPACE["xl"])
        self.drawer = CommentDrawer()
        self.drawer.setFocusPolicy(Qt.FocusPolicy.NoFocus)    # not interactive while it fills
        lay.addWidget(self.drawer)
        lay.addSpacing(T.SPACE["l"])
        self.count = QLabel()
        self.count.setObjectName("Heading")
        self.count.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setAccessibleName(self.tr("Analysis progress"))
        lay.addWidget(self.count)
        lay.addSpacing(T.SPACE["m"])
        lay.addWidget(self.bar)
        lay.addSpacing(T.SPACE["l"])
        self.next_btn = QPushButton()                 # idle: the way to the step that comes first
        self.next_btn.setProperty("role", "primary")
        lay.addWidget(self.next_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.next_btn.clicked.connect(lambda: (self.browseRequested if self._idle_has_file is False
                                               else self.columnRequested).emit())
        self._idle_has_file = False
        lay.addStretch(1)
        self.cancel_btn = QPushButton(self.tr("Cancel"))
        self.cancel_btn.setToolTip(self.tr("Stop the analysis (Esc)"))
        self.cancel_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.results_btn = QPushButton(self.tr("See the results"))
        self.results_btn.setProperty("role", "primary")
        bar.addWidget(self.cancel_btn)
        bar.addStretch(1)
        bar.addWidget(self.results_btn)
        self.cancel_btn.clicked.connect(self.cancel)
        self.results_btn.clicked.connect(self.resultsRequested)
        self._records: list[dict] = []
        self.total = 0
        self.set_idle()

    def set_idle(self, has_file: bool = False):
        """Nothing analyzed yet (or a new file opened): what this step does, buttons greyed,
        and one button to the step that comes first."""
        self._records = []
        self._idle_has_file = has_file
        self.title.setText(self.tr("Analyze comments"))
        if has_file:
            self.file_line.setText(self.tr("Your file is open. Check its comments column, then "
                                           "click Analyze comments."))
            self.next_btn.setText(self.tr("Check the column"))
        else:
            self.file_line.setText(self.tr("No analysis yet. Open a file to begin."))
            self.next_btn.setText(self.tr("Choose a file…"))
        self.next_btn.setVisible(True)
        self.drawer.set_data([])
        self.drawer.setVisible(False)
        self.count.setText("")
        self.bar.setToolTip("")
        self.bar.setRange(0, 1)
        self.bar.setValue(0)
        self.cancel_btn.setText(self.tr("Cancel"))
        self.cancel_btn.setEnabled(False)
        self.results_btn.setVisible(False)

    def start(self, file_name: str, total: int):
        self._records = []
        self.total = total
        self.title.setText(self.tr("Analyzing comments"))
        self.file_line.setText(self.tr("%1, %2 comments").replace("%1", file_name)
                               .replace("%2", f"{total:,}"))
        self.bar.setRange(0, max(total, 1))
        self.bar.setValue(0)
        self.drawer.set_data([])
        self.drawer.setVisible(True)
        self.count.setText(self.tr("Getting ready…"))
        self.bar.setToolTip("")
        self.next_btn.setVisible(False)
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.setText(self.tr("Cancel"))
        self.results_btn.setVisible(False)

    def add_batch(self, records: list[dict]):
        self._records.extend(records)
        self.drawer.add_records(records)            # only the new batch, merged in

    def set_progress(self, done: int, total: int, rate: float):
        self.bar.setValue(done)
        left = (total - done) / rate if rate > 0 else 0
        secs, mins = max(1, round(left)), max(1, round(left / 60))
        if left < 90:
            when = (self.tr("about 1 second left") if secs == 1 else
                    self.tr("about %1 seconds left").replace("%1", f"{secs:,}"))
        else:
            when = (self.tr("about 1 minute left") if mins == 1 else
                    self.tr("about %1 minutes left").replace("%1", f"{mins:,}"))
        self.count.setText(self.tr("%1 of %2 comments analyzed, %3.").replace("%1", f"{done:,}")
                           .replace("%2", f"{total:,}").replace("%3", when if done < total else
                                                                self.tr("finishing")))
        self.bar.setToolTip(self.tr("About %1 comments per second").replace("%1", f"{rate:,.0f}"))

    def finished(self, n: int):
        """Analysis complete: the page keeps the finished drawer, for coming back to it."""
        self.title.setText(self.tr("Analysis complete"))
        self.bar.setRange(0, max(n, 1))
        self.bar.setValue(max(n, 1))
        self.count.setText(self.tr("All %1 comments analyzed.").replace("%1", f"{n:,}"))
        self.cancel_btn.setEnabled(False)
        self.results_btn.setVisible(True)

    def cancelled(self):
        self.title.setText(self.tr("Analysis cancelled"))
        self.count.setText(self.tr("The analysis was cancelled. Your file is unchanged."))
        self.bar.setToolTip("")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.setText(self.tr("Cancel"))
        self.results_btn.setVisible(False)

    def cancelling(self):
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.setText(self.tr("Cancelling…"))
