"""Model information, the model card (UI_SPEC.md "Researcher-facing features"; PHASE_C.md M4).

Shows the expected performance (meta["expected_performance"], the ten-split estimate) and this
file's held-out score (meta["artifact_heldout"]) as two separately labelled columns, never one
bare score, with macro-F1 first and the per-class breakdown always beside it (CLAUDE.md: never
accuracy alone). Every figure is read from the loaded file's own meta; nothing is typed in here.
It is also where the researcher features start: the slang and emoji lists, and replacing the
model file. The words "model", "stacker" and "calibration" are allowed here and only here.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QScrollArea,
                               QVBoxLayout, QWidget)

from app import constants as C
from app.theme import tokens as T
from app.ui.dialogs import Dialog

KEY_WIDTH = 150
ALGORITHMS = {"logreg": "logistic regression", "linsvm": "linear SVM", "nb": "naive Bayes",
              "cnb": "complement naive Bayes", "svm": "linear SVM"}


def _f(x) -> str:
    return "–" if x is None else f"{x:.3f}"


def _mean(d) -> float | None:
    return d.get("mean") if isinstance(d, dict) else d


def _sd(d) -> str:
    return f" ± {d['sd']:.3f}" if isinstance(d, dict) and d.get("sd") is not None else ""


class ModelInfoDialog(Dialog):
    editListsRequested = Signal()
    replaceRequested = Signal()
    restoreRequested = Signal()

    def __init__(self, parent, loaded):
        super().__init__(parent, self.tr("Model information"),
                         self.tr("What %1 uses to label comments, and how accurate it is expected "
                                 "to be.").replace("%1", C.APP_DISPLAY_NAME))
        scr = parent.screen().availableGeometry() if parent is not None and parent.screen() else None
        w = 900 if scr is None else min(900, scr.width() - 80)
        h = 640 if scr is None else min(640, scr.height() - 80)
        self.resize(w, h)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("DialogScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body.addWidget(self.scroll, 1)
        close = self.add_button(self.tr("Close"), "primary")
        close.setDefault(True)
        close.clicked.connect(self.accept)
        self.refresh(loaded)

    # ------------------------------------------------------------------ content
    def refresh(self, loaded):
        self.loaded = loaded
        info = loaded.info
        inner = QWidget()
        inner.setObjectName("DialogInner")
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, T.SPACE["l"], 0)
        lay.setSpacing(T.SPACE["l"])
        lay.addWidget(self._accuracy(info))
        lay.addWidget(self._about(info))
        lay.addWidget(self._lists(info))
        lay.addWidget(self._file(info))
        lay.addStretch(1)
        self.scroll.setWidget(inner)

    def _heading(self, text: str) -> QLabel:
        h = QLabel(text)
        h.setObjectName("Heading")
        return h

    def _para(self, text: str, name: str = "Secondary") -> QLabel:
        lab = QLabel(text)
        lab.setObjectName(name)
        lab.setWordWrap(True)
        lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        return lab

    def _section(self, heading: str) -> tuple[QWidget, QVBoxLayout]:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(T.SPACE["s"])
        v.addWidget(self._heading(heading))
        return w, v

    def _accuracy(self, info) -> QWidget:
        w, v = self._section(self.tr("How accurate it is"))
        exp = info.get("expected_performance") or {}
        held = info.get("artifact_heldout") or {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(T.SPACE["xl"])
        grid.setVerticalSpacing(T.SPACE["xs"])
        n_seeds = len(exp.get("seeds") or []) or 10
        rows_held = held.get("rows")
        heads = [
            (self.tr("Expected on new comments"),
             self.tr("Average of %1 trainings (± spread)").replace("%1", str(n_seeds))),
            (self.tr("This model file, on its own held-out comments"),
             self.tr("%1 comments not used in training").replace(
                 "%1", f"{rows_held:,}" if isinstance(rows_held, int) else "–")),
        ]
        for col, (title, sub) in enumerate(heads, start=1):
            t = QLabel(title)
            t.setObjectName("ColumnHead")
            t.setWordWrap(True)
            s = QLabel(sub)
            s.setObjectName("Secondary")
            s.setWordWrap(True)
            box = QVBoxLayout()
            box.setSpacing(2)
            box.addWidget(t)
            box.addWidget(s)
            grid.addLayout(box, 0, col)
        pc_e, pc_h = exp.get("per_class_f1") or {}, held.get("per_class_f1") or {}
        pl_e, pl_h = exp.get("per_language_macro_f1") or {}, held.get("per_language_macro_f1") or {}
        rows = [(self.tr("Macro-F1, the main score (treats the three labels equally)"),
                 exp.get("macro_f1"), held.get("macro_f1"), True)]
        for c, word in (("negative", self.tr("F1 for negative")), ("neutral", self.tr("F1 for neutral")),
                        ("positive", self.tr("F1 for positive"))):
            rows.append((word, pc_e.get(c), pc_h.get(c), False))
        rows.append((self.tr("Accuracy"), exp.get("accuracy"), held.get("accuracy"), False))
        for lang, word in (("english", self.tr("Macro-F1 on English")),
                           ("filipino", self.tr("Macro-F1 on Filipino")),
                           ("taglish", self.tr("Macro-F1 on Taglish"))):
            rows.append((word, pl_e.get(lang), pl_h.get(lang), False))
        self.figures = {}
        for r, (word, e, h, main) in enumerate(rows, start=1):
            k = QLabel(word)
            k.setObjectName("DetailKey")
            k.setWordWrap(True)
            ev = QLabel(_f(_mean(e)) + _sd(e))
            hv = QLabel(_f(_mean(h)))
            for lab in (ev, hv):
                lab.setObjectName("FigureMain" if main else "DetailValue")
                lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(k, r, 0)
            grid.addWidget(ev, r, 1)
            grid.addWidget(hv, r, 2)
            self.figures[word] = (ev.text(), hv.text())
        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 2)
        grid.setColumnStretch(2, 2)
        v.addLayout(grid)
        v.addWidget(self._para(self.tr(
            "Expected: the average over ten trainings, each tested on unseen comments. Held-out: "
            "this model file on its own unseen comments. F1 of 1 is perfect."), "Lead"))
        return w

    def _kv(self, rows) -> QGridLayout:
        g = QGridLayout()
        g.setHorizontalSpacing(T.SPACE["xl"])
        g.setVerticalSpacing(T.SPACE["xs"])
        for r, (k, val) in enumerate(rows):
            kl = QLabel(k)
            kl.setObjectName("DetailKey")
            kl.setAlignment(Qt.AlignmentFlag.AlignTop)
            kl.setFixedWidth(KEY_WIDTH)            # one key column through every section
            vl = self._para(val, "DetailValue")
            g.addWidget(kl, r, 0)
            g.addWidget(vl, r, 1)
        g.setColumnStretch(1, 1)
        return g

    def _about(self, info) -> QWidget:
        w, v = self._section(self.tr("About this model"))
        alg = info.get("algorithms") or {}
        experts = "; ".join(f"{lang.capitalize()}: {ALGORITHMS.get(a, a)}" for lang, a in alg.items())
        sizes = info.get("split_sizes") or {}
        held = sizes.get("test")
        trained = (self.tr("%1 annotated product reviews in English, Filipino and Taglish")
                   .replace("%1", f"{info['fit_rows']:,}" if isinstance(info.get("fit_rows"), int) else "–"))
        if isinstance(held, int):
            trained += self.tr("; %1 more were held back to test it").replace("%1", f"{held:,}")
        rows = [
            (self.tr("Version"), str(info.get("model_version"))),
            (self.tr("Trained"), str(info.get("created") or "–")[:10]),
            (self.tr("Learned from"), trained + f" ({info.get('training_data')})"),
            (self.tr("How it decides"), self.tr(
                "Three classical experts (%1), combined by a logistic-regression stacker. No deep "
                "learning.").replace("%1", experts)),
            (self.tr("Languages"), self.tr("English, Filipino and Taglish")),
            (self.tr("Set aside for review"), self.tr("comments below %1% confidence, by default")
             .replace("%1", str(round(100 * info["review_threshold"])))),
            (self.tr("Record schema"), str(info.get("schema_version"))),
            (self.tr("Built with"), f"scikit-learn {info.get('sklearn_version')}, "
                                    f"emoji {info.get('emoji_version')}"),
            (self.tr("Application"), f"{C.APP_DISPLAY_NAME} {C.APP_VERSION}"),
        ]
        v.addLayout(self._kv(rows))
        return w

    def _lists(self, info) -> QWidget:
        w, v = self._section(self.tr("Slang and emoji lists"))
        v.addWidget(self._para(self.tr(
            "Changing these lists changes the labels."), "Lead"))

        def state(kind):
            n, h = info[f"{kind}_entries"], info[f"{kind}_lexicon_hash"]
            if info[f"{kind}_modified"]:
                return self.tr("%1 entries, changed by you (list %2; the list that ships is %3)") \
                    .replace("%1", f"{n:,}").replace("%2", str(h)) \
                    .replace("%3", str(info[f"shipped_{kind}_lexicon_hash"]))
            return self.tr("%1 entries, as shipped (list %2)").replace("%1", f"{n:,}").replace("%2", str(h))
        self.slang_state = state("slang")
        self.emoji_state = state("emoji")
        v.addLayout(self._kv([(self.tr("Slang list"), self.slang_state),
                              (self.tr("Emoji list"), self.emoji_state)]))
        row = QHBoxLayout()
        self.edit_lists = self.add_inline_button(self.tr("Edit slang and emoji lists…"), row)
        self.edit_lists.clicked.connect(self.editListsRequested)
        row.addStretch(1)
        v.addLayout(row)
        return w

    def _file(self, info) -> QWidget:
        w, v = self._section(self.tr("Model file"))
        where = (self.tr("The model that ships with this program.") if info["is_default"]
                 else self.tr("A replacement model file: %1").replace("%1", str(info["path"])))
        v.addLayout(self._kv([(self.tr("In use"), where), ("SHA-256", info["sha256"])]))
        v.addWidget(self._para(self.tr(
            "Only use model files from trusted sources.")))
        row = QHBoxLayout()
        self.replace = self.add_inline_button(self.tr("Use another model file…"), row)
        self.replace.clicked.connect(self.replaceRequested)
        self.restore = self.add_inline_button(self.tr("Return to the model that ships"), row)
        self.restore.clicked.connect(self.restoreRequested)
        self.restore.setVisible(not info["is_default"])
        row.addStretch(1)
        v.addLayout(row)
        return w

    def add_inline_button(self, text, row):
        from PySide6.QtWidgets import QPushButton
        b = QPushButton(text)
        row.addWidget(b)
        return b
