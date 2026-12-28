"""JustATuner settings persistence + defaults.

Stores app_settings.json in a platform-appropriate config directory:
  Windows: %APPDATA%\\JustATuner\\
  macOS:   ~/Library/Application Support/JustATuner/
  Linux:   $XDG_CONFIG_HOME/JustATuner/ (or ~/.config/JustATuner/)

Pattern mirrors Stohrer Sax Shop Companion's config module so users
get the same per-user persistence story.
"""

import copy
import json
import logging
import logging.handlers
import math
import os
import re
import shutil
import sys


APP_NAME = "JustATuner"
APP_VERSION = "1.2.0"


# Settings defaults. Anything read at runtime MUST exist here — the
# load_settings() merge only preserves keys that already appear in the
# defaults, so runtime-only keys silently disappear on next launch.
DEFAULT_SETTINGS = {
    # Strobe tuner — keys match the SSC tuner_settings block so the
    # tuner view code reads/writes them without translation.
    "tuner_settings": {
        "stripe_color": "#00FF00",
        "reference_pitch": 440.0,
        "transposition": "C",
        "sensitivity": 50,
        "waveform": "pure",
        "fps": "60",
        "ring_brightness": 100,
        "overall_brightness": 80,
        "octave_boost": 50,
        "faceplate_color": "#1A1A1A",
        "show_fps": False,
    },
    # Just-intonation exerciser
    "exerciser_settings": {
        "root_note": 0,
        "octave": 3,
        "transposition": "Concert (C)",
        "drone_voicing": "root",
        "drone_type": "rich",
        "drone_volume": 0.3,
        "show_et_diff": True,
        "instrument": "Auto",
        # "speakers": listen to the room when the drone starts and cancel
        # its bleed from the mic; "headphones": no cancellation at all.
        "monitoring": "speakers",
        "visualizer_mode": "Lissajous",
        "scope_color": "Green",
        "scope_trails": 1,
        "scope_thickness": 2,
        "scope_points": 300,
        # Most-recently-used drone sample (WAV path). Reloaded on launch
        # when drone_type == "sample". Recordings are auto-saved into the
        # config dir's recordings/ folder so they can persist by path too.
        "last_sample_path": None,
        # The last progression used on the drone tab (dict: name, text,
        # mode, bpm, beats_per_bar) and the key that advances it in manual
        # mode (a Tk keysym).
        "progression": None,
        "advance_key": "space",
    },
    # Audio input device, shared across tabs. The *name* is the source of
    # truth: PortAudio device indices shift whenever a USB or Bluetooth
    # device comes or goes (constantly, on macOS), so a saved index can
    # silently point at a different device or at nothing. The index is
    # kept only as a cache; resolve_input_device() re-derives it from
    # the name at startup. None = system default.
    "audio_input_device": None,
    "audio_input_device_name": None,
    # Where the drone plays, saved the same way (the name is the truth, the
    # index a cache). None = whatever the system's default output is at the
    # moment the stream opens, which is not always where the player is
    # listening: a USB microphone with a headphone jack is a playback device
    # too, and Windows may make it the default when it is plugged in.
    "audio_output_device": None,
    "audio_output_device_name": None,
    # Which tab is shown at startup
    "active_tab": "tuner",
}


# What a stored number may be (inclusive); anything else is the default.
# Types are checked against DEFAULT_SETTINGS itself. The reference pitch is
# looked after by audio_utils.pitch_or_default.
SETTING_RANGES = {
    "sensitivity": (0, 100), "ring_brightness": (0, 100), "overall_brightness": (0, 100),
    "octave_boost": (0, 100), "root_note": (0, 11), "octave": (2, 5), "drone_volume": (0.0, 1.0),
    "scope_trails": (0, 3), "scope_thickness": (1, 4), "scope_points": (50, 1200),
}
# What a setting whose default is None may hold besides None.
SETTING_TYPES = {
    "last_sample_path": str, "progression": dict, "audio_input_device": int,
    "audio_input_device_name": str, "audio_output_device": int, "audio_output_device_name": str,
}
# Set by load_settings when the file on disk was damaged: a sentence for the
# user, shown once by JustATunerApp. None when all is well.
load_problem = None


def get_input_devices():
    """Return list of (device_index, device_name) for usable audio input devices.

    Filters out Bluetooth hands-free profiles (8/16 kHz telephony, and
    picking one drops the headphones into low-quality mode too), Windows
    sound-mapper aliases, and duplicate names from multiple host APIs.
    Devices whose native rate isn't 44.1 kHz are *kept*: the engines open
    at the device's own rate when it refuses 44.1 kHz.

    Mirrors SSC's config.get_input_devices(); the tuner settings dialog
    imports this, and its absence made Tuner > Settings... raise
    ImportError in every release before v1.1.3.
    """
    try:
        import sounddevice as sd
        devices = []
        seen_names = set()
        for i, d in enumerate(sd.query_devices()):
            if d['max_input_channels'] <= 0:
                continue

            name = d['name']
            name_lower = name.lower()

            if 'bluetooth' in name_lower or 'hands-free' in name_lower:
                continue
            if 'bthhfenum' in name_lower:
                continue
            if 'sound mapper' in name_lower:
                continue
            if 'primary sound' in name_lower:
                continue

            # Windows often appends truncated driver names; dedupe on the
            # first 30 chars.
            clean_name = name.strip()
            if clean_name.endswith("()"):
                # "Microphone Array 1 ()": the driver-level (WDM-KS) twin of
                # a device already listed, with no product name; it would
                # not open beside it.
                continue
            dedup_key = clean_name[:30].strip()
            if dedup_key in seen_names:
                continue
            seen_names.add(dedup_key)

            devices.append((i, clean_name))
        return devices
    except Exception as e:
        logging.warning("Could not enumerate input devices: %s", e)
        return []


def get_output_devices():
    """Return list of (device_index, device_name) for usable playback devices.

    Same exclusions as get_input_devices (hands-free telephony profiles,
    the sound-mapper aliases, duplicate names). One more: only the devices
    of the host API the system's default output is on. Windows lists every
    playback device once per host API under names that differ, so the
    name de-duplication does not fold them (measured on the development
    PC: 19 output entries for 3 devices; 3 once restricted to MME).
    "System Default" is not in the list: the caller offers it as None.
    """
    try:
        import sounddevice as sd
        all_devices = list(sd.query_devices())
        api = None
        try:
            default_out = sd.default.device[1]
            if default_out is not None and 0 <= default_out < len(all_devices):
                api = all_devices[default_out].get('hostapi')
        except Exception:  # noqa: BLE001 — no default output: list every host API
            api = None
        devices = []
        seen_names = set()
        for i, d in enumerate(all_devices):
            if d['max_output_channels'] <= 0:
                continue
            if api is not None and d.get('hostapi') != api:
                continue
            name = d['name']
            name_lower = name.lower()
            if 'bluetooth' in name_lower or 'hands-free' in name_lower:
                continue
            if 'bthhfenum' in name_lower:
                continue
            if 'sound mapper' in name_lower:
                continue
            if 'primary sound' in name_lower:
                continue
            clean_name = name.strip()
            dedup_key = clean_name[:30].strip()
            if dedup_key in seen_names:
                continue
            seen_names.add(dedup_key)
            devices.append((i, clean_name))
        return devices
    except Exception as e:
        logging.warning("Could not enumerate output devices: %s", e)
        return []


def resolve_output_device(settings):
    """Turn the saved playback device into a PortAudio index (or None).

    By name, as resolve_input_device does: exact, then the first 30
    characters. A saved device that is not connected gives None, the
    system default, with one line in the log; the saved name is kept, so
    the device is used again when it comes back.
    """
    name = settings.get("audio_output_device_name")
    if not name:
        settings["audio_output_device"] = None
        return None
    devices = get_output_devices()
    for idx, dev_name in devices:
        if dev_name == name:
            settings["audio_output_device"] = idx
            return idx
    key = name[:30].strip()
    for idx, dev_name in devices:
        if dev_name[:30].strip() == key:
            settings["audio_output_device"] = idx
            return idx
    logging.warning("Saved output device %r not found; using system default", name)
    settings["audio_output_device"] = None
    return None


def remember_output_device(settings, index):
    """Persist a playback device pick (index or None) as name + cached index."""
    settings["audio_output_device"] = index
    name = None
    if index is not None:
        for idx, dev_name in get_output_devices():
            if idx == index:
                name = dev_name
                break
    settings["audio_output_device_name"] = name


def rescan_input_devices():
    """Have PortAudio look for audio devices again. True when it was done.

    PortAudio lists devices once, when it is initialised, so a microphone
    plugged in after the app started was never offered until a restart
    (Matt in SSC, 2026-11-12: "my usb mic is plugged in ... but the ssc
    (exe) shows only the built in mic").

    Only with no stream open: every stream is invalid afterwards and every
    device index may have moved. JustATunerApp._rescan_audio_devices stops
    the audio round this call and starts it again, and the engines come
    back on the chosen device by its name (resolve_input_device).
    """
    try:
        import sounddevice as sd
        sd._terminate()
        sd._initialize()
        return True
    except Exception as e:  # noqa: BLE001 — no sounddevice, or PortAudio would not restart
        logging.warning("Audio device rescan failed: %s", e)
        return False


def resolve_input_device(settings):
    """Turn the persisted device choice into a PortAudio index (or None).

    Prefers ``audio_input_device_name``: finds the input device with that
    exact name (falling back to a prefix match, since Windows truncates
    names differently between host APIs). If nothing matches, the device
    isn't connected right now, so use the system default rather than an
    index that may now belong to another device.

    Migration: configs from v1.1.2 and earlier have only the integer
    index. If that index still names a usable input device, adopt it and
    store its name so the next launch can resolve by name.
    """
    name = settings.get("audio_input_device_name")
    devices = get_input_devices()
    if name:
        for idx, dev_name in devices:
            if dev_name == name:
                settings["audio_input_device"] = idx
                return idx
        key = name[:30].strip()
        for idx, dev_name in devices:
            if dev_name[:30].strip() == key:
                settings["audio_input_device"] = idx
                return idx
        logging.warning("Saved input device %r not found; using system default",
                        name)
        settings["audio_input_device"] = None
        return None

    legacy_idx = settings.get("audio_input_device")
    if legacy_idx is not None:
        for idx, dev_name in devices:
            if idx == legacy_idx:
                settings["audio_input_device_name"] = dev_name
                return idx
        settings["audio_input_device"] = None
    return None


def remember_input_device(settings, index):
    """Persist a device pick (index or None) as name + cached index."""
    settings["audio_input_device"] = index
    name = None
    if index is not None:
        for idx, dev_name in get_input_devices():
            if idx == index:
                name = dev_name
                break
    settings["audio_input_device_name"] = name


def get_config_dir():
    """Platform-appropriate per-user config directory.

    JUSTATUNER_CONFIG_DIR overrides all of the below. It exists for tests
    and CI: a suite can point the app at a temp profile without touching
    the user's real settings. Must be set before config is imported, since
    the file paths are module constants.
    """
    override = os.environ.get("JUSTATUNER_CONFIG_DIR")
    if override:
        os.makedirs(override, exist_ok=True)
        return override
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        path = os.path.join(base, APP_NAME)
    elif sys.platform == "darwin":
        path = os.path.expanduser(f"~/Library/Application Support/{APP_NAME}")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
        path = os.path.join(base, APP_NAME)
    os.makedirs(path, exist_ok=True)
    return path


SETTINGS_FILE = os.path.join(get_config_dir(), "app_settings.json")
LOG_FILE = os.path.join(get_config_dir(), "app.log")


def setup_logging():
    """Set up rotating file logging for crash/error diagnostics.

    Writes ``app.log`` to the config dir (rotates at 500KB, keeps 1 backup).
    Without this, diagnostics are invisible in the shipped app: it's built
    --windowed/--noconsole so print()/stderr go nowhere, and Tk silently
    swallows exceptions raised inside callbacks. Returns the log file path.
    """
    logger = logging.getLogger()
    logger.setLevel(logging.WARNING)
    # Idempotent — don't stack handlers if this is called more than once.
    if any(isinstance(h, logging.handlers.RotatingFileHandler)
           for h in logger.handlers):
        return LOG_FILE
    handler = logging.handlers.RotatingFileHandler(
        LOG_FILE, maxBytes=500_000, backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"))
    logger.addHandler(handler)
    logging.warning("App starting — version %s", APP_VERSION)
    return LOG_FILE


def get_log_file():
    """Path to the diagnostic log file (may not exist until setup_logging)."""
    return LOG_FILE


def keep_damaged_copy(path, why):
    """A file of the user's that cannot be read is about to be written over:
    copy it to <name>.damaged<ext> first. Returns that path, or None."""
    base, ext = os.path.splitext(path)
    kept = f"{base}.damaged{ext}"
    try:
        shutil.copy2(path, kept)
    except OSError as e:
        logging.warning("%s is damaged (%s) and could not be copied: %s", path, why, e)
        return None
    logging.warning("%s is damaged (%s); kept as %s", path, why, kept)
    return kept


def write_json(path, data):
    """Write a JSON file so that a crash or a full disk half way leaves the
    old one whole: into a temporary file beside it, then renamed over it.
    Raises OSError, or TypeError / ValueError for data JSON cannot hold."""
    text = json.dumps(data, indent=2)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _usable(key, value, default):
    """The stored value if the app can use it, else the default. A value of
    the wrong kind used to reach the widgets: a root note of null or a
    transposition of [1] stopped the app from starting."""
    ok = True
    if default is None:
        ok = value is None or (isinstance(value, SETTING_TYPES.get(key, object)) and not isinstance(value, bool))
    elif isinstance(default, bool):
        ok = isinstance(value, bool) or value in (0, 1)
        value = bool(value) if ok else value
    elif key == "reference_pitch":
        pass
    elif isinstance(default, (int, float)):
        ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
        if ok and key in SETTING_RANGES:
            lo, hi = SETTING_RANGES[key]
            ok = lo <= value <= hi
        value = type(default)(value) if ok else value
    elif isinstance(default, str):
        ok = isinstance(value, str)
        if ok and default.startswith("#"):
            ok = re.fullmatch(r"#[0-9A-Fa-f]{6}", value) is not None
    if ok:
        return value
    logging.warning("Setting %r holds %.60r, which can't be used; using the default (%r)", key, value, default)
    return copy.deepcopy(default)


def load_settings():
    """Load settings, filling in any missing keys from DEFAULT_SETTINGS.

    Never raises. A damaged file is copied aside and load_problem says so
    (it used to be written over at the next close without a word); a value
    that can't be used is replaced by its default, with a line in the log.
    """
    global load_problem
    load_problem = None
    defaults = copy.deepcopy(DEFAULT_SETTINGS)
    if not os.path.exists(SETTINGS_FILE):
        return defaults
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            user = json.load(f)
        if not isinstance(user, dict):
            raise ValueError("not a settings file")
    except OSError as e:
        logging.warning("Could not open %s: %s", SETTINGS_FILE, e)
        load_problem = f"The settings file could not be opened, so the app started with its defaults.\n\n{e}"
        return defaults
    except (ValueError, RecursionError) as e:
        # ValueError covers json.JSONDecodeError AND UnicodeDecodeError: a
        # file with bytes that are not UTF-8 raised inside fp.read(), before
        # the parser, and nothing caught it, so a damaged settings file
        # stopped the app launching (found by tools/test_config.py, 2026-10-06).
        kept = keep_damaged_copy(SETTINGS_FILE, e)
        load_problem = "The settings file was damaged, so the app started with its defaults."
        if kept:
            load_problem += f"\n\nThe damaged file was kept as:\n{kept}"
        return defaults

    merged = defaults
    for key, default_val in defaults.items():
        if key not in user or user[key] is None:
            continue
        if isinstance(default_val, dict):
            if not isinstance(user[key], dict):
                continue
            # Two-level merge: nested keys from defaults preserved, user
            # values take precedence.
            sub = dict(default_val)
            for sk, sv in user[key].items():
                if sk in sub:
                    sub[sk] = _usable(sk, sv, sub[sk])
            merged[key] = sub
        else:
            merged[key] = _usable(key, user[key], default_val)
    return merged


def save_settings(settings):
    """Persist settings to disk. Returns True on success."""
    try:
        write_json(SETTINGS_FILE, settings)
        return True
    except (OSError, TypeError, ValueError) as e:
        logging.warning("Could not save settings: %s", e)
        return False
