"""The frame every step page sits in (DESIGN.md "Layout").

The page's content is a column of at most 1,120 px, centred, inside a scroll area (on a wide
screen the space either side reads as margin, not as something missing), and its
action buttons (Back, Analyze comments, Cancel) sit in a bar below it that never scrolls away.
When the window is small or Windows display scaling is large, the content scrolls instead of
being squeezed: squeezing is what clipped the sample comments and laid the More options boxes
over their own help text."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from app.theme import tokens as T

MAX_WIDTH = 1120


def _column(parent_layout: QHBoxLayout, max_width: int) -> QWidget:
    content = QWidget()
    content.setObjectName("PageColumn")
    content.setMaximumWidth(max_width)
    parent_layout.addStretch(1)
    parent_layout.addWidget(content, 10)
    parent_layout.addStretch(1)
    return content


def page_frame(page: QWidget, max_width: int = MAX_WIDTH, bar: bool = True):
    """Returns (content layout, action-bar layout or None, scroll area)."""
    outer = QVBoxLayout(page)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)
    scroll = QScrollArea()
    scroll.setObjectName("PageScroll")
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    inner = QWidget()
    inner.setObjectName("PageInner")
    row = QHBoxLayout(inner)
    row.setContentsMargins(T.SPACE["xl"], T.SPACE["xxl"], T.SPACE["xl"], T.SPACE["l"])
    lay = QVBoxLayout(_column(row, max_width))
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    scroll.setWidget(inner)
    outer.addWidget(scroll, 1)
    if not bar:
        return lay, None, scroll
    bar_w = QWidget()
    bar_w.setObjectName("ActionBar")
    brow = QHBoxLayout(bar_w)
    brow.setContentsMargins(T.SPACE["xl"], T.SPACE["s"], T.SPACE["xl"], T.SPACE["l"])
    actions = QHBoxLayout(_column(brow, max_width))
    actions.setContentsMargins(0, 0, 0, 0)
    actions.setSpacing(T.SPACE["s"])
    outer.addWidget(bar_w)
    return lay, actions, scroll
