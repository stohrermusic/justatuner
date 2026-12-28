"""audio_utils gates + TunerEngine stream handling on a fake sounddevice.

Standalone script (not pytest): prints PASS/FAIL per check and exits 1 on
any failure. Run directly or through tools/run_tests.py. Never opens a
real audio stream: every stream comes from FakeSD below, so it runs with
no display and no audio device.
"""
import logging
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["JUSTATUNER_CONFIG_DIR"] = tempfile.mkdtemp(prefix="jat_test_audio_utils_")

import numpy as np  # noqa: E402

import tuner.engine as te  # noqa: E402
from audio_utils import (  # noqa: E402
    AudioRingBuffer, hann_peak_freq, open_input_stream, open_output_stream,
    synthetic_tone,
)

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


class FakePortAudioError(Exception):
    pass


class FakeSD:
    """Stands in for the sounddevice module. Streams refuse any rate in
    refuse_rates, any device in refuse_devices, or everything when
    refuse_all; query_devices reports default_rate (or raises)."""

    def __init__(self, refuse_rates=(), refuse_devices=(), default_rate=44100,
                 query_raises=False):
        self.refuse_rates = set(refuse_rates)
        self.refuse_devices = set(refuse_devices)
        self.refuse_all = False
        self.default_rate = default_rate
        self.query_raises = query_raises
        self.attempts = []      # (kind, device, rate) for every constructor call
        self.constructed = []   # streams that opened
        self.raised = []        # exceptions raised, in order
        fake = self

        class _Stream:
            kind = None

            def __init__(s, samplerate=None, device=None, callback=None, **kw):
                s.samplerate, s.device, s.callback, s.kwargs = samplerate, device, callback, kw
                s.started = s.stopped = s.closed = False
                s.latency = 0.0116
                fake.attempts.append((s.kind, device, samplerate))
                if (fake.refuse_all or samplerate in fake.refuse_rates
                        or device in fake.refuse_devices):
                    err = FakePortAudioError(
                        f"Invalid sample rate [{samplerate}] on device {device!r}")
                    fake.raised.append(err)
                    raise err
                fake.constructed.append(s)

            def start(s):
                s.started = True

            def stop(s):
                s.stopped = True

            def close(s):
                s.closed = True

        class InputStream(_Stream):
            kind = "input"

        class OutputStream(_Stream):
            kind = "output"

        self.InputStream, self.OutputStream = InputStream, OutputStream

    def query_devices(self, device=None, kind=None):
        if self.query_raises:
            raise FakePortAudioError("no such device")
        return {"name": "Fake", "default_samplerate": float(self.default_rate)}


class Capture(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.records = []

    def emit(self, record):
        self.records.append(record)

    def warnings(self, word=""):
        return [r.getMessage() for r in self.records
                if r.levelno >= logging.WARNING and word in r.getMessage()]


LOG = Capture()
logging.getLogger().addHandler(LOG)
te.AUDIO_AVAILABLE = True   # start() must reach the fake even without PortAudio


def push(stream, block):
    """Deliver one block through the stream's recorded callback, shaped
    (frames, 1) the way sounddevice hands it over."""
    block = np.asarray(block, dtype=np.float32).reshape(-1, 1)
    stream.callback(block, len(block), None, None)


# ============================================
print("\n--- 1. AudioRingBuffer ---")
rb = AudioRingBuffer(10)
test("read() is None before any write", rb.read() is None)
test("buffer dtype is float32", rb.buffer.dtype == np.float32)
rb.write(np.arange(1, 8, dtype=np.float32))
rb.write(np.arange(8, 13, dtype=np.float32))
got = rb.read()
test(f"write 1..7 then 8..12 wraps; read() gives 3..12 (got {got.astype(int).tolist()})",
     got.tolist() == list(range(3, 13)))
test(f"read() returns float32 (got {got.dtype})", got.dtype == np.float32)
test("is_stale() True right after a read", rb.is_stale())
rb.write(np.array([13.0], dtype=np.float32))
test("is_stale() False after the next write", not rb.is_stale())
test("read() after 1 more sample gives 4..13", rb.read().tolist() == list(range(4, 14)))
rb.write(np.arange(1, 16, dtype=np.float32))
test("a 15-sample write keeps the last 10 (6..15)", rb.read().tolist() == list(range(6, 16)))
rb.clear()
test("clear() resets: read() None, zeros, write_pos 0, counts 0",
     rb.read() is None and not rb.buffer.any() and rb.write_pos == 0
     and rb.write_count == 0 and rb.last_read_count == 0)


# ============================================
print("\n--- 2. synthetic_tone ---")
chunks = np.concatenate([synthetic_tone(p, 1024, 440.0, 44100) for p in (0, 1024, 2048)])
whole = synthetic_tone(0, 3072, 440.0, 44100)
d = float(np.max(np.abs(chunks - whole)))
test(f"440 Hz: chunks at pos 0/1024/2048 == one 3072-sample call (max diff {d:.2e})", d < 1e-5)
# Each call normalises by its own peak, so the gain of a chunk depends on
# which samples it happens to hold. Measured 2026-10-06: worst 0.0120 abs
# (4.0 % of amplitude) at 3675.7 Hz; 0.0 at 440 Hz. Phase is continuous;
# per-chunk gain is not.
worst, worst_f = 0.0, 0.0
for f in np.arange(27.5, 4200.0, 0.37):
    c = np.concatenate([synthetic_tone(p, 1024, f, 44100) for p in (0, 1024, 2048)])
    dd = float(np.max(np.abs(c - synthetic_tone(0, 3072, f, 44100))))
    if dd > worst:
        worst, worst_f = dd, f
test(f"27.5-4200 Hz sweep: chunked vs one call within 5 % of amplitude "
     f"(worst {worst:.4f} = {worst / 0.3:.1%} at {worst_f:.1f} Hz; per-call peak normalisation)",
     worst < 0.3 * 0.05)
amp = float(np.max(np.abs(synthetic_tone(0, 4096, 440.0, 44100, amplitude=0.42))))
test(f"peak amplitude equals amplitude=0.42 (got {amp:.6f})", abs(amp - 0.42) < 1e-6)
pure = synthetic_tone(0, 4096, 430.6640625, 44100, harmonics_db=(0.0,))   # exactly bin 40
m = np.abs(np.fft.rfft(pure * np.hanning(4096)))
ratio = float(m[80] / m[40])
test(f"harmonics_db=(0.0,) is a pure sine: energy at 2f is {20 * np.log10(ratio + 1e-30):.0f} dB re f",
     ratio < 1e-4)
h2 = synthetic_tone(0, 4096, 430.6640625, 44100)
m2 = np.abs(np.fft.rfft(h2 * np.hanning(4096)))
test(f"default harmonics_db: 2f sits at -6 dB ({20 * np.log10(m2[80] / m2[40]):+.2f} dB)",
     abs(20 * np.log10(m2[80] / m2[40]) + 6.0) < 0.05)
test("dtype float32", pure.dtype == np.float32 and h2.dtype == np.float32)


# ============================================
print("\n--- 3. hann_peak_freq edge cases ---")
test("all-zero mags returns k*bin_freq (7 * 2.5 = 17.5)",
     hann_peak_freq(np.zeros(20), 7, 2.5) == 17.5)
# A hand-made lobe peaking at bin 6 with Hann on-bin neighbours (0.5).
lobe = np.array([0.01, 0.02, 0.04, 0.08, 0.16, 0.5, 1.0, 0.5, 0.16, 0.08, 0.04, 0.02])
test(f"k=4, peak two bins up: climbs to 6 (got {hann_peak_freq(lobe, 4, 1.0)})",
     hann_peak_freq(lobe, 4, 1.0) == 6.0)
test(f"k=8, peak two bins down: climbs to 6 (got {hann_peak_freq(lobe, 8, 1.0)})",
     hann_peak_freq(lobe, 8, 1.0) == 6.0)
# Three bins away the 2-step climb stops at bin 5 (or 7), on the lobe's
# flank; there a = 1.0/0.5 = 2 gives d = 1.0, which the clamp cuts to half
# a bin. Documented behaviour: reads 5.5 (6.5), half a bin short of 6.
got3 = hann_peak_freq(lobe, 3, 1.0)
test(f"k=3, peak three bins up: climb stops at 5, d clamps to +0.5 -> 5.5 (got {got3})", got3 == 5.5)
got9 = hann_peak_freq(lobe, 9, 1.0)
test(f"k=9, peak three bins down: climb stops at 7, d clamps to -0.5 -> 6.5 (got {got9})", got9 == 6.5)
sym = hann_peak_freq(np.array([0.0, 0.5, 1.0, 0.5, 0.0]), 2, 1.0)
test(f"symmetric Hann on-bin neighbours [0.5, 1, 0.5]: d = 0 (got {sym - 2:+.4f})", sym == 2.0)
# Which closed form: the one-neighbour one, d = (2a-1)/(a+1) on the larger
# neighbour, the same as SSC's so the two apps share one estimator (Matt,
# 2026-11-25: "Yes, match SSC"). From 2026-10-06 until then this was the
# two-neighbour form 2(R-L)/(L+2P+R), which reads +0.4 on the first lobe
# below; it was adopted on a gate that sampled only bin centres and is no
# better over the whole bin (see the sweep in test_tuner_engine).
up = hann_peak_freq(np.array([0.0, 0.2, 1.0, 0.8, 0.0]), 2, 1.0) - 2
down = hann_peak_freq(np.array([0.0, 0.8, 1.0, 0.2, 0.0]), 2, 1.0) - 2
test(f"the one-neighbour form, as in SSC: neighbours [0.2, 1, 0.8] read d = +1/3, mirrored -1/3 (got {up:+.4f}, {down:+.4f})",
     abs(up - 1.0 / 3.0) < 1e-9 and abs(down + 1.0 / 3.0) < 1e-9)


# ============================================
print("\n--- 4. Stream fallback ---")
for opener, kind in ((open_input_stream, "input"), (open_output_stream, "output")):
    fake = FakeSD()
    LOG.records.clear()
    s, rate = opener(fake, None, 44100, channels=1, blocksize=1024)
    test(f"{kind}: 44100 accepted returns (stream, 44100) (got {rate})",
         rate == 44100 and s.samplerate == 44100 and s.kind == kind
         and s.kwargs == {"channels": 1, "blocksize": 1024})
    test(f"{kind}: no 'refused' warning when the rate is accepted", not LOG.warnings("refused"))

    fake = FakeSD(refuse_rates={44100}, default_rate=16000)
    LOG.records.clear()
    s, rate = opener(fake, 3, 44100, channels=1)
    w = LOG.warnings("refused")
    test(f"{kind}: 44100 refused, default 16000 -> stream at 16000 (got {rate}, {s.samplerate})",
         rate == 16000 and s.samplerate == 16000 and s.device == 3)
    test(f"{kind}: WARNING names both rates ({w[0] if w else 'none'})",
         len(w) == 1 and "44100" in w[0] and "16000" in w[0])

    fake = FakeSD(refuse_rates={44100, 16000}, default_rate=16000)
    try:
        opener(fake, None, 44100)
        test(f"{kind}: fallback also refused raises", False)
    except FakePortAudioError as e:
        test(f"{kind}: fallback also refused raises the ORIGINAL exception ({e})",
             e is fake.raised[0] and "44100" in str(e) and len(fake.raised) == 2)

    fake = FakeSD(refuse_rates={44100}, query_raises=True)
    try:
        opener(fake, None, 44100)
        test(f"{kind}: no default rate (query_devices raises) re-raises", False)
    except FakePortAudioError as e:
        test(f"{kind}: no default rate (query_devices raises) re-raises the open error, one attempt",
             e is fake.raised[0] and len(fake.attempts) == 1)

    fake = FakeSD(refuse_rates={44100}, default_rate=44100)
    try:
        opener(fake, None, 44100)
        test(f"{kind}: default == refused rate re-raises", False)
    except FakePortAudioError as e:
        test(f"{kind}: default rate == refused 44100 re-raises without a retry",
             e is fake.raised[0] and len(fake.attempts) == 1)


# ============================================
print("\n--- 5. TunerEngine on a 16 kHz device (CoreAudio Bluetooth path) ---")
fake = FakeSD(refuse_rates={44100}, default_rate=16000)
te.sd = fake
eng = te.TunerEngine()
ok, err = eng.start()
test(f"start() returns (True, None) (got {ok}, {err})", ok and err is None)
test(f"engine.sample_rate == 16000 (got {eng.sample_rate})", eng.sample_rate == 16000)
size = len(eng._ring_buffer.buffer)
test(f"ring buffer = max(16000*{te.BUFFER_SECONDS}, FFT_SIZE) = FFT_SIZE {te.FFT_SIZE} (got {size})",
     size == max(int(16000 * te.BUFFER_SECONDS), te.FFT_SIZE) == te.FFT_SIZE)
stream = fake.constructed[-1]
test("stream opened at 16000, blocksize 1024, 1 channel, started",
     stream.samplerate == 16000 and stream.kwargs.get("blocksize") == 1024
     and stream.kwargs.get("channels") == 1 and stream.started)
n_blocks = 0
while n_blocks * 1024 < te.FFT_SIZE:
    t = (np.arange(1024) + n_blocks * 1024) / 16000.0
    push(stream, 0.5 * np.sin(2 * np.pi * 440.0 * t))
    n_blocks += 1
r = eng.analyze()
test(f"{n_blocks} blocks fill one FFT frame; analyze() lights A only "
     f"(mag {r.magnitudes[9]:.3f}, active {[i for i in range(12) if r.active[i]]})",
     r.active[9] and r.magnitudes[9] > 0.9 and sum(r.active) == 1)
test(f"A within 1 c at 16 kHz, bins {16000 / te.FFT_SIZE:.3f} Hz (cents_errors[9] = {r.cents_errors[9]:+.4f})",
     abs(r.cents_errors[9]) < 1.0)
eng.stop()


# ============================================
print("\n--- 6. Saved device that won't open ---")
fake = FakeSD(refuse_devices={7})
te.sd = fake
LOG.records.clear()
eng = te.TunerEngine()
ok, err = eng.start(device=7)
w = LOG.warnings("Input device")
test(f"device 7 refused, default accepted: (True, None) (got {ok}, {err})", ok and err is None)
test(f"_last_device is None after the fallback (got {eng._last_device!r})", eng._last_device is None)
test(f"WARNING mentions the device ({w[0] if w else 'none'})", len(w) == 1 and "7" in w[0])
test("the working stream is on the default device", fake.constructed[-1].device is None)
eng.stop()
fake = FakeSD(refuse_devices={7, None})
te.sd = fake
eng = te.TunerEngine()
ok, err = eng.start(device=7)
test(f"both refused: (False, message) and not running (got {ok}, {err!r})",
     ok is False and isinstance(err, str) and err and not eng.is_running)


# ============================================
print("\n--- 7. Stale-stream restart ---")
fake = FakeSD()
te.sd = fake
eng = te.TunerEngine()
eng.start()
first = fake.constructed[-1]
push(first, 0.5 * np.sin(2 * np.pi * 440.0 * np.arange(1024) / 44100.0))
eng.analyze()
n0 = len(fake.constructed)
for _ in range(te.STALE_RESTART_THRESHOLD + 1):
    eng.analyze()
test(f"{te.STALE_RESTART_THRESHOLD + 1} stale reads construct a new InputStream "
     f"({n0} -> {len(fake.constructed)})", len(fake.constructed) == n0 + 1)
test("old stream stopped and closed, new one started",
     first.stopped and first.closed and fake.constructed[-1].started)
test(f"last_error None and still running (got {eng.last_error!r})",
     eng.last_error is None and eng.is_running)
push(fake.constructed[-1], np.full(1024, 0.1))
eng.analyze()
fake.refuse_all = True
for _ in range(te.STALE_RESTART_THRESHOLD + 1):
    eng.analyze()
test(f"restart refused: last_error begins 'Audio stream lost' ({eng.last_error!r})",
     isinstance(eng.last_error, str) and eng.last_error.startswith("Audio stream lost"))
test("restart refused: is_running False", not eng.is_running)
# 2026-12-28: the one retry went to the same dead device; start() has always
# fallen back to the default.
fake = FakeSD()
te.sd = fake
eng = te.TunerEngine()
eng.start(device=7)
push(fake.constructed[-1], np.full(1024, 0.1))
eng.analyze()
fake.refuse_devices = {7}                 # unplugged while running
for _ in range(te.STALE_RESTART_THRESHOLD + 1):
    eng.analyze()
test(f"the microphone in use goes away: carries on with the system default (last_error {eng.last_error!r})",
     eng.is_running and eng.last_error is None and fake.constructed[-1].device is None)
eng.stop()


# ============================================
print("\n--- 8. silent_seconds ---")
fake = FakeSD()
te.sd = fake
eng = te.TunerEngine()
eng.start()
s0 = eng.silent_seconds()
test(f"after start silent_seconds() is near 0 ({s0:.4f} s)", 0.0 <= s0 < 0.02)
push(fake.constructed[-1], np.zeros(1024))
time.sleep(0.05)
s1 = eng.silent_seconds()
test(f"exact zeros don't reset it: > 0.04 s after a 0.05 s sleep ({s1:.4f} s)", s1 > 0.04)
push(fake.constructed[-1], np.full(1024, 1e-4))
s2 = eng.silent_seconds()
test(f"a non-zero block resets it to near 0 ({s2:.4f} s)", s2 < 0.01)
eng.stop()
test(f"after stop() it is 0.0 (got {eng.silent_seconds()})", eng.silent_seconds() == 0.0)


# ============================================
# 2026-11-28, Matt on the laptop's built-in microphone: "seems like the
# visualizer only responds for a second or two of a held note". That
# microphone's driver removes steady sound (noise suppression) and leaves
# digital near-silence between sounds: measured in 93 ms blocks, 121 of the 170
# blocks without a sound peaked at 4 steps of 16-bit audio or less, 49 a little
# over (the gate closing), and 45 of the 215 had sound in them. A room never
# reads that low. The app cannot undo it; the MIC lamp says "filtered input".
print("\n--- 8b. a microphone its own driver is filtering ---")
import audio_utils as au_mod  # noqa: E402

LSB = 1.0 / 32768.0
BLK = 4096 / 44100.0
Det = getattr(au_mod, "GatedInputDetector", None)
test("audio_utils has a GatedInputDetector", Det is not None)
if Det is not None:
    floor = [1, 2, 3, 3, 4, 4, 3, 2]                      # the measured floor, in 16-bit steps

    def feed(det, peaks):
        for p in peaks:
            det.push(p, BLK)

    det = Det()
    feed(det, [floor[i % 8] * LSB for i in range(110)])   # 10 s of that floor, nothing heard yet
    test("a floor of digital near-silence alone is not reported: no sound has been heard", det.gated() is False)

    det = Det()
    feed(det, [0.005] * 6 + [6 * LSB, 6 * LSB, 11 * LSB, 5 * LSB])   # half a second of sound, the gate closing
    flipped_at = None
    for i in range(60):
        det.push(floor[i % 8] * LSB, BLK)
        if det.gated() and flipped_at is None:
            flipped_at = (i + 1) * BLK
    test(f"sound, then near-silence: reported once 2 s of it have passed (at {flipped_at and round(flipped_at, 2)} s)",
         flipped_at is not None and 2.0 <= flipped_at <= 2.2)

    det = Det()
    feed(det, ([0.004, 0.003] + [7 * LSB, 9 * LSB] + [floor[i] * LSB for i in range(5)]) * 24)
    test("the measured mix (sounds, the gate closing, the floor; 20 s) is reported", det.gated() is True)

    det = Det()
    feed(det, [0.05] * 6 + [0.0004, 0.0008, 0.0006, 0.0005] * 54)    # a room at about -66 dBFS between sounds
    test("a real room between sounds (peaks 0.0004-0.0008) is never reported", det.gated() is False)

    det = Det()
    feed(det, [0.05] * 6 + [0.002, 0.004, 0.003] * 72)
    test("a noisy room (every block over the sound level) is never reported", det.gated() is False)

    det = Det()
    feed(det, [0.005] * 6 + [0.0] * 30)
    test("exact zeros after a sound count as that floor too", det.gated() is True)
    feed(det, [0.05] * int(31.0 / BLK))
    test("31 s of continuous sound later it is no longer reported (the window is 30 s)", det.gated() is False)
    feed(det, [2 * LSB] * 30)
    test("... and it is reported again when the floor comes back", det.gated() is True)
    det.reset()
    test("reset() forgets it (a new stream)", det.gated() is False)

rng = np.random.default_rng(7)


def tone_block(n):
    return 0.3 * np.sin(2 * np.pi * 440.0 * np.arange(n) / 44100.0)


def gated_block(n):
    """What the measured microphone delivers between sounds: -1, 0 or +1 step."""
    return rng.integers(-1, 2, n) * LSB


def room_block(n):
    """A real microphone in a quiet room: noise at about -74 dBFS rms."""
    return rng.normal(0.0, 0.0002, n)


def tuner_filtered(between, seconds=3.0):
    fake_sd = FakeSD()
    te.sd = fake_sd
    eng_ = te.TunerEngine()
    eng_.start()
    st = fake_sd.constructed[-1]
    for _ in range(22):                                   # half a second of a note
        push(st, tone_block(1024))
    for _ in range(int(seconds * 44100 / 1024)):
        push(st, between(1024))
    got = getattr(eng_, "input_filtered", lambda: None)()
    eng_.stop()
    return got, getattr(eng_, "input_filtered", lambda: None)()


got, after_stop = tuner_filtered(gated_block)
test(f"tuner engine: a note, then 3 s of the gated floor: input_filtered() is True (got {got})", got is True)
test(f"tuner engine: not after stop() (got {after_stop})", after_stop is False)
got, _ = tuner_filtered(room_block)
test(f"tuner engine: a note, then 3 s of a quiet room's noise: False (got {got})", got is False)
got, _ = tuner_filtered(gated_block, seconds=1.0)
test(f"tuner engine: only 1 s of the floor so far: False (got {got})", got is False)

import exerciser.engine as ex_mod  # noqa: E402


def drone_filtered(between):
    e_ = ex_mod.AudioEngine()
    e_._start_input_stream = lambda: None
    e_._start_output_stream = lambda: None
    e_._input_stream = object()                           # "open": the callback is what is under test
    for _ in range(6):
        e_._push_input(tone_block(4096))
    for _ in range(33):                                   # 3 s
        e_._push_input(between(4096))
    got_ = getattr(e_, "input_filtered", lambda: None)()
    e_._input_stream = None
    return got_, getattr(e_, "input_filtered", lambda: None)()


got, closed = drone_filtered(gated_block)
test(f"drone engine: a note, then 3 s of the gated floor: input_filtered() is True (got {got})", got is True)
test(f"drone engine: not with the microphone closed (got {closed})", closed is False)
got, _ = drone_filtered(room_block)
test(f"drone engine: a note, then 3 s of a quiet room's noise: False (got {got})", got is False)


# ============================================
# sounddevice starts PortAudio when it is imported. On a machine whose sound
# system will not start, that import raises sounddevice.PortAudioError, which
# is neither an ImportError nor an OSError; it went through every module that
# imports an engine and ended the app at launch (SSC's Linux CI runner,
# 2026-11-12; here 2026-11-25). A child interpreter with a sounddevice that
# raises at import: every module imports, with no audio and the reason kept.
print("\n--- 9. the audio library fails to start ---")
import subprocess  # noqa: E402

_child = r'''
import importlib.abc, importlib.machinery, sys
sys.path.insert(0, %r)

class Boom(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, name, path, target=None):
        if name == "sounddevice":
            return importlib.machinery.ModuleSpec(name, self)
    def create_module(self, spec):
        return None
    def exec_module(self, module):
        class PortAudioError(Exception):
            pass
        raise PortAudioError("Error initializing PortAudio: Unanticipated host error")

sys.meta_path.insert(0, Boom())
for name in ("tuner.engine", "exerciser.engine", "audio_latency"):
    try:
        m = __import__(name, fromlist=["x"])
        print(name, "imported", m.sd is None)
    except BaseException as e:
        print(name, "RAISED", type(e).__name__)
import audio_utils, tuner.engine, audio_latency
print("available", tuner.engine.AUDIO_AVAILABLE)
print("reason", getattr(audio_utils, "sounddevice_error", lambda: None)())
print("latency", audio_latency.measure().message)
''' % os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_p = subprocess.run([sys.executable, "-c", _child], capture_output=True, text=True)
_out = _p.stdout.splitlines()
for _name in ("tuner.engine", "exerciser.engine", "audio_latency"):
    test(f"{_name} imports with no audio when PortAudio will not start "
         f"({next((ln for ln in _out if ln.startswith(_name)), _p.stderr.strip()[-100:])})",
         f"{_name} imported True" in _out)
test("AUDIO_AVAILABLE is False", "available False" in _out)
_reason = next((ln for ln in _out if ln.startswith("reason ")), "")
test(f"the reason is kept for the log and the user ({_reason})", "Error initializing PortAudio" in _reason)
_lat = next((ln for ln in _out if ln.startswith("latency ")), "")
test(f"the latency test says why it cannot run ({_lat})", "Error initializing PortAudio" in _lat)


# ============================================
# A reference pitch that is not a number (a hand-edited settings file) went
# into a tk.DoubleVar, whose get() raises TclError, not ValueError.
print("\n--- 10. pitch_or_default ---")
import audio_utils as _au  # noqa: E402

_pod = getattr(_au, "pitch_or_default", lambda v, default=440.0: v)
test("pitch_or_default: numbers pass through as floats",
     _pod(442) == 442.0 and _pod("441.5") == 441.5 and isinstance(_pod(442), float))
test("pitch_or_default: 'abc', None, a list, nan and inf give 440.0",
     all(_pod(v) == 440.0 for v in ("abc", None, [1], float("nan"), float("inf"))))


# ============================================
print(f"\n{'=' * 50}")
print(f"Results: {passed} passed, {failed} failed out of {passed + failed}")
if failed:
    print("FAILURES")
    sys.exit(1)
print("ALL TESTS PASSED")
