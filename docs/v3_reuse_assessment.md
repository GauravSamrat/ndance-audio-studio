# V3 inspection and reuse assessment (read-only)

This document records what was inspected in the existing V2/V3 codebase while
building Milestone 1 of V4. **No V3 file was modified, copied or executed.**
V3 was opened only to understand its components, interfaces and dependencies so
that a later, explicitly approved milestone can decide what is worth adapting.

- Inspected path: `C:\abundance india\abundance_sound_studio_v2\abundance_sound_studio\v3`
- Inspected files: `app/project.py`, `app/timeline.py`, `app/mixer.py`,
  `app/renderer.py`, `app/engine.py`, `requirements.txt`, `README.md`, plus the
  test file names/count summary.
- Nothing under the V2 directory (including the nested `v3/` folder) was
  written to. A before/after SHA-256 manifest covering all V2 tree files was
  compared after Milestone 1; it matched exactly.

## 1. What V3 contains

V3 is a GUI-independent playback engine and offline multitrack renderer:

| File | Role | Main dependencies |
| --- | --- | --- |
| `app/project.py` | Immutable `Project`, `Track` and `Clip` dataclasses; strict JSON project format with `format_version = 1`; atomic load/save; source-path resolution | standard library |
| `app/timeline.py` | Seconds/frame conversion, `ClipSpan`, clip placement resolution, and immutable add/update/move/remove operations on tracks and clips | standard library; imports `project.py` |
| `app/mixer.py` | Bounded streaming mixer producing float64 stereo blocks, clip readers, seeking, fades, pan/gain and SOXR resampling | `numpy`, `soundfile`, `soxr` |
| `app/renderer.py` | Two-pass offline WAV renderer (measure peak, then write with deterministic attenuation-only safety gain), atomic replace, render metrics and SHA-256 | `numpy`, `soundfile`, `mixer.py`, `project.py` |
| `app/engine.py` | Streaming single-file playback engine with explicit `miniaudio` primary backend and `sounddevice` + `soundfile` fallback; probe and backend availability helpers | `soundfile`, optional `miniaudio`, optional `sounddevice` |

V3 `requirements.txt` lists `miniaudio>=1.61`, `soundfile>=0.12`,
`numpy>=1.26`, `sounddevice>=0.4`, `soxr>=0.5` and `pytest>=8`. V3's README
describes both playback and offline mixing milestones; its own test suite was
not run during V4 Milestone 1.

### Interfaces inspected

- `project.py`: `Project(name, duration, sample_rate=44100, block_frames=1024,
  master_gain=1.0, tracks=())`, `Track(id, name, mute, clips)`,
  `Clip(id, source, timeline_start, source_in, source_out, gain, pan, mute,
  fade_in, fade_out)`, `load_project(path)`, `save_project(project, path)`,
  `resolve_source(source, base_dir)`. Validation rejects unknown keys, checks
  clip bounds/fades/pans and supports atomic saves. A clip's `source` is a
  filesystem path resolved against `base_dir`.
- `timeline.py`: `seconds_to_frames`, `frames_to_seconds`, `resolve_clip_span`,
  `add_track`, `update_track`, `remove_track`, `add_clip`, `update_clip`,
  `move_clip`, `remove_clip`. Operations return rebuilt immutable values.
- `mixer.py`: `Mixer(project, base_dir=..., block_frames=...)` context manager
  with `iter_blocks()` and mix statistics; `SourceInfo`, `MixStats`. It opens
  one reader per active clip, uses bounded blocks, and resamples with SOXR's
  streaming resampler. Only mono/stereo sources are accepted.
- `renderer.py`: `RenderSettings(sample_rate=44100, channels=2,
  subtype="PCM_16", peak_ceiling=0.98, block_frames=None)`;
  `render_project(project, output_path, *, base_dir, settings)` returning
  `RenderResult` (path, frames, rates, peaks/gains, SHA-256). Output is a
  44.1 kHz stereo PCM_16 WAV, written to a temporary file and atomically
  replaced; it is attenuation-only (no normalization boost or limiter).
- `engine.py`: `probe(path)`, `available_backends()`,
  `AudioEngine(backend="miniaudio" | "sounddevice")` with
  `play/pause/resume/stop/wait/close`, state, position, info and backend name.
  Playback is OS/audio-device dependent and optional backends are detected at
  runtime.

## 2. Reuse suitability by component

**Bottom line for Milestone 1: nothing from V3 was reused or copied.** V4
Milestone 1 is a new asset/licence/job/import foundation with a stdlib runtime;
V3 code solves a later playback/mixing problem under different assumptions.

| Component | Reuse verdict | Why | Work needed before reuse |
| --- | --- | --- | --- |
| `project.py` concepts and JSON validation style | **Adapt later (medium)** | Immutable dataclasses, strict versioned JSON and atomic saves align well with V4. But V3 `Clip.source` is a raw path and the project has no `asset_id`, library, provenance, licence or job relationship. V3 fixes 44.1 kHz and does not model manifest assets. | Add a V4 project format that references V4 `asset_id` values, resolves them through `AssetLibrary`, and snapshots or verifies the relevant manifest facts. Do not mutate the V3 file. |
| `timeline.py` operations and frame math | **Adapt later (medium-low)** | Pure, immutable timeline edits with no audio-device dependency and only standard-library imports. Tightly coupled to V3 `Project`/`Clip`. | Port after the V4 project model exists; keep the frame-rounding rules covered by tests if reused. |
| `mixer.py` streaming engine | **Hold; adapt later only if V4 keeps these dependencies (medium-high)** | Technically solid bounded streaming design and SOXR resampling, but depends on `numpy`, `soundfile` and `soxr`, resolves raw source paths, forces stereo and a fixed project sample rate, and has no notion of asset verification or licences. | Decide whether V4 rendering uses these dependencies. Replace path-based source resolution with verified library assets; preserve channel/sample-rate handling; re-run its tests and add V4 integration tests. |
| `renderer.py` two-pass renderer and metrics | **Hold; reuse logic later after `mixer.py` (medium)** | Two-pass peak measurement, attenuation-only safety, atomic replace and hash reporting are good, reusable ideas. It is tied to V3 mixer/project and writes only 44.1 kHz stereo PCM_16 WAV. | Adapt after the V4 project/mixer contract; decide output formats; avoid duplicating SHA-256 helpers (V4 `core.utils` already has one). |
| `engine.py` playback | **Optional much later (higher risk)** | Useful reference for a future preview/playback feature, but depends on OS audio devices and optional third-party playback packages; no UI or playback is in Milestone 1. | Keep isolated behind a V4 playback interface; test on the actual Windows audio device. Not needed for milestone approval. |
| V3 tests / README | **Reference only** | They document measured behaviour and edge cases for V3. They were not executed or copied for V4 Milestone 1. | If code is adapted later, port or re-run the relevant tests in V4 under the user's test policy. |

## 3. Architectural boundary kept in Milestone 1

- V4 `app/project/` contains only the asset manifest model, not a timeline
  project format.
- V4 `app/audio/` contains audio probing/verification only. There is no mixer,
  renderer, playback engine or DSP code in Milestone 1.
- No V3 imports, paths or environment variables are referenced by V4 code.
- V4's runtime remains standard-library-only; V3's heavier dependencies were
  not installed into V4 and are not in V4 `requirements.txt`.

## 4. Updated sequencing for Milestone 2 (proposal only)

Milestone 1 is approved. The Phase 0 model experiment is deferred. The next
planned milestone is Milestone 2, the standalone desktop Studio; its revised
architecture is in [`m2_architecture.md`](m2_architecture.md). No Milestone 2
code has been written. If that proposal is approved:

1. **Production contract first.** Define `production.json` v1 and the
   immutable Qt-free `Production` model with canonical integer 44,100 Hz audio
   frames for project duration, clip positions, source ranges and fades (UI
   seconds are derived display only), plus new-project-only templates. V3
   `project.py`/`timeline.py` remain concept references only: V4 uses
   `asset_id` + `asset_sha256` snapshots, track roles, dB gains/pans/solo and
   an explicit frame duration, none of which V3 models.
2. **Resolver and editor next (M2A).** Resolve references read-only against the
   existing M1 library, report missing/changed/unavailable assets, and build
   the PySide6 editor without touching original library assets.
3. **Audio in M2B after the model is stable.** Adapt the proven ideas of V3
   `mixer.py` (bounded float64 blocks, SOXR streaming, exact source-to-clip
   frame mapping) into new V4 `app/audio` code consuming an immutable
   `MixPlan`. V4 deliberately defines separate mono equal-power and stereo
   balance pan laws, dB track/clip/master gains and linear fades; V3's single
   linear balance/fixed master handling is not copied unchanged. Adapt the
   two-pass attenuation-only renderer concept with explicit PCM_16 checks and
   an honest 0.98 sample-peak ceiling. Never import from the V2/V3 tree.
4. **Playback last.** Use V3 `engine.py` as a reference for an optional
   miniaudio/sounddevice WAV playback backend behind a V4 interface. Missing
   playback backends never block offline export. Playback previews the bounded
   persistent cache WAV; deleting that cache never touches projects or library
   assets. V3 engine code is not copied.

This remains conservative: V3's raw source paths and licence-blind mixer are
not compatible with V4's verified asset library. Any adaptation in M2B happens
only after M2A review and the Windows Python 3.11 dependency compatibility
gate, in new V4 files with new V4 tests. V3 itself stays untouched.
