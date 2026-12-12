"""Panel base.

A panel owns one LabelFrame. load() copies account settings into widgets,
store() copies them back, apply_language() relabels everything in place.
"""


class Panel:
    def __init__(self, parent, tab):
        self.parent = parent
        self.tab = tab
        self.frame = None
        self.build()
        self.load()

    @property
    def account(self):
        return self.tab.account

    def t(self, translation_key, **kwargs):
        return self.tab.t(translation_key, **kwargs)

    def build(self):
        """Create widgets."""

    def load(self):
        """Account settings -> widgets."""

    def store(self):
        """Widgets -> account settings."""

    def apply_language(self):
        """Refresh every visible string."""

    def set_busy(self, running):
        """Disable editing while the session runs."""


class Tooltip:
    """rc13.11.30: a small hover help for a widget; ``text`` is a callable so a language switch shows at once."""

    def __init__(self, widget, text, delay_ms=400):
        self.widget, self.text, self.delay = widget, text, delay_ms
        self._job = self._win = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _e=None):
        self._hide()
        self._job = self.widget.after(self.delay, self._show)

    def _show(self):
        import tkinter as tk

        self._job = None
        x, y = self.widget.winfo_rootx() + 16, self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        self._win = tk.Toplevel(self.widget)
        self._win.wm_overrideredirect(True)
        self._win.wm_geometry(f"+{x}+{y}")
        tk.Label(self._win, text=self.text(), justify="left", background="#ffffe0", relief="solid", borderwidth=1,
                 wraplength=420, padx=4, pady=2).pack()

    def _hide(self, _e=None):
        if self._job is not None:
            self.widget.after_cancel(self._job)
            self._job = None
        if self._win is not None:
            self._win.destroy()
            self._win = None
