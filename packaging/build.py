"""
build.py - build the desktop application (PHASE_C.md 3.4, 6). Run with the app environment:

    .venv-app\\Scripts\\python.exe packaging\\build.py [--bundle PATH] [--iscc PATH] [--onefile]

--onefile builds the single-.exe variant instead (D-41) into packaging/dist/onefile/: the same
checks, read from the build's table of contents and from inside the .exe; no installer.

FAILS, rather than producing an installer, if:
  - the bundle being packaged does not match the release SHA-256;
  - the moe_core.py being frozen does not hash to the release core hash (the bundle's
    meta["core_hash"]);
  - any forbidden package (torch, transformers, tensorflow, onnxruntime) is present in the
    output folder;
  - the bundle copied into the output does not match the release SHA-256.
Then compiles the Inno Setup installer if ISCC.exe is found, and writes
packaging/dist/build_manifest.json.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from app import constants as C  # noqa: E402

FORBIDDEN = ("torch", "transformers", "tensorflow", "onnxruntime")
ISCC_CANDIDATES = [Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Inno Setup 6" / "ISCC.exe",
                   Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Inno Setup 6" / "ISCC.exe",
                   Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe"]


def fail(msg):
    raise SystemExit(f"BUILD FAILED: {msg}")


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def default_bundle() -> Path:
    cands = [ROOT / "moe_output" / C.BUNDLE_FILENAME]
    if ROOT.parent.name == ".worktrees":
        cands.append(ROOT.parent.parent / "moe_output" / C.BUNDLE_FILENAME)
    return next((c for c in cands if c.is_file()), cands[-1])


def frozen_core_hash() -> str:
    """core_hash() of the exact moe_core.py PyInstaller will freeze (pathex: Model Code/)."""
    path = ROOT / "Model Code" / "moe_core.py"
    spec = importlib.util.spec_from_file_location("_moe_core_for_build", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod                 # dataclasses look the module up here
    try:
        spec.loader.exec_module(mod)
        return mod.core_hash()                   # the module's own hash, not a reimplementation
    finally:
        sys.modules.pop(spec.name, None)


def dir_size(p: Path) -> tuple[int, int]:
    files = [f for f in p.rglob("*") if f.is_file()]
    return sum(f.stat().st_size for f in files), len(files)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", default=None)
    ap.add_argument("--iscc", default=None)
    ap.add_argument("--no-installer", action="store_true")
    ap.add_argument("--onefile", action="store_true",
                    help="one .exe that unpacks itself at each start, instead of a folder (D-41)")
    ap.add_argument("--distpath", default=None,
                    help="output folder (default packaging/dist); use another while a build there is running")
    args = ap.parse_args()
    t0 = time.time()

    bundle = Path(args.bundle) if args.bundle else default_bundle()
    if not bundle.is_file():
        fail(f"bundle not found: {bundle}")
    bsha = sha256(bundle)
    if bsha != C.RELEASE_BUNDLE_SHA256:
        fail(f"{bundle} has SHA-256 {bsha}, not the release {C.RELEASE_BUNDLE_SHA256}")
    core = frozen_core_hash()
    if core != C.RELEASE_CORE_HASH:
        fail(f"Model Code/moe_core.py hashes to {core}, not the release core hash {C.RELEASE_CORE_HASH}")
    print(f"assertions: bundle SHA-256 = release; moe_core core_hash {core} = release")

    if args.onefile:
        return build_onefile(args, bundle, bsha, core, t0)
    dist, work = (Path(args.distpath) if args.distpath else HERE / "dist"), HERE / "build"
    out = dist / C.APP_NAME
    if out.exists():
        shutil.rmtree(out)
    env = {**os.environ, "SL_RELEASE_BUNDLE": str(bundle)}
    cmd = [sys.executable, "-m", "PyInstaller", str(HERE / "app.spec"), "--noconfirm", "--clean",
           "--distpath", str(dist), "--workpath", str(work), "--log-level", "WARN"]
    print("running:", " ".join(cmd), flush=True)
    r = subprocess.run(cmd, cwd=ROOT, env=env)
    if r.returncode != 0:
        fail(f"PyInstaller exited {r.returncode}")

    found = sorted({str(p.relative_to(out)) for p in out.rglob("*")
                    if any(part.lower() == f or part.lower().startswith(f + "-") or
                           part.lower().startswith(f + ".")
                           for part in p.relative_to(out).parts for f in FORBIDDEN)})
    if found:
        fail(f"forbidden packages in the output: {found[:10]}")
    shipped = out / "_internal" / "model" / C.BUNDLE_FILENAME
    if not shipped.is_file() or sha256(shipped) != C.RELEASE_BUNDLE_SHA256:
        fail(f"the bundle in the output is missing or altered: {shipped}")
    exe = out / f"{C.APP_NAME}.exe"
    size, nfiles = dir_size(out)
    print(f"output: {out} ({size / 1e6:.1f} MB, {nfiles} files); forbidden packages: none; "
          f"shipped bundle SHA-256 = release")

    installer = None
    iscc = Path(args.iscc) if args.iscc else next((c for c in ISCC_CANDIDATES if c.is_file()), None)
    if args.no_installer:
        print("installer: skipped (--no-installer)")
    elif iscc is None or not iscc.is_file():
        print("installer: NOT BUILT - Inno Setup (ISCC.exe) not found")
    else:
        odir = HERE / "Output"
        cmd = [str(iscc), f"/DAppName={C.APP_NAME}", f"/DAppDisplayName={C.APP_DISPLAY_NAME}",
               f"/DAppVersion={C.APP_VERSION}", f"/DAppPublisher={C.APP_PUBLISHER}",
               f"/DSourceDir={out}", f"/O{odir}", str(HERE / "installer.iss")]
        r = subprocess.run(cmd, cwd=HERE)
        if r.returncode != 0:
            fail(f"ISCC exited {r.returncode}")
        installer = odir / f"{C.APP_NAME}-setup-{C.APP_VERSION}.exe"
        print(f"installer: {installer} ({installer.stat().st_size / 1e6:.1f} MB)")

    manifest = {"app_name": C.APP_NAME, "app_version": C.APP_VERSION,
                "model_version": C.RELEASE_MODEL_VERSION, "bundle_sha256": bsha,
                "core_hash": core, "output_dir": str(out), "output_bytes": size,
                "output_files": nfiles, "exe": str(exe), "exe_sha256": sha256(exe),
                "installer": str(installer) if installer else None,
                "installer_bytes": installer.stat().st_size if installer else None,
                "installer_sha256": sha256(installer) if installer else None,
                "forbidden_found": found, "python": platform.python_version(),
                "build_seconds": round(time.time() - t0, 1),
                "built": time.strftime("%Y-%m-%dT%H:%M:%S")}
    (dist / "build_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print("BUILD OK")


def forbidden_in(names) -> list[str]:
    """The forbidden packages themselves: a top-level module (torch, torch.nn, ...) or a top-level
    folder or file (torch/lib/..., onnxruntime-1.x.dist-info). Modules that only carry the name
    inside another package, such as scipy's and scikit-learn's array_api_compat.torch adapters
    (which touch torch only if it is installed), are not the package and are not flagged."""
    hits = set()
    for n in names:
        s = str(n).replace("\\", "/")
        first = (s.split("/")[0] if "/" in s else s.split(".")[0]).lower()
        if any(first == f or first.startswith(f + "-") or first.startswith(f + ".") for f in FORBIDDEN):
            hits.add(str(n))
    return sorted(hits)


def build_onefile(args, bundle: Path, bsha: str, core: str, t0: float):
    """The single-.exe variant: everything inside one file, unpacked at each start."""
    from PyInstaller.archive.readers import CArchiveReader
    dist = Path(args.distpath) if args.distpath else HERE / "dist" / "onefile"
    work = HERE / "build-onefile"
    work.mkdir(parents=True, exist_ok=True)
    out = dist / f"{C.APP_NAME}.exe"
    if out.exists():
        out.unlink()
    toc_file = work / "toc.json"
    env = {**os.environ, "SL_RELEASE_BUNDLE": str(bundle), "SL_ONEFILE": "1",
           "SL_TOC_OUT": str(toc_file)}
    cmd = [sys.executable, "-m", "PyInstaller", str(HERE / "app.spec"), "--noconfirm", "--clean",
           "--distpath", str(dist), "--workpath", str(work), "--log-level", "WARN"]
    print("running:", " ".join(cmd), flush=True)
    r = subprocess.run(cmd, cwd=ROOT, env=env)
    if r.returncode != 0 or not out.is_file():
        fail(f"PyInstaller exited {r.returncode}")
    names = json.loads(toc_file.read_text(encoding="utf-8"))
    archive = CArchiveReader(str(out))
    found = forbidden_in(names) + forbidden_in(archive.toc)
    if found:
        fail(f"forbidden packages in the build: {found[:10]}")
    inside = [n for n in archive.toc if str(n).replace("\\", "/").endswith("model/" + C.BUNDLE_FILENAME)]
    if len(inside) != 1:
        fail(f"the bundle is not inside the .exe exactly once: {inside}")
    shipped_sha = hashlib.sha256(archive.extract(inside[0])).hexdigest()
    if shipped_sha != C.RELEASE_BUNDLE_SHA256:
        fail(f"the bundle inside the .exe is altered: {shipped_sha}")
    size = out.stat().st_size
    print(f"output: {out} ({size / 1e6:.1f} MB, one file); forbidden packages: none "
          f"({len(names):,} entries checked); bundle inside the .exe SHA-256 = release")
    print("installer: skipped (one-file variant)")
    manifest = {"app_name": C.APP_NAME, "app_version": C.APP_VERSION, "variant": "onefile",
                "model_version": C.RELEASE_MODEL_VERSION, "bundle_sha256": bsha,
                "core_hash": core, "output": str(out), "output_bytes": size,
                "exe_sha256": sha256(out), "entries_checked": len(names),
                "forbidden_found": found, "python": platform.python_version(),
                "build_seconds": round(time.time() - t0, 1),
                "built": time.strftime("%Y-%m-%dT%H:%M:%S")}
    (dist / "build_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print("BUILD OK")


if __name__ == "__main__":
    main()
