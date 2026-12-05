"""rc13.5: the two attack cursors - the SWORD (melee) and the ARROW (bow). Both are kind "attack"; this only tells
them apart, to catch a class / attack range that does not fit the character.

records_game/new/20261202_021116 + 034542 (길이, class set to knight, attack range 1): 35 / 35 and 72 / 72 attack
hovers showed the arrow - the character holds a bow. WEAPON_MISMATCH_N attack hovers in a row whose weapon does not
fit (arrow with a 1-step melee class, sword with an elf) = red UI line + event ``weapon_mismatch`` (once a hunt).
"""
from ..config.models import WEAPONS
from ..winapi.cursor import AHASH_MAX_DIST, hamming_hex, is_ahash

DEFAULTS = {"c0e0783028000000": "sword", "c0c0201818000000": "bow"}  # seen on both game PCs (01-02/12)
WEAPON_MISMATCH_N = 5


def weapon_of(account, cursor_hash):
    """"sword" / "bow" / None for an attack cursor hash (the account's own pictures first, then DEFAULTS)."""
    if not cursor_hash or not is_ahash(cursor_hash):
        return None
    known = {**DEFAULTS, **{k: v for k, v in (getattr(account, "weapon_cursors", None) or {}).items() if v in WEAPONS}}
    if cursor_hash in known:
        return known[cursor_hash]
    dist, best = min(((hamming_hex(cursor_hash, h), w) for h, w in known.items()), default=(64, None))
    return best if dist <= AHASH_MAX_DIST else None


def expected(account):
    """The weapon the class / attack range implies: elf = bow, a 1-step melee class = sword, else None (any).
    rc13.6: the weapon picked on the Main tab wins (rc13.11.2: so bow <-> sword is caught both ways; the Main tab line
    says which weapon the character holds)."""
    if getattr(account, "weapon", "") in WEAPONS:
        return account.weapon
    cls = getattr(account, "character_class", "")
    if cls == "elf":
        return "bow"
    if cls in ("prince", "knight"):
        steps = account.attack_steps() if hasattr(account, "attack_steps") else 1
        return "sword" if steps <= 1 else None
    return None


def note(ctx, cursor_hash):
    """One attack hover / click: count mismatches in a row; the WEAPON_MISMATCH_N-th sets state["weapon_mismatch"]
    (red UI line), logs and records the event once. -> the weapon or None."""
    w = weapon_of(ctx.account, cursor_hash)
    if w is None:
        return None
    want, state = expected(ctx.account), ctx.state
    state["weapon_bad_n"] = state.get("weapon_bad_n", 0) + 1 if want and w != want else 0
    if state["weapon_bad_n"] >= WEAPON_MISMATCH_N and not state.get("weapon_mismatch"):
        state["weapon_mismatch"] = w
        cls = ctx.account.character_class
        log = getattr(ctx, "log", None)
        if callable(log):
            log(f"WARNING: the attack cursor is the {w} but class = {cls} / attack range "
                f"{ctx.account.attack_steps()} expects the {want} - check the class / attack range")
        rec = getattr(ctx, "recorder", None)
        if rec:
            rec.event("weapon_mismatch", weapon=w, expected=want, cls=cls, steps=ctx.account.attack_steps())
            rec.count("weapon_mismatch")
    return w
