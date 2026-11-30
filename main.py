"""Entry point. app.runtime is imported FIRST: it pins BLAS/OpenMP to one thread, which must
happen before numpy is imported (PHASE_C.md 6)."""
import time

_T_PROCESS = time.perf_counter()

import app.runtime  # noqa: E402,F401  (side effect: thread environment variables)

import argparse  # noqa: E402
import sys  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--parity-check", metavar="FIXTURE")
    ap.add_argument("--expect-sha", metavar="SHA256")
    ap.add_argument("--point", default="source")
    ap.add_argument("--out", metavar="RESULT_JSON")
    ap.add_argument("--startup-marker", metavar="PATH",
                    help="write startup timings (window shown, model ready) to PATH")
    ap.add_argument("--theme", choices=["light", "dark"],
                    help="force a scheme instead of following the Windows setting")
    ap.add_argument("--offline-check", metavar="RESULT_JSON",
                    help="block every socket, then run open-analyze-review-save (PHASE_C.md A4)")
    ap.add_argument("--input", metavar="FILE", help="the file for --offline-check (default: the sample)")
    ap.add_argument("--perf-run", metavar="FILE",
                    help="open-analyze-review-save FILE, timing each phase and the interface (--out)")
    ap.add_argument("--restart-check", metavar="RESULT_JSON",
                    help="restart as Settings does; tests/app/check_restart.py judges the result")
    args, _ = ap.parse_known_args(argv)

    if args.offline_check:
        from app import netguard
        netguard.install()                 # before anything else is imported
        from app.flowchecks import run_offline
        return run_offline(args.offline_check, args.input)
    if args.perf_run:
        from app.flowchecks import run_perf
        return run_perf(args.perf_run, args.out)

    if args.restart_check:
        from app.flowchecks import run_restart
        return run_restart(args.restart_check)

    if args.parity_check:
        from app.selftest import run_parity
        return run_parity(args.parity_check, args.expect_sha, args.out, args.point)

    from PySide6.QtWidgets import QApplication

    from app import constants as C
    from app import settings
    from app.theme.theme import theme
    from app.ui.shell import Shell
    qapp = QApplication(sys.argv[:1])
    qapp.setApplicationName(C.APP_NAME)
    qapp.setApplicationDisplayName(C.APP_DISPLAY_NAME)
    theme.load_fonts()
    from app import i18n
    i18n.install(qapp, settings.get("language") or "en")       # before any window is built
    theme.set_text_scale(settings.get("text_size") or "normal")  # Windows' text size, times ours
    saved = settings.get("theme")
    theme.forced = args.theme or (saved if saved in ("light", "dark") else None)
    theme.apply(qapp)
    theme.follow_system(qapp)
    w = Shell(startup_marker=args.startup_marker, t_process=_T_PROCESS)
    geometry = settings.get("window_geometry")
    if geometry:                                  # reopen as the window was left
        from PySide6.QtCore import QByteArray
        w.restoreGeometry(QByteArray.fromBase64(geometry.encode("ascii")))
        w.show()
    else:
        w.showMaximized()
    return qapp.exec()


if __name__ == "__main__":
    sys.exit(main())
