"""rc13.11.22: the "Kéo quái (cận chiến)" box check, run by tests/test_ui.py and by the frozen build
(``main.exe --ui-check <out.json>``, build.ps1 after pyinstaller). Opens the UI on temporary configs - the real config
next to the exe is never read or written.

G1RN30H (rc13.11.21): a prince whose config had the bow saved picked the sword on the Main tab; the box stayed hidden
(``AccountTab.on_class_changed`` reloaded the Hunt tab for a wizard only), so the pull could not be turned on.
"""
import json
import os
import shutil
import tempfile

CASES = (("prince", "sword", True), ("knight", "", True), ("prince", "bow", False), ("elf", "", False),
         ("wizard", "", False))


def pull_box_check():
    """-> [failure text]; empty = the box follows the class + weapon at start and on every change, and the orange
    "pull off" line shows only with the box."""
    import tkinter as tk

    from .. import app_paths, characters
    from ..runtime.session import SessionState
    from .main_window import MainWindow

    fails = []

    def opened(cls, weapon=""):
        tmp = tempfile.mkdtemp(prefix="la_ui_pull_")
        app_paths.data_path = lambda name: os.path.join(tmp, name)
        with open(os.path.join(tmp, app_paths.CONFIG_FILE), "w", encoding="utf-8") as fh:
            json.dump({"lang": "vi", "accounts": [{"name": "A", "character_class": cls, "weapon": weapon}]}, fh)
        root = tk.Tk()
        tab = MainWindow(root).current_tab
        root.update()
        return root, tab, tmp

    def close(root, tmp):
        try:
            for after in root.tk.call("after", "info"):  # the UI poll: nothing runs on a destroyed root
                root.after_cancel(after)
            root.destroy()
        except tk.TclError:
            pass
        shutil.rmtree(tmp, ignore_errors=True)

    def shown(tab):
        return tab.scan.pull_box.winfo_manager() == "pack"

    def warned(tab):
        tab.control.show_state(SessionState.STOPPED, False)
        return tab.t("warn_pull_off") in tab.control.lbl_warn.cget("text")

    def want(ok, text):
        if not ok:
            fails.append(text)

    old = app_paths.data_path
    try:
        for cls, weapon, show in CASES:
            root, tab, tmp = opened(cls, weapon)
            try:
                want(shown(tab) == show, f"{cls} {weapon or 'default'}: box shown {shown(tab)} at start")
                want(warned(tab) == (show and cls in ("knight", "prince")), f"{cls} {weapon or 'default'}: orange line")
            finally:
                close(root, tmp)
        root, tab, tmp = opened("prince", "bow")  # the G1RN30H config: a bow saved, the sword picked on the Main tab
        try:
            steps, move = [], 5
            tab.scan.vars["move_range"].set(move)  # typed on the Hunt tab (a save stores the boxes)
            tab.scan.store()
            for kind in ("sword", "bow", "sword"):
                tab.character.weapon.set(tab.t(f"weapon_{kind}"))
                tab.character._on_weapon()
                steps.append((kind, shown(tab), warned(tab)))
            want(steps == [("sword", True, True), ("bow", False, False), ("sword", True, True)],
                 f"weapon changes: {steps}")
            want(tab.account.scan.move_range == move, "a weapon change keeps the Hunt values (move_range)")
            for cls, show in (("wizard", False), ("knight", True)):
                tab.character.selected.set(tab.translator.class_name(characters.get(cls)))
                tab.character._on_pick()
                want(shown(tab) == show and warned(tab) == show, f"class {cls}: box {shown(tab)}")
            tab.scan.vars["melee_pull"].set(1)
            tab.scan.store()
            want(tab.account.scan.melee_pull and not warned(tab), "turned on in the box: no orange line")
        finally:
            close(root, tmp)
    except Exception as exc:  # noqa: BLE001 - reported, the caller decides
        fails.append(f"crashed: {exc!r}")
    finally:
        app_paths.data_path = old
    return fails


def main(out_path):
    """``main.exe --ui-check <out.json>``: {"ok": bool, "fails": [...]}; exit code 0 / 1."""
    fails = pull_box_check()
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump({"ok": not fails, "fails": fails}, fh, ensure_ascii=False)
    return 0 if not fails else 1
