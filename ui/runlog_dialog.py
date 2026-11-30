"""The run log window (UI_SPEC.md "Run log"): what the program did on this computer, newest
first, with the full detail of the selected entry and Copy details. It never shows or stores the
text of a comment."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QHeaderView, QPlainTextEdit, QSplitter,
                               QTableWidget, QTableWidgetItem)

from app import runlog
from app.paths import log_dir
from app.ui.dialogs import Dialog


class RunLogDialog(Dialog):
    def __init__(self, parent):
        super().__init__(parent, self.tr("Run log"), self.tr(
            "Select an entry and click Copy details to report a problem."))
        scr = parent.screen().availableGeometry() if parent is not None and parent.screen() else None
        self.resize(860 if scr is None else min(860, scr.width() - 80),
                    600 if scr is None else min(600, scr.height() - 80))
        self.entries = runlog.read()
        split = QSplitter(Qt.Orientation.Vertical)
        self.table = QTableWidget(len(self.entries), 2)
        self.table.setHorizontalHeaderLabels([self.tr("When"), self.tr("What happened")])
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        hh = self.table.horizontalHeader()
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 170)
        for r, e in enumerate(self.entries):
            self.table.setItem(r, 0, QTableWidgetItem(str(e.get("time", ""))))
            self.table.setItem(r, 1, QTableWidgetItem(runlog.summary(e)))
        self.detail = QPlainTextEdit()
        self.detail.setObjectName("LogDetail")
        self.detail.setReadOnly(True)
        self.detail.setPlaceholderText(self.tr("Choose an entry to see its details."))
        split.addWidget(self.table)
        split.addWidget(self.detail)
        split.setSizes([300, 200])
        self.body.addWidget(split, 1)
        self.table.itemSelectionChanged.connect(self._selected)
        self.folder = self.add_button(self.tr("Open the log folder"), "link", left=True)
        self.folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(log_dir()))))
        self.copy = self.add_button(self.tr("Copy details"))
        self.copy.clicked.connect(self.copy_details)
        self.copy.setEnabled(False)
        close = self.add_button(self.tr("Close"), "primary")
        close.setDefault(True)
        close.clicked.connect(self.accept)
        if self.entries:
            self.table.selectRow(0)

    def _selected(self):
        rows = self.table.selectionModel().selectedRows()
        e = self.entries[rows[0].row()] if rows else None
        self.detail.setPlainText(runlog.details(e) if e else "")
        self.copy.setEnabled(e is not None)

    def copy_details(self):
        QGuiApplication.clipboard().setText(self.detail.toPlainText())
        self.copy.setText(self.tr("Copied"))
        QTimer.singleShot(2000, lambda: self.copy.setText(self.tr("Copy details")))
