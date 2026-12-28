"""
Shared audio utilities (ported from Stohrer Sax Shop Companion).

Contains the AudioRingBuffer class, the Hann peak-frequency estimator and
the sample-rate-fallback stream openers used by both audio engines. Pure
math/threading — no tkinter dependency; sounddevice is passed in.

Requires: numpy, threading (stdlib)
"""

import collections
import logging
import math
import threading

try:
    import numpy as np
except ImportError:
    np = None


class AudioRingBuffer:
    """Thread-safe ring buffer for audio samples."""

    def __init__(self, size):
        self.buffer = np.zeros(size, dtype=np.float32)
        self.write_pos = 0
        self.lock = threading.Lock()
        self.has_data = False
        self.write_count = 0         # Increments on each write
        self.last_read_count = 0     # write_count at last read

    def write(self, data):
        """Write audio data. Called from audio callback thread."""
        n = len(data)
        with self.lock:
            if n >= len(self.buffer):
                self.buffer[:] = data[-len(self.buffer):]
                self.write_pos = 0
            else:
                end = self.write_pos + n
                if end <= len(self.buffer):
                    self.buffer[self.write_pos:end] = data
                else:
                    first = len(self.buffer) - self.write_pos
                    self.buffer[self.write_pos:] = data[:first]
                    self.buffer[:n - first] = data[first:]
                self.write_pos = (self.write_pos + n) % len(self.buffer)
            self.has_data = True
            self.write_count += 1

    def read(self):
        """Read the full buffer in chronological order. Returns None if no data."""
        with self.lock:
            if not self.has_data:
                return None
            self.last_read_count = self.write_count
            return np.roll(self.buffer, -self.write_pos).copy()

    def is_stale(self):
        """True if no new data has been written since last read."""
        with self.lock:
            return self.write_count == self.last_read_count

    def clear(self):
        """Zero out the buffer."""
        with self.lock:
            self.buffer[:] = 0
            self.write_pos = 0
            self.has_data = False
            self.write_count = 0
            self.last_read_count = 0


class GatedInputDetector:
    """Says when a microphone is being filtered by its own driver.

    A laptop's built-in microphone often comes with noise suppression that
    the app cannot see or switch off: it lets the start of a note through,
    takes a steady tone for background noise, and removes it, so a held
    note fades from the tuner and the visualizer after a second or two
    (Matt, 2026-11-28, on an Intel Smart Sound microphone array). What can
    be seen from here is the floor it leaves between sounds: digital
    near-silence. Measured on that microphone, in 93 ms blocks: 121 of the
    170 blocks without a sound peaked at 4 steps of 16-bit audio or less
    (median 3, lowest 1), with 46-73 % of all samples exactly zero. A
    microphone in a room does not do that: its own noise and the room's sit
    well above it.

    So: fed each input block's peak, it reports True once sound has been
    heard (SOUND_PEAK, the level the visualizers need) and the input has
    also spent MIN_QUIET_S at or under QUIET_PEAK, both inside the last
    WINDOW_S of audio. Time is counted in audio, not on a clock, so tests
    run it as fast as they like. A very quiet recording chain (floor under
    -76 dBFS peak) would be reported too; none has been measured.

    push() is called from the audio callback, gated() from the UI thread.
    """

    QUIET_PEAK = 0.00015      # between 4 and 5 steps of 16-bit audio, -76 dBFS
    SOUND_PEAK = 0.001        # -60 dBFS: what every visualizer mode needs to draw
    WINDOW_S = 30.0
    MIN_QUIET_S = 2.0
    MIN_SOUND_S = 0.2

    def __init__(self):
        self.reset()

    def reset(self):
        """A new stream: nothing is known about it."""
        self._blocks = collections.deque()    # (seconds, kind) with kind 0 quiet, 1 between, 2 sound
        self._seconds = [0.0, 0.0, 0.0]
        self._total = 0.0

    def push(self, peak, seconds):
        """One input block: its largest absolute sample and its length."""
        kind = 0 if peak <= self.QUIET_PEAK else (2 if peak >= self.SOUND_PEAK else 1)
        self._blocks.append((seconds, kind))
        self._seconds[kind] += seconds
        self._total += seconds
        while self._blocks and self._total - self._blocks[0][0] >= self.WINDOW_S:
            old_seconds, old_kind = self._blocks.popleft()
            self._seconds[old_kind] = max(0.0, self._seconds[old_kind] - old_seconds)
            self._total -= old_seconds

    def gated(self):
        return self._seconds[2] >= self.MIN_SOUND_S and self._seconds[0] >= self.MIN_QUIET_S


def synthetic_tone(pos, n, freq_hz, sample_rate, harmonics_db=(0.0, -6.0), amplitude=0.3):
    """n samples of a steady tone, phase-continuous from sample index pos.

    Stands in for a microphone when an engine's `synthetic_hz` is set:
    `start()` opens no stream and `analyze()` feeds this into the ring
    buffer itself. That lets the tuner tab run end to end on a machine
    with no input device (the CI runners, --selftest, the --tour
    screenshots). harmonics_db[0] is the fundamental; each further entry
    is the level of the next harmonic relative to it.
    """
    t = (np.arange(n) + pos) / float(sample_rate)
    out = np.zeros(n, dtype=np.float64)
    for k, db in enumerate(harmonics_db, start=1):
        out += 10.0 ** (db / 20.0) * np.sin(2.0 * np.pi * freq_hz * k * t)
    peak = np.max(np.abs(out)) or 1.0
    return (out / peak * amplitude).astype(np.float32)


def hann_peak_freq(mags, k, bin_freq):
    """Frequency (Hz) of a Hann-windowed spectral peak at bin k.

    A parabola through three linear magnitudes is the wrong shape for a
    Hann main lobe and lands up to ~0.05 bin off — on the tuner's 10.77 Hz
    bins that is 0.54 Hz, which at A1 (55 Hz) is 17 cents and at A2 is
    8 cents (measured 2026-10-06: an exactly in-tune A1–A6 sweep read up
    to 15.3 c off, worst at B1). For a Hann window the larger neighbour
    fixes the offset exactly: with a = |X[k+1]| / |X[k]| = (1 + d) / (2 - d),
    d = (2a - 1) / (a + 1), and the mirror image on the other side. Exact
    on a clean lobe to 0.0002 bin. This is the form SSC uses; the two apps
    share one estimator on purpose, so a fix to it ports both ways.

    It is not exact on a note that decays during the frame, which broadens
    the lobe: over every offset in a bin the worst error is 0.0008 bin at
    a 300 ms decay, 0.006 at 100 ms, 0.105 at 20 ms, with a jump of twice
    that across a bin centre (the two neighbours tie there and the sign
    flips). From 2026-10-06 to 2026-11-25 this was the two-neighbour form
    d = 2 (R - L) / (L + 2 P + R), adopted on a gate that sampled only bin
    centres. Swept over the whole bin it has the same worst error and the
    same jump, half way between bins instead, and through the tuner on
    struck notes C2-C6 it was no better (300 ms decay: median worst error
    4.3 c against 3.3 c for this form). Matt, 2026-11-25: "Yes, match SSC".

    Rejected alternatives, measured: the two-neighbour form (above), and
    in SSC a 4x zero-padded FFT, equally accurate at four times the cost.

    The formula needs k to be the lobe's maximum, but callers pick k from
    a fixed window (the engine looks at the 3 bins round the reference
    pitch), which misses the top when a high note is well off pitch: B5
    26 c flat peaks at bin 90 while the window offers 91-93. So climb to
    the local maximum first, at most 2 bins (the Hann main lobe's
    half-width), so the climb can't leave this peak's lobe.

    Only the frequency comes from here; callers read levels as before.

    Args:
        mags: |rfft| of the Hann-windowed frame
        k: bin at or near the peak, 0 < k < len(mags) - 1
        bin_freq: bin width in Hz
    """
    for _ in range(2):
        if k > 1 and mags[k - 1] > mags[k]:
            k -= 1
        elif k < len(mags) - 2 and mags[k + 1] > mags[k]:
            k += 1
        else:
            break
    peak = float(mags[k])
    if peak <= 0:
        return k * bin_freq
    left, right = float(mags[k - 1]), float(mags[k + 1])
    if right >= left:
        a = right / peak
        d = (2.0 * a - 1.0) / (a + 1.0)
    else:
        a = left / peak
        d = -(2.0 * a - 1.0) / (a + 1.0)
    d = max(-0.5, min(0.5, d))
    return (k + d) * bin_freq


# ============================================
# STREAM OPENING WITH SAMPLE-RATE FALLBACK
# ============================================

_log = logging.getLogger(__name__)


def _device_default_rate(sd, device, kind):
    """Return the device's default sample rate (int) or None.

    ``kind`` is "input" or "output". ``device`` may be None (system
    default), an index, or a name — anything sounddevice accepts.
    """
    try:
        info = sd.query_devices(device, kind)
        rate = info.get("default_samplerate")
        return int(round(rate)) if rate else None
    except Exception:
        return None


def _open_with_fallback(sd, kind, device, preferred_rate, **kwargs):
    """Open an Input/OutputStream at ``preferred_rate``; if the device
    refuses that rate, retry at the device's own default rate.

    Windows (MME/WASAPI shared) and PulseAudio resample transparently, so
    the first attempt nearly always succeeds there. CoreAudio does not:
    a Bluetooth mic at 16/24 kHz, or an interface pinned to 48 kHz in
    Audio MIDI Setup, raises "Invalid sample rate" for a 44.1 kHz
    request. Callers must use the returned rate for all frequency math.

    Returns (stream, rate). Raises the *original* exception when the
    fallback rate is unavailable or fails too.
    """
    cls = sd.InputStream if kind == "input" else sd.OutputStream
    try:
        stream = cls(samplerate=preferred_rate, device=device, **kwargs)
        _log_open(kind, device, int(preferred_rate), stream)
        return stream, int(preferred_rate)
    except Exception as first_err:
        fallback = _device_default_rate(sd, device, kind)
        if not fallback or fallback == int(preferred_rate):
            raise
        try:
            stream = cls(samplerate=fallback, device=device, **kwargs)
        except Exception:
            raise first_err
        _log.warning(
            "%s device %r refused %d Hz (%s); opened at %d Hz instead",
            kind, device if device is not None else "default",
            int(preferred_rate), first_err, fallback)
        _log_open(kind, device, fallback, stream)
        return stream, fallback


def _log_open(kind, device, rate, stream):
    """One line per stream open with the driver's *reported* latency.

    That figure is the host API's own buffering estimate and stops at the
    driver: a Bluetooth link, its codec and the headset's DSP are invisible
    to it. Help > Test Audio Latency... measures the real round trip.
    Logged at WARNING because the app's root logger records nothing
    lower, and this is the line a field report needs.
    """
    try:
        lat_ms = float(stream.latency) * 1000.0
    except Exception:
        lat_ms = float("nan")
    _log.warning("%s stream open: device %r, %d Hz, reported latency %.0f ms",
                 kind, device if device is not None else "default", rate, lat_ms)


def open_input_stream(sd, device, preferred_rate, **kwargs):
    """sd.InputStream(...) with sample-rate fallback. Returns (stream, rate)."""
    return _open_with_fallback(sd, "input", device, preferred_rate, **kwargs)


def open_output_stream(sd, device, preferred_rate, **kwargs):
    """sd.OutputStream(...) with sample-rate fallback. Returns (stream, rate)."""
    return _open_with_fallback(sd, "output", device, preferred_rate, **kwargs)


_SOUNDDEVICE_ERROR = None


def import_sounddevice():
    """The sounddevice module, or None when there is no audio on this machine.

    One place for both engines and the latency test. sounddevice starts
    PortAudio when it is imported, so three different things can go wrong:
    the package is absent (ImportError), the PortAudio library is absent
    (OSError), or the sound system will not start, which raises
    sounddevice.PortAudioError (it cannot be named: the import is what
    failed). The last went through every module that imports an engine and
    ended the app at launch (SSC's Linux CI runner, 2026-11-12). Any failure
    is "no audio", and the reason is kept (sounddevice_error) because this
    runs before logging is set up: main.py logs it and both tabs show it.
    """
    global _SOUNDDEVICE_ERROR
    try:
        import sounddevice
    except ImportError:
        _SOUNDDEVICE_ERROR = "the sounddevice package is not installed"
        return None
    except Exception as e:  # noqa: BLE001 — see the docstring: nothing narrower can be named
        _SOUNDDEVICE_ERROR = f"the audio system did not start ({type(e).__name__}: {e})"
        return None
    _SOUNDDEVICE_ERROR = None
    return sounddevice


def sounddevice_error():
    """Why there is no audio (a sentence fragment), or None when there is."""
    return _SOUNDDEVICE_ERROR


def pitch_or_default(value, default=440.0):
    """A reference pitch from settings as a float, or the default when the
    stored value is not a finite number. A hand-edited "abc" went into a
    tk.DoubleVar; the A= slider then put its own bottom end there, and the
    tuner ran at A = 420 with nothing said (measured 2026-11-25; in SSC the
    same value stopped the tab building, 2026-11-10)."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) else default
