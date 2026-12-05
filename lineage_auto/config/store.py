"""Load and save settings, including one-time import of the v1/v2 config."""
import json
import os
import shutil
import time

from .. import app_paths
from .models import (SUPPORT_VERSION, AccountSettings, AppSettings, HealthSettings, SupportSettings,
                     migrate_legacy_skills)


def _import_legacy(path):
    """Convert a flat v1/v2 bot_config.json into a one-account AppSettings."""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    account = AccountSettings(name="Account 1")
    account.health = HealthSettings(
        threshold_pct=int(data.get("hp_threshold_pct", 50)),
        use_skill=bool(data.get("skill_hp_enabled", True)),
        skill_key=str(data.get("hp_skill_key", "F5")),
        use_potion=bool(data.get("pot_hp_enabled", True)),
        potion_key=str(data.get("hp_pot_key", "F6")),
    )
    legacy_hashes = data.get("cursor_hashes") or {}
    # Round-trip through from_dict so legacy cursor names are translated.
    account = AccountSettings.from_dict({**account.to_dict(), "cursor_hashes": legacy_hashes})

    legacy_skills = data.get("skills") or {}
    attack_skills, buff_skills = migrate_legacy_skills(legacy_skills)
    account.attack_skills = attack_skills
    account.buff_skills = buff_skills
    account.ensure_skill_maps()
    account.enforce_skill_exclusivity()

    lang = data.get("lang") if data.get("lang") in ("ko", "en", "vi") else "ko"
    print(f"[CONFIG] imported legacy settings from {os.path.basename(path)}")
    return AppSettings(lang=lang, accounts=[account])


def _ahashes(signature):
    return [t.strip() for t in str(signature or "").replace(";", ",").split(",") if len(t.strip()) == 16]


class ConfigStore:
    def __init__(self, filename=None, legacy_filename=None):
        self.path = filename or app_paths.data_path(app_paths.CONFIG_FILE)
        self.legacy_path = legacy_filename or app_paths.data_path(app_paths.LEGACY_CONFIG_FILE)
        # PLAN 0.17: cursor aHashes the user removed on purpose (delete / move / ignore) since the last save.
        self.removed_cursors = set()

    @property
    def support_path(self):
        """rc13.11.3: a copy of every account's Support table that older builds never write (m7AJBUJV 05/12: an rc13.2
        build ran on the same config at 22:03, saved the table without its version / every / HP / MP stop, and the next
        rc13.11.2 start migrated it again)."""
        return os.path.splitext(self.path)[0] + ".support.json"

    def _restore_support(self, raw, settings):
        try:
            with open(self.support_path, "r", encoding="utf-8") as f:
                copy = json.load(f)
        except (OSError, ValueError):
            return
        for acc, data in zip(settings.accounts, raw.get("accounts") or []):
            saved = copy.get(acc.id)
            old = int(((data or {}).get("support") or {}).get("version", 1) or 1)
            if isinstance(saved, dict) and old < SUPPORT_VERSION <= int(saved.get("version", 1) or 1):
                acc.support = SupportSettings.from_dict(saved)
                print(f"[CONFIG] {acc.name}: Support table v{old} (written by an older build) -> restored from "
                      f"{os.path.basename(self.support_path)}")

    def load(self):
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                settings = AppSettings.from_dict(raw)
            except Exception as exc:
                print(f"[CONFIG] unreadable, using defaults: {exc}")
                return AppSettings()
            self._restore_support(raw, settings)
            return settings

        if os.path.exists(self.legacy_path):
            try:
                return _import_legacy(self.legacy_path)
            except Exception as exc:
                print(f"[CONFIG] legacy import failed: {exc}")

        return AppSettings()

    def backup(self):
        """Copy the config to lineage_auto_config.backup_<stamp>.json next to it. Returns the path or None."""
        if not os.path.exists(self.path):
            return None
        stem, ext = os.path.splitext(self.path)
        target = f"{stem}.backup_{time.strftime('%Y%m%d_%H%M%S')}{ext}"
        try:
            shutil.copy2(self.path, target)
            return target
        except OSError as exc:
            print(f"[CONFIG] backup failed: {exc}")
            return None

    def lost_cursors(self, settings):
        """["account/kind/aHash"] registered in the saved file but gone now, not removed on purpose."""
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                old = json.load(f)
        except (OSError, ValueError):
            return []
        now = {a.id: a.cursor_hashes for a in settings.accounts}
        lost = []
        for account in old.get("accounts") or []:
            current = now.get(account.get("id"))
            if current is None:
                continue
            for kind, signature in (account.get("cursor_hashes") or {}).items():
                gone = set(_ahashes(signature)) - set(_ahashes(current.get(kind))) - self.removed_cursors
                lost += [f"{account.get('name')}/{kind}/{token}" for token in sorted(gone)]
        return lost

    def save(self, settings):
        lost = self.lost_cursors(settings)
        if lost:
            print(f"[CONFIG] WARNING: cursor pictures lost without a delete: {', '.join(lost)} "
                  f"(backup: {self.backup()})")
        tmp = self.path + ".tmp"
        try:  # rc12.3: write a temp file and swap it in, so a crash / power cut never leaves half a config
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(settings.to_dict(), f, indent=4, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
            self.removed_cursors.clear()
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({a.id: a.to_dict()["support"] for a in settings.accounts}, f, indent=1, ensure_ascii=False)
            os.replace(tmp, self.support_path)
            return True
        except Exception as exc:
            print(f"[CONFIG] save failed: {exc}")
            return False
