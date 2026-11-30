"""The slang and emoji list editor (UI_SPEC.md "Slang and emoji lists"; PHASE_C.md M4).

The lists tell the program how to read slang and emoji it never learned. Any edit changes its
labels relative to the evaluated model, so: the editor says so before anything is used, asks for
explicit confirmation, the lists are kept under %LOCALAPPDATA% (app/lexicons.py), the window
shows a persistent "changed lists" indicator, and every export records the lists' hashes.

What the editor checks, through the loader (the one module that touches the model):
  - a slang entry is cleaned exactly as comments are cleaned, and the user is told if that
    changed what they typed;
  - an entry for a word the program learned in training is marked "Not used": slots apply only
    to words it never saw (SoftGatedMoE.apply_slots), so such an entry silently does nothing;
  - an entry whose meaning the program does not know (an imported file can contain one) is
    marked the same way;
  - an emoji is named exactly as normalize() names it, skin tones and joiners removed.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QComboBox, QFileDialog,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton,
                               QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from app import model_loader as ML
from app.lexicons import ListError, read_list_file, write_list_file
from app.theme import tokens as T
from app.ui import dialogs
from app.ui.dialogs import Dialog


def _emoji_words(name: str) -> str:
    return name.removeprefix("emj_").replace("_", " ")


class ListPane(QWidget):
    changed = Signal()

    def __init__(self, kind: str, entries: dict, loaded, parent=None):
        super().__init__(parent)
        self.kind, self.loaded = kind, loaded
        self.entries = dict(entries)
        if kind == "slang":
            self.choices = [(ML.SLANG_SLOTS[0], self.tr("Positive slang")),
                            (ML.SLANG_SLOTS[1], self.tr("Negative slang")),
                            (ML.SLANG_SLOTS[2], self.tr("Sarcasm marker")),
                            (ML.SLANG_SLOTS[3], self.tr("Intensifier"))]
            heads = [self.tr("Word or phrase"), self.tr("Counts as"), self.tr("Note")]
            hint = self.tr("Find or add a word or phrase")
        else:
            self.choices = [(ML.EMOJI_SLOTS[0], self.tr("Positive")),
                            (ML.EMOJI_SLOTS[1], self.tr("Negative"))]
            heads = [self.tr("Emoji"), self.tr("Name"), self.tr("Counts as"), self.tr("Note")]
            hint = self.tr("Paste an emoji to find or add it")
        self.choices = [(v, w) for v, w in self.choices if ML.known_target(loaded, v, kind)]
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, T.SPACE["m"], 0, 0)
        lay.setSpacing(T.SPACE["s"])
        row = QHBoxLayout()
        row.setSpacing(T.SPACE["s"])
        self.field = QLineEdit()
        self.field.setPlaceholderText(hint)
        self.field.setAccessibleName(hint)
        self.field.textChanged.connect(self._filter)
        self.field.returnPressed.connect(self.add_typed)
        self.choice = QComboBox()
        self.choice.setAccessibleName(self.tr("Counts as"))
        for v, w in self.choices:
            self.choice.addItem(w, v)
        self.add = QPushButton(self.tr("Add"))
        self.add.clicked.connect(self.add_typed)
        row.addWidget(self.field, 1)
        row.addWidget(QLabel(self.tr("counts as")))
        row.addWidget(self.choice)
        row.addWidget(self.add)
        self.add.setEnabled(bool(self.choices))
        lay.addLayout(row)
        self.message = QLabel()
        self.message.setObjectName("InlineNote")
        self.message.setWordWrap(True)
        self.message.hide()
        lay.addWidget(self.message)
        self.table = QTableWidget(0, len(heads))
        self.table.setHorizontalHeaderLabels(heads)
        self.table.verticalHeader().hide()
        from app.theme.theme import theme
        self.table.verticalHeader().setDefaultSectionSize(theme.px(36))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        hh = self.table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        last = len(heads) - 1
        for c in range(len(heads)):
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.Stretch if c == last
                                    else QHeaderView.ResizeMode.Interactive)
        widths = [200, 170] if kind == "slang" else [70, 220, 130]
        for c, wd in enumerate(widths):
            self.table.setColumnWidth(c, wd)
        lay.addWidget(self.table, 1)
        foot = QHBoxLayout()
        self.remove = QPushButton(self.tr("Remove selected"))
        self.remove.clicked.connect(self.remove_selected)
        self.count = QLabel()
        self.count.setObjectName("Secondary")
        foot.addWidget(self.remove)
        foot.addStretch(1)
        foot.addWidget(self.count)
        lay.addLayout(foot)
        self.rebuild()

    # ------------------------------------------------------------------ table
    def _note(self, key: str, target: str) -> str:
        if not ML.known_target(self.loaded, target, self.kind):
            return self.tr("Not used: “%1” is not a known label").replace("%1", target)
        if self.kind == "slang" and key in self._known:
            return self.tr("Not used: already known")
        return ""

    def rebuild(self, select: str | None = None):
        self._known = ML.known_terms(self.loaded, self.entries) if self.kind == "slang" else set()
        keys = sorted(self.entries)
        self.combos = {}
        t = self.table
        t.setRowCount(0)
        t.setRowCount(len(keys))
        for r, key in enumerate(keys):
            target = self.entries[key]
            cells = ([key] if self.kind == "slang"
                     else [ML.emoji_char(key), _emoji_words(key)])
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                it.setData(Qt.ItemDataRole.UserRole, key)
                t.setItem(r, c, it)
            combo = QComboBox()
            combo.setAccessibleName(self.tr("Counts as, for %1").replace("%1", cells[-1]))
            for v, w in self.choices:
                combo.addItem(w, v)
            if combo.findData(target) < 0:
                combo.addItem(target, target)          # an imported meaning, shown as it is
            combo.setCurrentIndex(combo.findData(target))
            combo.currentIndexChanged.connect(lambda _i, k=key, cb=combo: self._set(k, cb.currentData()))
            holder = QWidget()                          # keeps the box inside the row's rules
            holder.setObjectName("CellHolder")
            hl = QHBoxLayout(holder)
            hl.setContentsMargins(0, 3, T.SPACE["m"], 3)
            hl.addWidget(combo)
            t.setCellWidget(r, len(cells), holder)
            self.combos[key] = combo
            note = QTableWidgetItem(self._note(key, target))
            note.setData(Qt.ItemDataRole.UserRole, key)
            t.setItem(r, len(cells) + 1, note)
        self.count.setText(self.tr("%1 entries").replace("%1", f"{len(keys):,}"))
        self._filter(self.field.text())
        if select is not None and select in self.entries:
            r = keys.index(select)
            t.setRowHidden(r, False)
            t.selectRow(r)
            t.scrollToItem(t.item(r, 0))

    def _set(self, key, target):
        if self.entries.get(key) != target:
            self.entries[key] = target
            self.rebuild(select=key)
            self.changed.emit()

    def _filter(self, text: str):
        text = text.strip().lower()
        names = ML.emoji_names_in(text) if self.kind == "emoji" else []
        for r in range(self.table.rowCount()):
            key = self.table.item(r, 0).data(Qt.ItemDataRole.UserRole)
            if not text:
                show = True
            elif self.kind == "emoji" and names:
                show = key in names
            else:
                show = text in (key if self.kind == "slang" else _emoji_words(key))
            self.table.setRowHidden(r, not show)

    def say(self, text: str):
        self.message.setText(text)
        self.message.setVisible(bool(text))

    # ------------------------------------------------------------------ editing
    def add_typed(self):
        text = self.field.text()
        target = self.choice.currentData()
        if self.kind == "slang":
            chk = ML.check_slang_term(self.loaded, text)
            if chk["problem"] == "empty":
                self.say(self.tr("Type a word or phrase first."))
                return
            if chk["problem"] == "letters":
                self.say(self.tr("Use letters only."))
                return
            key = chk["key"]
            if key in self.entries:
                self.say(self.tr("“%1” is already in the list.").replace("%1", key))
                self.rebuild(select=key)
                return
            self.entries[key] = target
            notes = []
            if chk["changed"]:
                notes.append(self.tr("Kept as “%1”.").replace("%1", key))
            if chk["known"]:
                notes.append(self.tr("“%1” is already known, so this entry will not be used.").replace("%1", key))
            self.say(" ".join(notes) or self.tr("Added “%1”.").replace("%1", key))
        else:
            names = ML.emoji_names_in(text)
            if not names:
                self.say(self.tr("Paste an emoji first. You can copy one from a comment."))
                return
            if len(names) > 1:
                self.say(self.tr("That is %1 emoji. Add them one at a time.").replace("%1", str(len(names))))
                return
            key = names[0]
            if key in self.entries:
                self.say(self.tr("%1 is already in the list.").replace("%1", _emoji_words(key)))
                self.rebuild(select=key)
                return
            self.entries[key] = target
            self.say(self.tr("Added %1.").replace("%1", _emoji_words(key)))
        self.field.blockSignals(True)
        self.field.clear()
        self.field.blockSignals(False)
        self.rebuild(select=key)
        self.changed.emit()

    def remove_selected(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        keys = [self.table.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in rows]
        for k in keys:
            self.entries.pop(k, None)
        if keys:
            self.say(self.tr("Removed %1 entries.").replace("%1", str(len(keys))) if len(keys) > 1
                     else self.tr("Removed one entry."))
            self.rebuild()
            self.changed.emit()

    def set_entries(self, entries: dict):
        self.entries = dict(entries)
        self.say("")
        self.rebuild()
        self.changed.emit()


class ListEditor(Dialog):
    """Returns, after exec(), `outcome`: None (nothing to do) or (slang, emoji), each a dict that
    differs from the shipped list, or None for "as shipped"."""

    def __init__(self, parent, loaded, shipped: tuple[dict, dict]):
        super().__init__(parent, self.tr("Slang and emoji lists"), self.tr(
            "Slang and emoji not learned in training. Changes affect the labels."))
        scr = parent.screen().availableGeometry() if parent is not None and parent.screen() else None
        self.resize(860 if scr is None else min(860, scr.width() - 80),
                    620 if scr is None else min(620, scr.height() - 80))
        self.loaded = loaded
        self.shipped = shipped
        current = ML.shipped_lists(loaded)            # the lists the program uses now
        self.start = current
        self.outcome = None
        tabs = QHBoxLayout()
        tabs.setSpacing(0)
        self.group = QButtonGroup(self)
        self.stack = QStackedWidget()
        self.panes = {}
        for i, (kind, entries) in enumerate((("slang", current[0]), ("emoji", current[1]))):
            b = QPushButton()
            b.setProperty("role", "filter")
            b.setCheckable(True)
            self.group.addButton(b, i)
            tabs.addWidget(b)
            pane = ListPane(kind, entries, loaded)
            pane.changed.connect(self._update)
            self.stack.addWidget(pane)
            self.panes[kind] = (b, pane)
        tabs.addStretch(1)
        bar = QWidget()
        bar.setObjectName("TabBar")
        bar.setLayout(tabs)
        self.body.addWidget(bar)
        self.body.addWidget(self.stack, 1)
        self.group.idClicked.connect(self.stack.setCurrentIndex)
        self.panes["slang"][0].setChecked(True)
        self.state = QLabel()
        self.state.setObjectName("Secondary")
        self.state.setWordWrap(True)
        self.body.addWidget(self.state)

        self.import_b = self.add_button(self.tr("Import a list…"), "link", left=True)
        self.export_b = self.add_button(self.tr("Export this list…"), "link", left=True)
        self.import_b.clicked.connect(self.import_list)
        self.export_b.clicked.connect(self.export_list)
        self.restore_b = self.add_button(self.tr("Restore the lists that ship"))
        self.restore_b.clicked.connect(self.restore)
        cancel = self.add_button(self.tr("Cancel"))
        cancel.clicked.connect(self.reject)
        self.use = self.add_button(self.tr("Use these lists"), "primary")
        self.use.clicked.connect(self.use_lists)
        self._update()

    def pane(self) -> ListPane:
        return self.stack.currentWidget()

    def lists(self) -> tuple[dict, dict]:
        return self.panes["slang"][1].entries, self.panes["emoji"][1].entries

    def _update(self):
        slang, emoji = self.lists()
        self.panes["slang"][0].setText(self.tr("Slang words  %1").replace("%1", f"{len(slang):,}"))
        self.panes["emoji"][0].setText(self.tr("Emoji  %1").replace("%1", f"{len(emoji):,}"))
        as_shipped = (slang, emoji) == self.shipped
        pending = (slang, emoji) != self.start
        self.restore_b.setEnabled(not as_shipped)
        self.use.setEnabled(pending)
        if as_shipped:
            self.state.setText(self.tr("Original lists."))
        else:
            parts = [w for w, d, s in ((self.tr("slang"), slang, self.shipped[0]),
                                       (self.tr("emoji"), emoji, self.shipped[1])) if d != s]
            self.state.setText(self.tr("Changed: %1 list.")
                               .replace("%1", self.tr(" and ").join(parts)))

    def restore(self):
        self.panes["slang"][1].set_entries(self.shipped[0])
        self.panes["emoji"][1].set_entries(self.shipped[1])

    def use_lists(self) -> bool:
        slang, emoji = self.lists()
        out = (None if slang == self.shipped[0] else dict(slang),
               None if emoji == self.shipped[1] else dict(emoji))
        if out != (None, None) and not dialogs.confirm(
                self, self.tr("Use the changed lists?"),
                self.tr("Labels will differ from the tested version. Saved files record the change."),
                self.tr("Use the changed lists")):
            return False
        self.outcome = out
        self.accept()
        return True

    # ------------------------------------------------------------------ files
    def import_list(self):
        path, _ = QFileDialog.getOpenFileName(self, self.tr("Import a list"), "",
                                              self.tr("Lists (*.json);;All files (*.*)"))
        if path:
            self.import_from(path)

    def import_from(self, path: str) -> bool:
        kind = self.pane().kind
        try:
            data = read_list_file(path, kind)
        except ListError as e:
            dialogs.show_error(self, e)
            return False
        self.pane().set_entries(data)
        self.pane().say(self.tr("Imported %1 entries. Check them, then click Use these lists.")
                        .replace("%1", f"{len(data):,}"))
        return True

    def export_list(self):
        kind = self.pane().kind
        name = "slang_slots.json" if kind == "slang" else "emoji_slots.json"
        path, _ = QFileDialog.getSaveFileName(self, self.tr("Export this list"), name,
                                              self.tr("Lists (*.json)"))
        if path:
            self.export_to(path)

    def export_to(self, path: str) -> bool:
        from app.fileio import FileError
        try:
            write_list_file(path, self.pane().entries)
        except FileError as e:
            dialogs.show_error(self, e)
            return False
        self.pane().say(self.tr("Exported to %1.").replace("%1", path))
        return True
