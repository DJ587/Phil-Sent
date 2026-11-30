"""Settings (UI_SPEC.md "Settings"), opened from the cog in the top right corner (Ctrl+,).

Each setting has one plain sentence under it:
  - Appearance: Dark (the default), Light, or Match Windows; text size (Normal, Large, Larger,
    on top of Windows' own text size); language (English or Filipino);
  - Saved results: only the sentiment label (the default), or the label with details;
  - Recent files: list them or not, and clear the list;
  - Advanced mode (off by default): shows the researcher tools, Model information (with the slang
    and emoji lists and replacing the model file), technical columns and technical details;
  - Problems: the run log, for sending details to the team.
The per-file choices (review threshold, column-name prefix) stay in More options on the column
step, where they are recorded with each analysis."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QRadioButton, QScrollArea, QVBoxLayout, QWidget)

from app import settings
from app.theme import tokens as T
from app.ui.dialogs import Dialog


class SettingsDialog(Dialog):
    modelInfoRequested = Signal()
    runLogRequested = Signal()

    def __init__(self, parent):
        super().__init__(parent, self.tr("Settings"))
        self.setMinimumWidth(600)
        scr = parent.screen().availableGeometry() if parent is not None and parent.screen() else None
        self.resize(640, 620 if scr is None else min(620, scr.height() - 80))
        scroll = QScrollArea()
        scroll.setObjectName("DialogScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("DialogInner")
        b = QVBoxLayout(inner)
        b.setContentsMargins(0, 0, T.SPACE["m"], 0)
        b.setSpacing(T.SPACE["s"])
        scroll.setWidget(inner)
        self.body.addWidget(scroll, 1)

        b.addWidget(self._heading(self.tr("Appearance")))
        self.themes = self._radios(b, "theme", (("dark", self.tr("Dark")), ("light", self.tr("Light")),
                                                ("system", self.tr("Match Windows"))))
        b.addSpacing(T.SPACE["s"])
        b.addWidget(self._subheading(self.tr("Text size")))
        self.text_size = self._radios(b, "text_size", (("normal", self.tr("Normal")),
                                                       ("large", self.tr("Large")),
                                                       ("larger", self.tr("Larger"))))
        b.addWidget(self._note(self.tr("Windows text size is also applied.")))
        b.addSpacing(T.SPACE["s"])
        b.addWidget(self._subheading(self.tr("Language")))
        self.language = self._radios(b, "language", (("en", "English"), ("fil", "Filipino")))
        b.addWidget(self._note(self.tr("Text size and language apply after a restart.")))
        b.addSpacing(T.SPACE["m"])

        b.addWidget(self._heading(self.tr("Saved results")))
        self.detail = self._radios(b, "output_detail", (
            ("label", self.tr("Sentiment label only")),
            ("details", self.tr("Label with confidence, language and review columns"))))
        b.addSpacing(T.SPACE["m"])

        b.addWidget(self._heading(self.tr("Recent files")))
        self.remember = QCheckBox(self.tr("Show recent files"))
        self.remember.setChecked(bool(settings.get("remember_recent")))
        b.addWidget(self.remember)
        b.addWidget(self._note(self.tr("Turn off on shared computers.")))
        row = QHBoxLayout()
        self.clear = QPushButton(self.tr("Clear the list"))
        self.clear.clicked.connect(self._clear)
        self.cleared = QLabel()
        self.cleared.setObjectName("Secondary")
        row.addWidget(self.clear)
        row.addWidget(self.cleared)
        row.addStretch(1)
        b.addLayout(row)
        b.addSpacing(T.SPACE["m"])

        b.addWidget(self._heading(self.tr("Advanced mode")))
        self.advanced = QCheckBox(self.tr("Show researcher tools"))
        self.advanced.setChecked(bool(settings.get("advanced")))
        b.addWidget(self.advanced)
        b.addWidget(self._note(self.tr(
            "Model information, word lists and technical details.")))
        row = QHBoxLayout()
        self.info_btn = QPushButton(self.tr("Open Model information"))
        self.info_btn.clicked.connect(self._model_info)
        row.addWidget(self.info_btn)
        row.addStretch(1)
        b.addLayout(row)
        self.advanced.toggled.connect(self.info_btn.setEnabled)
        self.info_btn.setEnabled(self.advanced.isChecked())
        b.addSpacing(T.SPACE["m"])

        b.addWidget(self._heading(self.tr("Help")))
        row = QHBoxLayout()
        self.tour_btn = QPushButton(self.tr("Show the tour again"))
        self.tour_btn.clicked.connect(self._tour)
        row.addWidget(self.tour_btn)
        row.addStretch(1)
        b.addLayout(row)
        b.addSpacing(T.SPACE["m"])
        b.addWidget(self._heading(self.tr("If something goes wrong")))
        b.addWidget(self._note(self.tr("Use the run log to report a problem.")))
        row = QHBoxLayout()
        self.log_btn = QPushButton(self.tr("See the run log"))
        self.log_btn.clicked.connect(self._run_log)
        row.addWidget(self.log_btn)
        row.addStretch(1)
        b.addLayout(row)
        b.addStretch(1)

        cancel = self.add_button(self.tr("Cancel"))
        cancel.clicked.connect(self.reject)
        ok = self.add_button(self.tr("Save settings"), "primary")
        ok.setDefault(True)
        ok.clicked.connect(self.save)
        self.next_action = None
        self.needs_restart = False

    def _heading(self, text):
        h = QLabel(text)
        h.setObjectName("Heading")
        return h

    def _subheading(self, text):
        h = QLabel(text)
        h.setObjectName("FieldLabel")
        return h

    def _note(self, text):
        n = QLabel(text)
        n.setObjectName("Secondary")
        n.setWordWrap(True)
        return n

    def _radios(self, layout, key, options) -> QButtonGroup:
        group = QButtonGroup(self)
        current = settings.get(key)
        for i, (value, text) in enumerate(options):
            rb = QRadioButton(text)
            rb.setProperty("key", value)
            group.addButton(rb, i)
            layout.addWidget(rb)
            if current == value:
                rb.setChecked(True)
        if group.checkedButton() is None:
            group.button(0).setChecked(True)
        return group

    def _clear(self):
        settings.clear_recent()
        self.cleared.setText(self.tr("Cleared."))

    def chosen_theme(self) -> str:
        return self.themes.checkedButton().property("key")

    def save(self):
        size = self.text_size.checkedButton().property("key")
        lang = self.language.checkedButton().property("key")
        self.needs_restart = (size != settings.get("text_size") or lang != settings.get("language"))
        settings.put("text_size", size)
        settings.put("language", lang)
        settings.put("theme", self.chosen_theme())
        settings.put("output_detail", self.detail.checkedButton().property("key"))
        settings.put("remember_recent", self.remember.isChecked())
        settings.put("advanced", self.advanced.isChecked())
        if not self.remember.isChecked():
            settings.clear_recent()
        self.accept()

    def _model_info(self):
        self.next_action = "model_info"
        self.save()

    def _run_log(self):
        self.next_action = "run_log"
        self.save()

    def _tour(self):
        self.next_action = "tour"
        self.save()
