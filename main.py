r"""Lineage Classic Auto — V3 entry point.

Same behaviour as auto_lineage_classic_v1.py, reorganised into the
`lineage_auto` package: features split per module, settings split per account,
and character classes described as data.

Build:
    .venv\Scripts\pyinstaller --noconfirm main.spec

    Output is the folder ``dist/main/`` (onedir). Zip that whole folder for
    customers — ``main.exe`` inside it will not start without ``_internal``.
    ``main.spec`` packs every ``model/*.onnx`` present at build time (all hunt
    maps that have a file). It does not pack ``.pth`` checkpoints. Drop a new
    ONNX into ``model/`` and rebuild to include it. The build env must have
    ``onnxruntime`` (CPU). CUDA / DirectML are not used.
"""

import multiprocessing
import sys

from lineage_auto import logging_setup
from lineage_auto.winapi.console import dpi_aware, hide_console, set_below_normal_priority


def main():
    hide_console()
    dpi_aware()  # rc13.11.49: before Tk - mss used to switch it at Start (the tool window jumped left)
    if len(sys.argv) == 3 and sys.argv[1] == "--ui-check":  # rc13.11.22: build.ps1 checks the frozen UI
        import os

        sys.stdout = sys.stdout or open(os.devnull, "w")  # console=False: no stdout, and no log next to the exe
        sys.stderr = sys.stderr or sys.stdout
        from lineage_auto.ui import selfcheck  # before the log setup: nothing is written next to the exe

        code = selfcheck.main(sys.argv[2])
        sys.stdout.flush()
        os._exit(code or 0)  # rc13.11.38: not sys.exit - the `keyboard` hook outlives the interpreter (tests/test_ui.py)
    logging_setup.install()
    from lineage_auto.runtime import crash_guard

    crash_guard.install()  # rc13.11.11: previous_crash, faulthandler, gpu_info
    set_below_normal_priority()

    from lineage_auto.ui.main_window import run

    run()


if __name__ == "__main__":
    multiprocessing.freeze_support()  # rc13.11.11: the DirectML detector runs in a child process (detect_proc)
    main()
