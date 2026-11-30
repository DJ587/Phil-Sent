"""Save results, step one: what the saved file will look like (UI_SPEC.md step 4).

Before the user chooses where to save, this shows the first rows of the file exactly as they
will be saved: their own columns, unchanged and in the same order, then the columns the program
adds, tinted and marked "new", at the right end. It names the added columns and the column
they follow, says what else is saved (the About sheet, or the _about.txt file beside a CSV),
and offers the two choices that change the file: Excel or CSV, and whether to add details
(confidence, language, needs review, versions) besides the label. The preview is built by the
same function that writes the file (app.output.append_outputs), on the first rows only.

"Which comments" saves all of them (the default) or only some: one label, the ones set aside
for review, the ones the user changed, or the ones shown on screen now (tab and search)."""
from __future__ import annotations

from PySide6.QtWidgets import QButtonGroup, QCheckBox, QComboBox, QHBoxLayout, QLabel, QRadioButton

from app.output import append_outputs
from app.theme import tokens as T
from app.ui.dialogs import Dialog
from app.ui.preview import TablePreview

ROWS = 5
SUBSETS = ("all", "pos", "neu", "neg", "review", "changed", "shown")


class SavePreviewDialog(Dialog):
    def __init__(self, parent, df, records, info: dict, opts: dict, corrections: dict,
                 fmt: str = "xlsx", subsets: dict | None = None):
        super().__init__(parent, self.tr("Save results"), self.tr(
            "Results are saved as a new file. Your original file is not changed."))
        scr = parent.screen().availableGeometry() if parent is not None and parent.screen() else None
        self.resize(900 if scr is None else min(900, scr.width() - 80),
                    560 if scr is None else min(560, scr.height() - 80))
        self.df, self.records, self.info, self.opts = df, records, info, dict(opts)
        self.all_corrections = dict(corrections)
        self.has_corrections = bool(corrections)
        self.subsets = subsets or {"all": list(range(len(df)))}

        choices = QHBoxLayout()
        choices.setSpacing(T.SPACE["l"])
        lab = QLabel(self.tr("Save as"))
        lab.setObjectName("FieldLabel")
        self.formats = QButtonGroup(self)
        self.xlsx = QRadioButton(self.tr("Excel workbook (.xlsx)"))
        self.csv = QRadioButton(self.tr("CSV file (.csv)"))
        for i, b in enumerate((self.xlsx, self.csv)):
            self.formats.addButton(b, i)
        (self.xlsx if fmt == "xlsx" else self.csv).setChecked(True)
        choices.addWidget(lab)
        choices.addWidget(self.xlsx)
        choices.addWidget(self.csv)
        choices.addStretch(1)
        self.body.addLayout(choices)
        which = QHBoxLayout()
        wl = QLabel(self.tr("Which comments"))
        wl.setObjectName("FieldLabel")
        self.which = QComboBox()
        self.which.setAccessibleName(self.tr("Which comments to save"))
        names = {"all": self.tr("All comments"), "pos": self.tr("Only the positive ones"),
                 "neu": self.tr("Only the neutral ones"), "neg": self.tr("Only the negative ones"),
                 "review": self.tr("Only those needing review"),
                 "changed": self.tr("Only changed labels"),
                 "shown": self.tr("Only those shown on screen")}
        for key in SUBSETS:
            rows = self.subsets.get(key)
            if rows is None or (key != "all" and not rows):
                continue
            self.which.addItem(f"{names[key]} ({len(rows):,})", key)
        wl.setBuddy(self.which)
        which.addWidget(wl)
        which.addWidget(self.which)
        which.addStretch(1)
        self.body.addLayout(which)
        self.details = QCheckBox(self.tr("Also add confidence, language and review columns"))
        self.details.setChecked(self.opts.get("detail") == "details")
        self.body.addWidget(self.details)

        heading = QLabel(self.tr("Preview"))
        heading.setObjectName("Heading")
        self.body.addSpacing(T.SPACE["s"])
        self.body.addWidget(heading)
        self.preview = TablePreview(ROWS, cap=160, picked_cap=220)
        self.body.addWidget(self.preview)
        self.summary = QLabel()
        self.summary.setObjectName("Lead")
        self.summary.setWordWrap(True)
        self.body.addWidget(self.summary)
        self.body.addStretch(1)

        cancel = self.add_button(self.tr("Cancel"))
        cancel.clicked.connect(self.reject)
        self.go = self.add_button(self.tr("Choose where to save…"), "primary")
        self.go.setDefault(True)
        self.go.clicked.connect(self.accept)
        self.details.toggled.connect(self.refresh)
        self.which.currentIndexChanged.connect(lambda _i: self.refresh())
        self.formats.idClicked.connect(lambda _i: self.refresh())
        self.refresh()

    def detail(self) -> str:
        return "details" if self.details.isChecked() else "label"

    def fmt(self) -> str:
        return "xlsx" if self.xlsx.isChecked() else "csv"

    def subset(self) -> str:
        return self.which.currentData() or "all"

    def rows(self) -> list[int]:
        return list(self.subsets.get(self.subset(), self.subsets["all"]))

    def refresh(self, *_):
        rows = self.rows()[:ROWS]
        head = self.df.iloc[rows]
        corrections = None
        # label_changed_to appears when a changed comment is among those saved, as in the file
        if any(r in self.all_corrections for r in self.rows()):
            corrections = {j: self.all_corrections[r] for j, r in enumerate(rows)
                           if r in self.all_corrections} or {-1: ""}
        out, renamed = append_outputs(head, [self.records[r] for r in rows], self.info["model_version"],
                                      self.info["schema_version"], detail=self.detail(),
                                      technical=self.opts.get("technical", False),
                                      prefix=self.opts.get("prefix", ""),
                                      threshold=self.opts.get("threshold"),
                                      corrections=corrections)
        n_own = self.df.shape[1]
        added = list(out.columns[n_own:])
        self.added = added
        self.preview.set_frame(list(out.columns), out.values.tolist(),
                               picked=range(n_own, len(out.columns)), marker=self.tr("new"))
        self.preview.set_picked(range(n_own, len(out.columns)))
        last = str(self.df.columns[-1]) if n_own else ""
        names = ", ".join(added)
        text = (self.tr("New columns after “%2”: %3.").replace("%1", f"{n_own:,}").replace("%2", last)
                .replace("%3", names) if n_own != 1 else
                self.tr("New columns: %1.")
                .replace("%1", names))
        if renamed:
            text += " " + self.tr("Renamed to keep your columns: %1.").replace(
                "%1", ", ".join(f"{a} → {b}" for a, b in renamed.items()))
        total, chosen = len(self.subsets["all"]), len(self.rows())
        if chosen != total:
            text += " " + self.tr("%1 of %2 comments are saved.").replace(
                "%1", f"{chosen:,}").replace("%2", f"{total:,}")
        if self.fmt() == "xlsx":
            text += " " + self.tr("An “About this analysis” sheet is added.")
        else:
            text += " " + self.tr("A details file (_about.txt) is saved beside it.")
        self.summary.setText(text)
