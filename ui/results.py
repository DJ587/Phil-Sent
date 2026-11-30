"""Step 4, Review and save (UI_SPEC.md; DESIGN.md "4. Review and save", "The comment drawer").

The comment drawer is the one bold element: every comment as one mark, sorted into three
piles, with the comments worth reading by hand pulled out as a stamped stack. Then the legend,
(in advanced mode) the caution line, filter tabs, the ranked review queue with live estimates, a virtualised
table, and the detail panel where a label can be changed."""
from __future__ import annotations

import datetime as dt

from PySide6.QtCore import (QAbstractProxyModel, QAbstractTableModel, QCoreApplication,
                            QModelIndex, QRectF, QSize, Qt, Signal)
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QComboBox, QFrame, QGridLayout,
                               QHBoxLayout, QHeaderView, QLabel, QPushButton, QScrollArea,
                               QSizePolicy, QSpinBox, QStyle, QStyledItemDelegate, QTableView,
                               QToolButton, QVBoxLayout, QWidget)

from app import review
from app.theme import tokens as T
from app.theme.theme import theme

KEYS = ("pos", "neu", "neg")
SENTIMENT_KEY = {"positive": "pos", "neutral": "neu", "negative": "neg"}
KEY_SENTIMENT = {v: k for k, v in SENTIMENT_KEY.items()}
ROLE_KEY = Qt.ItemDataRole.UserRole + 1        # the program's label: pos / neu / neg / None
ROLE_CONF = Qt.ItemDataRole.UserRole + 2       # float, or None
ROLE_REVIEW = Qt.ItemDataRole.UserRole + 3     # below the review threshold
ROLE_ROW = Qt.ItemDataRole.UserRole + 4        # source row
ROLE_CHANGED = Qt.ItemDataRole.UserRole + 5    # the label the user chose, or None
ROLE_RANK = Qt.ItemDataRole.UserRole + 6       # rank by confidence, least confident first


class Words:
    """The fixed interface words, translatable, in one place (DESIGN.md "Words")."""
    @staticmethod
    def get():
        tr = lambda s: QCoreApplication.translate("Words", s)
        return {"pos": tr("Positive"), "neu": tr("Neutral"), "neg": tr("Negative"),
                "review": tr("Review"), "not": tr("Not analyzed"), "changed": tr("changed"),
                "high": tr("High"), "medium": tr("Medium"), "low": tr("Low")}


HIGH = 0.85      # confidence at or above this reads "High"; below the review threshold, "Low"


def confidence_word(conf, flagged: bool) -> str:
    """Confidence in words for people who do not think in percentages (the % is on hover):
    Low for the comments set aside for review, High from 85 %, Medium between."""
    if conf is None:
        return ""
    return "low" if flagged else "high" if conf >= HIGH else "medium"


def summary_sentence(counts: dict, n_analyzed: int, review_n: int) -> str:
    """The results in one plain sentence, e.g. "Most comments are positive (59 of 148). 19 are
    negative, and 13 are worth reading yourself." """
    tr = lambda s: QCoreApplication.translate("Results", s)
    if n_analyzed <= 0:
        return ""
    names = {"pos": tr("positive"), "neu": tr("neutral"), "neg": tr("negative")}
    top = max(KEYS, key=lambda k: counts[k])
    first = (tr("Most comments are %1 (%2 of %3).") if counts[top] * 2 > n_analyzed else
             tr("The largest group is %1 (%2 of %3)."))
    first = first.replace("%1", names[top]).replace("%2", f"{counts[top]:,}").replace("%3", f"{n_analyzed:,}")
    other = "neg" if top != "neg" else "pos"
    second = tr("%1 are %2").replace("%1", f"{counts[other]:,}").replace("%2", names[other])
    if review_n:
        second += tr(", and %1 need review.").replace("%1", f"{review_n:,}")
    else:
        second += "."
    return f"{first} {second[0].upper()}{second[1:]}"


def draw_swatch(p: QPainter, x: float, cy: float, key: str, size: float = 9, hollow=False):
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    colour = QColor(theme.t[f"{key}_mark"])
    if hollow:
        p.setPen(QPen(colour, 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(x + 0.75, cy - size / 2 + 0.75, size - 1.5, size - 1.5),
                          T.RADIUS["mark"], T.RADIUS["mark"])
    else:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(colour)
        p.drawRoundedRect(QRectF(x, cy - size / 2, size, size), T.RADIUS["mark"], T.RADIUS["mark"])
    p.restore()


def draw_stamp(p: QPainter, x: float, cy: float, text: str) -> float:
    """The needs-review stamp: an amber outline that carries the word. Returns its width."""
    f = theme.ui_font(T.TYPE["small"], 500)
    fm = QFontMetricsF(f)
    w, h = fm.horizontalAdvance(text) + 10, fm.height() + 2
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor(theme.t["review"]), 1.5))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(x + 0.75, cy - h / 2, w, h), T.RADIUS["mark"], T.RADIUS["mark"])
    p.setFont(f)
    p.setPen(QColor(theme.t["ink"]))
    p.drawText(QRectF(x + 0.75, cy - h / 2, w, h), Qt.AlignmentFlag.AlignCenter, text)
    p.restore()
    return w + 1.5


def pct(x: float) -> str:
    return f"{round(100 * x)}%"


# ------------------------------------------------------------------------- the table
class ResultsModel(QAbstractTableModel):
    from app.i18n import N_
    HEADERS = (N_("Comment"), N_("Label"), N_("Confidence"), N_("Language"))

    def __init__(self, parent=None):
        super().__init__(parent)
        self.texts: list[str] = []
        self.records: list[dict] = []
        self.review_flags: list[bool] = []
        self.ranks: list[int | None] = []
        self.corrections: dict[int, str] = {}      # row -> pos / neu / neg
        self.words = Words.get()

    def set_data(self, texts, records, flags, ranks):
        self.beginResetModel()
        self.texts, self.records, self.review_flags, self.ranks = texts, records, flags, ranks
        self.corrections = {}
        self.endResetModel()

    def set_correction(self, row: int, key: str | None):
        if key is None:
            self.corrections.pop(row, None)
        else:
            self.corrections[row] = key
        self.dataChanged.emit(self.index(row, 0), self.index(row, 3))

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.records)

    def columnCount(self, parent=QModelIndex()):
        return 4

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return QCoreApplication.translate("Results", self.HEADERS[section])
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.ToolTipRole:
            from app.i18n import N_
            tip = (None, None, N_("How sure the label is"), N_("Detected language"))[section]
            return QCoreApplication.translate("Results", tip) if tip else None
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.TextAlignmentRole:
            return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row, c = index.row(), index.column()
        r = self.records[row]
        key = SENTIMENT_KEY.get(r["sentiment"])
        if role == ROLE_KEY:
            return key
        if role == ROLE_CONF:
            return r["confidence"]
        if role == ROLE_REVIEW:
            return self.review_flags[row]
        if role == ROLE_ROW:
            return row
        if role == ROLE_CHANGED:
            return self.corrections.get(row)
        if role == ROLE_RANK:
            return self.ranks[row]
        if role == Qt.ItemDataRole.DisplayRole:
            if c == 0:
                return " ".join(self.texts[row].split())
            if c == 1:
                shown = self.corrections.get(row, key)
                return self.words.get(shown, self.words["not"])
            if c == 2:
                word = confidence_word(r["confidence"], self.review_flags[row])
                return self.words.get(word, "")
            if c == 3:
                return (r["language_guess"] or "").capitalize()
        if role == Qt.ItemDataRole.FontRole and c == 0:
            return theme.text_font(T.TYPE["comment"])
        if role == Qt.ItemDataRole.ForegroundRole and c in (2, 3):
            return QColor(theme.t["ink_2"])
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        if role == Qt.ItemDataRole.ToolTipRole and c == 0:
            return self.texts[row]
        if role == Qt.ItemDataRole.ToolTipRole and c == 1:
            tr = lambda s: QCoreApplication.translate("Results", s)
            if row in self.corrections:
                return tr("Changed by you. Original: %1.").replace(
                    "%1", self.words.get(key, "").lower())
            if self.review_flags[row]:
                return tr("Needs review")
            return None
        if role == Qt.ItemDataRole.ToolTipRole and c == 2 and r["confidence"] is not None:
            return QCoreApplication.translate("Results", "%1 confidence").replace(
                "%1", pct(r["confidence"]))
        if role == Qt.ItemDataRole.AccessibleTextRole and c == 1:
            shown = self.corrections.get(row, key)
            text = self.words.get(shown, self.words["not"])
            if row in self.corrections:
                text += ", " + self.words["changed"]
            elif self.review_flags[row]:
                text += ", " + QCoreApplication.translate("Results", "needs review")
            return text
        return None


class FilterProxy(QAbstractProxyModel):
    """All / Positive / Neutral / Negative by the program's label, or the review queue: the
    `budget` least confident comments. Default order: least confident first (UI_SPEC.md), with
    comments that could not be analyzed at the end.

    The visible rows are one list of source rows, filtered and sorted in a single pass over keys
    computed once per file. A QSortFilterProxyModel with Python filterAcceptsRow/lessThan calls
    back into Python once per row and once per comparison: on 75,000 comments that froze the
    window for tens of seconds (the M5 performance test). Sorting and filtering keep the
    selection: persistent indexes are moved to the rows' new places."""

    _BIG = 10 ** 9
    _LABEL_ORDER = {"pos": 0, "neu": 1, "neg": 2, None: 3}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.key = "all"
        self.budget = 0
        self._col = 2
        self._order = Qt.SortOrder.AscendingOrder
        self._rows: list[int] = []
        self._pos: dict[int, int] = {}
        self._text_keys = None              # casefolded comments, made on the first text sort
        self.query = ""                     # the search box: only comments containing it
        self._by_rank = None                # rows least confident first, then those not analyzed

    # ---- the source
    def setSourceModel(self, m):
        super().setSourceModel(m)
        m.modelAboutToBeReset.connect(self.beginResetModel)
        m.modelReset.connect(self._source_reset)
        m.dataChanged.connect(self._source_changed)
        self._rows = self._compute()
        self._pos = {r: i for i, r in enumerate(self._rows)}

    def _source_reset(self):
        self._text_keys = None
        self._by_rank = None
        self._rows = self._compute()
        self._pos = {r: i for i, r in enumerate(self._rows)}
        self.endResetModel()

    def _source_changed(self, top_left, bottom_right, roles=()):
        for r in range(top_left.row(), bottom_right.row() + 1):
            i = self._pos.get(r)
            if i is not None:
                self.dataChanged.emit(self.index(i, 0), self.index(i, self.columnCount() - 1))

    # ---- filter and sort, in one pass
    def _compute(self) -> list[int]:
        m = self.sourceModel()
        if m is None:
            return []
        n = len(m.records)
        ranks = m.ranks
        if self.key == "all":
            rows = list(range(n))
        elif self.key == "review":
            b = self.budget
            rows = [i for i in range(n) if ranks[i] is not None and ranks[i] < b]
        else:
            want = KEY_SENTIMENT[self.key]
            rows = [i for i, r in enumerate(m.records) if r["sentiment"] == want]
        big = self._BIG
        if self._col == 2:
            # the default order needs no sort: the ranks already are it
            if self._by_rank is None:
                ranked = [0] * sum(1 for r in ranks if r is not None)
                rest = []
                for i, rk in enumerate(ranks):
                    if rk is None:
                        rest.append(i)
                    else:
                        ranked[rk] = i
                self._by_rank = ranked + rest
            base = self._by_rank
            if self.key == "all":
                rows = list(base)
            elif self.key == "review":
                rows = base[:min(self.budget, n - sum(1 for r in ranks if r is None))]
            else:
                keep = set(rows)
                rows = [i for i in base if i in keep]
            rows = self._match(rows)
            if self._order == Qt.SortOrder.DescendingOrder:
                rows.reverse()
            return rows
        rows = self._match(rows)
        if self._col == 0:
            if self._text_keys is None:
                self._text_keys = [" ".join(s.split()).casefold() for s in m.texts]
            tk = self._text_keys
            keyf = tk.__getitem__
        elif self._col == 1:
            order = self._LABEL_ORDER
            recs = m.records
            keyf = lambda i: (order[SENTIMENT_KEY.get(recs[i]["sentiment"])],
                              big if ranks[i] is None else ranks[i])
        elif self._col == 3:
            recs = m.records
            keyf = lambda i: (recs[i]["language_guess"] or "").casefold()
        else:
            keyf = lambda i: big if ranks[i] is None else ranks[i]
        rows.sort(key=keyf, reverse=self._order == Qt.SortOrder.DescendingOrder)
        return rows

    def _match(self, rows):
        if not self.query:
            return rows
        m = self.sourceModel()
        if self._text_keys is None:
            self._text_keys = [" ".join(s.split()).casefold() for s in m.texts]
        q, tk = " ".join(self.query.split()).casefold(), self._text_keys
        return [i for i in rows if q in tk[i]]

    def set_query(self, text: str):
        self.query = text.strip()
        self._relayout()

    def _relayout(self):
        self.layoutAboutToBeChanged.emit()
        old = self.persistentIndexList()
        src = [self._rows[i.row()] if i.isValid() and i.row() < len(self._rows) else None for i in old]
        self._rows = self._compute()
        self._pos = {r: i for i, r in enumerate(self._rows)}
        new = []
        for i, s in zip(old, src):
            p = self._pos.get(s) if s is not None else None
            new.append(self.index(p, i.column()) if p is not None else QModelIndex())
        self.changePersistentIndexList(old, new)
        self.layoutChanged.emit()

    def set_key(self, key):
        self.key = key
        self._relayout()

    def set_budget(self, n):
        self.budget = n
        self._relayout()

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        self._col, self._order = column, order
        self._relayout()

    def sortColumn(self) -> int:
        return self._col

    def sortOrder(self):
        return self._order

    # ---- the proxy model
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()):
        m = self.sourceModel()
        return 0 if parent.isValid() or m is None else m.columnCount()

    def index(self, row, column, parent=QModelIndex()):
        if parent.isValid() or not (0 <= row < len(self._rows)) or not (0 <= column < self.columnCount()):
            return QModelIndex()
        return self.createIndex(row, column)

    def parent(self, index=QModelIndex()):
        return QModelIndex()

    def hasChildren(self, parent=QModelIndex()):
        return not parent.isValid() and bool(self._rows)

    def mapToSource(self, proxy_index):
        if not proxy_index.isValid() or proxy_index.row() >= len(self._rows):
            return QModelIndex()
        return self.sourceModel().index(self._rows[proxy_index.row()], proxy_index.column())

    def mapFromSource(self, source_index):
        if not source_index.isValid():
            return QModelIndex()
        p = self._pos.get(source_index.row())
        return QModelIndex() if p is None else self.index(p, source_index.column())


class LabelDelegate(QStyledItemDelegate):
    """The label cell: swatch and word; the review stamp when the comment needs review; when
    the user changed the label, the new label with a hollow swatch and the word "changed"."""

    def paint(self, p, option, index):
        opt = option
        self.initStyleOption(opt, index)
        style = opt.widget.style() if opt.widget else None
        text = opt.text
        opt.text = ""
        if style:
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, p, opt.widget)
        key, changed = index.data(ROLE_KEY), index.data(ROLE_CHANGED)
        r = QRectF(option.rect)
        cy = r.center().y()
        p.save()
        x = r.left() + 8
        shown = changed or key
        if shown:
            draw_swatch(p, x, cy, shown, hollow=bool(changed))
            x += 9 + 8
            f = theme.ui_font(T.TYPE["body"], 500)
            p.setFont(f)
            p.setPen(QColor(theme.t[f"{shown}_text"]))
            tw = QFontMetricsF(f).horizontalAdvance(text)
            p.drawText(QRectF(x, r.top(), tw + 2, r.height()), Qt.AlignmentFlag.AlignVCenter, text)
            x += tw + 10
            if changed:
                f2 = theme.ui_font(T.TYPE["small"])
                p.setFont(f2)
                p.setPen(QColor(theme.t["ink_2"]))
                p.drawText(QRectF(x, r.top(), 80, r.height()), Qt.AlignmentFlag.AlignVCenter,
                           Words.get()["changed"])
            elif index.data(ROLE_REVIEW):
                draw_stamp(p, x, cy, Words.get()["review"])
        else:
            p.setFont(theme.ui_font(T.TYPE["small"]))
            p.setPen(QColor(theme.t["ink_2"]))
            p.drawText(QRectF(x, r.top(), r.width() - 8, r.height()), Qt.AlignmentFlag.AlignVCenter, text)
        p.restore()


# ------------------------------------------------------------------------- the drawer
class CommentDrawer(QWidget):
    """Every comment as one mark, sorted into three piles in proportion, most confident on
    the left of each pile, height showing confidence; the review budget pulled out as a
    stamped stack."""
    activated = Signal(str)            # pos / neu / neg / review

    BAND = 44
    GAP = 6
    STACK = 72
    STACK_GAP = 28

    def __init__(self, parent=None):
        super().__init__(parent)
        self.groups = {k: [] for k in KEYS}
        self.review: list[tuple[str, float]] = []
        self.total = 0
        self.focus_part = 0
        self.hover_part = None
        self.words = Words.get()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setMinimumHeight(self.BAND + theme.px(40))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(QCoreApplication.translate("Results", "Overview of all comments"))
        theme.changed.connect(self.update)

    def sizeHint(self):
        return QSize(800, self.BAND + theme.px(40))

    def set_data(self, records, threshold: float | None = None):
        self.groups = {k: [] for k in KEYS}
        self.review = []
        for r in records:
            k = SENTIMENT_KEY.get(r["sentiment"])
            if k is None:
                continue
            self.groups[k].append(r["confidence"])
            flagged = r["needs_review"] if threshold is None else r["confidence"] < threshold
            if flagged:
                self.review.append((k, r["confidence"]))
        for k in KEYS:
            self.groups[k].sort(reverse=True)
        self.review.sort(key=lambda kv: kv[1])
        self._finish()

    def add_records(self, records):
        """Add one batch while the analysis runs (step 3). Only the new comments are read; each
        pile, already sorted, gets the batch sorted onto its end, and Python's sort merges the
        two runs in about linear time. Rebuilding every pile from every comment after each
        batch had cost more with every batch (revision 1)."""
        new = {k: [] for k in KEYS}
        review = []
        for r in records:
            k = SENTIMENT_KEY.get(r["sentiment"])
            if k is None:
                continue
            new[k].append(r["confidence"])
            if r["needs_review"]:
                review.append((k, r["confidence"]))
        for k in KEYS:
            if new[k]:
                self.groups[k].extend(sorted(new[k], reverse=True))
                self.groups[k].sort(reverse=True)
        if review:
            self.review.extend(sorted(review, key=lambda kv: kv[1]))
            self.review.sort(key=lambda kv: kv[1])
        self._finish()

    def _finish(self):
        self.total = sum(len(v) for v in self.groups.values())
        self.setAccessibleDescription(", ".join(
            f"{self.words[k]} {len(self.groups[k])}" for k in KEYS) + f", {self.words['review']} {len(self.review)}")
        self.update()

    def _parts(self):
        W = self.width() - self.STACK - self.STACK_GAP
        avail = W - 2 * self.GAP
        parts, x = [], 0.0
        n = max(self.total, 1)
        for k in KEYS:
            c = len(self.groups[k])
            w = 0.0 if c == 0 else max(3.0, avail * c / n)
            parts.append((k, x, w))
            x += w + (self.GAP if c else 0)
        parts.append(("review", float(self.width() - self.STACK), float(self.STACK)))
        return parts

    def _height(self, conf):
        """A sure comment stands tall, an uncertain one lower: each pile's silhouette shows
        how sure the program was (DESIGN.md, "The comment drawer")."""
        return self.BAND * (0.42 + 0.58 * max(0.0, min(1.0, conf)))

    def _draw_marks(self, p, x, w, items, colour_of, conf_of):
        n = len(items)
        if n == 0 or w <= 0:
            return
        step = w / n
        if step >= 2.0:
            mark_w = max(1.0, min(3.0, step * 0.45))
            for i, it in enumerate(items):
                h = self._height(conf_of(it))
                p.fillRect(QRectF(x + i * step, self.BAND - h, mark_w, h), QColor(colour_of(it)))
        else:
            cols = int(w)
            for col in range(cols):
                lo = int(col * n / cols)
                hi = max(lo + 1, int((col + 1) * n / cols))
                chunk = items[lo:min(hi, n)]
                h = self._height(sum(conf_of(it) for it in chunk) / len(chunk))
                p.fillRect(QRectF(x + col, self.BAND - h, 1, h), QColor(colour_of(chunk[0])))
            edge = QColor(theme.t["sheet"])
            edge.setAlpha(70)
            for col in range(0, cols, 3):
                p.fillRect(QRectF(x + col, 0, 1, self.BAND), edge)

    def paintEvent(self, _):
        t = theme.t
        p = QPainter(self)
        parts = self._parts()
        for i, (k, x, w) in enumerate(parts):
            if k == "review":
                self._draw_marks(p, x + 4, w - 8, self.review, lambda it: t[f"{it[0]}_mark"],
                                 lambda it: it[1])
                p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                p.setPen(QPen(QColor(t["review"]), 1.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(QRectF(x + 0.75, 0.75, w - 1.5, self.BAND - 1.5),
                                  T.RADIUS["mark"], T.RADIUS["mark"])
                p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            else:
                self._draw_marks(p, x, w, self.groups[k], lambda conf, k=k: t[f"{k}_mark"],
                                 lambda conf: conf)
            if i == self.hover_part or (self.hasFocus() and i == self.focus_part):
                p.fillRect(QRectF(x, self.BAND + 3, w, 2), QColor(t["ink"]))
        y, h = self.BAND + theme.px(10), theme.px(24)
        for (lx, pieces) in self._legend(parts):
            k = pieces[0][3]
            draw_swatch(p, lx, y + h / 2, k, theme.px(10))
            lx += theme.px(16)
            for text, f, colour, _k in pieces:
                p.setFont(f)
                p.setPen(QColor(colour))
                tw = QFontMetricsF(f).horizontalAdvance(text)
                p.drawText(QRectF(lx, y, tw + 2, h), Qt.AlignmentFlag.AlignVCenter, text)
                lx += tw + theme.px(6)
        rx = self._review_x()
        p.setFont(theme.ui_font(T.TYPE["body"], 600))
        p.setPen(QColor(t["ink"]))
        sw = draw_stamp(p, rx, y + h / 2, self.words["review"])
        p.drawText(QRectF(rx + sw + 4, y, theme.px(70), h), Qt.AlignmentFlag.AlignVCenter,
                   f"{len(self.review):,}")
        p.end()

    def _review_x(self) -> float:
        """The review label sits under the stack, right-aligned to it if it is wider."""
        f = theme.ui_font(T.TYPE["small"], 500)
        fb = theme.ui_font(T.TYPE["body"], 600)
        need = (QFontMetricsF(f).horizontalAdvance(self.words["review"]) + 12 + 4
                + QFontMetricsF(fb).horizontalAdvance(f"{len(self.review):,}") + 2)
        return min(float(self.width() - self.STACK) - 2, self.width() - need)

    def _legend(self, parts):
        """Where each pile's label goes: under its pile, never closer than a clear gap to the
        next label, and never into the review label on the right (in a narrow window or with a
        large pile next to the stack, the labels are moved left together; if they still do not
        fit, the percentages are left out). Returns [(x, pieces)]."""
        gap = theme.px(24)

        def pieces(k, with_share):
            c = len(self.groups[k])
            out = [(self.words[k], theme.ui_font(T.TYPE["body"], 500), theme.t[f"{k}_text"], k),
                   (f"{c:,}", theme.ui_font(T.TYPE["body"], 600), theme.t["ink"], k)]
            if with_share and self.total:
                out.append((pct(c / self.total), theme.ui_font(T.TYPE["body"]), theme.t["ink_2"], k))
            return out

        def width(ps):
            return theme.px(16) + sum(QFontMetricsF(f).horizontalAdvance(s) + theme.px(6)
                                      for s, f, _c, _k in ps)

        limit = self._review_x() - gap
        for with_share in (True, False):
            items = [(x, pieces(k, with_share)) for (k, x, w) in parts[:3]]
            xs, end = [], -1e9
            for x, ps in items:                      # left to right: under the pile, spaced
                lx = max(x, end + gap)
                xs.append(lx)
                end = lx + width(ps)
            right = limit                             # right to left: clear of the review label
            for i in range(len(items) - 1, -1, -1):
                w_i = width(items[i][1])
                xs[i] = min(xs[i], right - w_i)
                right = xs[i] - gap
            if xs[0] >= 0 or not with_share:
                return [(max(0.0, x), items[i][1]) for i, x in enumerate(xs)]
        return []

    def _part_at(self, pos):
        for i, (k, x, w) in enumerate(self._parts()):
            if x <= pos.x() <= x + w and pos.y() <= self.BAND + theme.px(36):
                return i
        return None

    def _tip(self, part) -> str:
        if part is None or not self.total:
            return ""
        tr = lambda s: QCoreApplication.translate("Results", s)
        k = self._parts()[part][0]
        live = self.focusPolicy() != Qt.FocusPolicy.NoFocus
        if k == "review":
            tip = tr("%1 need review.").replace("%1", f"{len(self.review):,}")
            return tip + (" " + tr("Click to show them.") if live else "")
        c = len(self.groups[k])
        tip = (tr("%1: %2 comments (%3).").replace("%1", self.words[k]).replace("%2", f"{c:,}")
               .replace("%3", pct(c / self.total)))
        return tip + (" " + tr("Click to show them.") if live else "")

    def mouseMoveEvent(self, ev):
        part = self._part_at(ev.position())
        if part != self.hover_part:
            self.setToolTip(self._tip(part))
            self.hover_part = part
            self.setCursor(Qt.CursorShape.PointingHandCursor if part is not None else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, _):
        self.hover_part = None
        self.update()

    def mousePressEvent(self, ev):
        part = self._part_at(ev.position())
        if part is not None and self.focusPolicy() != Qt.FocusPolicy.NoFocus:
            self.focus_part = part
            self.activated.emit(self._parts()[part][0])

    def keyPressEvent(self, ev):
        if ev.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            self.focus_part = (self.focus_part + (1 if ev.key() == Qt.Key.Key_Right else -1)) % 4
            self.update()
        elif ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.activated.emit(self._parts()[self.focus_part][0])
        else:
            super().keyPressEvent(ev)


# ------------------------------------------------------------------------- detail panel
class LabelValue(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.key, self.review, self.hollow = None, False, False
        self.setMinimumHeight(24)

    def set(self, key, review, hollow=False):
        self.key, self.review, self.hollow = key, review, hollow
        self.update()

    def paintEvent(self, _):
        if not self.key:
            return
        p = QPainter(self)
        cy = self.height() / 2
        draw_swatch(p, 0, cy, self.key, 10, hollow=self.hollow)
        f = theme.ui_font(T.TYPE["body"], 600)
        p.setFont(f)
        p.setPen(QColor(theme.t[f"{self.key}_text"]))
        text = Words.get()[self.key]
        tw = QFontMetricsF(f).horizontalAdvance(text)
        p.drawText(QRectF(16, 0, tw + 2, self.height()), Qt.AlignmentFlag.AlignVCenter, text)
        if self.review:
            draw_stamp(p, 16 + tw + 12, cy, Words.get()["review"])
        p.end()


class DetailPanel(QFrame):
    labelChanged = Signal(int, object)      # row, pos / neu / neg (or None to undo)

    def tech_widgets(self):
        """The researcher's Technical details: the one place in the four steps where the words
        contribution and probability may appear (A3)."""
        return [self.disclosure, self.tech]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Detail")
        self.setFixedWidth(340)
        self.row = None
        self.rec = None
        self.text = ""
        self.probability_provider = None    # set by the shell: text -> {class: p}, via the loader
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()                # scrolls when it does not fit, never squashes
        self.scroll = scroll
        scroll.setObjectName("DetailScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("DetailInner")
        scroll.setWidget(inner)
        outer.addWidget(scroll)
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(T.SPACE["xl"], T.SPACE["l"], T.SPACE["l"], T.SPACE["l"])
        lay.setSpacing(T.SPACE["m"])
        self.comment = QLabel()
        self.comment.setObjectName("DetailComment")
        self.comment.setWordWrap(True)
        self.comment.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.comment.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.comment)
        rule = QFrame()
        rule.setFixedHeight(1)
        rule.setObjectName("HRule")
        lay.addWidget(rule)
        grid = QGridLayout()
        grid.setHorizontalSpacing(T.SPACE["l"])
        grid.setVerticalSpacing(T.SPACE["s"])
        grid.setColumnStretch(1, 1)          # the keys take only their width; the values the rest
        self.label_value = LabelValue()
        self.label_value.setMinimumHeight(theme.px(28))
        self.conf = QLabel()
        self.lang = QLabel()
        self.change = QComboBox()
        w = Words.get()
        self.change.addItems([w["pos"], w["neu"], w["neg"]])
        self.change_l = QLabel(self.tr("Change label"))
        self.change_l.setBuddy(self.change)
        self.change.setAccessibleName(self.tr("Change label"))
        self.keys = []
        for row, (k, wdg) in enumerate(((self.tr("Label"), self.label_value),
                                        (self.tr("Confidence"), self.conf),
                                        (self.tr("Language"), self.lang),
                                        (None, self.change))):
            kl = self.change_l if k is None else QLabel(k)
            kl.setObjectName("DetailKey")
            self.keys.append(kl)
            if isinstance(wdg, QLabel):
                wdg.setObjectName("DetailValue")
            grid.addWidget(kl, row, 0, Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(wdg, row, 1)
        lay.addLayout(grid)
        self.changed_note = QLabel()
        self.changed_note.setObjectName("Secondary")
        self.changed_note.setWordWrap(True)
        self.undo = QPushButton(self.tr("Undo change"))
        self.undo.setToolTip(self.tr("Restore the original label"))
        self.undo.setProperty("role", "link")
        nl = QHBoxLayout()
        nl.setContentsMargins(0, 0, 0, 0)
        nl.addWidget(self.changed_note, 1)
        nl.addWidget(self.undo, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(nl)
        self.disclosure = QToolButton()
        self.disclosure.setObjectName("Disclosure")
        self.disclosure.setText(self.tr("Technical details"))
        self.disclosure.setCheckable(True)
        self.disclosure.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.tech = QLabel()
        self.tech.setObjectName("TechText")
        self.tech.setWordWrap(True)
        self.tech.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.tech.setVisible(False)
        self.disclosure.toggled.connect(self._toggle)
        lay.addWidget(self.disclosure, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.tech)
        lay.addStretch(1)
        self.empty_text = self.tr("Select a comment to read it in full.")
        self.advanced = False                    # Technical details: advanced mode only
        self.change.activated.connect(self._user_changed)
        self.undo.clicked.connect(lambda: self.row is not None and self.labelChanged.emit(self.row, None))
        theme.changed.connect(self._restyle)
        self._restyle()
        self.show_record(None, None, None)

    def _restyle(self):
        self.disclosure.setIcon(theme.icon("chevron-down" if self.disclosure.isChecked()
                                           else "chevron-right", "ink_2", 16))

    def _toggle(self, on):
        self.tech.setVisible(on and self.advanced)
        if on and self.advanced:
            self._fill_tech()
        self._restyle()

    def set_advanced(self, on: bool):
        self.advanced = on
        if not on:
            self.disclosure.setChecked(False)
        self.show_record(self.row, self.text, self.rec, getattr(self, "_changed", None),
                         getattr(self, "_flagged", False))

    def _user_changed(self, i):
        if self.row is None or self.rec is None or self.rec["sentiment"] is None:
            return
        key = KEYS[i]
        original = SENTIMENT_KEY[self.rec["sentiment"]]
        self.labelChanged.emit(self.row, None if key == original else key)

    def show_record(self, row, text, rec, changed=None, flagged=False):
        self.row, self.rec, self.text = row, rec, text or ""
        self._changed, self._flagged = changed, flagged
        has = rec is not None
        analyzable = has and rec["sentiment"] is not None
        for w in (self.label_value, self.conf, self.lang, *self.keys):
            w.setVisible(has)
        self.change.setVisible(analyzable)
        self.change_l.setVisible(analyzable)
        self.disclosure.setVisible(analyzable and self.advanced)
        if not has:
            self.comment.setText(self.empty_text)
            self.tech.setVisible(False)
            self.changed_note.setVisible(False)
            self.undo.setVisible(False)
            return
        self.comment.setText(f"“{self.text.strip()}”" if self.text.strip() else self.tr("(empty comment)"))
        key = SENTIMENT_KEY.get(rec["sentiment"])
        shown = changed or key
        self.label_value.set(shown, flagged and not changed, hollow=bool(changed))
        if rec["confidence"] is None:
            self.conf.setText("")
        else:
            word = Words.get()[confidence_word(rec["confidence"], flagged)]
            self.conf.setText(f"{word} ({pct(rec['confidence'])})")
        self.lang.setText((rec["language_guess"] or "").capitalize())
        if analyzable:
            self.change.setCurrentIndex(KEYS.index(shown))
        w = Words.get()
        self.changed_note.setVisible(bool(changed))
        self.undo.setVisible(bool(changed))
        if changed:
            self.changed_note.setText(self.tr("Changed by you. Original: %1.")
                                      .replace("%1", w[key].lower()))
        if not analyzable:
            self.label_value.setVisible(False)
            self.conf.setText(self.tr("Empty comment; not analyzed."))
        self.tech.setVisible(self.disclosure.isChecked() and analyzable and self.advanced)
        if self.tech.isVisible():
            self._fill_tech()

    def _fill_tech(self):
        rec = self.rec
        if rec is None or rec["sentiment"] is None:
            return
        lines = [self.tr("For researchers.")]
        if self.probability_provider is not None:
            probs = self.probability_provider(self.text)
            lines.append(self.tr("Class probabilities: ") + ", ".join(
                f"{k} {v:.3f}" for k, v in probs.items()))
        lines.append(self.tr("Signed contribution of each language expert to the program's label "
                             "(%1), in logits (positive pushes toward it, negative away; not "
                             "shares): ").replace("%1", rec["sentiment"])
                     + ", ".join(f"{e} {rec['contrib_' + e]:+.2f}" for e in ("english", "filipino", "taglish")
                                 if rec["contrib_" + e] is not None) + ".")
        lines.append(self.tr("Strongest contributor: ") + (rec["strongest_contributor"] or "none") + ".")
        self.tech.setText("\n".join(lines))


# ------------------------------------------------------------------------- the review bar
class ReviewBar(QFrame):
    """Shown on the Needs review tab: choose how many of the least confident comments to read,
    with, in advanced mode, a live estimate from the training corpus (UI_SPEC.md, D-27)."""
    budgetChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ReviewBar")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(T.SPACE["m"], T.SPACE["s"], T.SPACE["m"], T.SPACE["s"])
        lay.setSpacing(T.SPACE["s"])
        a = QLabel(self.tr("Review the"))
        self.choice = QComboBox()
        self.choice.setAccessibleName(self.tr("How many comments to read"))
        self.custom = QSpinBox()
        self.custom.setRange(1, 10_000_000)
        self.custom.setGroupSeparatorShown(True)
        self.custom.setAccessibleName(self.tr("Number of comments to read"))
        self.custom.setVisible(False)
        b = QLabel(self.tr("least confident comments."))
        self.estimate = QLabel()
        self.estimate.setObjectName("Estimate")
        self.estimate.setWordWrap(True)
        for w in (a, self.choice, self.custom, b):
            lay.addWidget(w)
        lay.addSpacing(T.SPACE["l"])
        lay.addWidget(self.estimate, 1)
        self.one_by_one = QPushButton(self.tr("Review one by one…"))
        self.one_by_one.setProperty("role", "primary")
        self.one_by_one.setToolTip(self.tr("One at a time, with keys 1, 2 and 3"))
        lay.addWidget(self.one_by_one)
        self.advanced, self._last = False, (None, 0)
        self.choice.activated.connect(self._chosen)
        self.custom.valueChanged.connect(lambda v: self.custom.isVisible() and self.budgetChanged.emit(v))

    def setup(self, default: int, n: int):
        self.n = n
        self.choice.blockSignals(True)
        self.choice.clear()
        self.options = [default] + [b for b in review.BUDGETS if b < n] + [None]
        labels = [self.tr("%1 (default)").replace("%1", f"{default:,}")]
        labels += [f"{b:,}" for b in review.BUDGETS if b < n]
        labels += [self.tr("Custom number")]
        self.choice.addItems(labels)
        self.choice.setCurrentIndex(0)
        self.choice.blockSignals(False)
        self.custom.setMaximum(max(1, n))
        self.custom.setValue(max(1, min(default, n)))
        self.custom.setVisible(False)

    def _chosen(self, i):
        v = self.options[i]
        self.custom.setVisible(v is None)
        self.budgetChanged.emit(self.custom.value() if v is None else v)

    def set_advanced(self, on: bool):
        self.advanced = on
        self.show_estimate(*self._last)

    def show_estimate(self, est: dict | None, budget: int):
        self._last = (est, budget)
        if est is None or not self.advanced:
            self.estimate.setText("")          # the empty label still holds the bar's spacing
            return
        self.estimate.setText(self.tr(
            "From the training corpus: these would catch about %1 of the mistakes, and about %2 of "
            "these %3 are likely wrong.")
            .replace("%1", pct(est["caught"])).replace("%2", f"{est['wrong']:,}")
            .replace("%3", f"{min(budget, self.n):,}"))


# ------------------------------------------------------------------------- the page
class EmptyState(QFrame):
    """What an empty page shows: one sentence on what will appear, and the way to start."""

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self.setObjectName("EmptySheet")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(T.SPACE["xxl"], T.SPACE["xxl"], T.SPACE["xxl"], T.SPACE["xxl"])
        lay.addStretch(1)
        self.text = QLabel(text)
        self.text.setObjectName("EmptyText")
        self.text.setWordWrap(True)
        self.text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.text.setMaximumWidth(theme.px(640))
        self.text.setMinimumWidth(theme.px(520))
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.text)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addSpacing(T.SPACE["l"])
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.browse = QPushButton(QCoreApplication.translate("Results", "Choose a file…"))
        self.browse.setProperty("role", "primary")
        self.sample = QPushButton(QCoreApplication.translate("Results", "Open the sample"))
        buttons.addWidget(self.browse)
        buttons.addSpacing(T.SPACE["s"])
        buttons.addWidget(self.sample)
        buttons.addStretch(1)
        lay.addLayout(buttons)
        lay.addStretch(1)


class ResultsPage(QWidget):
    anotherRequested = Signal()
    saveRequested = Signal()
    openFolderRequested = Signal(str)
    correctionsChanged = Signal(int)
    saveCorrectionsRequested = Signal()
    browseRequested = Signal()
    sampleRequested = Signal()
    openFileRequested = Signal(str)
    reviewOneByOneRequested = Signal()
    summaryRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.texts, self.records = [], []
        self.curve = None
        self.words = Words.get()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(T.SPACE["xl"], T.SPACE["l"], T.SPACE["xl"], T.SPACE["l"])
        outer.setSpacing(0)

        top = QHBoxLayout()
        names = QVBoxLayout()
        names.setSpacing(2)
        self.file_name = QLabel()
        self.file_name.setObjectName("Heading")
        self.file_note = QLabel()
        self.file_note.setObjectName("Secondary")
        names.addWidget(self.file_name)
        names.addWidget(self.file_note)
        top.addLayout(names, 1)
        self.summary_btn = QPushButton(self.tr("Summary to print…"))
        self.summary_btn.setToolTip(self.tr("A one-page PDF to print"))
        top.addWidget(self.summary_btn, 0, Qt.AlignmentFlag.AlignTop)
        top.addSpacing(T.SPACE["s"])
        self.another_btn = QPushButton(self.tr("Analyze another file"))
        top.addWidget(self.another_btn, 0, Qt.AlignmentFlag.AlignTop)
        top.addSpacing(T.SPACE["s"])
        self.save_btn = QPushButton(self.tr("Save results"))
        self.save_btn.setProperty("role", "primary")
        top.addWidget(self.save_btn, 0, Qt.AlignmentFlag.AlignTop)
        outer.addLayout(top)

        self.saved_bar = QFrame()
        self.saved_bar.setObjectName("SavedBar")
        sbl = QHBoxLayout(self.saved_bar)
        sbl.setContentsMargins(T.SPACE["m"], T.SPACE["xs"], T.SPACE["m"], T.SPACE["xs"])
        self.saved_icon = QLabel()
        self.saved_text = QLabel()
        self.saved_text.setObjectName("SavedText")
        self.saved_text.setWordWrap(True)
        self.open_folder = QPushButton(self.tr("Open containing folder"))
        self.open_folder.setProperty("role", "link")
        self.open_file = QPushButton(self.tr("Open the file"))
        self.open_file.setProperty("role", "link")
        sbl.addWidget(self.saved_icon)
        sbl.addWidget(self.saved_text, 1)
        sbl.addWidget(self.open_file)
        sbl.addWidget(self.open_folder)
        self.open_file.clicked.connect(lambda: self.openFileRequested.emit(self._saved_path))
        self.saved_bar.setVisible(False)
        self._saved_path = ""
        self.open_folder.clicked.connect(lambda: self.openFolderRequested.emit(self._saved_path))
        outer.addSpacing(T.SPACE["s"])
        outer.addWidget(self.saved_bar)
        outer.addSpacing(T.SPACE["s"])

        self.display = QLabel()
        self.display.setObjectName("Display")
        self.summary = QLabel()
        self.summary.setObjectName("Summary")
        self.summary.setWordWrap(True)
        drow = QHBoxLayout()
        drow.setSpacing(T.SPACE["xl"])
        drow.addWidget(self.display, 0, Qt.AlignmentFlag.AlignBottom)
        drow.addWidget(self.summary, 1, Qt.AlignmentFlag.AlignBottom)
        outer.addLayout(drow)
        outer.addSpacing(T.SPACE["s"])
        self.drawer = CommentDrawer()
        outer.addWidget(self.drawer)
        self.caution = QLabel(self.tr(        # advanced mode only
            "Counts are approximate: slightly fewer comments are marked neutral, and slightly more "
            "positive, than a careful reader would mark."))
        self.caution.setObjectName("Caution")
        self.caution.setWordWrap(True)
        outer.addWidget(self.caution)
        outer.addSpacing(T.SPACE["l"])

        sheet = QFrame()
        sheet.setObjectName("Sheet")
        sl = QVBoxLayout(sheet)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(0)
        bar = QFrame()
        bar.setObjectName("FilterBar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(T.SPACE["s"], 0, T.SPACE["s"], 0)
        bl.setSpacing(0)
        self.tabs = {}
        self.tab_group = QButtonGroup(self)
        self.tab_group.setExclusive(True)
        for key in ("all", "pos", "neu", "neg", "review"):
            b = QPushButton()
            b.setProperty("role", "filter")
            b.setProperty("tone", key)
            b.setCheckable(True)
            self.tab_group.addButton(b)
            bl.addWidget(b)
            self.tabs[key] = b
            b.clicked.connect(lambda _=False, k=key: self.set_filter(k))
        bl.addStretch(1)
        from PySide6.QtWidgets import QLineEdit
        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search.setPlaceholderText(self.tr("Find a word…"))
        self.search.setAccessibleName(self.tr("Find comments containing a word"))
        self.search.setToolTip(self.tr("Find comments (Ctrl+F)"))
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(theme.px(200))
        self.found = QLabel()
        self.found.setObjectName("SortNote")
        bl.addWidget(self.search)
        bl.addWidget(self.found)
        bl.addSpacing(T.SPACE["m"])
        from PySide6.QtCore import QTimer
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(250)
        self._search_timer.timeout.connect(self._apply_search)
        self.search.textChanged.connect(lambda _t: self._search_timer.start())
        self.changes = QLabel()
        self.changes.setObjectName("SortNote")
        self.save_changes = QPushButton(self.tr("Save changed labels…"))
        self.save_changes.setProperty("role", "link")
        self.save_changes.setToolTip(self.tr("Save the changed labels as a separate file"))
        self.sort_note = QLabel()
        self.sort_note.setObjectName("SortNote")
        for w in (self.changes, self.save_changes):
            bl.addWidget(w)
            w.setVisible(False)
        bl.addSpacing(T.SPACE["l"])
        bl.addWidget(self.sort_note)
        sl.addWidget(bar)
        self.review_bar = ReviewBar()
        self.review_bar.setVisible(False)
        sl.addWidget(self.review_bar)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.model = ResultsModel(self)
        self.proxy = FilterProxy(self)
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setItemDelegateForColumn(1, LabelDelegate(self.table))
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(theme.px(T.ROW_HEIGHT))
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.table.setSortingEnabled(True)
        self.table.setAccessibleName(self.tr("Comments and their labels"))
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c, w in ((1, theme.px(210)), (2, theme.px(124)), (3, theme.px(110))):
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.Fixed)
            hh.resizeSection(c, w)
        hh.setHighlightSections(False)
        hh.setSortIndicatorShown(False)
        hh.sortIndicatorChanged.connect(self._sort_changed)
        self.detail = DetailPanel()
        body.addWidget(self.table, 1)
        body.addWidget(self.detail)
        sl.addLayout(body, 1)
        outer.addWidget(sheet, 1)
        self.sheet = sheet
        self.empty_box = EmptyState(self.tr(
            "Open and analyze a file to see results here."))
        self.empty_box.browse.clicked.connect(self.browseRequested)
        self.empty_box.sample.clicked.connect(self.sampleRequested)
        self.empty_box.setVisible(False)
        outer.addWidget(self.empty_box, 1)

        self.table.selectionModel().currentRowChanged.connect(self._row_changed)
        self.drawer.activated.connect(self.set_filter)
        self.save_btn.clicked.connect(self.saveRequested)
        self.another_btn.clicked.connect(self.anotherRequested)
        self.save_changes.clicked.connect(self.saveCorrectionsRequested)
        self.summary_btn.clicked.connect(self.summaryRequested)
        self.review_bar.one_by_one.clicked.connect(self.reviewOneByOneRequested)
        self.detail.labelChanged.connect(self.set_correction)
        self._undo: list[tuple[int, str | None]] = []
        self._undoing = False
        self.review_bar.budgetChanged.connect(self.set_budget)
        theme.changed.connect(self._restyle)
        self._restyle()

    def clear(self):
        """No results yet (nothing analyzed, or a new file opened): the page says so, and its
        buttons are greyed out until there is something to save."""
        self.set_results(self.tr("No results yet"), [], [])
        self.file_note.setText("")
        self.display.setText("")
        self.has_results = False
        for b in (self.save_btn, self.another_btn, self.summary_btn, *self.tabs.values()):
            b.setEnabled(False)
        for w in (self.drawer, self.caution, self.sheet, self.display, self.summary):
            w.setVisible(False)
        self.empty_box.setVisible(True)

    def set_advanced(self, on: bool):
        self.advanced = on
        self.detail.set_advanced(on)
        self.review_bar.set_advanced(on)
        self.caution.setVisible(on and self.has_results)

    def _restyle(self):
        self.save_btn.setIcon(theme.icon("save", "on_primary", 18))
        self.saved_icon.setPixmap(theme.icon_pixmap("check", theme.t["ink"], 16))
        self.table.viewport().update()

    # ---- results in
    def set_results(self, file_name: str, texts: list[str], records: list[dict], when=None,
                    threshold: float | None = None, curve: dict | None = None):
        from app.output import needs_review
        self.texts, self.records, self.curve = texts, records, curve
        self.has_results = True
        for b in (self.save_btn, self.another_btn, self.summary_btn, *self.tabs.values()):
            b.setEnabled(True)
        if hasattr(self, "empty_box"):
            for w in (self.drawer, self.sheet, self.display, self.summary):
                w.setVisible(True)
            self.caution.setVisible(getattr(self, "advanced", False))
            self.empty_box.setVisible(False)
        self._undo = []
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.proxy.query = ""
        self.found.setText("")
        self.saved_bar.setVisible(False)
        when = when or dt.date.today()
        n = len(records)
        flags = [needs_review(r, threshold) and r["sentiment"] is not None for r in records]
        skipped = sum(1 for r in records if r["sentiment"] is None)
        self.n_analyzed = n - skipped
        self.file_name.setText(file_name)
        note = self.tr("Analyzed on %1.").replace("%1", f"{when.day} {when.strftime('%B')} {when.year}")
        if skipped:
            note += " " + (self.tr("1 empty comment was skipped.") if skipped == 1 else
                           self.tr("%1 empty comments were skipped.").replace("%1", str(skipped)))
        self.file_note.setText(note)
        self.display.setText(self.tr("%1 comments").replace("%1", f"{n:,}"))
        self.drawer.set_data(records, threshold)
        self.default_budget = sum(flags)
        # least confident first BEFORE the new rows arrive, so they are ordered once, by rank
        self.table.sortByColumn(2, Qt.SortOrder.AscendingOrder)
        self.model.set_data(texts, records, flags, review.ranks(records))
        self.proxy.set_budget(self.default_budget)
        self.review_bar.setup(self.default_budget, self.n_analyzed)
        self._update_counts()
        self._update_changes()
        self.set_filter("all")
        self.table.sortByColumn(2, Qt.SortOrder.AscendingOrder)
        counts = {k: len(self.drawer.groups[k]) for k in KEYS}
        self.summary.setText(summary_sentence(counts, self.n_analyzed, self.default_budget))

    def _apply_search(self):
        self.proxy.set_query(self.search.text())
        n = self.proxy.rowCount()
        q = self.search.text().strip()
        self.found.setText("" if not q else self.tr("1 found") if n == 1 else
                           self.tr("%1 found").replace("%1", f"{n:,}"))
        if n:
            self.table.selectRow(0)
        else:
            self.detail.show_record(None, None, None)

    def review_queue(self) -> list[int]:
        """The comments to review one by one: the review budget, least confident first."""
        budget = self.proxy.budget or self.default_budget
        ranks = self.model.ranks
        order = sorted((i for i, r in enumerate(ranks) if r is not None and r < budget),
                       key=lambda i: ranks[i])
        return order

    def undo_last(self) -> bool:
        """Ctrl+Z: take back the last label change, whichever comment it was."""
        if not self._undo:
            return False
        row, previous = self._undo.pop()
        self._undoing = True
        try:
            self.set_correction(row, previous)
        finally:
            self._undoing = False
        self.select_source_row(row)
        return True

    def _update_counts(self):
        counts = {k: len(self.drawer.groups[k]) for k in KEYS}
        labels = {"all": self.tr("All"), "pos": self.words["pos"], "neu": self.words["neu"],
                  "neg": self.words["neg"], "review": self.tr("Needs review")}
        nums = {"all": len(self.records), **counts, "review": self.default_budget}
        for k, b in self.tabs.items():
            b.setText(f"{labels[k]}  {nums[k]:,}")

    # ---- filtering and the review queue
    def set_filter(self, key):
        self.tabs[key].setChecked(True)
        self.proxy.set_key(key)
        self.review_bar.setVisible(key == "review")
        if key == "review":
            self.table.sortByColumn(2, Qt.SortOrder.AscendingOrder)
            self.set_budget(self.proxy.budget or self.default_budget)
        if self.proxy.rowCount():
            self.table.selectRow(0)
        else:
            self.detail.show_record(None, None, None)

    def set_budget(self, n: int):
        self.proxy.set_budget(n)
        self.review_bar.show_estimate(review.estimate(self.curve, n, self.n_analyzed), n)
        if self.proxy.rowCount():
            self.table.selectRow(0)

    def _sort_changed(self, col, order):
        asc = order == Qt.SortOrder.AscendingOrder
        notes = {0: (self.tr("Comments A to Z"), self.tr("Comments Z to A")),
                 1: (self.tr("By label"), self.tr("By label, reversed")),
                 2: (self.tr("Least confident first"), self.tr("Most confident first")),
                 3: (self.tr("By language"), self.tr("By language, reversed"))}
        self.sort_note.setText(notes[col][0 if asc else 1])

    # ---- corrections
    def set_correction(self, row: int, key):
        if not self._undoing and self.model.corrections.get(row) != key:
            self._undo.append((row, self.model.corrections.get(row)))
        self.model.set_correction(row, key)
        self._update_changes()
        self._row_changed(self.table.currentIndex(), None)
        self.correctionsChanged.emit(len(self.model.corrections))

    def corrections(self) -> dict[int, str]:
        """row -> the label the user chose, as the export words (positive / neutral / negative)."""
        return {r: KEY_SENTIMENT[k] for r, k in self.model.corrections.items()}

    def _update_changes(self):
        n = len(self.model.corrections)
        self.changes.setText(self.tr("You changed 1 label.") if n == 1 else
                             self.tr("You changed %1 labels.").replace("%1", f"{n:,}"))
        self.changes.setVisible(n > 0)
        self.save_changes.setVisible(n > 0)

    # ---- selection, saving
    def select_source_row(self, row: int):
        idx = self.proxy.mapFromSource(self.model.index(row, 0))
        if idx.isValid():
            self.table.selectRow(idx.row())
            self.table.scrollTo(idx)

    def _row_changed(self, cur, _prev):
        if cur is None or not cur.isValid():
            self.detail.show_record(None, None, None)
            return
        row = self.proxy.mapToSource(cur).row()
        self.detail.show_record(row, self.texts[row], self.records[row],
                                changed=self.model.corrections.get(row),
                                flagged=self.model.review_flags[row])

    def show_saved(self, path: str, note: str = ""):
        import os
        self._saved_path = path
        self.saved_text.setText(self.tr("Saved %1.").replace("%1", os.path.basename(path)) + note)
        self.saved_bar.setVisible(True)
