"""rc13.11.49 (bước 2): two accounts on one PC - pure helpers the UI and the tests share.

- ``title_email``: the login e-mail in a game window title ("Login [x@y.com]"); an account's settings follow it, not
  the hwnd (a new one every time the game opens).
- ``pair_windows``: Start pairs every account with the open window carrying its e-mail; a missing / doubled one is
  reported, never guessed.
- ``arrange_layout``: "Xếp 2 cửa sổ" - account 1's client on the left, account 2's on the right, the tool in the strip
  under them (minimized when that strip is too low to be any use).
"""

import re

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
TITLE_H = 31  # px of a window's title bar (Windows 10 / 11 at 100 %)
BORDER = 8  # px of the invisible resize border round a window (the visible frame is 1 px)
TOOL_MIN_H = 160  # a tool strip lower than this is useless: the tool is minimized instead


def title_email(title):
    """The login e-mail in a window title / list label, lower case; "" when there is none."""
    m = EMAIL.search(str(title or ""))
    return m.group(0).lower() if m else ""


def pair_windows(accounts, windows):
    """{account.id: (label, hwnd)} for every account whose ``login_email`` is in exactly one window title, plus
    [(account, why)] for the rest: why "no_email" (the account never picked a window that showed one), "not_found",
    "two_windows" (the same e-mail in two titles), "taken" (another account claims that window)."""
    by_mail = {}
    for label, hwnd in windows.items():
        mail = title_email(label)
        if mail:
            by_mail.setdefault(mail, []).append((label, hwnd))
    pairs, problems, used = {}, [], {}
    for acc in accounts:
        mail = (getattr(acc, "login_email", "") or "").lower()
        if not mail:
            problems.append((acc, "no_email"))
            continue
        found = by_mail.get(mail, [])
        if not found:
            problems.append((acc, "not_found"))
        elif len(found) > 1:
            problems.append((acc, "two_windows"))
        elif found[0][1] in used:
            problems.append((acc, "taken"))
        else:
            pairs[acc.id] = found[0]
            used[found[0][1]] = acc.id
    return pairs, problems


def arrange_layout(client_w, client_h, left, top, gap, work, n=2, title_h=TITLE_H, border=BORDER):
    """Client rects (x, y, w, h) of ``n`` game windows side by side and the tool window's outer rect (x, y, w, h) in
    the strip under them, or None = minimize the tool (the strip is lower than TOOL_MIN_H). ``work`` = the screen's
    work area (x0, y0, x1, y1) without the taskbar; ``top`` -1 = right under the work area's top + the title bar."""
    x0, y0, x1, y1 = work
    y = y0 + title_h if top is None or top < 0 else top
    clients = [(left + i * (client_w + gap), y, client_w, client_h) for i in range(n)]
    strip = y + client_h + border + 1  # under the game windows' bottom frame
    tool = (x0, strip, x1 - x0, y1 - strip)
    return clients, (tool if tool[3] >= TOOL_MIN_H else None)


def overlaps(a, b):
    """Two (x, y, w, h) rects share a pixel."""
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]
