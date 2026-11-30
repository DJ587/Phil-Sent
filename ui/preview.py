"""A small preview of a table: the first rows of a file with some columns picked out.

Used twice: on Check the column, where every column of the file is shown and the comments
column is picked out (click another to choose it), and in Save results, where the columns the
program adds are picked out, so the user sees what the saved file will look like and where the
new columns go. Picked-out columns carry a tint AND a word in their header ("comments", "new"),
so colour is never the only signal. Only a few rows are held, so it is instant on any file."""
from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QAbstractItemView, QFrame, QHeaderView, QTableView, QVBoxLayout

from app.theme import tokens as T
from app.theme.theme import theme

ROW_HEIGHT = 32


def cell_text(v) -> str:
    return " ".join(str("" if v is None else v).split())


class PreviewModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.columns: list[str] = []
        self.rows: list[list[str]] = []
        self.picked: set[int] = set()
        self.marker = ""

    def set_frame(self, columns, rows, picked=(), marker=""):
        self.beginResetModel()
        self.columns = [str(c) for c in columns]
        self.rows = [[cell_text(v) for v in r] for r in rows]
        self.picked, self.marker = set(picked), marker
        self.endResetModel()

    def set_picked(self, picked):
        self.picked = set(picked)
        self.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, max(0, len(self.columns) - 1))
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, len(self.columns) - 1))

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.columns)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        picked = index.column() in self.picked
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return self.rows[index.row()][index.column()]
        if role == Qt.ItemDataRole.BackgroundRole and picked:
            return QColor(theme.t["selected"])
        if role == Qt.ItemDataRole.ForegroundRole:
            return QColor(theme.t["ink"] if picked or not self.picked else theme.t["ink_2"])
        if role == Qt.ItemDataRole.FontRole and picked:
            return theme.ui_font(T.TYPE["body"], 500)
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation != Qt.Orientation.Horizontal or section >= len(self.columns):
            return None
        picked = section in self.picked
        if role == Qt.ItemDataRole.DisplayRole:
            name = self.columns[section]
            return f"{name}  ({self.marker})" if picked and self.marker else name
        if role == Qt.ItemDataRole.FontRole:
            return theme.ui_font(T.TYPE["small"], 700 if picked else 500)
        if role == Qt.ItemDataRole.ForegroundRole:
            return QColor(theme.t["ink"] if picked else theme.t["ink_2"])
        if role == Qt.ItemDataRole.BackgroundRole and picked:
            return QColor(theme.t["selected"])
        return None


class TablePreview(QFrame):
    columnClicked = Signal(int)

    def __init__(self, rows_shown: int = 6, parent=None, cap: int = 240, picked_cap: int = 380):
        super().__init__(parent)
        self.setObjectName("Sheet")
        self.rows_shown = rows_shown
        self.cap, self.picked_cap = cap, picked_cap
        from PySide6.QtWidgets import QSizePolicy
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.model = PreviewModel(self)
        self.table = QTableView()
        self.table.setObjectName("PreviewTable")
        self.table.setModel(self.model)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(theme.px(ROW_HEIGHT))
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.table.setShowGrid(True)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        hh = self.table.horizontalHeader()
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        hh.setHighlightSections(False)
        hh.setStretchLastSection(True)
        hh.sectionClicked.connect(self.columnClicked)
        self.table.clicked.connect(lambda ix: self.columnClicked.emit(ix.column()))
        lay.addWidget(self.table)
        theme.changed.connect(self.table.viewport().update)

    def set_frame(self, columns, rows, picked=(), marker="", wide=()):
        self.model.set_frame(columns, rows, picked, marker)
        fm = self.table.fontMetrics()
        for c, name in enumerate(self.model.columns):
            longest = max([fm.horizontalAdvance(name) + 70] +
                          [fm.horizontalAdvance(r[c]) + 24 for r in self.model.rows[:self.rows_shown]])
            cap = self.picked_cap if c in wide or c in self.model.picked else self.cap
            self.table.setColumnWidth(c, max(90, min(cap, longest)))
        self._fit_height()

    def _fit_height(self):
        """Exactly the rows shown, plus room for a scroll bar only when the columns overflow."""
        n = min(len(self.model.rows), self.rows_shown)
        overflow = self.table.horizontalHeader().length() > max(1, self.width() - 2)
        sb = self.table.horizontalScrollBar().sizeHint().height() if overflow else 0
        self.table.setFixedHeight(self.table.horizontalHeader().sizeHint().height()
                                  + theme.px(ROW_HEIGHT) * max(n, 1) + sb + 2)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._fit_height()

    def set_picked(self, picked):
        picked = list(picked)
        self.model.set_picked(picked)
        for c in picked:
            if self.table.columnWidth(c) < 160:
                self.table.setColumnWidth(c, 160)
        self._fit_height()
        self._last_picked = max(picked) if picked else None
        self.scroll_to_picked()

    def scroll_to_picked(self):
        """Bring the picked columns into view (again once the window has its real size)."""
        c = getattr(self, "_last_picked", None)
        if c is None:
            return
        if c == self.model.columnCount() - 1:
            bar = self.table.horizontalScrollBar()
            bar.setValue(bar.maximum())
        elif self.model.rowCount():
            self.table.scrollTo(self.model.index(0, c))

    def showEvent(self, ev):
        super().showEvent(ev)
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self.scroll_to_picked)
