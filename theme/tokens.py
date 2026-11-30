"""Design tokens: the ONE source of truth for colour, type, spacing and shape (docs/DESIGN.md).
The QSS (app/theme/style.qss.tmpl) and the custom-painted widgets read these; nothing else
hard-codes a colour or a size. Light and dark come from the same names.
"""
from __future__ import annotations

# ---------------------------------------------------------------- colour
LIGHT = {
    # base: bond paper under office light, ruled sheets, ink
    "paper": "#F1F2F4",        # window background
    "sheet": "#FFFFFF",        # reading surfaces: the comments, the overview
    "rule": "#D6DAE0",         # hairline rules between rows and sections
    "rule_strong": "#B9BFC8",  # input borders, the drop tray's dashed edge
    "ink": "#1C1F25",          # body text
    "ink_2": "#474E59",        # secondary text (at least 7:1 on paper: never dim)
    "hover": "#E7E9ED",        # quiet hover on the window
    "selected": "#DDEBEC",     # selected table row (a tint of the primary)
    # primary action: "ledger ink", a deep teal (chosen at D0 approval, 2026-11-06)
    "primary": "#083A40",
    "primary_hover": "#062F34",
    "primary_pressed": "#052629",
    "on_primary": "#FFFFFF",
    "focus": "#083A40",
    # sentiment (fixed by the brief: blue / orange / grey, amber outline for review)
    "pos_text": "#1D5DA6", "pos_mark": "#3D82D2", "pos_tint": "#E2ECF8",
    "neg_text": "#A3460C", "neg_mark": "#D9701F", "neg_tint": "#FAEADC",
    "neu_text": "#5B626C", "neu_mark": "#878E98", "neu_tint": "#EBEDF0",
    "review": "#9C6D00",       # the needs-review stamp outline
    "review_tint": "#FBF3DC",
    "error": "#A3460C",
}

DARK = {
    "paper": "#191B1F",
    "sheet": "#22252A",
    "rule": "#353941",
    "rule_strong": "#4C525C",
    "ink": "#E8EAED",
    "ink_2": "#BCC2CB",
    "hover": "#262A30",
    "selected": "#21383A",
    "primary": "#E2F3F3",
    "primary_hover": "#FFFFFF",
    "primary_pressed": "#C6E6E7",
    "on_primary": "#0B3439",
    "focus": "#E2F3F3",
    "pos_text": "#8EBAF1", "pos_mark": "#6AA2E6", "pos_tint": "#1E2C3D",
    "neg_text": "#F3A86C", "neg_mark": "#E8873E", "neg_tint": "#3A2A1E",
    "neu_text": "#AEB4BD", "neu_mark": "#868D97", "neu_tint": "#2B2F35",
    "review": "#E0B23A",
    "review_tint": "#352E1B",
    "error": "#F3A86C",
}

# The alternative NOT chosen at D0 ("stamp ink" violet), kept so the colour checks still
# cover it and the comparison stays reproducible. The program uses the teal above.
ALT_ACCENT = {
    "light": {"primary": "#40205E", "primary_hover": "#341A4D", "primary_pressed": "#29143C",
              "focus": "#40205E", "selected": "#E9E3F0"},
    "dark": {"primary": "#EFE8F7", "primary_hover": "#FFFFFF", "primary_pressed": "#DCD0EC",
             "on_primary": "#2A1640", "focus": "#EFE8F7", "selected": "#352C40"},
}

SCHEMES = {"light": LIGHT, "dark": DARK}

# ---------------------------------------------------------------- type (points)
FONT_UI = "Atkinson Hyperlegible Next"   # the interface: labels, buttons, numbers
FONT_TEXT = "Literata"                   # the comments themselves: a reading face
TYPE = {               # at 100 %; app/theme/theme.py multiplies them by the text scale
    "display": 28,     # the overview's total
    "title": 18,       # screen title
    "heading": 13.5,   # section heading
    "body": 11,        # UI_SPEC: base font 11 pt (a step up from 10, for older eyes)
    "small": 10,       # secondary text; nothing smaller
    "comment": 12,     # UI_SPEC: table 12 pt; the comments in the table
    "comment_large": 14,  # one comment read on its own, in the detail panel
}
TEXT_SIZES = {"normal": 1.0, "large": 1.15, "larger": 1.3}   # Settings, times Windows' own
WEIGHT = {"regular": 400, "medium": 500, "semibold": 600, "bold": 700}

# ---------------------------------------------------------------- spacing and shape (px)
SPACE = {"xxs": 2, "xs": 4, "s": 8, "m": 12, "l": 16, "xl": 24, "xxl": 32, "xxxl": 48}
RADIUS = {
    "sheet": 0,        # paper has square corners: sheets, the table, the overview
    "mark": 2,         # sentiment swatches and the review stamp
    "input": 4,        # fields, combo boxes, filter tabs
    "button": 6,       # buttons
    "tray": 10,        # the drop tray on Welcome: the one soft, receiving shape
}
ROW_HEIGHT = 32        # table rows at 100 % (theme.px scales it with the text)
MIN_WINDOW = (1280, 640)   # fits 1366x768 with the taskbar and title bar
