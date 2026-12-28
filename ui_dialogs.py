"""Small shared UI helpers: hover tooltips, and buttons that keep their colours.

The tooltips are ported from Stohrer Sax Shop Companion's ui_dialogs.py (only the tooltip
part; SSC's module also holds its many app-specific dialogs). The tuner
settings dialog in tuner/view.py imports ``add_tooltip`` from here, and
that import was missing in every JustATuner release before v1.1.3, so
Tuner > Settings... raised ImportError instead of opening.
"""

import sys
import tkinter as tk

# Aqua draws a tk.Button itself and ignores its bg: the drone tab's buttons
# were white with pale text on every Mac. A label's bg is honoured.
USE_LABEL_BUTTONS = sys.platform == "darwin"


# Tooltips can be switched off globally; bindings stay in place but
# become no-ops while disabled.
_TOOLTIPS_ENABLED = True


def set_tooltips_enabled(enabled):
    """Globally enable or disable tooltip popups. Applies immediately."""
    global _TOOLTIPS_ENABLED
    _TOOLTIPS_ENABLED = bool(enabled)


def tooltips_enabled():
    return _TOOLTIPS_ENABLED


class Tooltip:
    """Lightweight hover-to-explain tooltip for any tk widget.

    Shows a small borderless popup near the cursor after a short hover delay,
    hides on leave / click / focus-out. Safe across Windows/macOS/Linux:
    uses an overrideredirect Toplevel and avoids grabbing focus.
    """

    _BG = "#FFFFE0"  # pale yellow, readable on every platform
    _FG = "#000000"
    _BORDER = "#7A7A7A"
    DELAY_MS = 500
    WRAPLENGTH = 360

    def __init__(self, widget, text, delay_ms=None, wraplength=None):
        self.widget = widget
        self.text = text
        self.delay_ms = self.DELAY_MS if delay_ms is None else delay_ms
        self.wraplength = self.WRAPLENGTH if wraplength is None else wraplength
        self._after_id = None
        self._tip = None
        self._label = None

        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")
        widget.bind("<FocusOut>", self._hide, add="+")
        widget.bind("<Destroy>", self._on_destroy, add="+")

    def update_text(self, text):
        self.text = text
        if self._tip and self._label is not None:
            try:
                self._label.configure(text=text)
            except tk.TclError:
                pass

    def _schedule(self, _event=None):
        self._cancel()
        self._after_id = self.widget.after(self.delay_ms, self._show)

    def _cancel(self):
        if self._after_id is not None:
            try:
                self.widget.after_cancel(self._after_id)
            except (tk.TclError, ValueError):
                pass
            self._after_id = None

    def _show(self):
        if self._tip is not None or not self.text:
            return
        if not _TOOLTIPS_ENABLED:
            return
        try:
            x = self.widget.winfo_pointerx() + 14
            y = self.widget.winfo_pointery() + 18
        except tk.TclError:
            return
        try:
            tip = tk.Toplevel(self.widget)
        except tk.TclError:
            return
        tip.wm_overrideredirect(True)
        # Keep tooltip out of the taskbar / above grabbed dialogs.
        try:
            tip.wm_attributes("-topmost", True)
        except tk.TclError:
            pass
        tip.configure(bg=self._BORDER)
        self._label = tk.Label(
            tip, text=self.text,
            bg=self._BG, fg=self._FG,
            justify="left", relief="flat",
            wraplength=self.wraplength,
            padx=6, pady=3,
            font=("Helvetica", 9),
        )
        self._label.pack(padx=1, pady=1)
        tip.update_idletasks()
        # Nudge back on screen if we'd overflow the right/bottom edge.
        try:
            sw = self.widget.winfo_screenwidth()
            sh = self.widget.winfo_screenheight()
            tw = tip.winfo_reqwidth()
            th = tip.winfo_reqheight()
            if x + tw > sw:
                x = max(0, sw - tw - 4)
            if y + th > sh:
                y = max(0, sh - th - 4)
        except tk.TclError:
            pass
        tip.wm_geometry(f"+{x}+{y}")
        self._tip = tip

    def _hide(self, _event=None):
        self._cancel()
        if self._tip is not None:
            try:
                self._tip.destroy()
            except tk.TclError:
                pass
            self._tip = None
            self._label = None

    def _on_destroy(self, _event=None):
        self._hide()


def add_tooltip(widget, text, **kwargs):
    """Attach a Tooltip to `widget`. Returns the Tooltip for further tweaking."""
    return Tooltip(widget, text, **kwargs)


def add_tooltips(text, *widgets, **kwargs):
    """Attach the same tooltip text to multiple widgets in one call."""
    return [Tooltip(w, text, **kwargs) for w in widgets]


def color_button(parent, **options):
    """A button with colours of its own. Takes tk.Button's options; use it for
    every button that sets bg. A plain dialog button stays a tk.Button."""
    return LabelButton(parent, **options) if USE_LABEL_BUTTONS else tk.Button(parent, **options)


class LabelButton(tk.Label):
    """A label that works as a button: pressed and released inside, or the
    space bar when it has the focus (Tab reaches it); disabled does nothing."""

    def __init__(self, parent, command=None, **options):
        self._command = command
        self._look = {"bg": "#333333", "fg": "#dddddd", "activebackground": None,
                      "activeforeground": None, "disabledforeground": None, "state": "normal"}
        self._pressed = False
        options = {"padx": 8, "pady": 4, "takefocus": 1, "highlightthickness": 1,
                   "highlightbackground": parent.cget("bg"), "highlightcolor": "#c89040", **options}
        super().__init__(parent)
        self.configure(**options)
        self.bind("<ButtonPress-1>", lambda e: self._press(True))
        self.bind("<Leave>", lambda e: self._press(False))
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<KeyPress-space>", lambda e: self.invoke())

    def configure(self, cnf=None, **options):
        options = {**(cnf or {}), **options} if not isinstance(cnf, str) else options
        if isinstance(cnf, str) or not options:
            return super().configure(cnf)
        if "command" in options:
            self._command = options.pop("command")
        for long, short in (("background", "bg"), ("foreground", "fg")):
            if long in options:
                options[short] = options.pop(long)
        for key in self._look:
            if key in options:
                self._look[key] = options.pop(key)
        # The colours are worked out here, not left to the label's own states:
        # which of those Aqua draws is not documented.
        look = self._look
        bg, fg = look["bg"], look["fg"]
        if look["state"] == "disabled":
            fg = look["disabledforeground"] or "#7a7a7a"
        elif self._pressed:
            bg, fg = look["activebackground"] or bg, look["activeforeground"] or fg
        return super().configure(bg=bg, fg=fg, **options)

    config = configure

    def cget(self, key):
        return self._look["state"] if key == "state" else super().cget(key)

    def _press(self, down):
        if self._pressed != down:
            self._pressed = down
            self.configure(state=self._look["state"])

    def _release(self, event):
        was, inside = self._pressed, (0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height())
        self._press(False)
        if was and inside:
            self.invoke()

    def invoke(self):
        if self._look["state"] != "disabled" and self._command is not None:
            return self._command()
