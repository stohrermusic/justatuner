"""Settings, input-device and logging gates for config.py — no display, no audio.

Standalone script (not pytest): prints PASS/FAIL per check and exits 1 on
any failure. Runs against a temp profile via JUSTATUNER_CONFIG_DIR, which
must be set before config is imported (SETTINGS_FILE/LOG_FILE are module
constants). sounddevice is never called: get_input_devices is monkeypatched,
and its own filter test swaps in a fake sounddevice module.
"""
import copy
import json
import logging
import logging.handlers
import os
import shutil
import sys
import tempfile
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TMP = tempfile.mkdtemp(prefix="jat_test_config_")
os.environ["JUSTATUNER_CONFIG_DIR"] = TMP

import config  # noqa: E402

passed = 0
failed = 0


def test(name, condition):
    global passed, failed
    if condition:
        print(f"  PASS: {name}")
        passed += 1
    else:
        print(f"  FAIL: {name}")
        failed += 1


class Capture(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.messages = []

    def emit(self, record):
        self.messages.append(record.getMessage())


cap = Capture()
logging.getLogger().addHandler(cap)  # also stops logging.warning from calling basicConfig
DEFAULTS_SNAPSHOT = copy.deepcopy(config.DEFAULT_SETTINGS)


def write_raw(data):
    with open(config.SETTINGS_FILE, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))


def safe_load():
    """(settings, exception) — load_settings must never raise."""
    try:
        return config.load_settings(), None
    except Exception as e:  # noqa: BLE001
        return None, e


def clear_file():
    if os.path.isfile(config.SETTINGS_FILE):
        os.remove(config.SETTINGS_FILE)


# ============================================
print("\n--- Config dir override ---")
test(f"get_config_dir() == temp dir {TMP}", config.get_config_dir() == TMP)
test("SETTINGS_FILE is app_settings.json inside the temp dir",
     config.SETTINGS_FILE == os.path.join(TMP, "app_settings.json"))
test("LOG_FILE is app.log inside the temp dir", config.LOG_FILE == os.path.join(TMP, "app.log"))
test("override directory exists", os.path.isdir(TMP))

# ============================================
print("\n--- load_settings ---")
clear_file()
s, err = safe_load()
test("no file: returns DEFAULT_SETTINGS", err is None and s == config.DEFAULT_SETTINGS)
s["tuner_settings"]["stripe_color"] = "#FFFFFF"
s["active_tab"] = "exerciser"
test("no file: mutating the result leaves DEFAULT_SETTINGS unchanged (deep copy)",
     config.DEFAULT_SETTINGS == DEFAULTS_SNAPSHOT)

old = {  # v1.1.2 shape: no audio_input_device_name, last_sample_path, show_fps
    "tuner_settings": {k: v for k, v in DEFAULTS_SNAPSHOT["tuner_settings"].items()
                       if k != "show_fps"} | {"stripe_color": "#FF0000", "reference_pitch": 442.0},
    "exerciser_settings": {"root_note": 5, "drone_type": "sine"},
    "audio_input_device": 3,
    "active_tab": "exerciser",
}
write_raw(json.dumps(old))
s, err = safe_load()
ok = err is None
test("v1.1.2 file: every top-level default key present",
     ok and set(s) == set(DEFAULTS_SNAPSHOT))
test("v1.1.2 file: every nested default key present",
     ok and all(set(s[k]) == set(DEFAULTS_SNAPSHOT[k]) for k in ("tuner_settings", "exerciser_settings")))
test("v1.1.2 file: stored stripe_color #FF0000 and reference_pitch 442.0 win",
     ok and s["tuner_settings"]["stripe_color"] == "#FF0000" and s["tuner_settings"]["reference_pitch"] == 442.0)
test("v1.1.2 file: stored root_note 5, drone_type sine, audio_input_device 3, active_tab exerciser win",
     ok and s["exerciser_settings"]["root_note"] == 5 and s["exerciser_settings"]["drone_type"] == "sine"
     and s["audio_input_device"] == 3 and s["active_tab"] == "exerciser")
test("v1.1.2 file: missing show_fps=False, last_sample_path=None, audio_input_device_name=None defaulted",
     ok and s["tuner_settings"]["show_fps"] is False and s["exerciser_settings"]["last_sample_path"] is None
     and s["audio_input_device_name"] is None)

# Current behaviour: the merge keeps only keys that exist in DEFAULT_SETTINGS.
write_raw(json.dumps({"bogus_top": 1, "tuner_settings": {"bogus_nested": 2, "sensitivity": 70}}))
s, err = safe_load()
test("unknown top-level key 'bogus_top' dropped (documented behaviour)", err is None and "bogus_top" not in s)
test("unknown tuner_settings key 'bogus_nested' dropped, known sensitivity 70 kept",
     err is None and "bogus_nested" not in s["tuner_settings"] and s["tuner_settings"]["sensitivity"] == 70)

write_raw(json.dumps({"active_tab": None, "exerciser_settings": None, "tuner_settings": 5}))
s, err = safe_load()
test("top-level None active_tab -> default 'tuner'", err is None and s["active_tab"] == "tuner")
test("top-level None exerciser_settings -> default dict",
     err is None and s["exerciser_settings"] == DEFAULTS_SNAPSHOT["exerciser_settings"])
test("tuner_settings decoded to int 5 -> default dict",
     err is None and s["tuner_settings"] == DEFAULTS_SNAPSHOT["tuner_settings"])

write_raw(json.dumps({"tuner_settings": {"stripe_color": None, "sensitivity": None}}))
s, err = safe_load()
test("nested None stripe_color/sensitivity -> their defaults",
     err is None and s["tuner_settings"] == DEFAULTS_SNAPSHOT["tuner_settings"])

# 2026-12-28: values of the wrong kind reached the widgets, and most of these
# stopped the app from starting.
BAD = {
    "tuner_settings": {"faceplate_color": "blue", "stripe_color": 5, "ring_brightness": "x", "octave_boost": None,
                       "show_fps": "yes", "transposition": [1], "sensitivity": 900, "overall_brightness": True,
                       "fps": 60, "waveform": {}},
    "exerciser_settings": {"root_note": None, "octave": 9, "drone_volume": "loud", "scope_trails": [1],
                           "scope_thickness": "x", "scope_points": "abc", "progression": "abc", "advance_key": 3,
                           "drone_voicing": ["major"], "last_sample_path": 7, "show_et_diff": "no"},
    "audio_input_device": "x", "audio_input_device_name": 5, "audio_output_device_name": 5, "active_tab": 3,
}
write_raw(json.dumps(BAD))
s, err = safe_load()
wrong = []
if s:
    for k, v in BAD.items():
        for name, got, want in ([(sk, s[k][sk], DEFAULTS_SNAPSHOT[k][sk]) for sk in v] if isinstance(v, dict)
                                else [(k, s[k], DEFAULTS_SNAPSHOT[k])]):
            if got != want:
                wrong.append(f"{name}={got!r}")
test(f"26 values of the wrong kind or out of range -> their defaults (kept: {wrong or 'none'})", err is None and not wrong)
write_raw('{"exerciser_settings": {"drone_volume": 1e999, "root_note": NaN, "octave": 4.0}}')
s, err = safe_load()
test("infinite volume and NaN root -> defaults; octave 4.0 read as 4",
     err is None and s["exerciser_settings"]["drone_volume"] == 0.3 and s["exerciser_settings"]["root_note"] == 0
     and s["exerciser_settings"]["octave"] == 4)

for label, raw in [("corrupt JSON '{\"tuner_settings\": {'", '{"tuner_settings": {'),
                   ("JSON list [1, 2, 3]", "[1, 2, 3]"),
                   ("empty file", b""),
                   ("invalid UTF-8 bytes b'\\xff\\xfe\\x00garbage'", b"\xff\xfe\x00garbage")]:
    write_raw(raw)
    s, err = safe_load()
    test(f"{label}: defaults, no exception (got {type(err).__name__ if err else 'none'})",
         err is None and s == DEFAULTS_SNAPSHOT)
    kept = os.path.join(TMP, "app_settings.damaged.json")
    same = os.path.exists(kept) and open(kept, "rb").read() == (raw if isinstance(raw, bytes) else raw.encode())
    test("    the damaged file is kept beside it, and the app has something to say about it",
         same and "app_settings.damaged.json" in (getattr(config, "load_problem", None) or ""))
    if os.path.exists(kept):
        os.remove(kept)
write_raw("{}")
safe_load()
test("a good file: nothing to say", getattr(config, "load_problem", "?") is None)
clear_file()

saved_path = config.SETTINGS_FILE
config.SETTINGS_FILE = os.path.join(TMP, "a_directory")
os.makedirs(config.SETTINGS_FILE, exist_ok=True)
s, err = safe_load()
test(f"unreadable settings path (a directory): defaults, no exception "
     f"(got {type(err).__name__ if err else 'none'})",
     err is None and s == DEFAULTS_SNAPSHOT)

# ============================================
print("\n--- save_settings ---")
cap.messages.clear()
result = config.save_settings(DEFAULTS_SNAPSHOT)
test("save to a directory path returns False", result is False)
test("save failure logged 'Could not save settings'",
     any("Could not save settings" in m for m in cap.messages))
config.SETTINGS_FILE = saved_path


# A crash or a full disk half way through a save must leave the old file whole.
config.save_settings(DEFAULTS_SNAPSHOT)
before = open(config.SETTINGS_FILE, "rb").read()
half = copy.deepcopy(DEFAULTS_SNAPSHOT)
half["active_tab"] = {1, 2}                       # JSON cannot hold a set: fails part way through
try:
    r, err = config.save_settings(half), None
except Exception as e:  # noqa: BLE001
    r, err = None, e
test(f"a save that fails returns False, never raises (got {r}, {type(err).__name__ if err else 'no exception'})",
     r is False and err is None)
test("... and the settings file is as it was", open(config.SETTINGS_FILE, "rb").read() == before)
real_replace = os.replace


def no_replace(*a):
    raise OSError("disk full")


os.replace = no_replace
r = config.save_settings({"active_tab": "exerciser"})
os.replace = real_replace
test("a disk error at the last step: False, the old file whole, no temporary file left",
     r is False and open(config.SETTINGS_FILE, "rb").read() == before
     and not [f for f in os.listdir(TMP) if f.endswith(".tmp")])


def changed(k, v):
    if isinstance(v, bool):
        return not v
    if isinstance(v, (int, float)):
        step = 0.1 if isinstance(v, float) else 1
        return v - step if v >= 100 and k != "scope_points" and k != "reference_pitch" else v + step
    if isinstance(v, str):
        return "#123456" if v.startswith("#") else v + "_x"
    return {"progression": {"name": "x"}, "audio_input_device": 3, "audio_output_device": 4}.get(k, "set")


every = {k: ({sk: changed(sk, sv) for sk, sv in v.items()} if isinstance(v, dict) else changed(k, v))
         for k, v in DEFAULTS_SNAPSHOT.items()}
leaves_differ = all(
    (all(every[k][sk] != sv for sk, sv in v.items()) if isinstance(v, dict) else every[k] != v)
    for k, v in DEFAULTS_SNAPSHOT.items())
test("round-trip fixture changes every default leaf", leaves_differ)
test("save_settings returns True", config.save_settings(every) is True)
s, err = safe_load()
test("load_settings reads every changed value back equal", err is None and s == every)
with open(config.SETTINGS_FILE, encoding="utf-8") as f:
    test("saved file is valid JSON", json.load(f) == every)
clear_file()

# ============================================
print("\n--- resolve_input_device / remember_input_device ---")
DEVICES = [(1, "Microphone (Realtek High Definition Audio)"), (3, "USB Audio CODEC"),
           (5, "Headset Microphone (Jabra Evolve2 65 Mono)")]
real_get = config.get_input_devices
config.get_input_devices = lambda: list(DEVICES)

st = {"audio_input_device": None, "audio_input_device_name": "USB Audio CODEC"}
test("exact name 'USB Audio CODEC' -> 3", config.resolve_input_device(st) == 3)
test("exact match caches index 3", st["audio_input_device"] == 3)

st = {"audio_input_device": None, "audio_input_device_name": "Headset Microphone (Jabra Evolve2 65 Stereo)"}
test("prefix match (same first 30 chars, different tail) -> 5", config.resolve_input_device(st) == 5)
test("prefix match caches index 5", st["audio_input_device"] == 5)

st = {"audio_input_device": 3, "audio_input_device_name": "AirPods Pro"}
test("absent name 'AirPods Pro' -> None", config.resolve_input_device(st) is None)
test("absent name clears cached index 3 -> None", st["audio_input_device"] is None)
test("absent name keeps 'AirPods Pro'", st["audio_input_device_name"] == "AirPods Pro")
config.get_input_devices = lambda: list(DEVICES) + [(8, "AirPods Pro")]
test("device comes back at index 8 -> resolves to 8", config.resolve_input_device(st) == 8)
config.get_input_devices = lambda: list(DEVICES)

st = {"audio_input_device": 3, "audio_input_device_name": None}
test("legacy index 3 -> 3", config.resolve_input_device(st) == 3)
test("legacy index 3 adopts name 'USB Audio CODEC'", st["audio_input_device_name"] == "USB Audio CODEC")
st = {"audio_input_device": 7, "audio_input_device_name": None}
test("legacy index 7 (gone) -> None", config.resolve_input_device(st) is None)
test("legacy index 7 cleared to None", st["audio_input_device"] is None and st["audio_input_device_name"] is None)
st = {"audio_input_device": None, "audio_input_device_name": None}
test("no name, no index -> None", config.resolve_input_device(st) is None)

st = {}
config.remember_input_device(st, 5)
test("remember 5 stores index 5 + Jabra name",
     st == {"audio_input_device": 5, "audio_input_device_name": "Headset Microphone (Jabra Evolve2 65 Mono)"})
config.remember_input_device(st, None)
test("remember None clears both", st == {"audio_input_device": None, "audio_input_device_name": None})
config.remember_input_device(st, 9)
test("remember 9 (not listed) stores index 9, name None",
     st == {"audio_input_device": 9, "audio_input_device_name": None})
config.get_input_devices = real_get

# ============================================
print("\n--- get_input_devices filtering (fake sounddevice) ---")


def dev(name, ins, outs=2):
    return {"name": name, "max_input_channels": ins, "max_output_channels": outs,
            "hostapi": 0, "default_samplerate": 44100.0}


FAKE = [dev("Speakers (Realtek High Definition Audio)", 0),      # 0 output-only
        dev("Microphone (Realtek High Definition Audio)", 2),    # 1 kept
        dev("Headset (Bluetooth Hands-Free AG Audio)", 1),       # 2 bluetooth
        dev("Headset Hands-Free Microphone", 1),                 # 3 hands-free
        dev("Input (@System32\\drivers\\bthhfenum.sys,#2;%1)", 1),  # 4 BTHHFENUM
        dev("Microsoft Sound Mapper - Input", 2),                # 5 sound mapper
        dev("Primary Sound Capture Driver", 2),                  # 6 primary sound
        dev("Microphone (Realtek High Defini", 2),               # 7 dup of 1 (first 30)
        dev("  USB Audio CODEC  ", 1)]                           # 8 kept, stripped
real_sd = sys.modules.get("sounddevice")
sys.modules["sounddevice"] = types.SimpleNamespace(query_devices=lambda: FAKE)
got = config.get_input_devices()
test(f"filtered list == [(1, Realtek mic), (8, 'USB Audio CODEC')] (got {got})",
     got == [(1, "Microphone (Realtek High Definition Audio)"), (8, "USB Audio CODEC")])
idxs = [i for i, _ in got]
test("output-only index 0 dropped", 0 not in idxs)
test("Bluetooth/Hands-Free/BTHHFENUM/Sound Mapper/Primary Sound (2-6) dropped",
     not any(i in idxs for i in (2, 3, 4, 5, 6)))
test("30-char duplicate index 7 dropped, first index 1 kept", 7 not in idxs and 1 in idxs)
test("'  USB Audio CODEC  ' stripped", (8, "USB Audio CODEC") in got)


def boom():
    raise RuntimeError("PortAudio not initialized")


cap.messages.clear()
sys.modules["sounddevice"] = types.SimpleNamespace(query_devices=boom)
try:
    got, err = config.get_input_devices(), None
except Exception as e:  # noqa: BLE001
    got, err = None, e
test("query_devices raising -> [] with no exception", err is None and got == [])
test("enumeration failure logged", any("Could not enumerate input devices" in m for m in cap.messages))

# ============================================
# 2026-11-28: the drone played into "the system default", which was a USB
# microphone's own headphone jack. The playback device is now a choice, saved
# by name like the microphone.
print("\n--- output devices: the list, and the saved choice by name ---")


def out(name, outs, api, ins=0):
    return {"name": name, "max_input_channels": ins, "max_output_channels": outs,
            "hostapi": api, "default_samplerate": 44100.0}


FAKE_OUT = [out("Microsoft Sound Mapper - Output", 2, 0),            # 0 sound mapper
            out("Microphone (AT2020USB-X)", 0, 0, ins=1),            # 1 input only
            out("Speakers (Realtek High Definition Audio)", 2, 0),   # 2 kept
            out("Headphones (AT2020USB-X)", 2, 0),                   # 3 kept
            out("Primary Sound Driver", 2, 1),                       # 4 other host API
            out("Speakers (Realtek High Definition Audio)", 2, 1),   # 5 other host API
            out("Speakers (Realtek HD Audio output with SST)", 2, 2),  # 6 other host API, another name
            out("Headset (Hands-Free AG Audio)", 1, 0),              # 7 hands-free
            out("Speakers (Realtek High Definiti", 2, 0)]            # 8 same first 30 characters as 2
sys.modules["sounddevice"] = types.SimpleNamespace(
    query_devices=lambda: FAKE_OUT, default=types.SimpleNamespace(device=(1, 2)))
get_out = getattr(config, "get_output_devices", lambda: None)
got = get_out()
test(f"playback devices: only the default host API's, no aliases, no duplicates (got {got})",
     got == [(2, "Speakers (Realtek High Definition Audio)"), (3, "Headphones (AT2020USB-X)")])
sys.modules["sounddevice"] = types.SimpleNamespace(
    query_devices=lambda: FAKE_OUT, default=types.SimpleNamespace(device=(-1, -1)))
got = get_out() or []
test("with no default output to go by, every host API is listed (still no aliases)",
     [i for i, _ in got] == [2, 3, 6])
cap.messages.clear()
sys.modules["sounddevice"] = types.SimpleNamespace(query_devices=boom)
test("the list is [] and a line is logged when the devices cannot be read",
     get_out() == [] and any("Could not enumerate output devices" in m for m in cap.messages))

OUTS = [(2, "Speakers (Realtek(R) Audio)"), (3, "Headphones (AT2020USB-X)")]
real_get_out = getattr(config, "get_output_devices", None)
config.get_output_devices = lambda: list(OUTS)
resolve_out = getattr(config, "resolve_output_device", lambda st: "missing")
remember_out = getattr(config, "remember_output_device", lambda st, i: None)
st = {}
remember_out(st, 3)
test("picking a playback device saves its name and index",
     st == {"audio_output_device": 3, "audio_output_device_name": "Headphones (AT2020USB-X)"})
config.get_output_devices = lambda: [(2, "Speakers (Realtek(R) Audio)"), (5, "Headphones (AT2020USB-X)")]
test("the saved device is found by name at a new index (3 -> 5)",
     resolve_out(st) == 5 and st.get("audio_output_device") == 5)
config.get_output_devices = lambda: [(2, "Speakers (Realtek(R) Audio)")]
cap.messages.clear()
test("a saved device that is not connected: the system default (None), said in the log",
     resolve_out(st) is None and any("Saved output device" in m for m in cap.messages))
test("... and its name is kept, so it is used again when it comes back",
     st.get("audio_output_device_name") == "Headphones (AT2020USB-X)" and st.get("audio_output_device") is None)
remember_out(st, None)
test("picking System Default clears both", st == {"audio_output_device": None, "audio_output_device_name": None})
test("no saved device: None", resolve_out({}) is None)
test("the two keys are in DEFAULT_SETTINGS (a key that is not there is lost at the next load)",
     config.DEFAULT_SETTINGS.get("audio_output_device", "missing") is None
     and config.DEFAULT_SETTINGS.get("audio_output_device_name", "missing") is None)
if real_get_out is not None:
    config.get_output_devices = real_get_out

# PortAudio lists devices once, when it starts: a microphone plugged in after
# launch was never offered (SSC, Matt, 2026-11-12). A rescan terminates and
# re-initialises it, in that order.
print("\n--- rescan_input_devices (fake sounddevice) ---")
calls = []
sys.modules["sounddevice"] = types.SimpleNamespace(
    _terminate=lambda: calls.append("terminate"), _initialize=lambda: calls.append("initialize"))
rescan = getattr(config, "rescan_input_devices", lambda: None)
test(f"rescan_input_devices() is True and terminates, then initialises ({calls})",
     rescan() is True and calls == ["terminate", "initialize"])
cap.messages.clear()
sys.modules["sounddevice"] = types.SimpleNamespace(_terminate=boom, _initialize=boom)
test("a rescan that fails is False, logged, and raises nothing",
     rescan() is False and any("rescan failed" in m for m in cap.messages))
sys.modules["sounddevice"] = None
test("no sounddevice: False", rescan() is False)
if real_sd is not None:
    sys.modules["sounddevice"] = real_sd
else:
    del sys.modules["sounddevice"]

# ============================================
print("\n--- setup_logging ---")
root = logging.getLogger()
path1 = config.setup_logging()
path2 = config.setup_logging()
rfh = [h for h in root.handlers if isinstance(h, logging.handlers.RotatingFileHandler)]
test("setup_logging twice -> exactly 1 RotatingFileHandler", len(rfh) == 1)
test("handler writes to LOG_FILE inside the temp dir",
     len(rfh) == 1 and rfh[0].baseFilename == os.path.abspath(os.path.join(TMP, "app.log")))
test("both calls return LOG_FILE", path1 == path2 == config.LOG_FILE)
test("root logger level is WARNING", root.level == logging.WARNING)
test("get_log_file() == LOG_FILE", config.get_log_file() == config.LOG_FILE)
for h in rfh:
    h.flush()
with open(config.LOG_FILE, encoding="utf-8") as f:
    test(f"app.log contains the 'App starting' line for version {config.APP_VERSION}",
         f"App starting — version {config.APP_VERSION}" in f.read())
for h in rfh:
    root.removeHandler(h)
    h.close()
shutil.rmtree(TMP, ignore_errors=True)

# ============================================
print(f"\n{'=' * 50}")
print(f"Results: {passed} passed, {failed} failed out of {passed + failed}")
if failed:
    print("FAILURES")
    sys.exit(1)
print("ALL TESTS PASSED")
