"""Shared dialog pieces (DESIGN.md "Dialogs"): one frame for every dialog, the error dialog with
Copy details (UI_SPEC.md "File handling rules"), and a confirmation helper.

Every error the program shows goes through show_error(): the title and message come from the
catalogue (app/errors.py), the technical detail goes to the run log and to Copy details, never
into the message.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton,
                               QVBoxLayout, QWidget)

from app import errors, runlog
from app.theme import tokens as T
from app.theme.theme import FocusRing


class Dialog(QDialog):
    """Title, an optional lead sentence, a body, and a row of buttons on the right."""

    def __init__(self, parent, title: str, lead: str = ""):
        super().__init__(parent)
        self.setObjectName("Dialog")
        self.setWindowTitle(title)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(T.SPACE["xl"], T.SPACE["xl"], T.SPACE["xl"], T.SPACE["l"])
        outer.setSpacing(T.SPACE["m"])
        self.title = QLabel(title)
        self.title.setObjectName("DialogTitle")
        outer.addWidget(self.title)
        self.lead = QLabel(lead)
        self.lead.setObjectName("Lead")
        self.lead.setWordWrap(True)
        self.lead.setVisible(bool(lead))
        outer.addWidget(self.lead)
        self.body = QVBoxLayout()
        self.body.setSpacing(T.SPACE["m"])
        outer.addLayout(self.body, 1)
        rule = QFrame()
        rule.setObjectName("HRule")
        rule.setFixedHeight(1)
        outer.addWidget(rule)
        self.buttons = QHBoxLayout()
        self.buttons.setSpacing(T.SPACE["s"])
        self.buttons_left = QHBoxLayout()
        self.buttons_left.setSpacing(T.SPACE["s"])
        self.buttons.addLayout(self.buttons_left)
        self.buttons.addStretch(1)
        outer.addLayout(self.buttons)
        self.focus_ring = FocusRing(self)

    def add_button(self, text: str, role: str | None = None, left: bool = False) -> QPushButton:
        b = QPushButton(text)
        if role:
            b.setProperty("role", role)
        (self.buttons_left if left else self.buttons).addWidget(b)
        return b


class ErrorDialog(Dialog):
    def __init__(self, parent, key: str, detail: str = ""):
        super().__init__(parent, errors.title(key))
        self.key, self.detail = key, detail
        self.entry = runlog.write("error", key=key, title=errors.title(key),
                                  message=errors.raw_message(key), detail=detail)
        msg = QLabel(errors.message(key))
        msg.setObjectName("DialogMessage")
        msg.setWordWrap(True)
        msg.setMinimumWidth(420)
        msg.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.body.addWidget(msg)
        self.message_label = msg
        self.copy = self.add_button(self.tr("Copy details"), left=True)
        self.copy.clicked.connect(self.copy_details)
        ok = self.add_button(self.tr("OK"), "primary")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)

    def copy_details(self):
        QGuiApplication.clipboard().setText(runlog.details(self.entry))
        self.copy.setText(self.tr("Copied"))
        QTimer.singleShot(2000, lambda: self.copy.setText(self.tr("Copy details")))


def show_error(parent: QWidget, err, detail: str = "") -> ErrorDialog:
    """Show a catalogue error: `err` is a ProgramError or a catalogue key."""
    key = getattr(err, "key", err)
    detail = getattr(err, "detail", detail) or detail
    box = ErrorDialog(parent, key, detail)
    box.exec()
    return box


def confirm(parent: QWidget, title: str, text: str, yes: str, no: str = "") -> bool:
    """A yes/no question with buttons named for what they do. True only for `yes`."""
    box = QMessageBox(QMessageBox.Icon.Question, title, text, parent=parent)
    y = box.addButton(yes, QMessageBox.ButtonRole.AcceptRole)
    box.addButton(no or QMessageBox.tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(y)
    box.exec()
    return box.clickedButton() is y


def inform(parent: QWidget, title: str, text: str) -> None:
    box = QMessageBox(QMessageBox.Icon.Information, title, text, parent=parent)
    box.exec()
