"""The application shell (DESIGN.md "Layout", "Shell") and the flow between the four steps
(UI_SPEC.md): Welcome, Check the column, Analyze, Review and save. Any step can be opened from
the step bar at any time; a step with nothing to show yet says what to do first. Settings is
the cog in the top right corner. The footer holds the privacy line, the persistent indicators
for changed lists and a replacement model file, and, in advanced mode only, the link to Model
information (where the researcher features start)."""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QThread, QTimer, QUrl, Qt
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtCore import QSize
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QHBoxLayout, QLabel,
                               QMainWindow, QMessageBox, QPushButton, QStackedWidget,
                               QToolButton, QVBoxLayout, QWidget)

from app import constants as C
from app import autosave, lexicons, runlog, settings
from app.fileio import (FileError, about_path_for, looks_like_numbers_or_dates, propose_text_column,
                        read_table, write_about_text, write_csv, write_xlsx)
from app.output import added_columns, append_outputs, needs_review
from app.theme import tokens as T
from app.theme.theme import FocusRing, resource_dir, theme
from app.ui import dialogs
from app.ui.results import ResultsPage
from app.ui.step_indicator import PAD as STEP_PAD
from app.ui.step_indicator import StepIndicator
from app.ui.steps import AnalyzePage, ColumnPage
from app.ui.welcome import WelcomePage
from app.worker import LabelWorker, ModelLoadWorker, TaskWorker

SAMPLE = "sample_comments.csv"


def start_detached(proc) -> bool:
    """Start a prepared QProcess on its own (it outlives this program); True if it started.
    PySide6 returns a bool here, or (bool, pid); tests/app/test_restart.py replaces this."""
    r = proc.startDetached()
    return bool(r[0] if isinstance(r, tuple) else r)


class FooterWatch(QObject):
    """The footer draws its rule only while it holds something (a busy line, a changed-program
    indicator, Model information in advanced mode); empty, it reads as margin. Its height never
    changes, so nothing on the page moves when an item comes and goes (D-42)."""

    def __init__(self, footer, items):
        super().__init__(footer)
        self.footer, self.items = footer, items
        for w in items:
            w.installEventFilter(self)
        self.update()

    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.Type.ShowToParent, QEvent.Type.HideToParent):
            self.update()
        return False

    def update(self):
        empty = not any(w.isVisibleTo(self.footer) for w in self.items)
        if self.footer.property("empty") != empty:
            self.footer.setProperty("empty", empty)
            self.footer.style().unpolish(self.footer)
            self.footer.style().polish(self.footer)


class Shell(QMainWindow):
    def __init__(self, startup_marker: str | None = None, t_process: float | None = None):
        super().__init__()
        self.setWindowTitle(C.APP_DISPLAY_NAME)
        self.setMinimumSize(*T.MIN_WINDOW)
        # the marker also says which process this is and where a one-file build unpacked it
        # (tests/app/check_restart.py tells a restarted copy from the one that started it)
        self._marker, self._t_process = startup_marker, t_process
        self._marks = {"pid": os.getpid(), "unpacked_to": getattr(sys, "_MEIPASS", None)}
        self.base = None            # LoadedModel: the model file as loaded
        self.loaded = None          # LoadedModel in use: the base with the user's lists, if any
        self.run_loaded = None      # the LoadedModel that produced the results on screen
        self.table = None           # LoadedTable
        self.column = None
        self.records = None
        self.texts = None
        self.analyzed_at = None
        self._threads = []
        self._worker = None
        self._running = False
        self._unsaved_changes = False
        self._t_run = 0.0
        self._loading_saved_replacement = False
        self._busy_task = None      # "open" or "save" while a file is read or written
        self._saved_once = False    # step 4's check mark: these results were saved
        self.info_dialog = None

        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        header = QWidget()
        header.setObjectName("Header")
        header.setFixedHeight(max(56, theme.px(52)))
        hl = QHBoxLayout(header)
        hl.setContentsMargins(T.SPACE["xl"] - STEP_PAD, 0, T.SPACE["l"], 0)
        hl.setSpacing(T.SPACE["m"])
        self.steps = StepIndicator()
        hl.addWidget(self.steps, 0, Qt.AlignmentFlag.AlignVCenter)
        hl.addStretch(1)
        name = QLabel(C.APP_DISPLAY_NAME)
        name.setObjectName("Signature")
        hl.addWidget(name, 0, Qt.AlignmentFlag.AlignVCenter)
        # Settings: a cog, large enough to see and to hit, always in the same corner
        self.settings_btn = QToolButton()
        self.settings_btn.setObjectName("HeaderButton")
        self.settings_btn.setText(self.tr("Settings"))
        self.settings_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.settings_btn.setIconSize(QSize(24, 24))
        self.settings_btn.setFixedSize(40, 40)
        self.settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_btn.setToolTip(self.tr("Settings (Ctrl+,)"))
        self.settings_btn.setAccessibleName(self.tr("Settings"))
        self.settings_btn.clicked.connect(self.open_settings)
        hl.addWidget(self.settings_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(header)

        self.stack = QStackedWidget()
        self.welcome = WelcomePage()
        self.column_page = ColumnPage()
        self.analyze_page = AnalyzePage()
        self.results = ResultsPage()
        for w in (self.welcome, self.column_page, self.analyze_page, self.results):
            self.stack.addWidget(w)
        root.addWidget(self.stack, 1)

        footer = QWidget()
        footer.setObjectName("Footer")
        footer.setFixedHeight(theme.px(36))
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(T.SPACE["xl"], 0, T.SPACE["xl"], 0)
        fl.setSpacing(T.SPACE["s"])
        self.busy = QLabel()                     # "Opening survey.xlsx…", "Saving…"
        self.busy.setObjectName("Busy")
        self.busy.hide()
        fl.addWidget(self.busy)
        # persistent indicators: shown for as long as the program differs from the tested one
        self.lists_flag = QPushButton(self.tr("Slang and emoji lists changed"))
        self.model_flag = QPushButton(self.tr("Replacement model file in use"))
        for f in (self.lists_flag, self.model_flag):
            f.setProperty("role", "indicator")
            f.setToolTip(self.tr("Click to see or undo the change."))
            f.clicked.connect(self.open_model_info)
            f.hide()
            fl.addWidget(f)
        fl.addStretch(1)
        self.info_btn = QPushButton(self.tr("Model information"))     # advanced mode only
        self.info_btn.setProperty("role", "link")
        self.info_btn.clicked.connect(self.open_model_info)
        fl.addWidget(self.info_btn)
        self.info_btn.setEnabled(False)            # until the model is ready
        root.addWidget(footer)
        self.footer = footer
        self._footer_watch = FooterWatch(footer, (self.busy, self.lists_flag, self.model_flag,
                                                  self.info_btn))
        self.setCentralWidget(central)
        self.focus_ring = FocusRing(self)

        self.steps.stepClicked.connect(self.go_step)
        self.analyze_page.resultsRequested.connect(lambda: self.go_step(3))
        self.welcome.browseRequested.connect(self.browse)
        self.welcome.sampleRequested.connect(self.open_sample)
        self.column_page.browseRequested.connect(self.browse)
        self.column_page.sampleRequested.connect(self.open_sample)
        self.analyze_page.browseRequested.connect(self.browse)
        self.analyze_page.columnRequested.connect(lambda: self.go_step(1))
        self.results.browseRequested.connect(self.browse)
        self.results.sampleRequested.connect(self.open_sample)
        self.results.openFileRequested.connect(self._open_file)
        self.results.reviewOneByOneRequested.connect(self.open_review)
        self.results.summaryRequested.connect(self.save_summary)
        self.setAcceptDrops(True)                  # a file can be dropped anywhere on the window
        self.welcome.openRequested.connect(self.open_path_async)
        cp = self.column_page
        cp.back.connect(lambda: self.go_step(0))
        cp.analyze.connect(self.analyze_clicked)
        cp.sheetChanged.connect(self._sheet_changed)
        cp.columnChanged.connect(self._column_changed)
        self.analyze_page.cancel.connect(self.cancel_analysis)
        self.results.saveRequested.connect(self.save_results)
        self.results.openFolderRequested.connect(self._open_folder)
        self.results.anotherRequested.connect(self._another)
        self.results.correctionsChanged.connect(self._corrections_changed)
        self.results.saveCorrectionsRequested.connect(self.save_corrections)
        self.results.detail.probability_provider = self._probabilities
        theme.changed.connect(self._restyle)
        self._restyle()
        self._make_shortcuts()
        self.results.clear()
        self.apply_advanced()
        self.go_step(0)
        QTimer.singleShot(0, self._shown)

    def _make_shortcuts(self):
        """Every main action has a key (PHASE_C.md M5; UI_SPEC.md "Keyboard"). Each one only acts
        on the step it belongs to, and the buttons' tooltips name the keys."""
        def sc(keys, slot):
            s = QShortcut(QKeySequence(keys), self)
            s.setContext(Qt.ShortcutContext.WindowShortcut)
            s.activated.connect(slot)
            return s
        self.shortcuts = {
            "open": sc(QKeySequence.StandardKey.Open, self.shortcut_open),          # Ctrl+O
            "save": sc(QKeySequence.StandardKey.Save, self.shortcut_save),          # Ctrl+S
            "analyze": sc("Ctrl+Return", self.shortcut_analyze),
            "analyze_keypad": sc("Ctrl+Enter", self.shortcut_analyze),
            "cancel": sc("Escape", self.shortcut_cancel),
            "settings": sc("Ctrl+,", self.open_settings),
            "undo": sc(QKeySequence.StandardKey.Undo, self.shortcut_undo),     # Ctrl+Z
            "find": sc(QKeySequence.StandardKey.Find, self.shortcut_find),     # Ctrl+F
        }
        tips = ((self.welcome.open_btn, self.tr("Open a file (Ctrl+O)")),
                (self.column_page.go_btn, self.tr("Analyze (Ctrl+Enter)")),
                (self.analyze_page.cancel_btn, self.tr("Stop the analysis (Esc)")),
                (self.results.save_btn, self.tr("Save results (Ctrl+S)")))
        for b, tip in tips:
            b.setToolTip(tip)

    def shortcut_open(self):
        step = self.stack.currentIndex()
        if self._running or self._busy_task or step == 2:
            return
        if step == 3 and not self._confirm_discard():
            return
        self.browse()

    def shortcut_save(self):
        if self.stack.currentIndex() == 3 and self.records is not None and not self._busy_task:
            self.save_results()

    def shortcut_undo(self):
        if self.stack.currentIndex() == 3 and self.results.has_results:
            self.results.undo_last()

    def shortcut_find(self):
        if self.stack.currentIndex() == 3 and self.results.has_results:
            self.results.search.setFocus()
            self.results.search.selectAll()

    def shortcut_analyze(self):
        if self.stack.currentIndex() == 1 and self.column_page.go_btn.isEnabled():
            self.analyze_clicked()

    def shortcut_cancel(self):
        if self.stack.currentIndex() == 3 and self.results.search.text():
            self.results.search.clear()                  # Esc clears the search box
            return
        if self.stack.currentIndex() == 2:
            self.cancel_analysis()

    # ------------------------------------------------------------------ plumbing
    def _restyle(self):
        self.settings_btn.setIcon(theme.icon("settings", "ink", 24))
        for f in (self.lists_flag, self.model_flag):
            f.setIcon(theme.icon("pencil", "ink", 14))

    def _mark(self, name):
        if self._t_process is not None:
            self._marks[name] = round(time.perf_counter() - self._t_process, 3)
        if self._marker:
            Path(self._marker).write_text(json.dumps(self._marks), encoding="utf-8")

    def _run(self, worker, done, failed, extra=()):
        th = QThread(self)
        worker.moveToThread(th)
        th.started.connect(worker.run)
        for sig, slot in ((done[0], done[1]), (worker.failed, failed), *extra):
            sig.connect(slot)
            sig.connect(th.quit)
        pair = (th, worker)
        th.finished.connect(lambda: self._threads.remove(pair) if pair in self._threads else None)
        self._threads.append(pair)
        th.start()
        return worker

    def _shown(self):
        self._mark("window_shown_s")
        runlog.write("started")
        if not settings.get("tour_done"):
            QTimer.singleShot(300, self.start_tour)
        saved = settings.get("model_path")
        self._loading_saved_replacement = bool(saved)
        w = ModelLoadWorker(saved or None)
        self._run(w, (w.loaded, self._model_loaded), self._model_failed)

    def _model_loaded(self, payload):
        base, active, notice = payload
        self._use_model(base, active, notice)
        self._marks["bundle_load_s"] = round(base.timings["load_s"], 3)
        self._mark("model_ready_s")

    def _use_model(self, base, active=None, notice: str = ""):
        """Everything that depends on the model in use, in one place for every path."""
        self.base = base
        self.loaded = active or base
        self._loading_saved_replacement = False
        self.column_page.threshold.setValue(round(100 * self.loaded.info["review_threshold"]))
        self.info_btn.setEnabled(True)
        self._update_flags()
        info = self.loaded.info
        runlog.write("model_ready", model_version=info["model_version"], sha256=info["sha256"],
                     shipped_model=info["is_default"], load_s=round(base.timings.get("load_s", 0), 3),
                     slang_list=info["slang_lexicon_hash"], emoji_list=info["emoji_lexicon_hash"])
        if notice:
            QTimer.singleShot(0, lambda: dialogs.inform(self, self.tr("Slang and emoji lists"), self.tr(notice)))
        if self.info_dialog is not None:
            self.info_dialog.refresh(self.loaded)

    def _update_flags(self):
        info = self.loaded.info if self.loaded else None
        self.lists_flag.setVisible(bool(info and (info["slang_modified"] or info["emoji_modified"])))
        self.model_flag.setVisible(bool(info and not info["is_default"]))

    def _model_failed(self, key, detail):
        runlog.write("model_failed", key=key, detail=detail)
        if self._loading_saved_replacement:
            # the replacement chosen last time cannot be used now: say so, use the shipped model
            self._loading_saved_replacement = False
            settings.put("model_path", None)
            dialogs.show_error(self, key, detail)
            w = ModelLoadWorker(None)
            self._run(w, (w.loaded, self._model_loaded), self._model_failed)
            return
        dialogs.show_error(self, key, detail)

    def go_step(self, i: int):
        """Open step i's page. Every step can be opened at any time from the step bar."""
        self.stack.setCurrentIndex(i)
        self.steps.set_current(i)
        done = set()
        if self.table is not None:
            done.add(0)
        if self.records is not None and self.results.has_results:
            done |= {1, 2}
            if self._saved_once:
                done.add(3)
        self.steps.set_done(done)
        if i == 0:
            self.welcome.refresh_recent()

    def apply_advanced(self):
        """Advanced mode (Settings) shows the researcher tools; off, they are out of sight."""
        on = bool(settings.get("advanced"))
        self.info_btn.setVisible(on)
        self.column_page.set_advanced(on)
        self.results.set_advanced(on)

    @staticmethod
    def sample_path() -> Path:
        return resource_dir() / "sample" / SAMPLE

    # ------------------------------------------------------------------ step 1
    def browse(self):
        start = settings.get("last_folder") or ""
        path, _ = QFileDialog.getOpenFileName(self, self.tr("Open a file of comments"), start,
                                              self.tr("Comments (*.csv *.xlsx);;All files (*.*)"))
        if path:
            settings.put("last_folder", str(Path(path).parent))
            self.open_path_async(path)

    def open_sample(self):
        self.open_path_async(str(self.sample_path()))

    # a file dropped anywhere on the window opens it (the drop area on Welcome does the same)
    def _dropped_path(self, ev):
        if not ev.mimeData().hasUrls() or self._running or self._busy_task:
            return None
        for u in ev.mimeData().urls():
            if u.isLocalFile() and u.toLocalFile().lower().endswith((".csv", ".xlsx", ".xls")):
                return u.toLocalFile()
        return None

    def dragEnterEvent(self, ev):
        p = self._dropped_path(ev)
        if p:
            ev.acceptProposedAction()
            self.busy.setText(self.tr("Drop the file to open %1").replace("%1", Path(p).name))
            self.busy.setVisible(True)

    def dragLeaveEvent(self, ev):
        if not self._busy_task:
            self.busy.setVisible(False)

    def dropEvent(self, ev):
        p = self._dropped_path(ev)
        if not self._busy_task:
            self.busy.setVisible(False)
        if p:
            ev.acceptProposedAction()
            self.open_path_async(p)

    # Reading and writing files run off the interface thread (TaskWorker), so a large workbook
    # never freezes the window; open_path and save_to are the same work done in place, for
    # tests and tools.
    def _set_busy(self, task: str | None, text: str = ""):
        from PySide6.QtWidgets import QApplication
        if task and not self._busy_task:
            QApplication.setOverrideCursor(Qt.CursorShape.BusyCursor)
        elif not task and self._busy_task:
            QApplication.restoreOverrideCursor()
        previous, self._busy_task = self._busy_task, task
        self.busy.setText(text)
        self.busy.setVisible(bool(task))
        if "open" in (task, previous):              # opening: nothing else to do meanwhile
            self.stack.setEnabled(not task)
        if "save" in (task, previous):              # saving: the results stay readable
            r = self.results
            for b in (r.save_btn, r.another_btn, r.save_changes):
                b.setEnabled(not task)

    def open_path_async(self, path: str, sheet: str | None = None):
        if self._busy_task or self._running:
            return
        if sheet is None and self.records is not None and not self._confirm_discard():
            return                               # unsaved label changes: the user said Cancel
        self._forget_autosave()
        self._set_busy("open", self.tr("Opening %1…").replace("%1", Path(path).name))
        self._pending_open = path
        w = TaskWorker(self._read, (path, sheet), "open.unexpected")
        # bound methods of this window, so they run on the interface thread (a plain function
        # connected to a worker's signal would run on the worker's thread)
        self._run(w, (w.done, self._open_done), self._open_error)

    @staticmethod
    def _read(path, sheet):
        """Reading and proposing the comments column: the slow part of opening, off the
        interface thread in the window's own path."""
        table = read_table(path, sheet)
        return table, propose_text_column(table.df)

    def _open_done(self, result):
        self._set_busy(None)
        table, proposed = result
        self._opened(self._pending_open, table, proposed=proposed)

    def _open_error(self, key, detail):
        self._set_busy(None)
        self._open_failed(self._pending_open, FileError(key, detail))

    def open_path(self, path: str, sheet: str | None = None, quiet_notice: list | None = None):
        try:
            table = read_table(path, sheet)
        except FileError as e:
            return self._open_failed(path, e)
        return self._opened(path, table, quiet_notice)

    def _open_failed(self, path, e) -> bool:
        runlog.write("file_refused", file=Path(path).name, key=e.key, detail=e.detail)
        dialogs.show_error(self, e)
        return False

    def _opened(self, path, table, quiet_notice: list | None = None, proposed=False) -> bool:
        self.table = table
        # a new file: the earlier results belong to the earlier file
        self.records = None
        self._unsaved_changes = False
        self._saved_once = False
        self.results.clear()
        self.analyze_page.set_idle(True)
        self.column_page.set_table(table.df)
        runlog.write("file_opened", file=table.path.name, rows=len(table.df),
                     columns=int(table.df.shape[1]), sheet=table.sheet, encoding=table.encoding)
        if Path(path).resolve() != self.sample_path().resolve():
            settings.add_recent(path)
        cp = self.column_page
        cols = [str(c) for c in table.df.columns]
        for combo, items, current in ((cp.column, cols, None), (cp.sheet, table.sheets, table.sheet)):
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(items)
            if current:
                combo.setCurrentText(current)
            combo.blockSignals(False)
        multi = len(table.sheets) > 1
        cp.sheet.setVisible(multi)
        cp.sheet_l.setVisible(multi)
        if proposed is False:
            proposed = propose_text_column(table.df)
        remembered = settings.remembered_column(table.df.columns)
        notices = list(quiet_notice or []) + list(table.notices)
        if proposed is not None:
            cp.column.setCurrentText(str(proposed))
            cp.why.setText(self.tr("We chose “%1”. If this is not the comments column, click the "
                                   "right one below.")
                           .replace("%1", str(proposed)))
        else:
            cp.why.setText(self.tr("Click the column that holds the comments."))
        if remembered is not None:
            cp.column.setCurrentText(remembered)
            cp.why.setText(self.tr("We chose “%1”, as last time. If this is not the comments "
                                   "column, click the right one below.").replace("%1", remembered))
        rate = settings.get("rows_per_s") or 3000.0
        cp.set_estimate(len(table.df), float(rate))
        cp.notice.show_lines(notices)
        self._column_changed(cp.column.currentText())
        self.go_step(1)
        return True

    def _sheet_changed(self, sheet):
        if self.table is not None and sheet != self.table.sheet:
            self.open_path_async(str(self.table.path), sheet)

    def _column_changed(self, col):
        if self.table is None or not col or col not in self.table.df.columns:
            return
        vals = []
        for v in self.table.df[col]:                 # the first three, without reading them all
            v = " ".join(str(v).split())
            if v:
                vals.append(v)
                if len(vals) == 3:
                    break
        self.column_page.set_samples(vals)
        self.column_page.show_column(col)
        self.column_page.go_btn.setEnabled(bool(vals))

    # ------------------------------------------------------------------ step 3
    def analyze_clicked(self):
        """Analyze comments, from the button or Ctrl+Enter: first a warning if the chosen column
        looks like numbers or dates rather than written comments."""
        if self.table is None or self._running:
            return
        col = self.column_page.column.currentText()
        if col in self.table.df.columns and looks_like_numbers_or_dates(self.table.df[col]):
            if not dialogs.confirm(self, self.tr("These look like numbers, not comments"), self.tr(
                    "The column “%1” is mostly numbers or dates, not comments.").replace("%1", col),
                    self.tr("Analyze it anyway"), self.tr("Choose another column")):
                return
        self.start_analysis()

    def start_analysis(self):
        if self.loaded is None:
            QTimer.singleShot(200, self.start_analysis)
            return
        if self.table is None or self._running:
            return
        if self.records is not None and not self._confirm_discard():
            return                               # unsaved label changes: the user said Cancel
        self.records = None
        self._unsaved_changes = False
        self._saved_once = False
        self.results.clear()
        self.column = self.column_page.column.currentText()
        settings.remember_column(self.table.df.columns, self.column)
        self.texts = self.table.df[self.column].astype(str).tolist()
        self.analyze_page.start(self.table.path.name, len(self.texts))
        self.go_step(2)
        self._running = True
        self.run_loaded = self.loaded
        self._t_run = time.perf_counter()
        w = LabelWorker(self.run_loaded.model, self.texts)
        w.batch.connect(self.analyze_page.add_batch)
        w.progress.connect(self.analyze_page.set_progress)
        self._worker = self._run(w, (w.finished, self._analysed), self._failed,
                                 extra=((w.cancelled, self._cancelled),))

    def cancel_analysis(self):
        if self._worker is not None and self._running:
            self.analyze_page.cancelling()
            self._worker.cancel()

    def _cancelled(self):
        self._running = False
        self.analyze_page.cancelled()
        runlog.write("analysis_cancelled", file=self.table.path.name, rows=len(self.texts),
                     seconds=round(time.perf_counter() - self._t_run, 2))
        self.column_page.notice.show_lines([self.tr("The analysis was cancelled. Your file is unchanged.")])
        self.go_step(1)

    def _failed(self, key, detail):
        self._running = False
        runlog.write("analysis_failed", file=self.table.path.name, key=key, detail=detail)
        dialogs.show_error(self, key, detail)
        self.go_step(1)

    def _analysed(self, records):
        self._running = False
        self._log_analysis(records, time.perf_counter() - self._t_run)
        self.analyze_page.finished(len(records))
        took = time.perf_counter() - self._t_run
        if len(records) >= 2000 and took > 0:           # for the next time estimate
            settings.put("rows_per_s", round(len(records) / took))
        if not self.isActiveWindow():
            QApplication.alert(self)                      # the taskbar button flashes
        self.show_results(self.texts, records)

    def _log_analysis(self, records, seconds):
        info = self.run_loaded.info
        counts = {k: sum(1 for r in records if r["sentiment"] == k) for k in ("positive", "neutral", "negative")}
        runlog.write("analysis_finished", file=self.table.path.name, column=str(self.column),
                     rows=len(records), seconds=round(seconds, 2),
                     rows_per_s=round(len(records) / max(seconds, 1e-9)), counts=counts,
                     not_analyzed=sum(1 for r in records if r["sentiment"] is None),
                     model_version=info["model_version"], shipped_model=info["is_default"],
                     slang_list=info["slang_lexicon_hash"], emoji_list=info["emoji_lexicon_hash"])

    def show_results(self, texts, records, when=None):
        self.records = records
        self.texts = texts
        self.analyzed_at = dt.datetime.now()
        self._unsaved_changes = False
        if self.run_loaded is None:
            self.run_loaded = self.loaded
        name = self.table.path.name + (f" ({self.table.sheet})" if len(self.table.sheets) > 1 else "")
        opts = self.output_options()
        thr = opts["threshold"] if opts["threshold"] is not None else self.run_loaded.info["review_threshold"]
        self.results.set_results(name, texts, records, when, threshold=thr,
                                 curve=self.run_loaded.info["review_curve"])
        self.go_step(3)
        QTimer.singleShot(0, self._offer_restore)

    def _offer_restore(self):
        """Label changes kept from a session that ended before they were saved."""
        if self.records is None or self.table is None or self.results.corrections():
            return False
        kept = autosave.load(self.table.path, str(self.column), len(self.records),
                             self.run_loaded.sha256)
        if not kept:
            return False
        n = len(kept)
        if dialogs.confirm(self, self.tr("Restore unsaved changes?"), self.tr(
                "There are %1 unsaved label changes from last time. Restore them?").replace("%1", f"{n:,}"),
                self.tr("Restore"), self.tr("Discard")):
            for row, key in sorted(kept.items()):
                self.results.set_correction(row, key)
            self.results._undo = []
            return True
        self._forget_autosave()
        return False

    def _corrections_changed(self, n):
        self._unsaved_changes = True
        if self.table is not None and self.records is not None:
            autosave.save(self.table.path, str(self.column), len(self.records),
                          self.run_loaded.sha256, dict(self.results.model.corrections))

    def _forget_autosave(self):
        if self.table is not None and self.column:
            autosave.clear(self.table.path, str(self.column))

    def _probabilities(self, text):
        from app.model_loader import class_probabilities
        return class_probabilities(self.run_loaded or self.loaded, text)

    def _confirm_discard(self) -> bool:
        """True when it is fine to leave the results: nothing unsaved, or the user chose."""
        if not self._unsaved_changes:
            return True
        box = QMessageBox(QMessageBox.Icon.Question, self.tr("Save changes?"),
                          self.tr("You have unsaved label changes."), parent=self)
        save = box.addButton(self.tr("Save results…"), QMessageBox.ButtonRole.AcceptRole)
        discard = box.addButton(self.tr("Don't save"), QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(self.tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save)
        box.exec()
        if box.clickedButton() is save:
            self.save_results(wait=True)          # leaving: finish saving before going on
            return not self._unsaved_changes
        if box.clickedButton() is discard:
            self._forget_autosave()
            return True
        return False

    def _another(self):
        if self._confirm_discard():
            self._unsaved_changes = False
            self.go_step(0)

    # ------------------------------------------------------------------ step 4
    def output_options(self):
        cp = self.column_page
        thr = cp.threshold.value() / 100
        info = (self.run_loaded or self.loaded).info
        default = round(100 * info["review_threshold"]) / 100
        return {"technical": cp.technical.isChecked() and bool(settings.get("advanced")),
                "detail": settings.get("output_detail") if settings.get("output_detail") in
                ("label", "details") else "label",
                "prefix": cp.prefix.text().strip(),
                "threshold": None if abs(thr - default) < 1e-9 else thr}

    def list_state(self, info, kind: str) -> str:
        h = info[f"{kind}_lexicon_hash"]
        if info[f"{kind}_modified"]:
            return (f"{h} (changed by the user, so results differ from the tested program; "
                    f"the list that ships is {info[f'shipped_{kind}_lexicon_hash']})")
        return f"{h} (as shipped, not modified)"

    def about_rows(self, opts) -> list[tuple[str, str]]:
        info, recs = self.run_loaded.info, self.records
        counts = {k: sum(1 for r in recs if r["sentiment"] == k) for k in ("positive", "neutral", "negative")}
        thr = opts["threshold"] if opts["threshold"] is not None else info["review_threshold"]
        flagged = sum(1 for r in recs if needs_review(r, opts["threshold"]) and r["sentiment"])
        return [
            ("Application", f"{C.APP_DISPLAY_NAME} {C.APP_VERSION}"),
            ("Model version", str(info["model_version"])),
            ("Model file", "the model that ships with this application" if info["is_default"]
             else f"a replacement model file, so results differ from the tested program: {info['path']}"),
            ("Model file SHA-256", info["sha256"]),
            ("Record schema version", str(info["schema_version"])),
            ("Slang list", self.list_state(info, "slang")),
            ("Emoji list", self.list_state(info, "emoji")),
            ("Analyzed on", self.analyzed_at.strftime("%Y-%m-%d %H:%M")),
            ("Source file", self.table.path.name + (f", sheet {self.table.sheet}" if self.table.sheet else "")),
            ("Comments column", str(self.column)),
            ("Comments", str(len(recs))),
            ("Positive", str(counts["positive"])),
            ("Neutral", str(counts["neutral"])),
            ("Negative", str(counts["negative"])),
            ("Could not be analyzed (empty)", str(sum(1 for r in recs if r["sentiment"] is None))),
            ("Set aside for review below this confidence", f"{round(100 * thr)}%"
             + ("" if opts["threshold"] is None else " (changed from the default)")),
            ("Comments set aside for review", str(flagged)),
            ("Labels changed by hand", str(len(self.results.corrections()))),
            ("Columns added", ", ".join(opts.get("prefix", "") + c for c in added_columns(
                opts.get("detail", "label"), opts.get("technical", False),
                bool(self.results.corrections())))),
        ]

    def save_results(self, wait: bool = False):
        """Save results: first what the saved file will look like (and the two choices that
        change it), then where to save it."""
        if self._busy_task or self.records is None:
            return
        from app.ui.save_preview import SavePreviewDialog
        pre = SavePreviewDialog(self, self.table.df, self.records, self.run_loaded.info,
                                self.output_options(), self.results.corrections(),
                                "xlsx" if self.table.kind == "xlsx" else "csv", self.subsets())
        if pre.exec() != QDialog.DialogCode.Accepted:
            return
        fmt, detail, rows, which = pre.fmt(), pre.detail(), pre.rows(), pre.subset()
        stem = self.table.path.stem + "_analyzed"
        default = str(self.table.path.with_name(stem + "." + fmt))
        filt = self.tr("Excel workbook (*.xlsx)") if fmt == "xlsx" else self.tr("CSV file (*.csv)")
        path, _ = QFileDialog.getSaveFileName(self, self.tr("Save results"), default, filt)
        if path:
            if not path.lower().endswith("." + fmt):
                path += "." + fmt
            (self.save_to if wait else self.save_to_async)(path, detail, rows, which)

    def subsets(self) -> dict:
        """Which comments a save can hold: all, one label, the ones set aside for review, the
        ones changed by hand, or the ones on screen now (tab and search), in file order."""
        recs, n = self.records, len(self.records)
        r = self.results
        out = {"all": list(range(n))}
        for k, s in (("pos", "positive"), ("neu", "neutral"), ("neg", "negative")):
            out[k] = [i for i in range(n) if recs[i]["sentiment"] == s]
        out["review"] = [i for i in range(n) if r.model.review_flags[i]]
        out["changed"] = sorted(r.corrections())
        p = r.proxy
        out["shown"] = sorted(p.mapToSource(p.index(i, 0)).row() for i in range(p.rowCount()))
        return out

    def _save_job(self, path: str, detail: str | None = None, rows: list | None = None,
                  which: str = "all") -> dict:
        """Everything a save needs, taken on the interface thread, so the writing can run
        anywhere: nothing in the job changes while it is written."""
        info = self.run_loaded.info
        opts = self.output_options()
        if detail in ("label", "details"):
            opts["detail"] = detail
        about = self.about_rows(opts)
        whole = rows is None or len(rows) == len(self.records)
        if not whole:
            names = {"pos": "positive only", "neu": "neutral only", "neg": "negative only",
                     "review": "only those set aside for review",
                     "changed": "only those whose label was changed by hand",
                     "shown": "only those shown on screen"}
            about.append(("Comments saved", f"{len(rows):,} of {len(self.records):,}, "
                                            f"{names.get(which, 'a selection')}"))
        return {"path": path, "df": self.table.df, "records": self.records, "info": info,
                "opts": opts, "corrections": dict(self.results.corrections()),
                "about": about, "rows": None if whole else list(rows)}

    @staticmethod
    def _write_results(job: dict) -> dict:
        """The writing itself (no interface calls): may run on a worker thread."""
        info, opts, path = job["info"], job["opts"], job["path"]
        df, records, corrections = job["df"], job["records"], job["corrections"]
        if job.get("rows") is not None:                  # only some comments
            rows = job["rows"]
            df = df.iloc[rows].reset_index(drop=True)
            records = [records[r] for r in rows]
            corrections = {j: corrections[r] for j, r in enumerate(rows) if r in corrections}
            job = {**job, "corrections_in_file": corrections}
        out, renamed = append_outputs(df, records, info["model_version"],
                                      info["schema_version"], detail=opts["detail"],
                                      technical=opts["technical"], prefix=opts["prefix"],
                                      threshold=opts["threshold"], corrections=corrections)
        side = None
        if path.lower().endswith(".xlsx"):
            write_xlsx(out, path, job["about"])
        else:
            write_csv(out, path)
            side = about_path_for(path)
            write_about_text(side, job["about"], Path(path).name)
        return {"rows": len(out), "columns": int(out.shape[1]), "renamed": renamed,
                "side": side.name if side else None}

    def save_to_async(self, path: str, detail: str | None = None, rows: list | None = None,
                      which: str = "all"):
        if self._busy_task:
            return
        job = self._save_job(path, detail, rows, which)
        self._set_busy("save", self.tr("Saving %1…").replace("%1", Path(path).name))
        self._pending_save = job
        w = TaskWorker(self._write_results, (job,), "save.unexpected")
        self._run(w, (w.done, self._save_done), self._save_error)

    def _save_done(self, result):
        self._set_busy(None)
        self._after_save(self._pending_save, result)

    def _save_error(self, key, detail):
        self._set_busy(None)
        self._save_failed(self._pending_save["path"], FileError(key, detail))

    def save_to(self, path: str, detail: str | None = None, rows: list | None = None,
                which: str = "all") -> bool:
        job = self._save_job(path, detail, rows, which)
        try:
            result = self._write_results(job)
        except FileError as e:
            return self._save_failed(path, e)
        self._after_save(job, result)
        return True

    def _save_failed(self, path, e) -> bool:
        runlog.write("save_failed", file=Path(path).name, key=e.key, detail=e.detail)
        dialogs.show_error(self, e)
        return False

    def _after_save(self, job: dict, result: dict):
        path, info, renamed = job["path"], job["info"], result["renamed"]
        runlog.write("saved", file=Path(path).name, rows=result["rows"], columns=result["columns"],
                     labels_changed=len(job["corrections"]), model_version=info["model_version"],
                     slang_list=info["slang_lexicon_hash"], emoji_list=info["emoji_lexicon_hash"])
        note = ""
        if result["side"]:
            note = self.tr(" Details in %1.").replace("%1", result["side"])
        if renamed:
            note += self.tr(" Renamed to keep your columns: %1.").replace("%1", ", ".join(f"{a} → {b}" for a, b in renamed.items()))
        self.results.show_saved(path, note)
        self._saved_once = True
        self.go_step(self.stack.currentIndex())          # step 4's check mark
        if job["corrections"] == self.results.corrections() and job.get("rows") is None:
            self._unsaved_changes = False         # every change is in the saved file
            self._forget_autosave()

    def save_corrections(self):
        default = str(self.table.path.with_name(self.table.path.stem + "_changed_labels.csv"))
        path, _ = QFileDialog.getSaveFileName(self, self.tr("Save changed labels"), default,
                                              self.tr("CSV file (*.csv)"))
        if path:
            self.save_corrections_to(path)

    def save_corrections_to(self, path: str) -> bool:
        """The comments whose label the user changed, for the next retraining (UI_SPEC.md)."""
        import pandas as pd
        info = self.run_loaded.info
        rows = []
        for r, label in sorted(self.results.corrections().items()):
            rec = self.records[r]
            rows.append({"row": r + 2, "comment": self.texts[r], "program_label": rec["sentiment"],
                         "changed_to": label, "confidence": rec["confidence"],
                         "language_guess": rec["language_guess"],
                         "model_version": info["model_version"],
                         "slang_list": info["slang_lexicon_hash"],
                         "emoji_list": info["emoji_lexicon_hash"]})
        try:
            write_csv(pd.DataFrame(rows), path)
        except FileError as e:
            runlog.write("save_failed", file=Path(path).name, key=e.key, detail=e.detail)
            dialogs.show_error(self, e)
            return False
        runlog.write("saved", file=Path(path).name, rows=len(rows), kind="changed labels")
        self.results.show_saved(path)
        return True

    def _open_file(self, path: str):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def open_review(self):
        from app.ui.review_dialog import ReviewDialog
        rows = self.results.review_queue()
        if not rows:
            return None
        dlg = ReviewDialog(self, self.results, rows)
        dlg.exec()
        self.results.set_filter("review")
        return dlg

    def save_summary(self, path: str | None = None):
        """The one-page summary to print, as a PDF."""
        from app.summary_pdf import write_summary_pdf
        from app.ui.results import KEYS
        if self.records is None:
            return None
        if path is None:
            default = str(self.table.path.with_name(self.table.path.stem + "_summary.pdf"))
            path, _ = QFileDialog.getSaveFileName(self, self.tr("Summary to print"), default,
                                                  self.tr("PDF file (*.pdf)"))
            if not path:
                return None
            if not path.lower().endswith(".pdf"):
                path += ".pdf"
        r = self.results
        try:
            write_summary_pdf(path, self.table.path.name, self.records, self.texts,
                              r.default_budget, r.summary.text(), self.run_loaded.info["model_version"])
        except OSError as e:
            return self._save_failed(path, FileError("save.folder", repr(e)))
        runlog.write("saved", file=Path(path).name, kind="summary")
        r.show_saved(path)
        return path

    def _open_folder(self, path: str):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))

    # ------------------------------------------------------------------ researcher features
    def open_model_info(self):
        from app.ui.model_info import ModelInfoDialog
        if self.loaded is None:
            return None
        dlg = ModelInfoDialog(self, self.loaded)
        dlg.editListsRequested.connect(lambda: self.open_lists_editor(dlg))
        dlg.replaceRequested.connect(lambda: self.choose_model_file(dlg))
        dlg.restoreRequested.connect(self.restore_model)
        self.info_dialog = dlg
        try:
            dlg.exec()
        finally:
            self.info_dialog = None
        return dlg

    def open_lists_editor(self, parent=None):
        from app.model_loader import shipped_lists
        from app.ui.lexicon_editor import ListEditor
        ed = ListEditor(parent or self, self.loaded, shipped_lists(self.base))
        if ed.exec() == QDialog.DialogCode.Accepted and ed.outcome is not None:
            self.apply_lists(*ed.outcome)
        return ed

    def apply_lists(self, slang: dict | None, emoji: dict | None) -> bool:
        """Keep the user's lists (None = as shipped) and use them from the next analysis on."""
        from app.model_loader import with_lists
        try:
            lexicons.save(self.base.sha256, slang, emoji)
        except lexicons.ListError as e:
            dialogs.show_error(self, e)
            return False
        sp, ep, _ = lexicons.stored_paths(self.base.sha256)
        self.loaded = with_lists(self.base, sp, ep)
        info = self.loaded.info
        runlog.write("lists_changed" if (sp or ep) else "lists_restored",
                     slang_list=info["slang_lexicon_hash"], emoji_list=info["emoji_lexicon_hash"])
        self._update_flags()
        if self.info_dialog is not None:
            self.info_dialog.refresh(self.loaded)
        return True

    def choose_model_file(self, parent=None):
        path, _ = QFileDialog.getOpenFileName(parent or self, self.tr("Use another model file"), "",
                                              self.tr("Model files (*.joblib);;All files (*.*)"))
        if not path:
            return
        if not dialogs.confirm(parent or self, self.tr("Use another model file?"), self.tr(
                "Results from “%1” may differ from the tested version. Only use model files from "
                "trusted sources.")
                .replace("%1", Path(path).name), self.tr("Use this model file")):
            return
        w = ModelLoadWorker(path)
        self._run(w, (w.loaded, self._replacement_loaded), self._replacement_failed)

    def use_model_file_now(self, path: str | None) -> bool:
        """Synchronous replacement (or, with None, the model that ships), for tests."""
        from app.model_loader import ModelLoadError, load_model
        try:
            base = load_model(path)
        except ModelLoadError as e:
            self._replacement_failed(e.key, e.detail)
            return False
        active, notice = lexicons.activate(base)
        self._replacement_loaded((base, active, notice))
        return True

    def _replacement_loaded(self, payload):
        base = payload[0]
        settings.put("model_path", None if base.is_default else str(base.path))
        runlog.write("model_restored" if base.is_default else "model_replaced",
                     file=base.path.name, sha256=base.sha256,
                     model_version=base.info["model_version"])
        self._use_model(*payload)

    def _replacement_failed(self, key, detail):
        runlog.write("model_failed", key=key, detail=detail)
        dialogs.show_error(self.info_dialog or self, key, detail)

    def restore_model(self):
        w = ModelLoadWorker(None)
        self._run(w, (w.loaded, self._replacement_loaded), self._replacement_failed)

    def open_settings(self):
        from app.ui.settings_dialog import SettingsDialog
        dlg = SettingsDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.apply_settings()
            if dlg.needs_restart and dialogs.confirm(
                    self, self.tr("Restart %1?").replace("%1", C.APP_DISPLAY_NAME),
                    self.tr("Restart %1 now to apply the changes?").replace("%1", C.APP_DISPLAY_NAME),
                    self.tr("Restart now"), self.tr("Later")):
                self.restart()
                return dlg
            if dlg.next_action == "tour":
                QTimer.singleShot(0, lambda: self.start_tour(force=True))
            if dlg.next_action == "model_info":
                QTimer.singleShot(0, self.open_model_info)
            elif dlg.next_action == "run_log":
                QTimer.singleShot(0, self.open_run_log)
        return dlg

    def apply_settings(self):
        t = settings.get("theme")
        theme.forced = None if t == "system" else t
        theme.apply(QApplication.instance())
        self.welcome.refresh_recent()
        self.apply_advanced()

    def open_run_log(self):
        from app.ui.runlog_dialog import RunLogDialog
        dlg = RunLogDialog(self)
        dlg.exec()
        return dlg

    # ------------------------------------------------------------------ closing
    def start_tour(self, force: bool = False):
        """The three tips. By itself only on an untouched Welcome page (never pulls someone
        back who has started); from Settings, always."""
        from app.ui.tour import TourBubble
        if not force and (self.stack.currentIndex() != 0 or self.table is not None):
            return None
        if getattr(self, "tour", None) is not None and self.tour.isVisible():
            return self.tour
        self.go_step(0)
        steps = [
            (self.welcome.tray, self.tr("Start here"),
             self.tr("Drop a CSV or Excel file here, or click Open a file.")),
            (self.steps, self.tr("Four steps"),
             self.tr("Click any step to move between them.")),
            (self.settings_btn, self.tr("Settings"),
             self.tr("Text size, language and appearance.")),
        ]
        bubble = TourBubble(self, [(w, t, s, "below-left" if w is self.settings_btn else "below")
                                   for w, t, s in steps])
        bubble.finished.connect(lambda: settings.put("tour_done", True))
        bubble.finished.connect(lambda: setattr(self, "tour", None))
        self.tour = bubble
        return bubble

    def restart(self):
        """Start the program again (a new text size or language), after the unsaved-changes
        question. The new copy gets PYINSTALLER_RESET_ENVIRONMENT=1: without it, a one-file
        build's new copy inherits this copy's PyInstaller variables, runs from this copy's
        temporary folder instead of unpacking its own, and crashes when this copy's launcher
        deletes that folder on closing (D-50). If it cannot be started, this window stays."""
        from PySide6.QtCore import QProcess, QProcessEnvironment
        if not self._confirm_discard():
            return False
        proc = QProcess()
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYINSTALLER_RESET_ENVIRONMENT", "1")
        proc.setProcessEnvironment(env)
        proc.setProgram(sys.executable)
        if getattr(sys, "frozen", False):
            proc.setArguments(sys.argv[1:])
        else:
            from app.paths import source_root
            proc.setArguments(["-m", "app.main", *sys.argv[1:]])
            proc.setWorkingDirectory(str(source_root()))
        started = start_detached(proc)
        if not started:
            runlog.write("restart_failed", detail=proc.errorString())
            dialogs.inform(self, self.tr("Could not restart"), self.tr(
                "Close %1 and open it again to apply the changes.").replace("%1", C.APP_DISPLAY_NAME))
            return False
        runlog.write("restarting")
        self._unsaved_changes = False
        self.close()
        return True

    def closeEvent(self, ev):
        if self._busy_task == "save":
            dialogs.inform(self, self.tr("Still saving"), self.tr(
                "Wait until saving finishes."))
            ev.ignore()
            return
        if not self._running and not self._confirm_discard():
            ev.ignore()
            return
        if self._running:
            r = QMessageBox.question(self, self.tr("Stop the analysis?"),
                                     self.tr("Analysis in progress. Stop and close?"))
            if r != QMessageBox.StandardButton.Yes:
                ev.ignore()
                return
            if self._worker is not None:
                self._worker.cancel()
        settings.put("window_geometry", bytes(self.saveGeometry().toBase64()).decode("ascii"))
        for th, _ in list(self._threads):
            th.quit()
            th.wait(5000)
        ev.accept()

    # ------------------------------------------------------------------ tooling
    def analyze_now(self, path: str, column: str | None = None, when=None):
        """Synchronous open-and-analyze, for screenshots and tests (no worker thread)."""
        from app.model_loader import load_model
        if self.loaded is None:
            base = load_model(settings.get("model_path") or None)
            self._use_model(base, *lexicons.activate(base))
        self.table = read_table(path)
        self.column = column or propose_text_column(self.table.df)
        texts = self.table.df[self.column].astype(str).tolist()
        self.run_loaded = self.loaded
        t0 = time.perf_counter()
        records = self.loaded.model.predict_records(texts, batch_size=C.BATCH_SIZE)
        self._log_analysis(records, time.perf_counter() - t0)
        self.show_results(texts, records, when)
