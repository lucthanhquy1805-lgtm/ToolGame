"""rc13.11.11 A2-A4: notice a tool that died (G1RN30H 06/12: main.exe killed twice in 2 h inside the NVIDIA D3D12
driver nvwgf2umx_cfg.dll, 0xc0000005, while DirectML ran YOLOX - no traceback, no "[ENGINE] stopped").

- ``running.flag`` next to the config: written at start, removed by ``clean_exit`` (ui.main_window.run). Still there at
  the next start = the last run died -> log ``previous_crash`` + an orange line on the Main tab.
- ``faulthandler`` writes the Python stacks of a hard crash to ``crash_<stamp>.txt`` (deleted on a clean exit if empty).
- ``gpu_info`` (WMI Win32_VideoController through PowerShell, on a thread): an NVIDIA driver older than
  ``OLD_DRIVER_YEAR`` = orange line (the crash PC ran 387.92 of 2017-10-06 on a GTX 1060).
"""
import faulthandler
import os
import subprocess
import sys
import threading
import time

from .. import app_paths

FLAG_FILE = "running.flag"
OLD_DRIVER_YEAR = 2021
PS_GPU = ("Get-CimInstance Win32_VideoController | ForEach-Object { "
          "\"$($_.Name)|$($_.DriverVersion)|$(if ($_.DriverDate) { $_.DriverDate.ToString('yyyy-MM-dd') })\" }")

STATE = {"previous_crash": None, "gpus": None, "old_driver": None}  # read by ui/panels/control_panel
_crash_file = None


def _flag_path():
    return app_paths.data_path(FLAG_FILE)


def install(log=print):
    """At start, after logging_setup.install: previous crash check, the run flag, faulthandler, gpu_info thread."""
    global _crash_file
    path = _flag_path()
    try:
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                STATE["previous_crash"] = f.read().strip() or "?"
            log(f"previous_crash: the tool started {STATE['previous_crash']} did not exit cleanly "
                "(no [ENGINE] exit) - check crash_*.txt / the Windows event log")
        with open(path, "w", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S"))
    except OSError as exc:
        log(f"run flag error: {exc}")
    try:
        _crash_file = open(app_paths.data_path(f"crash_{time.strftime('%Y%m%d_%H%M%S')}.txt"), "w", encoding="utf-8")
        faulthandler.enable(file=_crash_file, all_threads=True)
    except OSError as exc:
        log(f"faulthandler off: {exc}")
    if sys.platform == "win32":
        threading.Thread(target=lambda: read_gpu_info(log=log), daemon=True, name="gpu-info").start()


def clean_exit():
    """The tool closes normally: no previous_crash next time, an empty crash file goes."""
    print("[ENGINE] exit")
    try:
        os.remove(_flag_path())
    except OSError:
        pass
    if _crash_file is not None:
        try:
            faulthandler.disable()
            _crash_file.close()
            if os.path.getsize(_crash_file.name) == 0:
                os.remove(_crash_file.name)
        except OSError:
            pass


def _run_ps(cmd):
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd], capture_output=True,
                          text=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout


def parse_gpus(text):
    """'name|version|yyyy-mm-dd' lines -> [{name, version, date}]."""
    gpus = []
    for line in (text or "").splitlines():
        parts = [p.strip() for p in line.split("|")]
        if len(parts) >= 2 and parts[0]:
            gpus.append({"name": parts[0], "version": parts[1], "date": parts[2] if len(parts) > 2 else ""})
    return gpus


def old_nvidia(gpus):
    """The first NVIDIA card whose driver is dated before OLD_DRIVER_YEAR, else None."""
    for g in gpus:
        year = g["date"][:4]
        if "nvidia" in g["name"].lower() and year.isdigit() and int(year) < OLD_DRIVER_YEAR:
            return g
    return None


def read_gpu_info(run=_run_ps, log=print):
    try:
        gpus = parse_gpus(run(PS_GPU))
    except Exception as exc:  # no PowerShell / WMI off: no warning, just the log
        log(f"gpu_info: unreadable ({exc})")
        return None
    STATE["gpus"], STATE["old_driver"] = gpus, old_nvidia(gpus)
    log("gpu_info: " + ("; ".join(f"{g['name']} driver {g['version']} ({g['date'] or '?'})" for g in gpus) or "none"))
    return gpus
