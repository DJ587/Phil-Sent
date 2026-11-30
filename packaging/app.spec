# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for the desktop application (PHASE_C.md 3.4, 6). Build with
# packaging/build.py, never directly: the build script checks the release bundle's SHA-256 and
# moe_core's core hash first, passes the bundle path in SL_RELEASE_BUNDLE, and scans the output
# for forbidden packages afterwards.
#
#   onedir by default (onefile unpacks on every launch and attracts antivirus false positives,
#   D-14); SL_ONEFILE=1 makes the one-file variant instead (D-41), a single .exe that unpacks
#   itself into a temporary folder each time it starts
#   SL_TOC_OUT=<path> writes every module, binary and data file going in, for build.py to check
#   UPX disabled (compressed executables attract antivirus false positives)
#   moe_core frozen under its own module name: the bundle unpickles its classes by module path
import json
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

SPEC_DIR = Path(SPECPATH)
ROOT = SPEC_DIR.parent
sys.path.insert(0, str(ROOT))
from app import constants as C  # noqa: E402  (APP_NAME: one place)

BUNDLE = os.environ["SL_RELEASE_BUNDLE"]

FORBIDDEN = ["torch", "transformers", "tensorflow", "onnxruntime"]
UNUSED = ["tkinter", "matplotlib", "IPython", "notebook", "pytest", "PIL", "pyarrow",
          "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets",
          "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtDBus", "PySide6.QtDesigner",
          "PySide6.QtHelp", "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtPdf",
          "PySide6.QtPdfWidgets", "PySide6.QtSvgWidgets", "PySide6.QtUiTools",
          "PySide6.QtXml", "PySide6.QtConcurrent", "PySide6.QtPrintSupport"]

a = Analysis(
    [str(SPEC_DIR / "entry.py")],
    pathex=[str(ROOT), str(ROOT / "Model Code")],
    binaries=[],
    # app/resources: bundled fonts (OFL), icons (CC0), the sample file, the QSS template
    datas=[(BUNDLE, "model"), (str(ROOT / "app" / "resources"), "app/resources"),
           (str(ROOT / "app" / "theme" / "style.qss.tmpl"), "app/theme")] + collect_data_files("emoji"),
    hiddenimports=["moe_core", "sklearn.calibration", "sklearn.isotonic",
                   "sklearn.svm._classes", "sklearn.linear_model._logistic",
                   "sklearn.feature_extraction.text", "sklearn.pipeline",
                   "sklearn.naive_bayes"],
    hookspath=[],
    runtime_hooks=[str(SPEC_DIR / "rthook_threads.py")],
    excludes=FORBIDDEN + UNUSED,
    noarchive=False,
)
if os.environ.get("SL_TOC_OUT"):                 # what goes in, for the forbidden-package check
    with open(os.environ["SL_TOC_OUT"], "w", encoding="utf-8") as f:
        json.dump(sorted({str(e[0]) for e in list(a.pure) + list(a.binaries) + list(a.datas)}), f)

pyz = PYZ(a.pure)
if os.environ.get("SL_ONEFILE") == "1":
    # one file: everything inside the .exe, unpacked to %TEMP%\_MEI... at each start (D-41)
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name=C.APP_NAME,
        debug=False,
        strip=False,
        upx=False,
        console=False,
        runtime_tmpdir=None,
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name=C.APP_NAME,
        debug=False,
        strip=False,
        upx=False,
        console=False,
    )
    coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, upx_exclude=[], name=C.APP_NAME)
