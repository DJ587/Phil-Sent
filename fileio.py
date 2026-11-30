"""The file service (PHASE_C.md section 5; UI_SPEC.md "File handling rules"). Every rule here
has a test in tests/app/test_m2.py.

Reading
  - every column as text; user data round-trips untouched (this project once lost a category
    to pandas turning the string "None" into a missing value);
  - CSV encodings tried in order: UTF-8 with BOM, UTF-8, cp1252, latin-1; the user is told
    when it was not UTF-8;
  - Excel .xlsx through openpyxl directly, every cell converted by one explicit rule (empty is
    "", never "None"), with a sheet list; .xls refused with a plain request to re-save;
  - empty files, files without rows, and unreadable files give plain-language errors.
Writing
  - CSV in UTF-8 WITH a byte order mark, so Filipino letters and emoji show in Excel;
  - Excel with EVERY text cell written as a string, so "=)" and "-10" stay text; cells over
    32,767 characters are truncated and counted; characters Excel cannot store are removed
    and counted; an "About this analysis" sheet;
  - a locked destination ("open in Excel") gets a plain-language message.
"""
from __future__ import annotations

import datetime as _dt
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from app.errors import ProgramError

ENCODINGS = ("utf-8-sig", "utf-8", "cp1252", "latin-1")
ENCODING_NAMES = {"utf-8-sig": "UTF-8", "utf-8": "UTF-8", "cp1252": "Windows-1252 (Western)",
                  "latin-1": "Latin-1"}
EXCEL_CELL_MAX = 32_767


class FileError(ProgramError):
    """A file failure from the catalogue (app/errors.py): `key` names the entry, `message` is
    shown to the user, `detail` goes to the run log, `code` is the short form."""


@dataclass
class LoadedTable:
    df: pd.DataFrame
    path: Path
    encoding: str | None = None          # CSV only
    sheets: list[str] = field(default_factory=list)   # workbooks only
    sheet: str | None = None
    notices: list[str] = field(default_factory=list)

    @property
    def kind(self) -> str:
        return "xlsx" if self.path.suffix.lower() == ".xlsx" else "csv"


# ------------------------------------------------------------------------------ reading
def read_table(path: str | Path, sheet: str | None = None) -> LoadedTable:
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix == ".xls":
        raise FileError("open.xls", str(p))
    if suffix not in (".csv", ".xlsx"):
        raise FileError("open.type", str(p))
    if not p.is_file():
        raise FileError("open.missing", str(p))
    try:
        t = read_xlsx(p, sheet) if suffix == ".xlsx" else read_csv(p)
    except PermissionError as e:
        raise FileError("open.locked", repr(e))
    if t.df.shape[1] == 0 or len(t.df) == 0:
        raise FileError("open.no_rows", str(p))
    if t.df.shape[1] == 1:
        t.notices.append("This file has one column, so that column is read as the comments.")
    return t


def read_csv(path: str | Path) -> LoadedTable:
    p = Path(path)
    raw = p.read_bytes()
    if not raw.strip(b" \t\r\n\xef\xbb\xbf"):
        raise FileError("open.empty_file", str(p))
    has_bom = raw.startswith(b"\xef\xbb\xbf")
    last = None
    for enc in ENCODINGS:
        if enc == "utf-8-sig" and not has_bom:
            continue
        try:
            raw.decode(enc)
        except UnicodeDecodeError as e:
            last = e
            continue
        try:
            df = pd.read_csv(p, dtype=str, keep_default_na=False, na_filter=False, encoding=enc)
        except pd.errors.EmptyDataError:
            raise FileError("open.empty_file", str(p))
        except pd.errors.ParserError as e:
            raise FileError("open.parse", repr(e))
        t = LoadedTable(df=df, path=p, encoding=enc)
        if enc not in ("utf-8", "utf-8-sig"):
            t.notices.append(f"This file was read as {ENCODING_NAMES[enc]} text, not UTF-8. If "
                             "letters such as ñ look wrong, save it from Excel as "
                             "\"CSV UTF-8\" and open it again.")
        return t
    raise FileError("open.encoding", repr(last))


def _cell_text(v) -> str:
    """One explicit rule per Excel cell type. Empty is "", never "None"."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else repr(v)
    if isinstance(v, _dt.datetime):
        return v.isoformat(sep=" ") if (v.hour or v.minute or v.second) else v.date().isoformat()
    if isinstance(v, (_dt.date, _dt.time)):
        return v.isoformat()
    return str(v)


def sheet_names(path: str | Path) -> list[str]:
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        return list(wb.sheetnames)
    finally:
        wb.close()


def read_xlsx(path: str | Path, sheet: str | None = None) -> LoadedTable:
    from openpyxl import load_workbook
    p = Path(path)
    try:
        wb = load_workbook(p, read_only=True, data_only=True)
    except (zipfile.BadZipFile, KeyError, OSError) as e:
        if isinstance(e, PermissionError):
            raise
        raise FileError("open.xlsx", repr(e))
    try:
        names = list(wb.sheetnames)
        name = sheet if sheet in names else names[0]
        rows = wb[name].iter_rows(values_only=True)
        header = next(rows, None)
        if header is None:
            raise FileError("open.empty_sheet", f"{p} [{name}]")
        cols, seen = [], set()
        for i, h in enumerate(header):
            base = _cell_text(h).strip() or f"Column {i + 1}"
            c, n = base, 2
            while c in seen:
                c, n = f"{base} ({n})", n + 1
            seen.add(c)
            cols.append(c)
        data = []
        for r in rows:
            vals = [_cell_text(v) for v in r][:len(cols)]
            vals += [""] * (len(cols) - len(vals))
            if any(vals):
                data.append(vals)
    finally:
        wb.close()
    df = pd.DataFrame(data, columns=cols, dtype=str) if data else pd.DataFrame(columns=cols, dtype=str)
    t = LoadedTable(df=df, path=p, sheets=names, sheet=name)
    if len(names) > 1:
        t.notices.append(f"This workbook has {len(names)} sheets. Showing \"{name}\"; choose "
                         "another sheet if the comments are elsewhere.")
    return t


# ------------------------------------------------------------------------------ columns
def is_text_like(s: pd.Series) -> float:
    """Share of non-empty values that read like prose (letters and a space)."""
    s = s.astype(str)
    s = s[s.str.strip() != ""]
    if len(s) == 0:
        return 0.0
    return float((s.str.contains(r"[^\W\d_]", regex=True) & s.str.contains(" ", regex=False)).mean())


def propose_text_column(df: pd.DataFrame) -> str | None:
    """The likeliest free-text column (UI_SPEC.md step 2): long values that read like prose,
    weighted by how many are unique. None when no column reads like comments at all."""
    best, best_score = None, 0.0
    for col in df.columns:
        s = df[col].astype(str)
        if len(s) == 0:
            continue
        score = s.str.len().mean() * is_text_like(s) * (s.nunique() / len(s)) ** 0.5
        if score > best_score:
            best, best_score = col, score
    if best is None and df.shape[1] == 1:
        best = df.columns[0]
    return best


# ------------------------------------------------------------------------------ writing
def _atomic_save(path: str | Path, write) -> None:
    """Write to a temporary file beside the destination, then swap it in, so a failed save
    never leaves a half-written file and never damages the file already there."""
    import os
    import tempfile
    dest = Path(path)
    try:
        fd, tmp = tempfile.mkstemp(prefix=".saving-", suffix=dest.suffix, dir=dest.parent)
        os.close(fd)
    except OSError as e:
        raise FileError("save.folder", repr(e))
    try:
        write(tmp)
        os.replace(tmp, dest)
    except PermissionError as e:
        raise FileError("save.locked", repr(e))
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def write_csv(df: pd.DataFrame, path: str | Path) -> None:
    """UTF-8 WITH a byte order mark, so Filipino letters and emoji display in Excel."""
    _atomic_save(path, lambda tmp: df.to_csv(tmp, index=False, encoding="utf-8-sig"))


@dataclass
class ExcelReport:
    truncated_cells: int = 0
    cleaned_cells: int = 0


def write_xlsx(df: pd.DataFrame, path: str | Path, about: list[tuple[str, str]]) -> ExcelReport:
    """Every text cell as a STRING (data type "s"), never a formula or a number, so "=)",
    "-10" and "+63 917..." stay exactly as typed. Numbers the program adds (confidence,
    contributions, codes) are written as numbers. An "About this analysis" sheet follows."""
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    rep = ExcelReport()
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("Results")

    def text_cell(v):
        from openpyxl.cell import WriteOnlyCell
        s = "" if v is None else str(v)
        clean = ILLEGAL_CHARACTERS_RE.sub("", s)
        if clean != s:
            rep.cleaned_cells += 1
        if len(clean) > EXCEL_CELL_MAX:
            clean = clean[:EXCEL_CELL_MAX]
            rep.truncated_cells += 1
        c = WriteOnlyCell(ws, value=clean)
        c.data_type = "s"
        return c

    def is_num(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool)

    # a column the program filled with numbers (confidence, codes, contributions) stays numeric,
    # its gaps empty; the user's own columns are read as text and so are never numeric
    numeric = {c for c in df.columns
               if df[c].map(lambda v: is_num(v) or v == "").all() and df[c].map(is_num).any()}
    ws.append([text_cell(c) for c in df.columns])
    for row in df.itertuples(index=False, name=None):
        out = []
        for col, v in zip(df.columns, row):
            if col in numeric:
                out.append(v if is_num(v) else None)
            elif isinstance(v, bool):
                out.append(v)
            else:
                out.append(text_cell(v))
        ws.append(out)
    about = list(about) + [("Cells cut to Excel's limit of 32,767 characters", str(rep.truncated_cells)),
                           ("Cells with characters Excel cannot store (removed)", str(rep.cleaned_cells))]
    ab = wb.create_sheet("About this analysis")
    for k, v in about:
        ab.append([text_cell(k), text_cell(v)])
    _atomic_save(path, wb.save)
    return rep


_NUMBERY = None


def looks_like_numbers_or_dates(values) -> bool:
    """True when most of a column's non-empty cells are numbers, scores, dates or times rather
    than written comments: "5", "4.5", "100%", "2026-10-01", "10/01/2026", "8:30". Used to warn
    before analyzing the wrong column."""
    import re
    global _NUMBERY
    if _NUMBERY is None:
        _NUMBERY = re.compile(r"^[\s+\-]*[\d.,%/:\- ]+[\sAPMapm.]*$")
    seen = hits = 0
    for v in values:
        s = str(v).strip()
        if not s:
            continue
        seen += 1
        hits += bool(_NUMBERY.match(s)) and any(ch.isdigit() for ch in s)
        if seen >= 2000:
            break
    return seen > 0 and hits / seen >= 0.8


def about_path_for(csv_path: str | Path) -> Path:
    """A CSV has no room for the About sheet, so its fields go in a text file beside it:
    results.csv -> results_about.txt (UI_SPEC.md "File handling rules")."""
    p = Path(csv_path)
    return p.with_name(p.stem + "_about.txt")


def write_about_text(path: str | Path, about: list[tuple[str, str]], results_name: str) -> None:
    """The About fields as plain text (UTF-8 with a byte order mark, for Notepad)."""
    lines = ["About this analysis", "", f"These details describe {results_name}, saved beside this file.", ""]
    lines += [f"{k}: {v}" for k, v in about]

    def write(tmp):
        with open(tmp, "w", encoding="utf-8-sig", newline="\r\n") as f:
            f.write("\n".join(lines) + "\n")
    _atomic_save(path, write)
