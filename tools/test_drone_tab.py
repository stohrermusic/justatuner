"""Drive the Just Intonation Drone tab end to end on a synthetic tone — no
microphone needed.

`AudioEngine.synthetic_hz` replaces the mic with a generated tone (the
same hook the tuner has), so the whole tab — tab switch, engine start, the
real analysis and scope timers, every visualizer mode, the interval panel —
runs on a machine with no input device. The tone is a just major third
(5:4) above the saved root, so the panel must say "Major 3rd", 5:4, LOCKED.

Also gates: the "Phase Wheel" visualizer-mode migration, the transposed
note name, the MIC lamp on the synthetic source, a visualizer-mode cycle
with no Tk callback exception, and save_settings round-tripping the mode.

Frames run under a real mainloop with a quit timer (a root.update() loop
livelocks when a frame outlasts its interval). Self-skips without a
display. Isolated profile via JUSTATUNER_CONFIG_DIR.
"""
import builtins
import json
import os
import sys
import tempfile
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_PROFILE = tempfile.mkdtemp(prefix="jat-drone-test-")
os.environ["JUSTATUNER_CONFIG_DIR"] = _PROFILE
with open(os.path.join(_PROFILE, "app_settings.json"), "w", encoding="utf-8") as _f:
    # A retired mode from an old config, and the drone tab as the saved tab.
    json.dump({"exerciser_settings": {"visualizer_mode": "Phase Wheel", "root_note": 0, "octave": 3},
               "active_tab": "exerciser"}, _f)
if not hasattr(builtins, "_"):
    builtins._ = lambda s: s

import faulthandler  # noqa: E402
# A GUI suite that hangs must say where: dump every thread's stack to
# stderr and exit after four minutes (a Windows CI runner hung test_tour
# for the runner's whole 600 s with no output, 2026-10-06).
faulthandler.dump_traceback_later(240, exit=True)

import numpy as np  # noqa: E402
import tkinter as tk  # noqa: E402
from tkinter import messagebox  # noqa: E402

messagebox.showerror = lambda *a, **k: print("  (showerror suppressed)", a[:2])
messagebox.showinfo = lambda *a, **k: print("  (showinfo suppressed)", a[:2])

results = []
tk_errors = []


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
    app.root.after(int(seconds * 1000), app.root.quit)
    app.root.mainloop()


def _invoke_menu(menu, label):
    """Invoke the command with this label anywhere under a menu; False if absent."""
    end = menu.index("end")
    for i in range((end if end is not None else -1) + 1):
        kind = menu.type(i)
        if kind == "command" and menu.entrycget(i, "label") == label:
            menu.invoke(i)
            return True
        if kind == "cascade" and _invoke_menu(menu.nametowidget(menu.entrycget(i, "menu")), label):
            return True
    return False


def main():
    try:
        probe = tk.Tk()
        probe.destroy()
    except tk.TclError as e:
        print(f"Skipping: no display available ({e})")
        return 0
    from exerciser.engine import sd
    if sd is None:
        print("Skipping: sounddevice not installed — the drone engine refuses to start without it")
        return 0

    print("Drone tab on a synthetic tone")
    print("=" * 60)
    from main import JustATunerApp
    from exerciser.intervals import note_freq
    import exerciser.view as ev_mod

    app = JustATunerApp(autostart=False)
    app.root.state("normal")
    app.root.geometry("1000x720+0+0")
    app.root.report_callback_exception = lambda et, ev_, tb: tk_errors.append(
        "".join(traceback.format_exception(et, ev_, tb)))
    app.root.update()
    ex = app.exerciser

    check("retired visualizer mode 'Phase Wheel' migrated to Lissajous",
          lambda: ex.visualizer_mode.get() == "Lissajous")
    check("saved tab (drone) is the initial selection",
          lambda: app.notebook.select() == str(app.exerciser_frame))

    root_hz = note_freq(ex.root_note, ex.octave)          # C3
    tone_hz = root_hz * 5.0 / 4.0                         # just major third
    ex.engine.synthetic_hz = tone_hz
    app._on_tab_changed()                                  # starts the drone tab
    _run(app, 2.5)

    check("drone tab running, tuner stopped",
          lambda: ex._running and ex.engine.running and not app.tuner._tuner_running)
    check("no microphone stream opened, no input error",
          lambda: ex.engine._input_stream is None and ex.engine.input_error is None)
    check(f"engine fed {ex.engine._synth_pos // 4096} blocks of the tone",
          lambda: ex.engine._synth_pos >= 10 * 4096)

    def pitch_within_a_cent():
        f, conf = ex.engine.get_pitch()
        assert f is not None, "no pitch"
        cents = 1200.0 * __import__("math").log2(f / tone_hz)
        assert abs(cents) < 1.0, f"{f:.3f} Hz = {cents:+.2f} c, conf {conf:.2f}"
        assert conf > 0.5, f"confidence {conf:.2f}"
    check(f"YIN reads the tone within 1 c ({tone_hz:.2f} Hz)", pitch_within_a_cent)

    check("interval panel says Major 3rd", lambda: ex.interval_label.cget("text") == "Major 3rd")
    check("ratio 5:4", lambda: ex.interval_ratio.cget("text") == "5:4" and ex.ratio_label.cget("text") == "5:4")
    check("LOCKED (within 5 c of just)", lambda: "LOCKED" in ex.lock_label.cget("text"))
    check("played label names E3 at the tone's frequency",
          lambda: ex.played_label.cget("text").startswith("Playing: E3") and f"{tone_hz:.1f} Hz" in ex.played_label.cget("text"))
    check("ET difference line says JI M3 is -13.7 c from ET",
          lambda: ex.et_label.cget("text") == "JI M3 is -13.7¢ from ET")
    check("MIC lamp green on the synthetic source", lambda: ex._mic_state == ("green", ""))

    # A microphone its own driver is filtering (noise suppression): a held
    # note fades from the visualizer after a second or two (Matt, 2026-11-28,
    # on a laptop's built-in microphone). The detection is the engine's
    # (test_audio_utils); here, what the tab shows for it.
    had_filtered = hasattr(ex.engine, "input_filtered")
    ex.engine.input_filtered = lambda: True
    _run(app, 0.3)
    check("a microphone that is being filtered: MIC lamp amber, 'filtered input'",
          lambda: ex._mic_state == ("amber", "filtered input"))
    ex.engine.silent_seconds = lambda: 10.0
    _run(app, 0.3)
    check("... but exact silence still reads 'no signal'", lambda: ex._mic_state == ("amber", "no signal"))
    del ex.engine.silent_seconds
    del ex.engine.input_filtered
    _run(app, 0.3)
    check("... and the lamp is green again when neither holds",
          lambda: ex._mic_state == ("green", "") and had_filtered)

    # Transposition: a Bb instrument reads concert E as written F#.
    ex.transposition = "Bb"
    _run(app, 0.3)
    check("Bb transposition shows the written note F#3",
          lambda: ex.played_label.cget("text").startswith("Playing: F#3"))
    ex.transposition = "Concert (C)"

    # Every visualizer mode draws for half a second without a Tk error.
    for mode in ex._available_modes:
        ex.visualizer_mode.set(mode)
        ex._on_visualizer_mode_changed()
        before = len(tk_errors)
        _run(app, 0.6)
        check(f"visualizer {mode}: frames drawn, no callback exception, scope has items",
              lambda m=mode, b=before: len(tk_errors) == b and len(ex.scope.find_all()) > 0)

        # The scope is resized with the window (it is the part of the tab
        # that gives, 2026-11-25): shrunk to the window's minimum and grown
        # back, each mode keeps drawing, inside the scope's new square.
        def survives_a_resize(b=before):
            seen = []
            for w, h in (app.root.minsize(), (1000, 720)):
                # Wait for the window to BE that size, not for a fixed time: with
                # the PC busy the Garden mode had not been resized inside half a
                # second, 1 run in 4 (2026-11-28: sizes [266, 266]).
                app.root.geometry("%dx%d+0+0" % (w, h))
                for _ in range(40):
                    _run(app, 0.1)
                    if abs(app.root.winfo_width() - w) <= 2 and abs(app.root.winfo_height() - h) <= 2:
                        break
                _run(app, 0.4)
                s = ex.scope
                box = s.bbox("all")
                assert box is not None and box[0] >= -3 and box[1] >= -3 \
                    and box[2] <= s._size + 3 and box[3] <= s._size + 3, f"drawn outside a {s._size} px scope: {box}"
                seen.append(s._size)
            assert len(tk_errors) == b, tk_errors[-1][-300:]
            assert seen[0] < seen[1], f"the scope did not follow the window: {seen}"
        check(f"visualizer {mode}: keeps drawing inside the scope when the window is shrunk and grown",
              survives_a_resize)

    # ---- a progression on the synthetic tone --------------------------
    # The tone stays E3; the root moves C -> F -> G -> C, so the interval
    # read against it must go Major 3rd -> Major 7th -> Major 6th -> Major 3rd.
    from exerciser.progression import PRESETS, Progression
    ex.monitoring.set("headphones")
    ex._on_monitoring_changed()
    prog = Progression("test", PRESETS[0].steps, mode="seconds")
    for s in prog.steps:
        s.length = 0.7
    app.notebook.select(app.exerciser_frame)
    _run(app, 0.3)
    ex._prog_use(prog)
    check("the transport shows the chosen progression while idle",
          lambda: "test" in ex.prog_label.cget("text") and "4 chords" in ex.prog_label.cget("text"))
    ex._prog_start()
    check("start turns the drone on and the button says Stop",
          lambda: ex.drone_on and ex.engine.drone_on and "Stop" in ex.prog_btn.cget("text"))
    check("count-in first (headphones: no listen)", lambda: ex._player.state == "countin" and "Count-in" in ex.prog_label.cget("text"))
    seen = []
    deadline = time.monotonic() + 2.0 + 4 * 0.7 + 1.0
    while time.monotonic() < deadline:
        _run(app, 0.15)
        name = ex.interval_label.cget("text")
        if name != "- - -" and (not seen or seen[-1] != name):
            seen.append(name)
    check(f"interval names follow the roots: {seen}",
          lambda: seen[:4] == ["Major 3rd", "Major 7th", "Major 6th", "Major 3rd"])
    check("root buttons follow the progression", lambda: ex.root_note in (0, 5, 7))
    check("the transport shows current and next chord with time left",
          lambda: "next" in ex.prog_label.cget("text") and "s" in ex.prog_label.cget("text"))
    ex._prog_stop()
    check("stop: button back to Start, drone still on", lambda: "Start" in ex.prog_btn.cget("text") and ex.drone_on)

    # Manual mode: the key advances, typing in an Entry does not.
    manual = Progression("manual", PRESETS[0].steps, mode="manual")
    ex._prog_use(manual)
    ex._prog_start()
    _run(app, 0.2)
    check("manual: playing at once on C", lambda: ex._player.state == "playing" and ex.root_note == 0)
    # A generated key goes to the window that holds the keyboard focus. Run
    # straight after another suite's window closed, this one had not been
    # given it and the key went nowhere (4 checks failed, 2 runs of 2 after
    # test_tour, 2026-11-25): take the focus first.
    ex.root.focus_force()
    _run(app, 0.1)
    ex.root.event_generate("<KeyPress-space>")
    _run(app, 0.2)
    check("manual: the space key advances to F", lambda: ex.root_note == 5)
    entry = tk.Entry(ex.root)
    entry.pack()
    entry.focus_set()
    _run(app, 0.1)
    entry.event_generate("<KeyPress-space>")
    _run(app, 0.2)
    check("manual: a space typed into a text field does not advance", lambda: ex.root_note == 5)
    entry.destroy()
    ex._prog_next()
    check("Next button advances to G", lambda: ex.root_note == 7)

    # 2026-12-28: TRANSPOSE kept the keyboard after a pick, and the key then
    # did nothing until something else was clicked.
    box = [w for w in ex.note_buttons[0].master.master.winfo_children()[1].winfo_children()
           if w.winfo_class() == "TCombobox"][0]
    box.focus_force()
    box.event_generate("<<ComboboxSelected>>")
    _run(app, 0.1)
    (app.root.focus_get() or app.root).event_generate("<KeyPress-space>")
    _run(app, 0.2)
    check(f"manual: after picking a TRANSPOSE key the space key still advances (root {ex.root_note})",
          lambda: ex.root_note == 0)
    ex._prog_stop()
    ex.prog_btn.focus_force()                      # reached with Tab
    _run(app, 0.1)
    ex.prog_btn.event_generate("<KeyPress-space>")
    _run(app, 0.2)
    check(f"the space bar on Start itself starts it on the first chord, not the second (index {ex._player and ex._player.index})",
          lambda: ex._player is not None and ex._player.index == 0)
    ex.prog_next_btn.focus_force()
    _run(app, 0.1)
    ex.prog_next_btn.event_generate("<KeyPress-space>")
    _run(app, 0.3)
    check(f"the space bar on Next moves one chord on, not two (index {ex._player and ex._player.index})",
          lambda: ex._player.index == 1)
    app.root.focus_force()
    while ex.root_note != 7:                       # on G, as the checks below expect
        ex._prog_next()
    text = []
    for name in ("Minor  i - VI - III - VII", "I - IV - V - I in C", "A name far too long for the line it is shown on"):
        ex.progression = Progression(name, PRESETS[4].steps, mode="seconds")
        ex._prog_show_idle()
        text.append(ex.prog_label.cget("text"))
    ex.progression = manual
    check(f"the PROG line's text fits its width of {ex.prog_label.cget('width')} characters ({max(map(len, text))} at most)",
          lambda: max(map(len, text)) <= ex.prog_label.cget("width") and all(t.endswith("chords, seconds)") for t in text))
    ex._set_drone(False)
    check("switching the drone off stops the progression", lambda: ex._player is None)
    ex.save_settings()
    check("save_settings keeps the progression and the key",
          lambda: app.settings["exerciser_settings"]["progression"]["name"] == "manual"
          and app.settings["exerciser_settings"]["advance_key"] == "space")

    # ---- the spectrum is of the microphone, at the microphone's rate ----
    # 2026-12-28: it was scaled by the drone's output rate. The two differ only
    # where the mic refuses 44.1 kHz (a 16 kHz headset on a Mac).
    was = ex.engine.in_sr, ex.visualizer_mode.get()
    ex.visualizer_mode.set("Spectrum")
    ex._on_visualizer_mode_changed()
    ex.engine.in_sr = 16000
    ex.engine._lissajous_mic = np.sin(2 * np.pi * 440.0 * np.arange(4096) / 16000.0).astype(np.float32)
    ex._draw_spectrum()
    tops = [ex.scope.coords(r)[1] for r, _cap in ex._spectrum_items]
    bar = min(range(len(tops)), key=tops.__getitem__)
    shown = 60.0 * (4000.0 / 60.0) ** ((bar + 0.5) / len(tops))
    check(f"440 Hz from a 16 kHz microphone stands at 440 Hz in the spectrum (tallest bar at {shown:.0f} Hz)",
          lambda: 380 < shown < 510)
    ex.engine._lissajous_mic = np.sin(2 * np.pi * 440.0 * np.arange(4096) / 16000.0).astype(np.float32)
    _bars, centroid = ex._garden_spectrum(ex.engine._lissajous_mic)
    check(f"... and the garden's tone colour is read at 440 Hz too ({centroid:.0f})", lambda: 380 < centroid < 510)
    ex.engine.in_sr = was[0]
    ex.visualizer_mode.set(was[1])
    ex._on_visualizer_mode_changed()

    # ---- a sample drone through speakers says that it hears itself ----
    ex.engine.set_drone(on=True)
    ex.drone_on, ex.drone_type, ex.engine.drone_type = True, "sample", "sample"
    ex.monitoring.set("speakers")
    ex.engine.monitoring = "speakers"
    ex._update_bleed_status()
    said = ex.drone_status.cget("text")
    ex.monitoring.set("headphones")
    ex.engine.monitoring = "headphones"
    ex._update_bleed_status()
    check(f"a sample drone in Speakers mode says to use headphones ({said!r}), in Headphones mode it does not",
          lambda: "headphones" in said and ex.drone_status.cget("text") == "Playing")
    ex.drone_type = ex.engine.drone_type = "rich"
    ex.engine._rebuild_oscillators()
    ex.engine.set_drone(on=False)
    ex.drone_on = False

    # ---- one bad frame does not end the readings ----
    real_pitch, calls = ex.engine.get_pitch, []

    def bad_pitch():
        calls.append(1)
        raise RuntimeError("planted")
    ex.engine.get_pitch = bad_pitch
    n_err = len(tk_errors)
    _run(app, 0.6)
    ex.engine.get_pitch = real_pitch
    check(f"an error in the analysis is reported once and the analysis goes on ({len(calls)} passes, "
          f"{len(tk_errors) - n_err} report(s))", lambda: len(calls) > 2 and len(tk_errors) - n_err == 1)
    del tk_errors[n_err:]

    # ---- a chosen microphone that would not open ----
    ex.engine.input_note = "busy"
    app.settings["audio_input_device_name"] = "USB Mic"
    ex._update_mic_status()
    check(f"the MIC line says which microphone would not open ({ex._mic_state})",
          lambda: ex._mic_state[0] == "amber" and "USB Mic would not open" in ex._mic_state[1])
    ex.engine.input_note = None
    app.settings["audio_input_device_name"] = None

    # ---- the recording dialog ----
    app.root.geometry("+200+120")
    _run(app, 0.3)
    dlg = ev_mod.RecordSampleDialog(app.root, ex.engine)
    _run(app, 0.3)
    check("the recording dialog opens over the app, not at the screen's corner",
          lambda: dlg.winfo_rootx() >= app.root.winfo_rootx() and dlg.winfo_rooty() >= app.root.winfo_rooty())
    dlg._on_cancel()
    app.root.geometry("+0+0")
    _run(app, 0.2)

    # ---- Refresh Devices: PortAudio lists devices once, when it starts ----
    # The rescan is the test's own (no suite re-initialises the real
    # PortAudio); it records what was running at that instant.
    import config
    import exerciser.view as ev
    rescans = []
    listed = {"devices": [(1, "Built-in Microphone")]}

    def fake_rescan():
        rescans.append((ex._running, ex.engine.running))
        listed["devices"] = [(1, "USB Microphone (plugged in late)"), (2, "Built-in Microphone")]
        return True
    config.rescan_input_devices = fake_rescan
    config.get_input_devices = ev.get_input_devices = lambda: list(listed["devices"])
    app.settings["audio_input_device"], app.settings["audio_input_device_name"] = 1, "Built-in Microphone"
    check("Exerciser Options > Input has a Refresh Devices entry",
          lambda: _invoke_menu(app._menubar, "Refresh Devices"))
    _run(app, 0.3)
    check(f"Refresh Devices looks for devices again, once, with the drone tab's streams closed ({rescans})",
          lambda: rescans == [(False, False)])
    check("the drone tab is running again afterwards", lambda: ex._running and ex.engine.running)

    def late_microphone_listed():
        m = ex._device_menu
        labels = [m.entrycget(i, "label") for i in range(m.index("end") + 1) if m.type(i) == "radiobutton"]
        assert "USB Microphone (plugged in late)" in labels, labels
    check("a microphone plugged in after launch is in the Input Device menu", late_microphone_listed)
    check("the saved microphone is found by name at its new index (1 -> 2), not the device now at 1",
          lambda: ex.engine._input_device == 2 and ex.input_device.get() == "Built-in Microphone")
    app.settings["audio_input_device"] = app.settings["audio_input_device_name"] = None

    # ---- Where the drone plays (2026-11-28) ----
    # Matt: "I cant get any soud to come out on the drone". The output was
    # "the system default", which was his USB microphone's headphone jack,
    # and nothing on the tab said so. From here on the engine's output opener
    # is a stand-in that records which device was asked for: no real device
    # is opened by index.
    outs = {"devices": [(4, "Speakers (Built-in)"), (6, "Headphones (USB microphone)")]}
    config.get_output_devices = lambda: list(outs["devices"])
    if hasattr(ev, "get_output_devices"):
        ev.get_output_devices = config.get_output_devices
    opened = []
    refuse = {"all": False}

    class _DummyStream:
        def stop(self):
            pass

        def close(self):
            pass

    def fake_open():
        eng = ex.engine
        if eng._output_stream is not None:
            return
        if refuse["all"]:
            eng.output_error = "no playback device"
            return
        opened.append(getattr(eng, "_output_device", "old engine"))
        eng._output_stream = _DummyStream()
        eng.output_error = eng.output_note = None
    ex.engine._start_output_stream = fake_open
    # A machine with no playback device (the Windows CI runner, 38a7f56) has
    # no output at this point: the tab's real start could not open one, and it
    # rightly said "No sound output". The stand-in opens one, so that what
    # follows starts from the same place everywhere.
    had_real_output = ex.engine._output_stream is not None
    ex.engine._start_output_stream()
    opened.clear()
    print(f"  INFO  this machine {'has a' if had_real_output else 'has no'} playback device the drone could open")

    def out_line():
        return ex.output_status.cget("text")

    def out_labels():
        m = ex._output_menu
        return [m.entrycget(i, "label") for i in range(m.index("end") + 1) if m.type(i) == "radiobutton"]

    def pick_output(label):
        m = ex._output_menu
        for i in range(m.index("end") + 1):
            if m.type(i) == "radiobutton" and m.entrycget(i, "label") == label:
                m.invoke(i)
                return True
        return False

    _run(app, 0.3)
    def says_default():
        assert out_line() == "Output: system default", f"the line reads {out_line()!r}"
    check("the tab says where the drone plays: the system default, to begin with", says_default)
    ex._refresh_output_menu()
    check("Exerciser Options > Output > Output Device lists System Default and the playback devices",
          lambda: out_labels() == ["System Default", "Speakers (Built-in)", "Headphones (USB microphone)"])
    check("picking a device there is found in the menu", lambda: pick_output("Speakers (Built-in)"))
    _run(app, 0.2)
    check(f"the drone's output is reopened on the device picked (opened {opened})", lambda: opened == [4])
    check("the pick is saved by name",
          lambda: app.settings["audio_output_device_name"] == "Speakers (Built-in)"
          and app.settings["audio_output_device"] == 4)
    check("the tab names the device", lambda: out_line() == "Output: Speakers (Built-in)")

    def rescan_moves_outputs():
        outs["devices"] = [(4, "Headphones (USB microphone)"), (7, "Speakers (Built-in)")]
        return True
    config.rescan_input_devices = rescan_moves_outputs
    ex._on_refresh_devices()
    _run(app, 0.3)
    check(f"after Refresh Devices the saved output is found by name at its new index, 4 -> 7 (opened {opened})",
          lambda: ex.engine._output_device == 7 and opened[-1] == 7 and out_line() == "Output: Speakers (Built-in)")

    def rescan_loses_output():
        outs["devices"] = [(4, "Headphones (USB microphone)")]
        return True
    config.rescan_input_devices = rescan_loses_output
    ex._on_refresh_devices()
    _run(app, 0.3)
    check(f"a saved output that is gone: the system default, and the tab says which device is missing ({out_line()!r})",
          lambda: ex.engine._output_device is None and opened[-1] is None
          and "system default" in out_line() and "Speakers (Built-in) is not connected" in out_line())
    check("... and its name is still saved for when it comes back",
          lambda: app.settings["audio_output_device_name"] == "Speakers (Built-in)")

    refuse["all"] = True
    ex.engine._output_stream = None
    ex.engine.output_error = "no playback device"
    _run(app, 0.3)
    check(f"with no sound output at all the tab says so, and why ({out_line()!r})",
          lambda: out_line() == "No sound output: no playback device")
    refuse["all"] = False
    check("picking System Default is in the menu", lambda: pick_output("System Default"))
    _run(app, 0.2)
    check("System Default clears the saved device and the tab says system default",
          lambda: app.settings["audio_output_device_name"] is None and out_line() == "Output: system default"
          and ex.output_device.get() == "Default")
    config.rescan_input_devices = lambda: True

    # Switching back to the tuner stops the drone.
    app.notebook.select(app.tuner_frame)
    _run(app, 0.5)
    check("switching tabs stops the drone engine", lambda: not ex._running and not ex.engine.running)

    ex.visualizer_mode.set("Spectrum")
    ex.save_settings()
    check("save_settings records the visualizer mode and root",
          lambda: app.settings["exerciser_settings"]["visualizer_mode"] == "Spectrum"
          and app.settings["exerciser_settings"]["root_note"] == 7)   # the progression left it on G
    check("no Tk callback exceptions during the run", lambda: not tk_errors)
    if tk_errors:
        print(tk_errors[0])
    app.tuner.stop()
    app.root.destroy()

    # ---- the buttons a Mac gets (2026-12-28) ----
    # Aqua ignores a tk.Button's bg: these were white with pale text there.
    # The same buttons are built here on every platform.
    import ui_dialogs
    import user_guide
    was, ui_dialogs.USE_LABEL_BUTTONS = getattr(ui_dialogs, "USE_LABEL_BUTTONS", None), True
    app = JustATunerApp(autostart=False)
    app.root.state("normal")
    app.root.geometry("1000x720+0+0")
    ex = app.exerciser
    ex.engine.synthetic_hz = 220.0
    app.notebook.select(app.exerciser_frame)
    app._on_tab_changed()
    _run(app, 0.5)
    dlg = ev_mod.RecordSampleDialog(app.root, ex.engine)
    user_guide.open_user_guide(app.root)
    _run(app, 0.2)

    def walk(w):
        yield w
        for c in w.winfo_children():
            yield from walk(c)
    plain = tk.Button(app.root).cget("bg")
    lost = [w.cget("text") for w in walk(app.root) if w.winfo_class() == "Button" and w.cget("bg") != plain]
    check(f"no button that sets its own colour is left to Aqua ({len(lost)}: {ascii(lost)})", lambda: not lost)

    if hasattr(ui_dialogs, "LabelButton"):
        def click(b, inside=True):
            b.event_generate("<ButtonPress-1>", x=5, y=5)
            pressed = b.cget("bg")
            if not inside:
                b.event_generate("<Leave>")
            b.event_generate("<ButtonRelease-1>", x=5 if inside else -40, y=5)
            return pressed
        check("Stop & Use is disabled at first: a click does nothing",
              lambda: dlg.stop_btn.cget("state") == "disabled" and click(dlg.stop_btn) and not dlg._stopped)
        _run(app, 1.6)
        check("... and is enabled after the hold-off, in its own colour",
              lambda: dlg.stop_btn.cget("state") == "normal" and dlg.stop_btn.cget("fg") == ev_mod.COLOR_GREEN)
        dlg._on_cancel()
        click(ex.note_buttons[7])
        check("a click on G selects it, and only it is gold",
              lambda: ex.root_note == 7 and [b.cget("bg") == ev_mod.COLOR_GOLD for b in ex.note_buttons].index(True) == 7
              and ex.note_buttons[0].cget("bg") == ev_mod.COLOR_BEZEL)
        click(ex.note_buttons[2], inside=False)
        check("pressed and let go outside: nothing is selected", lambda: ex.root_note == 7)
        check("a pressed button shows it", lambda: click(ex.prog_next_btn) == ev_mod.COLOR_GOLD
              and ex.prog_next_btn.cget("bg") == ev_mod.COLOR_BEZEL)
        ex.monitoring.set("headphones")
        ex._on_monitoring_changed()
        ex._prog_use(Progression("manual", PRESETS[0].steps, mode="manual"))
        app.root.focus_force()
        ex.prog_btn.focus_force()
        _run(app, 0.1)
        ex.prog_btn.event_generate("<KeyPress-space>")
        ex.prog_next_btn.focus_force()
        _run(app, 0.1)
        ex.prog_next_btn.event_generate("<KeyPress-space>")
        check(f"the space bar works Start, and Next by one chord (index {ex._player and ex._player.index})",
              lambda: ex._player is not None and ex._player.index == 1 and "Stop" in ex.prog_btn.cget("text"))
    ex.stop()
    app.root.destroy()
    if was is not None:
        ui_dialogs.USE_LABEL_BUTTONS = was

    print("=" * 60)
    print(f"{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
