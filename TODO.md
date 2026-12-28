# JustATuner TODO

Outstanding work, roughly prioritized. v1.0.0 shipped 2026-06-04.

## Near-term

### v1.1.0 — shipped 2026-06-06

Four things shipped together in **v1.1.0** (binaries on the [release page](https://github.com/stohrermusic/justatuner/releases/tag/v1.1.0)):

1. **macOS microphone fix** — v1.0.0's `.app` shipped without `NSMicrophoneUsageDescription`, so macOS silently denied mic access (tuner wheels never move, drone analyzer gets no input). The SSC extraction had dropped SSC's `_patch_macos_plist()` step; `build.py` now restores it and CI asserts the key via `plutil -extract`.
2. **GPU strobe renderer** — *the big one.* v1.0.0 shipped CPU-only: the extraction brought `tuner/view.py`'s GPU integration but not the Rust crate or build wiring, so **every user except the dev** (who had a stray local `tuner_render` install) got the canvas fallback. Now `tuner_renderer/` is copied from SSC, maturin-built in CI on all three platforms, and bundled via `build.py`'s `--hidden-import` capability check. Verified locally: the crate builds clean (release wheel produced in 71s).
3. **Drone sample persistence** — `exerciser_settings["last_sample_path"]` remembers the last loaded/recorded sample and reloads it on launch (falls back to the rich synth if the file is gone). Recordings auto-save to `<config dir>/recordings/last_recording.wav`; new **Drone > Sample > Save Sample As...** exports a loaded or recorded sample to a WAV.
4. **CI `softprops/action-gh-release` v1 → v2** — Node 20 removal (Sept 2026).

✅ Released: `APP_VERSION` 1.1.0, release notes written, merged `beta` → `main`, all three platform binaries attached. CI caught (and we fixed) a Linux-only `libx11-dev` link gap on the first `beta` push, before the release.

### v1.1.1 — shipped 2026-06-10

More extraction-gap fixes + polish, headlined by the macOS launch-crash fix. **Shipped without a launch test on real Apple Silicon** — no Mac hardware available; the fix removes the crashing code path entirely (canvas-only on macOS), but the first mac user report is the real confirmation. If a mac user still reports a launch crash, get the OS crash report (Console.app → Crash Reports) — app.log won't capture native crashes.

- **macOS: GPU renderer crashed the app at launch** — *ship this asap.* Tk Aqua's `winfo_id()` returns an internal `MacDrawable` pointer, not an NSView; `tuner_renderer` handed it to wgpu's Metal backend, which segfaults in `objc_msgSend` during surface creation — a native crash the Python fallback can't catch. v1.1.0 was the first release to bundle the renderer on macOS *and* the tuner tab is the default tab, so the v1.1.0 mac zip most likely crashes on launch (the release notes told v1.0.0 mac users to upgrade into it, for the mic fix). Fixed three ways: `tuner/view.py` never imports `tuner_render` on darwin, `build.py` never bundles it on darwin, CI no longer Rust-builds on the macOS runner. Macs are canvas-only by design now (docs updated). SSC ships the same renderer — **check whether SSC's macOS build has the same crash** (handoff prompt was written for an SSC-repo Claude session, 2026-06-10).
- **macOS: Cmd-Q never saved settings** — Cmd-Q / app-menu Quit fire `::tk::mac::Quit`, which exits without running the `WM_DELETE_WINDOW` handler, so `_on_close` (and settings save) never ran on the standard mac quit path. Fixed: `main.py` routes `::tk::mac::Quit` through `_on_close` on darwin.
- **Exerciser engine: guarded stream stop()** — `AudioEngine.stop()` now swallows PortAudioError from `stop()`/`close()` (device vanished mid-session, e.g. Bluetooth disconnect) so tab switches and app close still complete. Mirrors `TunerEngine.stop()`.
- **Tuner Settings menu** — `_tuner_open_settings` (stripe/faceplate color, brightness, octave boost, input-device picker, on-screen FPS toggle) existed but nothing opened it; the extraction dropped SSC's `Tuner > Settings...` menu wiring. Now wired via `TunerView.populate_menu()`.
- **Error logging** — rotating `app.log` + `sys.excepthook` + Tk `report_callback_exception` + Help > Open Log File. Another SSC-parity gap: the app ships `--windowed`, so prints went nowhere and Tk swallowed callback exceptions, leaving user crashes untraceable. (Catches Python errors, not native wgpu/Metal crashes — those need the OS crash report.)
- **Drone sample: cubic interpolation** — Catmull-Rom 4-tap replaces linear in `_render_sample_voices` for cleaner pitch-shifting. Increment 1 of the sample-quality work (see "Sample pitch-shifting quality" under Stretches).

Known macOS polish, not release-blocking: hardcoded 44.1 kHz streams (CoreAudio usually resamples, but a Bluetooth mic can refuse — retry with the device's `default_samplerate` would be cheap insurance), and the maximize fallback sizes the window to the full screen so the bottom edge can sit behind the Dock.

### v1.1.2 — shipped 2026-07-01

The mac user reports on v1.1.1 came in: **launch was fine** (the canvas-only fix held) but **the mic permission dialog never appeared** — macOS silently denied mic access, wheels never moved. The v1.1.0 plist fix turned out to be necessary but not sufficient:

- **Root cause 1: broken signature seal.** PyInstaller ad-hoc signs the `.app` during build, and Info.plist is sealed into that signature; `_patch_macos_plist()` edited the plist *after* signing with no re-sign, and TCC refuses to prompt for an app whose signature doesn't validate. Confirmed from Windows without Mac hardware by parsing the shipped executable's Mach-O CodeDirectory: the sealed Info.plist hash (special slot −1) didn't match the shipped plist. `build.py` now runs `_resign_macos_app()` (`codesign --force --deep --sign -` + `--verify --strict`) after the patch.
- **Root cause 2: `zip -r` flattened bundle symlinks.** CI's zip step followed the Frameworks↔Resources symlinks and stored 485 duplicate files, breaking the signature's resource seal a second, independent way. Now packaged with `ditto -c -k --keepParent`; the macOS download dropped 70 MB → 21 MB.
- **CI guards**: `codesign --verify --deep --strict` on the built `.app` *and* on an unzipped copy of the final artifact, so neither regression can ship silently again.
- README gained an upgrade note + `tccutil reset Microphone com.stohrer.justatuner` for users whose Macs cached the old denial; ad-hoc signing means a fresh permission prompt per release (normal).
- Windows/Linux unchanged — macOS-only fix release.

**SSC has the same latent bug** (plist patch after signing, no re-sign) — handoff prompt for an SSC-repo Claude session written 2026-07-02; affects Apple Silicon SSC builds (Intel builds were unsigned, where TCC still prompts, which is why it worked historically). Camera key (`NSCameraUsageDescription`) affected too.

✅ Released: `APP_VERSION` 1.1.2, notes written, merged `beta` → `main`, all three binaries attached. Still unconfirmed on real hardware: a mac user clicking Allow — the artifact's seal is verified byte-for-byte, but the prompt appearing is the final proof.

### v1.1.3 — shipped 2026-09-22 (Apple Silicon test still pending)

Audio-input robustness pass, prompted by "did we miss any of the SSC mac audio fixes?" (answer: no — the three SSC mac commits were all ported both ways already; the shared `tuner_engine.py`/`audio_utils.py` were byte-identical). What remained were latent issues in the shared audio code that only a Mac would surface, plus one real extraction bug:

- **Sample-rate negotiation** — both engines demanded 44.1 kHz. Windows/PulseAudio resample; CoreAudio refuses ("Invalid sample rate", PaErrorCode -9997) for Bluetooth HFP mics (16/24 kHz) and interfaces pinned to 48 kHz. New `audio_utils.open_input_stream()/open_output_stream()` retry at the device's `default_samplerate`; `TunerEngine.sample_rate` and `AudioEngine.in_sr`/`sr` carry the live rates through all the frequency math. Tuner ring buffer is sized `max(rate*0.2s, FFT_SIZE)` so 16 kHz still fills one FFT frame.
- **Tuner > Settings… was broken in every release** — `tuner/view.py` lazily imports `config.get_input_devices` *and* `ui_dialogs.add_tooltip`, neither of which the SSC extraction brought over; the dialog raised ImportError (caught by the Tk exception hook → error dialog). `get_input_devices` added to `config.py` (minus SSC's "skip devices under 44.1 kHz" filter since we resample now); `ui_dialogs.py` ported with just the Tooltip part. Found the second one only because the smoke test finally opened the dialog — lazy imports hide from `import tuner.view`.
- **Device persisted by name** — new `audio_input_device_name` setting; `config.resolve_input_device()` matches by name at startup (prefix fallback for Windows' truncated names), migrates a legacy integer index, and falls back to system default when the device is absent. Both tabs now honor the same saved device (the exerciser used to ignore it).
- **Tuner: chosen device that fails → system default** (`TunerEngine.start` retries with `device=None`, logs a warning).
- **Exerciser: input health check + auto-reopen** — `_check_input_health()` on the `get_pitch()` timer: reopens when the callback has been silent >1.5 s or never opened, paced at 3 s. `engine.input_error` feeds a new **MIC** status line in the drone tab ("Listening (44.1 kHz)" / "No input: …"). All audio failures now go to `app.log` instead of `print()`.
- **MIC lamp on both tabs** (`status_lamp.StatusLamp`) — tuner: right of the VU meter (Matt: keep it beside the gauge, not under it, and keep the text terse); drone: status panel. Green good / amber + "low quality input" below 32 kHz / amber + "no signal" after 3 s of exact digital silence on a live stream (`engine.silent_seconds()`, both engines) / dark for no input. The silence state is the one that matters for the Mac test: a denied mic permission delivers zeros, not an error, so before this the wheels just sat still. Bluetooth mic input is a hands-free telephony channel (8/16/24 kHz, speech codec + DSP, 100–300 ms lag): pitch *range* is fine even at 16 kHz, signal quality and timing are not. The point of the rate fallback is not "tune with AirPods", it's "don't die when macOS makes AirPods the default input".
- **Help > Test Audio Latency…** — `audio_latency.py` loopback round trip (chirps out, cross-correlate mic, median of ≥2 agreeing readings). Exists because the driver's reported latency stops at the host API and can't see a Bluetooth link. Every stream open now also logs the driver's reported latency. Dev-machine caveat: the Intel Smart Sound mic array's echo cancellation eats the chirps (mic RMS drops 40× during playback), so the built-in mic here can't validate it — the Realtek Stereo Mix loopback (90 ms at 48 kHz, WDM-KS) and a synthetic mock did.

Verified on Windows: unit-level mock of the CoreAudio refusal (fallback to 16 kHz, A4 detected on the A wheel at 0.76 ¢), bogus-device fallback on both engines, stale-callback restart, legacy-index migration, both tabs running in Tk. **Mac test checklist for next week** (friend's Apple Silicon Mac, ideally with AirPods): (1) launch, mic prompt appears, wheels move on built-in mic, MIC lamp green (if the prompt is *denied*, the lamp should go amber "no signal" within ~3 s on both tabs); (2) pair AirPods, pick them in Tuner > Settings… → wheels still move, `app.log` shows the "refused 44100 Hz … opened at N Hz" line; (3) same on the drone tab — MIC line shows the rate; (4) disconnect AirPods mid-session → drone tab MIC line goes red then recovers on the built-in mic within ~5 s; tuner shows retry or recovers; (5) quit with Cmd-Q, relaunch → device choice remembered; (6) Help > Test Audio Latency… on the built-in mic + speakers (expect well under 100 ms) and again with AirPods as input and output (expect 150 ms+ and an amber "low quality input" MIC lamp on both tabs). Matt chose to ship v1.1.3 before that test rather than hold the Windows/Linux fixes; the Mac checklist still applies to the shipped build. **If everything passes, port to SSC**: `audio_utils.py` (drop-in, identical), `tuner_engine.py` (identical to `tuner/engine.py`), `config.get_input_devices` (SSC already has it; drop the <44100 filter and add `resolve_input_device`/`remember_input_device` + the `audio_input_device_name` default), `tuner_tab.py` device handling, and consider the same rate fallback in `toner_engine.py`.

### v1.2.0 — shipped 2026-12-28 (Matt's own test and the Apple Silicon test still pending)

Ported SSC's tuner fixes and synthetic Mac testing, then went well past them. Matt chose to release first and test the download himself later:

- **Tuner accuracy**: Hann closed-form peak estimator (two-neighbour form; in-tune A1–A6 were up to 15.3 c off, now 0.13 c pure / 0.72 c with a second harmonic at A1); numpy and sounddevice imported separately.
- **GPU strobe**: real adapter texture limits (the 2048 px cap panicked `Surface::configure` on scaled displays), Mailbox presentation (0.16 ms/frame, was 16.67 with Fifo), panic-safe fallback to the canvas (a pyo3 panic is a `BaseException`), software adapters take the canvas path.
- **Audio-error text survives canvas rebuilds**; Tuner Settings' device box no longer blank (collected `StringVar`); dialogs open over the app; colour swatches render on Aqua.
- **Drone**: Speakers / Headphones monitoring with room-listening drone cancellation and a per-session room table; eleven just-ratio voicings; click-free chord changes; **chord progressions** (editor, presets, notation, bars / seconds / manual key, pre-calibration); float and int32 WAVs read correctly; seamless sample loops; A1 samples; rounded saves; a settings file with bad bytes no longer blocks launch.
- **Testing**: twelve suites (~440 checks) in `tools/`, `--selftest`, `--tour all`, CI with lint + three-platform tests + frozen-build probes + Windows installer round trip + Mac light/dark screenshot tours; `tools/measure_bleed.py` for the real-room measurement.
- **Done 2026-10-08**: version bumped to 1.2.0 (`config.py`, `installer.iss`), `release_notes_v1.2.0.md` drafted, CLAUDE.md split into four companions.
- **2026-11-25, SSC's November tuner fixes, measured before porting**: the strobe drifts right for a sharp note in all twelve windows on both renderers (the GPU's bottom row and the canvas's top row ran backwards; SSC's fix as written leaves the canvas backwards everywhere); the app starts when PortAudio will not; a microphone plugged in late is found (Tuner Settings on open, the drone tab's Refresh Devices); a non-numeric reference pitch is 440, not a silent 420; the Linux build is pinned to Ubuntu 24.04. 489 checks. **Owed to SSC** (read-only from here): its canvas renderer needs the same clockwise turn (every Mac on 3.0 drifts left for sharp in every window), and `hann_peak_freq` still has the one-neighbour form.
- **2026-11-25, from Matt's first drive of the above** ("the strobe wheels discs do not seem solid and individual rings are moving in different directions"; "why is it slow?"): the frame loop is paced on a clock with a 1 ms Windows timer tick (the 60 setting gave 32 fps; now 60), and a ring follows its own pitch only for a real partial of its own (room noise was steering the inner rings). 501 checks. **Open**: the canvas renderer (every Mac) draws 5–9 fps maximised on a 3840×2400 screen; not looked into. **Owed to SSC**: both of these as well.
- **2026-11-25, window sizes** (Matt: "when run in a smaller window, controls get cut off"): the tuner bar fits from about 890 px (equal sides, the middle takes its own width); the drone tab's scope is the part that shrinks (240–380 px), so its bottom rows are whole on a 1920×1080 laptop at 150 % and on 1366×768; the window's minimum is measured from the tabs (937×599 here). Thirteen suites, 514 checks. **Open**: the PROG line is a fixed 34 characters and its idle text needs 37, at every window size; the next `mac-tour` pictures are the check on Aqua.
- **2026-11-25, back from the SSC session and the first CI run**: `hann_peak_freq` is the one-neighbour form again, the same as SSC's (the two-neighbour form was no better over a whole bin; Matt: "Yes, match SSC"). CI on 88cb9b0 failed on Linux (no sound server on the runner) and macOS (two test assumptions); fixed in the tests, the runner now counts self-skipped suites, and the synthetic source needs no sound library. **Open**: the bare pacing check failed here 3 runs of 3 one afternoon with a hidden window; it now uses a visible one and has not been re-run on this PC.
- **2026-11-25, CI green on 223c035**: lint, tests on all three platforms with no suite skipping itself (the Linux job now starts a sound server), and all three builds: Linux built on Ubuntu 24.04.5 with glibc 2.39 and its frozen `--selftest` OK; the Mac tour ran light and dark with nothing cut off at 984×649. **Open, from the Mac pictures**: the drone tab's unselected buttons are white with pale text on Aqua.
- **2026-11-25, tests off the screen**: on Windows `tools/run_tests.py` runs the suites on a private desktop (`tools/hidden_desktop.py`, from SSC), so nothing shows or takes the focus while the PC is in use; `--visible` keeps them in view. Fourteen suites, 527 checks, all passing there; the bare pacing check left open above passed 3 runs of 3. The runner now repeats any "SKIP" line of a passing suite. **Open**: the GPU stripe-direction check cannot grab the screen from there and needs a `--visible` run. CI on 38d3512: the new gate passed on the Windows runner; the Mac test job failed on the bare pacing check (47.2 fps, same code and runner image as two passing runs), so the builds were skipped. That check is now printed, not judged, on macOS (see the traps); pushed as 308c4b6, where CI was green on every job (tests on all three platforms, fourteen suites, none skipped; all three builds).
- **2026-11-26, the Mac's numbers shown**: the pacing check printed its number on the Mac runner and nobody could read it, because the runner shows one line for a passing suite. `tools/run_tests.py` now repeats a passing suite's "INFO" lines after its totals. 528 checks. CI on 5b49233, green on every job, is the first record of the Mac runner: bare loop a median 64.1 fps with timers 9.2 ms late at the median (0.0–0.1 ms on the Windows and Linux runners), canvas tab 36.8 fps with Tk busy 7.1 ms. A shared virtual machine; a real Mac's timers are unmeasured. **Seen in the same summary**: the Mac and Windows runners' screens are 1024×768, so `test_layout` leaves out both laptop sizes there, and the Linux runner (1280×1024) leaves out 1366×669; those sizes are fully checked only on this PC.
- **2026-11-28, Matt's drive of the installed build before the 1.2.0 cut** ("I cant get any soud to come out on the drone"; "maybe there needs to be an output device selector same as input device"): the drone played into the system default, most likely his USB microphone's own headphone jack, and the output was never reopened after that device left. Built: **Exerciser Options > Output > Output Device** (saved by name), a line under the DRONE status naming the device in use or saying why there is no sound, and a health check that reopens a dead output. 563 checks. **Not yet driven by Matt**; not proved on real hardware: that pulling the device stops the callback and so triggers the reopen. The tuner tab has no reference tone in this app, so it has no output picker. The release is held until he has driven this.
- **2026-11-28, the held note** (Matt: "seems like the visualizer only responds for a second or two of a held note"): the laptop's built-in microphone, whose driver's noise suppression removes steady sound (floor −96.7 dBFS, mostly exact zeros). Not the app, and not new: 1.1.3 does the same on that microphone. The MIC lamp now turns amber with "filtered input" on both tabs, and the user guide says how to switch the processing off. 586 checks. **Not yet driven by Matt.** **Open**: opening the microphone unprocessed on Windows (the setting exists under the sound library, untried); the same warning is owed to SSC.
- **2026-12-28, audit**: the whole program driven by hand and by probes, 14 findings fixed; each is a trap of that date in CLAUDE.md with its gate.
- **2026-12-28, the Mac's buttons**: the drone tab's own-coloured buttons are labels on macOS (`ui_dialogs.color_button`), which closes the pale-text item above. 674 checks.
- **Still to do after the release**: Matt drives it (headphones; Scarlett 2i2 with speakers; laptop speakers + USB mic, running `measure_bleed.py` on each); the Apple Silicon test from v1.1.3 is still outstanding; `release_notes_v1.2.0.md` (cut down to the short user-side form on 2026-11-25, from an 11.7 K catalog; see Versioning in CLAUDE.md) and the user guide reviewed in Matt's voice. **No longer owed to SSC** (corrected 2026-11-25): the two "owed" notes above were settled the same day; SSC's `beta` has the clockwise canvas, the frame pacing and the ring rule, and both apps keep the one-neighbour estimator. **Roadmap**: MIDI entry for progressions (needs a MIDI library proven in CI first); click track.

## Iterative (Garden is marked beta for a reason)

### Garden visualizer tuning

The `GARDEN_*` class attributes just above `_draw_garden` in `exerciser/view.py` are the obvious knobs:

- `GARDEN_PLANT_BASE_SPEED` (0.45) — pixels/frame for a fresh main stem
- `GARDEN_PLANT_BASE_LIFE` (400) — frames a main stem lives
- `GARDEN_DEPTH_DECAY_SPEED / WIDTH / LIFE` — vigor inheritance per generation
- `GARDEN_BRANCH_FAN` (28°) — angle children spawn at relative to parent
- `GARDEN_HUE_PER_FRAME` (0.00045) — color cycle speed
- `GARDEN_LEAF_INTERVAL` (22) — average frames between leaf drops
- `GARDEN_FIREFLY_CAP / BASE_RATE / LIFE` — firefly population behavior

Tweak these based on what feels right in real playing sessions, not from synthetic tests.

### Garden visualizer feature stretches

Open ideas from `memory/garden_visualizer.md`:

- **Sample-based plant texture** — when a WAV sample drone is loaded, derive the rib's FFT shape from the sample itself instead of mic input, so the visible plant matches the drone's character
- **Day/night cycle** — slow ambient brightness shift over ~10 minutes (inherited vision from the JustATone Rust pivot)
- **Vibrato-driven branch curvature** — a vibrato-y note would make the branch wiggle as it grows
- **Garden archive pane** — small thumbnail strip of past plants that scrolled off-screen, so the treadmill doesn't discard them entirely

## Stretches

### Port the GPU tuner renderer from SSC — ✅ done on beta (v1.1.0)

`tuner_renderer/` copied from SSC (8 source files), Rust toolchain + maturin build added to all three CI runners, bundled via `build.py`'s `--hidden-import tuner_render` capability check, with the canvas fallback in `tuner/view.py` intact. Crate verified to build locally. See the v1.1.0 item at the top.

### Sample pitch-shifting quality — octave mipmaps (researched 2026-06-09, deferred)

**Problem.** `_render_sample_voices` resamples each drone voice by advancing a float playhead at `rate = (target_freq / sample_freq) * (sample_sr / output_sr)`. Beyond ~an octave from the source pitch this degrades two ways: (1) **aliasing** on upward shifts — the interpolator is a weak anti-alias filter, so partials above the new Nyquist fold back; (2) the natural **formant / "chipmunk" shift**. The use case that makes this matter: users loading **arbitrary existing WAV files** and droning them at **any octave** (not just tones recorded near the drone pitch).

**Already done (v1.1.x, `beta` — commit `095afc0`).** Swapped 2-tap linear interpolation for 4-tap **Catmull-Rom cubic** in `_render_sample_voices`. Removes interpolation grit everywhere; cleanly handles down-shifts and modest shifts. Does *not* anti-alias large upward shifts — cubic is a better interpolator, not an anti-alias filter.

**Approaches weighed and rejected:**
- **Phase vocoder** — the reflexive answer, but wrong here. It decouples pitch from *duration*, which is irrelevant for a looping drone. A vanilla PV still chipmunks (formants move with pitch); formant-preserving PV is the hard part — real-time multi-voice FFT, phase coherence, transient/loop handling. Multi-day, artifact-prone. No.
- **Additive / harmonic resynthesis** — would reuse the `rich`-synth oscillator bank, gives exact pitch with zero aliasing and optional formant hold. BUT it assumes a clean *harmonic* tone; it would wreck arbitrary/noisy/inharmonic WAVs (pads, voices, field recordings) by collapsing them to a buzzy harmonic series. Wrong for the "any WAV" use case. No.
- **Formant preservation in general** — *not wanted.* Deliberately pitching a sample and hearing its timbre move is normal, expected sampler behavior — part of the fun. The actual defect is digital aliasing, not the formant shift.

**Chosen direction (if revisited): octave mipmaps** — the standard hardware-sampler technique. Anti-aliased resampling that preserves the sample's real character (no synthesis). **Moderate, low-risk** — the heavy work is offline at load, so the audio callback stays cheap.

1. **Build the pyramid (offline, in `_install_sample`):** ~3–4 levels, each = previous level low-passed then downsampled 2×. Lowpass = windowed-sinc FIR via `np.convolve` (no scipy needed). Two subtleties: filter **circularly** so the seamless loop survives each level, and carry the existing loop crossfade down each level. Memory ≈ 2× the sample (levels halve).
2. **Pick the level per voice (real-time, in `_render_sample_voices`):** `level = clamp(floor(log2(rate)), 0, maxlevel)`. Upshifts read an already-band-limited copy; downshifts use level 0. ~3 lines.
3. **Refactor the playhead — the key trick:** store each voice's playhead as a **normalized phase in [0, 1)** (fraction of the loop), not an absolute sample index. Then advance-per-output-sample = `rate / N_original` (**level-independent**), and read index at level L = `phase × len(level_L)`. That makes switching levels mid-note seamless. ~20–30 line rewrite of the render loop.

**Risks (all manageable):** lowpass quality (too weak → no benefit; too strong → dull samples); keeping the loop seamless at every level (circular filtering + the existing crossfade); clean transitions when a voice crosses a level boundary (the normalized phase handles it; an inter-level crossfade — "trilinear" style — is available if ever needed, but a drone won't need it).

**Verify when built:** before/after **spectral check** on an up-shifted render (high-frequency energy above the fundamental's harmonics should drop vs cubic-only) — not just "it runs"; plus seamless level transitions (no clicks as `rate` crosses a boundary) and no loop regressions (finite/bounded, still seamless).

**Do we need it?** Only matters for large *upward* shifts. Cubic already nails down-shifts and modest shifts. Worth building if users pitch arbitrary WAVs up a lot (the stated use case); skippable if they mostly stay near or below source pitch.

## Done in v1.0.0

- Stroboscopic Tuner + Just Intonation Drone in one Tk window, mic-handoff on tab change
- Six visualizer modes: Lissajous, Waveform, Spectrum, Waterfall, Warp, Garden (beta)
- WAV-sample drone (load file or record from mic) with trim + crossfade for clean looping
- Garden with branching plants, leaves, species-styled flowers, fireflies
- Warm five-layer motor pilot, responsive tuner control bar
- Cross-platform builds (Win installer, macOS .app, Linux binary)
- CLAUDE.md + memory files in `~/.claude/projects/C--code-justatuner/memory/`
