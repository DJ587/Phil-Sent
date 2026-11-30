"""The one-page summary to print (UI_SPEC.md step 4): an A4 PDF of the results, for a meeting
or a report. Drawn with QPdfWriter (part of QtGui, so no printing module is shipped); the user
prints it from their PDF viewer.

On the page: the program's name and the file, the total, the results in one sentence, the three
labels as bars with counts and shares, how many comments are worth reading by hand, the
negative comments the program is surest about (up to twelve; emoji left out, since a PDF cannot
use Windows' colour emoji font), and at the foot the program's name and version."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QMarginsF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPageLayout, QPageSize, QPainter, QPdfWriter

from app import constants as C
from app.theme import tokens as T

KEYS = ("pos", "neu", "neg")
MAX_NEGATIVE = 12


def _tr(s: str) -> str:
    return QCoreApplication.translate("Summary", s)


DPI = 150


def write_summary_pdf(path: str | Path, file_name: str, records: list[dict], texts: list[str],
                      review_n: int, sentence: str, model_version: str,
                      when: dt.date | None = None, preview: str | Path | None = None) -> Path:
    """Writes the PDF; with `preview`, also the same page as a PNG (for checking the layout)."""
    path = Path(path)
    pdf = QPdfWriter(str(path))
    pdf.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    pdf.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait,
                                  QMarginsF(18, 18, 18, 18), QPageLayout.Unit.Millimeter))
    pdf.setResolution(DPI)
    pdf.setTitle(_tr("%1 summary: %2").replace("%1", C.APP_DISPLAY_NAME).replace("%2", file_name))
    pdf.setCreator(f"{C.APP_DISPLAY_NAME} {C.APP_VERSION}")
    p = QPainter(pdf)
    _paint(p, pdf.width(), pdf.height(), file_name, records, texts, review_n, sentence,
           model_version, when or dt.date.today())
    p.end()
    if preview is not None:
        from PySide6.QtGui import QImage
        img = QImage(pdf.width(), pdf.height(), QImage.Format.Format_RGB32)
        img.setDotsPerMeterX(round(DPI / 0.0254))
        img.setDotsPerMeterY(round(DPI / 0.0254))
        img.fill(QColor("#FFFFFF"))
        q = QPainter(img)
        _paint(q, img.width(), img.height(), file_name, records, texts, review_n, sentence,
               model_version, when or dt.date.today())
        q.end()
        img.save(str(preview))
    return path


def _paint(p, W, H, file_name, records, texts, review_n, sentence, model_version, when):
    """One A4 page, on any paint device of width W and height H at DPI."""
    from app.ui.results import Words
    words = Words.get()
    t = T.LIGHT
    y = 0.0

    def font(size, weight=400, face=T.FONT_UI):
        f = QFont(face)
        f.setPointSizeF(size)
        f.setWeight(QFont.Weight(weight))
        return f

    def text(s, f, colour="ink", height=None, flags=Qt.TextFlag.TextWordWrap):
        nonlocal y
        p.setFont(f)
        p.setPen(QColor(t[colour]))
        rect = QRectF(0, y, W, 10_000)
        br = p.boundingRect(rect, int(flags), s)
        p.drawText(QRectF(0, y, W, br.height()), int(flags), s)
        y += (height if height is not None else br.height())

    n = len(records)
    counts = {"pos": sum(1 for r in records if r["sentiment"] == "positive"),
              "neu": sum(1 for r in records if r["sentiment"] == "neutral"),
              "neg": sum(1 for r in records if r["sentiment"] == "negative")}
    analysed = sum(counts.values())
    text(_tr("%1 summary").replace("%1", C.APP_DISPLAY_NAME), font(9, 600), "ink_2")
    text(file_name, font(16, 600))
    text(_tr("Analyzed on %1.").replace("%1", f"{when.day} {when.strftime('%B')} {when.year}"),
         font(9), "ink_2")
    y += 30
    text(_tr("%1 comments").replace("%1", f"{n:,}"), font(26, 600))
    y += 6
    text(sentence, font(11))
    y += 30

    bar_h, label_w = 34.0, W * 0.24
    for k in KEYS:
        share = counts[k] / analysed if analysed else 0
        p.setFont(font(11, 600))
        p.setPen(QColor(t[f"{k}_text"]))
        p.drawText(QRectF(0, y, label_w, bar_h), int(Qt.AlignmentFlag.AlignVCenter), words[k])
        bw = (W - label_w - W * 0.2) * share
        p.fillRect(QRectF(label_w, y + 6, max(bw, 2), bar_h - 12), QColor(t[f"{k}_mark"]))
        p.setFont(font(11))
        p.setPen(QColor(t["ink"]))
        p.drawText(QRectF(label_w + bw + 12, y, W * 0.2, bar_h), int(Qt.AlignmentFlag.AlignVCenter),
                   f"{counts[k]:,}  ({round(100 * share)}%)")
        y += bar_h + 6
    y += 14
    if n - analysed:
        text(_tr("%1 empty comments were skipped.").replace("%1", f"{n - analysed:,}"),
             font(10), "ink_2")
    text(_tr("%1 comments need review.")
         .replace("%1", f"{review_n:,}"), font(10))
    y += 30

    neg = sorted((i for i, r in enumerate(records) if r["sentiment"] == "negative"),
                 key=lambda i: -records[i]["confidence"])[:MAX_NEGATIVE]
    if neg:
        text(_tr("Negative comments"), font(12, 600))
        y += 8
        cf = font(10, 400, T.FONT_TEXT)
        fm = QFontMetricsF(cf, p.device())          # measured at the page's resolution
        foot_room = 100
        import emoji as _emoji
        for i in neg:
            # a PDF cannot use Windows' colour emoji font, so emoji would print as empty boxes
            s = " ".join(_emoji.replace_emoji(texts[i], replace=" ").split())
            if not s:
                continue
            if len(s) > 240:
                s = s[:237].rstrip() + "…"
            br = p.boundingRect(QRectF(24, y, W - 24, 10_000), int(Qt.TextFlag.TextWordWrap), f"“{s}”")
            if y + br.height() > H - foot_room:
                break
            p.setFont(cf)
            p.setPen(QColor(t["ink"]))
            p.fillRect(QRectF(0, y + fm.height() / 2 - 4, 8, 8), QColor(t["neg_mark"]))
            p.drawText(QRectF(24, y, W - 24, br.height()), int(Qt.TextFlag.TextWordWrap), f"“{s}”")
            y += br.height() + 10

    y = H - 60
    p.fillRect(QRectF(0, y, W, 1), QColor(t["rule"]))
    y += 12
    text(_tr("Made with %1 %2.")
         .replace("%1", C.APP_DISPLAY_NAME).replace("%2", C.APP_VERSION),
         font(8), "ink_2")
