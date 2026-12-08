"""Unified MPA-DFM desktop entry point (PCB, SMT and Checklist)."""
import sys
import traceback

def main(argv=None):
    argv=list(sys.argv[1:] if argv is None else argv)
    # Old diagnostic flags remain explicit compatibility routes. Normal startup
    # never imports Tk or loads the legacy UI.
    from mpa_dfm_qt import QT_DIAGNOSTICS
    if "--legacy-tk" in argv or any(arg.startswith("--check-") and arg.split("=",1)[0] not in QT_DIAGNOSTICS for arg in argv):
        from evan_dfm import main as legacy
        return legacy([arg for arg in argv if arg!="--legacy-tk"])
    from mpa_dfm_qt import main as qt_main
    return qt_main(argv)


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    try:
        sys.exit(main())
    except Exception:
        try:
            from src.infrastructure.diagnostics import log_path
            with log_path().open("w", encoding="utf-8") as handle:
                handle.write(traceback.format_exc())
        except OSError:
            pass
        raise
