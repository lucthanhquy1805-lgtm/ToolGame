"""UI v7 preview: run the tool in demo mode on the dev PC and save one picture per tab.

Usage:  python tests/ui_screenshots.py [--out docs/ui_v7] [--size 440x640] [--langs vi,ko] [--tabs support]
rc13.11: the Support tab is wide - python tests/ui_screenshots.py --tabs support --size 1100x900

Demo mode: a temporary data folder (the real lineage_auto_config.json is never touched) with the game PC
config of 23/11 19:56, the "cursors seen" box filled from records_game/20261123_193903_observe, fake HP/MP and
kills. Also prints, per tab, whether the page fits without scrolling. Windows only (Tk + screen grab).
"""
import argparse
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default=os.path.join(ROOT, "docs", "ui_v7"))
    parser.add_argument("--size", default="440x640")
    parser.add_argument("--langs", default="vi,ko")
    parser.add_argument("--tabs", default="", help="only these tabs (comma list), e.g. support")
    args = parser.parse_args()

    import cv2
    import mss
    import numpy as np
    import tkinter as tk

    from lineage_auto import app_paths

    tmp = tempfile.mkdtemp(prefix="la_demo_")
    app_paths.data_path = lambda name: os.path.join(tmp, name)  # also used by asset_path for sidecars
    cfg = os.path.join(ROOT, "records_game", "game_pc_config_1956.json")
    if os.path.exists(cfg):
        shutil.copy(cfg, os.path.join(tmp, app_paths.CONFIG_FILE))

    from lineage_auto.config.models import UI_TABS
    from lineage_auto.ui.main_window import MainWindow

    root = tk.Tk()
    app = MainWindow(root)
    app.settings.ui.topmost = False
    root.geometry(f"{args.size}+40+40")
    root.attributes("-topmost", True)
    tab = app.current_tab
    record = os.path.join(ROOT, "records_game", "20261123_193903_observe")
    if os.path.isdir(record):
        tab.session.ctx.seen.load_record(record)
    tab.record.real_map.set("") if hasattr(tab.record, "real_map") else None
    tab.zone.real_map.set("오염된 축복의 땅 - 오크의 땅")
    tab.account.record.real_map = "오염된 축복의 땅 - 오크의 땅"
    tab.session.ctx.state.update(hp_abs=(156, 190), mp_abs=(240, 317), kills=7)
    tab.show_hp(82)
    tab.show_mp(76)
    if args.tabs:  # rc13.11: a wizard with two read members, one with its own buffs, a status and the green line
        from lineage_auto.config.models import SupportMember, SupportSettings
        import numpy as np_
        acc = tab.account
        acc.character_class = "wizard"
        acc.support = SupportSettings.from_dict({"spells": [s.__dict__ for s in acc.support.spells], "version": 1,
                                                 "mp_low_pct": 60, "heal_pct": 70})
        from lineage_auto.vision import party_bars
        rng = np_.random.default_rng(3)
        x0, x1, dy0, dy1 = party_bars.NAME_BOX
        sig = lambda: party_bars._sig_str(rng.random((dy0 - dy1, x1 - x0)) > 0.75)  # noqa: E731
        acc.support.members = [SupportMember(sig=sig(), name="길이", heal_pct=60,
                                             buffs=[["pinwheel", 300.0, 0], ["winged_sword", 0.0, 90]]),
                               SupportMember(sig=sig(), name="여걸이")]
        tab.session.ctx.state["support_status"] = [("F2", "F5", "heal", "idle", None, None),
                                                   ("F1", "F6", "shield", "next", "self", 84),
                                                   ("F2", "F9", "pinwheel", "next", "길이", 212),
                                                   ("F2", "F11", "cross", "mp", None, None),
                                                   ("F2", "", "winged_helm", "no_key", None, None)]
        tab.support.load()
    os.makedirs(args.out, exist_ok=True)
    fits = {}
    with mss.mss() as grab:
        for lang in args.langs.split(","):
            app.translator.lang = lang
            app.apply_language()
            tab.cursor._refresh_seen(force=True)
            for key in [k for k in UI_TABS if not args.tabs or k in args.tabs.split(",")]:
                tab.select_page(key)
                for _ in range(5):
                    root.update()
                    root.after(60)
                body = tab.pages[key]
                canvas = body.master
                fits[key] = (body.winfo_reqheight(), canvas.winfo_height(), body.winfo_reqwidth(), canvas.winfo_width())
                box = {"left": root.winfo_rootx(), "top": root.winfo_rooty(),
                       "width": root.winfo_width(), "height": root.winfo_height()}
                img = np.array(grab.grab(box))[:, :, :3]
                path = os.path.join(args.out, f"{UI_TABS.index(key) + 1}_{key}_{lang}.png")
                cv2.imencode(".png", np.ascontiguousarray(img))[1].tofile(path)
            print(lang, "page content h/visible h, w/visible w:",
                  {k: f"{a}/{b} {c}/{d}" + ("" if a <= b and c <= d else " SCROLLS") for k, (a, b, c, d) in fits.items()})
    app._closing = True
    root.destroy()
    shutil.rmtree(tmp, ignore_errors=True)
    print("pictures ->", args.out)


if __name__ == "__main__":
    main()
