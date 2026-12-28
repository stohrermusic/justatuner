"""The screenshot tour as a gate, and the dialogs it opens.

`run_tour(app, shots_dir=None)` walks every stop on the live app with
screenshots off, so every tab and dialog is constructed and torn down on
every platform in CI, and anything that raised lands in the error list.
Then the two dialogs the tour cannot inspect from a picture: Tuner
Settings must open (its imports are lazy, and two releases shipped with it
raising ImportError) with the input-device box reading "System Default",
and the latency dialog must open and close without starting a test.

Both tabs run on synthetic tones. Self-skips without a display; isolated
profile via JUSTATUNER_CONFIG_DIR.
"""
import builtins
import os
import sys
import tempfile
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["JUSTATUNER_CONFIG_DIR"] = tempfile.mkdtemp(prefix="jat-tour-test-")
if not hasattr(builtins, "_"):
    builtins._ = lambda s: s

import faulthandler  # noqa: E402
# A GUI suite that hangs must say where: dump every thread's stack to
# stderr and exit after four minutes (a Windows CI runner hung test_tour
# for the runner's whole 600 s with no output, 2026-10-06).
faulthandler.dump_traceback_later(240, exit=True)

import tkinter as tk  # noqa: E402
from tkinter import messagebox  # noqa: E402

messagebox.showerror = lambda *a, **k: print("  (showerror suppressed)", a[:2])
messagebox.showinfo = lambda *a, **k: print("  (showinfo suppressed)", a[:2])

results = []


def check(name, fn):
    try:
        if fn() is False:
            raise AssertionError("check returned False")
        print(f"  PASS  {name}")
        results.append(True)
    except Exception as e:
        print(f"  FAIL  {name}: {e}")
        traceback.print_exc()
        results.append(False)


def _run(app, seconds):
    """Let the app's timers run, then return. Never root.update() while an
    engine's animate loop is live: on a slow runner a canvas frame outlasts
    its 16 ms interval and update() keeps servicing the already-due
    reschedule forever (the Windows CI runner, 2026-10-06; SSC measured a
    25 s stall the same way)."""
    app.root.after(int(seconds * 1000), app.root.quit)
    app.root.mainloop()


def _toplevels(root):
    return [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]


def _widgets(w, cls):
    out = []
    for c in w.winfo_children():
        out += _widgets(c, cls)
        if c.winfo_class() == cls:
            out.append(c)
    return out


def main():
    try:
        probe = tk.Tk()
        probe.destroy()
    except tk.TclError as e:
        print(f"Skipping: no display available ({e})")
        return 0
    from tuner.engine import AUDIO_AVAILABLE
    if not AUDIO_AVAILABLE:
        print("Skipping: audio libraries not installed")
        return 0

    print("Tour as a gate, and the dialogs")
    print("=" * 60)
    from main import JustATunerApp, run_tour
    import config

    # No suite re-initialises the real PortAudio: the rescan is recorded, with
    # what was running at that instant, and the device list is the test's own.
    rescans = []
    listed = {"devices": [(1, "Built-in Microphone")]}
    config.get_input_devices = lambda: list(listed["devices"])

    app = JustATunerApp(autostart=False)

    def fake_rescan():
        rescans.append((app.tuner._tuner_running, bool(app.tuner._tuner_engine.is_running),
                        app.exerciser._running))
        listed["devices"] = [(1, "USB Microphone (plugged in late)"), (2, "Built-in Microphone")]
        return True
    config.rescan_input_devices = fake_rescan
    app.root.state("normal")
    app.root.geometry("1000x720+0+0")
    tk_errors = []
    app.root.report_callback_exception = lambda et, ev, tb: tk_errors.append(
        "".join(traceback.format_exception(et, ev, tb)))
    app.root.update()

    # ---- the whole tour, screenshots off, fast steps ----
    done = {}
    log, errors = run_tour(app, shots_dir=None, step_ms=400,
                           on_done=lambda: done.setdefault("yes", app.root.quit()))
    app.root.after(60000, app.root.quit)        # safety net
    app.root.mainloop()
    check("tour finished", lambda: "yes" in done)
    check(f"tour visited all 14 stops ({len(log)})", lambda: len(log) == 14)
    check(f"tour raised nothing ({errors})", lambda: not errors)
    check("no Tk callback exception during the tour", lambda: not tk_errors)
    if tk_errors:
        print(tk_errors[0])
    check("tour left no dialog open", lambda: not _toplevels(app.root))
    check("tour stopped both engines", lambda: not app.tuner._tuner_running and not app.exerciser._running)

    # ---- Tuner Settings: lazy imports, the device box, a change applies ----
    app.notebook.select(app.tuner_frame)
    app.tuner._tuner_engine.synthetic_hz = 440.0
    app._on_tab_changed()
    _run(app, 0.5)
    del rescans[:]
    listed["devices"] = [(1, "Built-in Microphone")]
    app.tuner._tuner_open_settings()
    _run(app, 0.3)
    dlg = [w for w in _toplevels(app.root) if w.title() == "Tuner Settings"]
    check("Tuner > Settings... opens a 'Tuner Settings' window (lazy imports resolved)", lambda: len(dlg) == 1)
    if dlg:
        combos = _widgets(dlg[0], "TCombobox")
        check("input-device box reads 'System Default' (StringVar kept alive)",
              lambda: combos and combos[0].get() == "System Default")
        if sys.platform != "linux":                 # Linux shows no picker: the system default only
            check(f"opening Settings looks for devices again, once, with the tuner stopped round it ({rescans})",
                  lambda: rescans == [(False, False, False)])
            check("the tuner is running again afterwards",
                  lambda: app.tuner._tuner_running and app.tuner._tuner_engine.is_running)
            check("a microphone plugged in after launch is in the list",
                  lambda: "USB Microphone (plugged in late)" in combos[0].cget("values"))

            def pick_the_late_microphone():
                combos[0].current(1)
                combos[0].event_generate("<<ComboboxSelected>>")
                _run(app, 0.3)
                assert app.settings["audio_input_device_name"] == "USB Microphone (plugged in late)", \
                    app.settings["audio_input_device_name"]
                assert app.tuner._tuner_running and app.tuner._tuner_engine._last_device == 1, \
                    (app.tuner._tuner_running, app.tuner._tuner_engine._last_device)
            check("picking it saves it by name and restarts the tuner on it", pick_the_late_microphone)
            app.settings["audio_input_device"] = app.settings["audio_input_device_name"] = None
        check("dialog opened over the app, not at the screen corner",
              lambda: dlg[0].winfo_rootx() >= app.root.winfo_rootx() and dlg[0].winfo_rooty() >= app.root.winfo_rooty())
        checks = _widgets(dlg[0], "Checkbutton")
        check("the FPS checkbox toggles show_fps",
              lambda: checks and (checks[0].invoke() or app.tuner._tuner_show_fps.get() is True))
        dlg[0].destroy()
    _run(app, 0.2)

    # ---- latency dialog opens and closes without running ----
    app._open_latency_test()
    _run(app, 0.3)
    lat = [w for w in _toplevels(app.root) if w.title() == "Audio Latency Test"]
    check("Help > Test Audio Latency... opens its dialog", lambda: len(lat) == 1)
    check("a second open just raises the same dialog",
          lambda: (app._open_latency_test() or True) and len([w for w in _toplevels(app.root) if w.title() == "Audio Latency Test"]) == 1)
    if lat:
        lat[0].destroy()
        _run(app, 0.2)
    check("closing it clears the handle", lambda: app._latency_dialog is None)
    check("tuner still running on its tone after the dialogs", lambda: app.tuner._tuner_running)

    # ---- the latency test holds the microphone; nothing else may ----
    # 2026-12-28: a tab switch during the 2.5 s measurement opened the mic
    # under it, and closing the dialog and opening it again ran two at once.
    import threading
    import audio_latency
    gate, running, most = threading.Event(), [], []

    def slow_measure(input_device=None):
        running.append(1)
        most.append(len(running))
        gate.wait(10)
        running.pop()
        r = audio_latency.LatencyResult()
        r.message = "planted"
        return r
    real_measure, audio_latency.measure = audio_latency.measure, slow_measure

    def latency_dialog():
        app._open_latency_test()
        _run(app, 0.2)
        d = app._latency_dialog
        return d, [b for b in _widgets(d, "Button") if b.cget("text") == "Run Test"][0]
    dlg, run_btn = latency_dialog()
    run_btn.invoke()
    _run(app, 0.3)
    app.notebook.select(app.exerciser_frame)
    _run(app, 0.4)
    check("a tab switch during the latency test opens neither engine",
          lambda: running and not app.exerciser._running and not app.tuner._tuner_running)
    dlg.destroy()
    dlg, run_btn = latency_dialog()
    run_btn.invoke()
    _run(app, 0.3)
    check(f"a second test during the first does not start ({max(most)} at once)", lambda: max(most) == 1)
    gate.set()
    _run(app, 0.6)
    check("when it ends, the tab in front gets the microphone",
          lambda: app.exerciser._running and not app.tuner._tuner_running and not app._latency_busy)
    if app._latency_dialog is not None:
        app._latency_dialog.destroy()
    audio_latency.measure = real_measure
    _run(app, 0.2)

    # ---- the progression editor ----
    app.notebook.select(app.exerciser_frame)
    _run(app, 0.3)
    ex = app.exerciser
    from exerciser.progression import PRESETS
    ex._prog_use(PRESETS[0])                     # the tour left its own progression in place
    ex._open_progression_editor()
    _run(app, 0.3)
    ed = [w for w in _toplevels(app.root) if w.title() == "Drone Progression"]
    check("Drone > Progression... opens the editor", lambda: len(ed) == 1)
    if ed:
        d = ex._prog_dialog
        check("editor shows the current progression's chords", lambda: d.text_var.get() == "C | F | G | C")
        d.pick_var.set("Preset: 12-bar blues in F")
        d._on_pick()
        check("picking a preset fills the fields", lambda: d.text_var.get().startswith("F7 | F7") and d.bpm_var.get() == "100")
        d.text_var.set("C | H")
        check("a bad chord is reported in the status line, not a dialog",
              lambda: d.read() is None and "H" in d.status.cget("text"))
        d.text_var.set("")
        d.root_var.set("A")
        d.chord_var.set("Minor 7th")
        d.len_var.set("2")
        d._add_chord()
        d._add_chord()
        check("the picker appends chord symbols", lambda: d.text_var.get() == "Am7:2 | Am7:2")
        d._capture_key()
        d.focus_force()
        _run(app, 0.1)
        d.event_generate("<KeyPress-Escape>")
        _run(app, 0.1)
        check(f"Escape gives up choosing the key and leaves it as it was ({ex.advance_key})",
              lambda: d.winfo_exists() and ex.advance_key == "space" and "space" in d.key_btn.cget("text"))
        d.name_var.set("tour-saved")
        d.mode_var.set("manual")
        d._save()
        check("Save writes progressions.json and lists it", lambda: any(v == "Saved: tour-saved" for v in d.pick["values"]))
        d._use()
        _run(app, 0.2)
        check("Use applies it to the tab and closes the editor",
              lambda: ex.progression.name == "tour-saved" and ex.progression.mode == "manual" and not d.winfo_exists())
        ex._open_progression_editor()
        _run(app, 0.2)
        d = ex._prog_dialog
        d.name_var.set("tour-saved")
        d._delete()
        check("Delete removes a saved progression", lambda: not any(v == "Saved: tour-saved" for v in d.pick["values"]))
        d.focus_force()
        d.event_generate("<KeyPress-Escape>")
        _run(app, 0.2)
        check("Escape closes the editor", lambda: not d.winfo_exists())
        if d.winfo_exists():
            d.destroy()

    app.exerciser.stop()
    app.tuner.stop()
    app.root.destroy()
    print("=" * 60)
    print(f"{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
