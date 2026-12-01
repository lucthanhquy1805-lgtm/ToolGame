"""rc13.1 (customer feedback on the support wizard, records_game/mage/20261201_041633_hunt: the wizard 길이다 ran
as class prince with move_range 8 -> melee hunt, no support).

- the party panel's row 1 = MP bar + leader crown while the class is not wizard -> ctx.state["wizard_suspect"]
  (red line in the UI), log + event wrong_class; never for a wizard, never on an elf's frame;
- a wizard starts with move_range 0;
- meta.json carries "version" (BUILD) and "support_enabled".
(key -> click order and the per-member buff lists: tests/test_support.py)
Run: .venv/Scripts/python tests/test_rc13_1.py
"""
import glob
import json
import os
import sys
import tempfile
import types

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from lineage_auto import BUILD  # noqa: E402
from lineage_auto.config.models import AccountSettings  # noqa: E402
from lineage_auto.runtime import recorder as recmod  # noqa: E402
from lineage_auto.runtime.session import AccountSession  # noqa: E402
from lineage_auto.vision import party_bars  # noqa: E402

REC = os.path.join(ROOT, "records_game", "mage", "20261201_041633_hunt")


def _check(cls, frame):
    events, logs = [], []
    fake = types.SimpleNamespace(
        account=AccountSettings(character_class=cls), _class_t=-1e9,
        ctx=types.SimpleNamespace(state={}, log=logs.append, grabber=types.SimpleNamespace(grab_bgr=lambda r: frame),
                                  recorder=types.SimpleNamespace(event=lambda k, **d: events.append(k))))
    AccountSession._class_check(fake, None)
    return fake.ctx.state.get("wizard_suspect"), events, logs


def test_wrong_class():
    path = os.path.join(REC, "f_00020.jpg")
    if not os.path.exists(path):
        print("skip: records_game/mage/20261201_041633_hunt not on this machine")
        return
    frame = cv2.imread(path)
    assert party_bars.looks_wizard(frame)
    warned, events, logs = _check("prince", frame)
    assert warned and events == ["wrong_class"] and "check the class" in logs[0], (warned, events, logs)
    assert _check("wizard", frame)[0] is None, "a wizard is not warned"
    for elf in sorted(glob.glob(os.path.join(ROOT, "records_game", "m6TSP63T", "*", "f_00005.jpg")))[:3]:
        assert not party_bars.looks_wizard(cv2.imread(elf)), elf


def test_meta_and_range():
    a = AccountSettings(character_class="wizard")
    a.scan.move_range = 8
    with tempfile.TemporaryDirectory() as root:
        rec = recmod.Recorder(a, "hunt", root=root)
        meta = json.load(open(os.path.join(rec.path, "meta.json"), encoding="utf-8"))
    assert meta["version"] == BUILD == "rc13.1" and meta["support_enabled"] is True, meta
    with tempfile.TemporaryDirectory() as root:
        meta = json.load(open(os.path.join(recmod.Recorder(AccountSettings(character_class="prince"), "hunt",
                                                           root=root).path, "meta.json"), encoding="utf-8"))
    assert meta["support_enabled"] is False
    # session.start: a wizard never walks (a client of the wrong size stops start right after the rule)
    for cls, want in (("wizard", 0), ("prince", 8)):
        acc = AccountSettings(character_class=cls)
        acc.scan.move_range = 8
        small = types.SimpleNamespace(w=800, h=600, left=0, top=0, right=800, bottom=600)
        win = types.SimpleNamespace(attached=True, client_rect=lambda: small, resize_client=lambda w, h: "test")
        fake = types.SimpleNamespace(
            running=False, account=acc,
            ctx=types.SimpleNamespace(window=win, cursors=types.SimpleNamespace(ready=True), rect=lambda: small,
                                      log=lambda m: None))
        assert AccountSession.start(fake) is False and acc.scan.move_range == want, (cls, acc.scan.move_range)


if __name__ == "__main__":
    for fn in (test_wrong_class, test_meta_and_range):
        fn()
        print(f"ok {fn.__name__}")
