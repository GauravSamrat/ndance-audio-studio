# Milestone 2 architecture proposal (revised)

**Status:** revised architecture for approval. **Milestone 2 implementation has
not started.** No application code, schema, dependency or test file was changed
for this revision.

This document supersedes the earlier Milestone 2 proposals. It keeps the
approved direction (standalone, premium, low-spec Windows desktop Studio;
existing V4 contracts intact) and applies the five approval decisions:

1. integer audio frames at 44,100 Hz are the canonical timeline
   representation (seconds are UI display only);
2. licence enforcement with a non-overridable export hard block for
   `not_allowed`;
3. templates create new projects only (no existing-project Apply Template);
4. a baseline performance measurement plan for the target Windows laptop, with
   no untested performance guarantees;
5. a bounded persistent preview cache with stale-entry cleanup, corruption
   recovery, eviction and safe deletion that never touches projects or library
   assets.

It also retains the earlier clarifications: portability, exact mixing semantics,
preview lifecycle, licensing report, render safety, timeline determinism,
application reliability and the separation of Creative Direction from
generation.

## 1. Scope and fixed constraints

Milestone 2 turns V4 into a usable offline desktop audio Studio:

- a versioned `production.json` v1 project format with canonical integer
  44,100 Hz audio-frame timing, separate from `job.json`;
- a PySide6 Widgets desktop UI with a two-way model/UI binding;
- Cinematic, Nature, Documentary, Meditation and Podcast templates that create
  new projects only;
- Music, Narration, Ambience and SFX **Creative Direction** panels (saved
  instructions only, no generation);
- an asset library panel that reuses existing V4 `asset_id`s and the existing
  library/importer;
- a basic multitrack timeline, preview playback and offline WAV rendering;
- a persistent licence report, honest licence warnings and hard-block export
  enforcement for `not_allowed` assets.

Fixed boundaries:

- M1 asset manifest, job-pack, result-pack, library and import contracts stay
  intact; M1 CLI commands keep working.
- No AI model download, model runtime, notebook execution, paid API, cloud
  service, public server, tunnel or background platform service.
- No changes to V2 or V3. V3 is a read-only reference; any adapted idea lives
  in new V4 code with new V4 tests.
- No Phase 0 model experiment in Milestone 2. It remains separately gated.
- The Qt-free `app/studio` service layer is the future integration boundary for
  Abundance Movie Studio. Qt widgets are a replaceable presentation layer.

## 2. Revised architecture decisions

| # | Decision | Reason |
| --- | --- | --- |
| D1 | **PySide6 Widgets**, Qt Quick/QML/WebEngine/Electron excluded | Native Windows behaviour, custom-painted timeline, LGPL, no web runtime on a low-spec laptop. |
| D2 | **Keep M1 modules unchanged; add a layer above them** | `production`, `studio`, `playback` and `ui` are new packages; audio mixing and rendering extend `app/audio`. |
| D3 | **`production.json` references assets, never owns them** | Project files stay small and portable; audio stays in the existing V4 library; only `asset_id` + `asset_sha256` snapshot are stored. |
| D4 | **The immutable `Production` model is the single source of truth** | Widgets never write JSON directly. UI → validated command → model → widgets/JSON; JSON → validated model → widgets. |
| D5 | **Mix state and Creative Direction are separate** | Only mix/timing fields affect audio. Direction edits never invalidate preview, trigger render or imply generation. |
| D6 | **One renderer for preview and export** | Preview and final WAV come from the same immutable `MixPlan` and block mixer; tests compare the resulting WAV bytes. No second "preview mixer". |
| D7 | **Canonical integer audio frames at 44,100 Hz** | `production.json` stores integer frames for project duration, clip positions, source ranges and fades. UI derives seconds only for display; edits commit integer frames; there are no seconds timing fields and no rounding drift. Future video FPS/timebases are separate and out of M2 scope. |
| D8 | **Safety is attenuation-only and honest** | Two-pass peak measure, 0.98 sample-peak ceiling, explicit PCM_16 quantisation check, atomic replace. 0.98 is not a true-peak limiter. |
| D9 | **Licensing is reported and enforced, never inferred** | Library manifest facts are copied verbatim; `allowed` exports are subject to licence conditions; `conditional` and `unknown` require a warning and explicit acknowledgement; `not_allowed` hard-blocks export and acknowledgement never overrides it; nothing is silently rewritten. |
| D10 | **Playback is optional; rendering is not** | Missing playback backends disable only transport; offline render works with no audio device. |
| D11 | **M2 is split into M2A (editor/foundation) and M2B (audio)** | Each slice is reviewable; M1 contracts and headless domain tests stay stable throughout. |
| D12 | **Templates create new projects only** | M2 has no Apply Template action on an existing project and no full or partial replacement of an open project; selective application is deferred to a later milestone. |
| D13 | **Performance is measured, not promised** | A baseline plan fixes the metrics and fixture for the target Windows laptop. Actual measurements are recorded when taken; no untested startup, memory, responsiveness, latency or render guarantee is claimed. |
| D14 | **Preview cache is bounded, persistent and isolated** | LRU cache under the app cache directory with stale cleanup, corruption recovery, eviction and path-safe deletion. Deleting it never affects projects, exports or original library assets. |

### Dependency direction

```text
app/ui            PySide6 widgets, theme, Qt workers
   │  calls
   ▼
app/studio        Qt-free session, controller, commands, resolver, preview/export orchestration
   │  uses
   ├── app/production   production model, strict IO, templates, direction blocks, timing
   ├── app/library      existing M1 AssetLibrary / AssetManifest (unchanged)
   ├── app/importer     existing manual/result importers (unchanged)
   ├── app/audio        existing probe/verify + new MixPlan, block mixer, renderer
   └── app/playback     optional backends used only for playing a rendered WAV
```

Rules:

- `app/production`, `app/studio`, `app/audio`, `app/playback` import **no
  PySide6**. `app/ui` depends on them, never the reverse.
- `app/audio` receives a neutral `MixPlan`; it imports neither `production` nor
  `library` nor `playback`. `app/playback` only plays a WAV file path.
- `app/production` depends only on `app/core`; it has no filesystem audio
  access and no library lookups.
- Resolving a production against a library is done by `app/studio/resolver.py`.
  M1 jobs/notebooks/import code and CLI stay as they are.

## 3. Planned directory structure (M2)

New paths are shown for approval only; they are **not created yet**.

```text
abundance_sound_studio_v4/
├── app/
│   ├── core/                    existing M1 helpers (unchanged except shared constants if approved)
│   ├── project/                 existing asset manifest (unchanged)
│   ├── jobs/                    existing job/result packs (unchanged)
│   ├── library/                 existing asset library (unchanged)
│   ├── importer/                existing importers (unchanged)
│   ├── audio/
│   │   ├── probe.py, verify.py  existing M1 code
│   │   ├── mixplan.py           immutable Qt-free MixPlan/MixClip/MixWindow types
│   │   ├── mixer.py             bounded block mixer, SOXR streaming, fixed block size
│   │   └── renderer.py          two-pass peak safety, explicit PCM_16 WAV writer, atomic output
│   ├── playback/
│   │   ├── base.py              PlaybackBackend protocol + typed errors
│   │   ├── miniaudio_backend.py
│   │   ├── sounddevice_backend.py
│   │   └── service.py           backend selection/availability reporting
│   ├── production/
│   │   ├── timing.py            canonical frame helpers, exact display/input conversion, span validation
│   │   ├── direction.py         tagged Creative Direction blocks
│   │   ├── model.py             Production, Settings, Track, Clip, validation
│   │   ├── io.py                strict load/save, fingerprint, atomic replace
│   │   └── templates.py         five built-in templates (new projects only)
│   ├── studio/
│   │   ├── session.py           create/open/save, new-from-template (no existing-project apply)
│   │   ├── controller.py        selection, dirty state, undo/redo, preview invalidation
│   │   ├── commands.py          undoable commands and grouped commands
│   │   ├── resolver.py          Production + AssetLibrary -> ResolvedProduction / problems
│   │   ├── problems.py          typed problem codes and summaries
│   │   ├── preview.py           preview cache, keys, worker-facing job/result types
│   │   ├── export.py            final render orchestration and preflight
│   │   └── licence_report.py    persistent report builder/writer
│   ├── ui/
│   │   ├── __main__.py          python -m app.ui entry point
│   │   ├── main_window.py
│   │   ├── theme.py             design tokens + QSS
│   │   ├── binding.py           display <-> canonical unit conversions
│   │   ├── state.py             QSettings UI state only
│   │   ├── workers.py           Qt worker wrappers for resolve/preview/export
│   │   ├── widgets/             timeline, ruler, transport, badges, dialogs
│   │   └── panels/              library, inspector, creative-direction panels
│   └── cli.py                   existing M1 CLI (unchanged)
├── schemas/
│   ├── asset_manifest.schema.json, job_pack.schema.json, result_pack.schema.json   unchanged
│   └── production.schema.json   proposed for M2; not created yet
├── tests/                       existing M1 tests + planned M2 tests
├── docs/                        the documents listed in section 17
├── requirements.txt             M2 runtime additions after approval
├── requirements-dev.txt         pytest + pytest-qt after approval
└── README.md
```

The first draft had a placeholder `app/audio/preview.py`; it is deliberately
moved to `app/studio/preview.py` because cache keys, stale-job handling and
licence/UI policy belong to the application layer, while `app/audio` remains a
pure deterministic audio engine. `app/audio` will contain only `mixplan.py`,
`mixer.py` and `renderer.py` additions.

## 4. UI technology and low-spec laptop design

### Technology choice (unchanged)

**PySide6 with Qt Widgets** (`QtCore`/`QtGui`/`QtWidgets` + SVG icons only).
Prefer `PySide6-Essentials`; if packaging/resolution requires it, full
`PySide6` is acceptable. No QML/Qt Quick, WebEngine, Electron, Tkinter or
Dear PyGui.

### Visual direction

- Dark, calm studio surfaces; warm sunrise-amber accent; role colours: Music
  amber, Narration teal, Ambience sage, SFX coral, Stem/Other muted slate.
- Native window frame, system font (`Segoe UI` on Windows), embedded SVG
  icons, no downloaded fonts or assets.
- Two primary work areas: asset library on the left, custom-painted timeline
  centre, role-aware inspector on the right. Transport bar above; status bar
  below for library state, problems, preview/render progress.
- The inspector heading is explicitly **“Creative Direction”** for direction
  fields, with helper text stating they do not generate audio (section 6).

### Low-spec measures

- No embedded browser, QML scene graph, 3D, video, waveform decoding or
  **waveform/peak rendering** in M2. No waveform thumbnails, peak caches or
  background audio analysis are generated.
- Timeline is one custom-painted widget drawing only visible tracks, the
  visible time range and the playhead dirty region; no widget-per-clip and no
  full-project repaint on mouse movement or scroll.
- Library startup reads `manifest.json` only; audio is probed when preview,
  resolve or render needs it, not to display rows. There is no background
  library scan, no periodic polling timer, no speculative analysis and no
  eager preview/cache warm-up at startup.
- Resolve, preview and export run in worker threads only on demand. Mixing is
  block-bounded and streams from disk; there is no whole-file decode or
  whole-mix array in memory.
- Preview rendering is scheduled only after mix-relevant edits (debounced,
  latest wins) and not while the playback backend is unavailable. One preview
  worker runs at a time; stale requests are cancelled. The file watcher watches
  only the open project file, not the library tree. Idle work is limited to
  responding to user input and external project-file events.
- Preview WAVs are complete rendered files in a bounded LRU cache under the
  user's application cache directory; they are never kept in project or
  library directories.
- Performance is measured on the actual target Windows laptop using the plan
  below. Actual measurements are recorded; no startup, memory, responsiveness,
  latency or render guarantee is claimed before measurement.

### Baseline performance measurement plan

The baseline uses the target Windows 10/11 x64 laptop after the measurement
fixture exists. The measurement host, software versions and raw results are
recorded with the numbers, not inferred from a different build machine.

**Host and fixture**

- Record the exact laptop model, CPU, installed RAM, storage type and free
  space, GPU/display resolution and Windows scaling, Windows build, power mode,
  Python 3.11.9, exact resolved dependency versions, V4 version/commit and
  measurement date.
- Use the laptop's normal default power mode while plugged into AC power, with
  no other user applications running and no Windows Update/Defender scan in
  progress for every run. If a run differs, record that fact.
- Use a deterministic local fixture created by M2 test tooling with no external
  downloads: a library of 20 generated WAV assets (44.1, 48 and 24 kHz, mono
  and stereo, 5-60 s), a 120 s project with 8 tracks and 40 clips (mixed source
  rates, gains, pans, fades and mute/solo states, using `allowed` assets only
  so export is not blocked or paused for interaction), and an empty project.
  Freeze the fixture definitions and file checksums before the first run and
  reuse them for every measurement.
- Record raw runs and the median/min/max. Use monotonic timers (`perf_counter`
  or `QElapsedTimer`); interaction measurements use the normal event dispatch
  path with synthetic input events, not a special fast path.

| Metric | Procedure | What is recorded |
| --- | --- | --- |
| Startup | Cold = first launch after a fresh reboot with no other user apps; warm = launch after closing the app within 5 minutes. Measure process start to main window visible and responsive with the fixture library loaded. 5 runs each. | Median/min/max seconds for cold and warm; host/build/date. |
| Idle RAM and idle CPU | After the main window is open and idle for 60 s: (a) empty state, (b) fixture project open without preview. Read working set and private memory (Task Manager / `Get-Process`) and process CPU time over the 60 s idle window. 5 samples. | Median/range MB for both states and idle CPU %; peak working set during preview/export separately. |
| Timeline responsiveness | With the 120 s / 40-clip fixture open at 100% zoom, measure input-to-repaint latency for clip selection, drag-move, trim, horizontal scroll, zoom and playhead click. 20 repetitions per action. | Median/p95/max milliseconds per action; confirm no waveform work or full-project repaint occurs during interaction. |
| Preview latency | With the fixture and a working playback backend: (a) mix-relevant edit commit to preview ready (cache miss, includes debounce and two-pass render); (b) `Play` request to audible playback start (cache hit); (c) cache-hit lookup to ready. 3 trials for render paths, 10 for cache-hit/play. | Seconds and realtime factor (120 s audio / elapsed render seconds); cache hit/miss state; backend name. Record "not measured" and the reason if no playback device is available. |
| Render performance | Export the 120 s fixture project to WAV (two-pass, 44.1 kHz stereo PCM_16) and time start to atomic replace. 3 runs per build. Re-check identical output SHA-256 across runs. | Wall seconds, realtime factor, output size, peak working set MB, output SHA-256, host/build/date. |

**Measurement record**

M2A records startup, idle memory/CPU and timeline responsiveness when the
editor exists. M2B completes preview latency and render performance and
re-checks the M2A rows. Update this table with actual measured values; until
then keep the honest "not measured" entries below. Do not convert a result into
a performance guarantee or pass/fail threshold without recording the host,
fixture, build and date it was measured on.

| Measurement | Result |
| --- | --- |
| Host profile and software versions | Not measured - M2 not implemented |
| Startup cold / warm | Not measured - M2 not implemented |
| Idle RAM (empty / project) and idle CPU | Not measured - M2 not implemented |
| Timeline input-to-repaint latency (per action) | Not measured - M2 not implemented |
| Preview latency (miss / cache hit / play start) | Not measured - M2 not implemented |
| Export render time, realtime factor and peak memory | Not measured - M2 not implemented |

## 5. `production.json` v1 — format and schema design

### 5.1 Example document

The values below are illustrative; the two `asset_sha256` strings are
placeholders. A real project copies the asset's checksum from the library
manifest when a clip is placed or relinked. All timeline values are canonical
integer frames at 44,100 Hz (section 5.4): 45 s = 1,984,500 frames, 30 s =
1,323,000 frames, 12 s = 529,200 frames, 1 s = 44,100 frames, 2 s = 88,200
frames, 0.3 s = 13,230 frames and 0.5 s = 22,050 frames. Seconds appear only in
this explanation, not in the JSON.

```json
{
  "production_version": 1,
  "production_id": "prod_00000000000000000000000000000001",
  "title": "Morning in the Himalayas",
  "template_id": "meditation",
  "created_at": "2026-12-26T12:00:00Z",
  "updated_at": "2026-12-26T12:00:00Z",
  "settings": {
    "duration_frames": 1984500,
    "sample_rate": 44100,
    "channels": 2,
    "master_gain_db": 0.0,
    "render": {
      "format": "wav",
      "subtype": "PCM_16",
      "peak_ceiling": 0.98
    }
  },
  "tracks": [
    {
      "track_id": "trk_00000000000000000000000000000001",
      "name": "Music",
      "role": "music",
      "gain_db": -3.0,
      "pan": 0.0,
      "mute": false,
      "solo": false,
      "default_direction": {
        "kind": "music",
        "mood": "warm, hopeful",
        "energy": 35,
        "tempo_bpm": null,
        "instrumentation": ["bansuri", "tanpura"],
        "vocals": "none",
        "notes": "Slow dawn raga; leave space for narration from 30 s."
      },
      "clips": [
        {
          "clip_id": "clip_00000000000000000000000000000001",
          "asset_id": "ast_morning_music_001",
          "asset_sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
          "timeline_start_frame": 0,
          "source_in_frame": 0,
          "source_out_frame": 1323000,
          "gain_db": 0.0,
          "pan": 0.0,
          "fade_in_frames": 44100,
          "fade_out_frames": 88200,
          "direction": {
            "kind": "music",
            "mood": "warm, hopeful",
            "energy": 35,
            "tempo_bpm": null,
            "instrumentation": ["bansuri", "tanpura"],
            "vocals": "none",
            "notes": "Slow dawn raga; leave space for narration from 30 s."
          }
        }
      ]
    },
    {
      "track_id": "trk_00000000000000000000000000000002",
      "name": "Narration",
      "role": "narration",
      "gain_db": 0.0,
      "pan": 0.0,
      "mute": false,
      "solo": false,
      "default_direction": {
        "kind": "narration",
        "script": "The Himalayan morning begins with a single bell and a slow breath.",
        "tone": "calm, intimate",
        "language": "en",
        "voice_preference": "warm adult female, unhurried",
        "pace": 0.9,
        "pronunciation_notes": "Himalaya: hi-MAH-luh-yuh",
        "notes": null
      },
      "clips": [
        {
          "clip_id": "clip_00000000000000000000000000000002",
          "asset_id": "ast_morning_narration_001",
          "asset_sha256": "fedcba9876543210fedcba9876543210fedcba9876543210fedcba9876543210",
          "timeline_start_frame": 1323000,
          "source_in_frame": 0,
          "source_out_frame": 529200,
          "gain_db": 0.0,
          "pan": 0.0,
          "fade_in_frames": 13230,
          "fade_out_frames": 22050,
          "direction": {
            "kind": "narration",
            "script": "The Himalayan morning begins with a single bell and a slow breath.",
            "tone": "calm, intimate",
            "language": "en",
            "voice_preference": "warm adult female, unhurried",
            "pace": 0.9,
            "pronunciation_notes": "Himalaya: hi-MAH-luh-yuh",
            "notes": null
          }
        }
      ]
    }
  ]
}
```

### 5.2 Schema shape

Proposed `schemas/production.schema.json` (draft 2020-12, same style and strict
reader rules as the M1 schemas; **not created in this revision**):

| Object | Required fields and rules |
| --- | --- |
| Root | `production_version` const `1`; `production_id`, `title` (non-blank, max 200 chars), `template_id` (`cinematic`, `nature`, `documentary`, `meditation`, `podcast` or `null`), `created_at`, `updated_at` (timezone-aware ISO-8601, normalized UTC; `updated_at >= created_at`), `settings`, `tracks` (0–32 items). |
| `settings` | `duration_frames` integer `1..635040000` (4 h at 44,100 Hz); `sample_rate` const `44100`; `channels` const `2`; `master_gain_db` number `-60..+12`; `render` object with `format: "wav"`, `subtype: "PCM_16"`, `peak_ceiling: 0.98` all fixed for v1. |
| Track | `track_id`, `name` (1–100 chars), `role` in M1 `asset_type` values (`music`, `narration`, `ambient`, `sfx`, `stem`, `other`), `gain_db` `-60..+12`, `pan` `-1..+1`, `mute` boolean, `solo` boolean, `default_direction`, `clips`. |
| Clip | `clip_id`, `asset_id` (M1 ID pattern), `asset_sha256` (lowercase 64-hex; case-normalized like M1 checksums), `timeline_start_frame` integer `>= 0`, `source_in_frame` integer `>= 0`, `source_out_frame` integer `> source_in_frame`, `gain_db` `-60..+12`, `pan` `-1..+1`, `fade_in_frames` integer `>= 0`, `fade_out_frames` integer `>= 0`, `direction`. |
| IDs | Generated as `prod_<32 hex>`, `trk_<32 hex>`, `clip_<32 hex>` via M1 `new_id`-style helper, accepted with M1's general ID rule. `production_id` is implicit (one per file); every `track_id` is unique and every `clip_id` is unique across the whole production. `asset_id` is not validated against the library by the schema. |
| Arrays/strings | Bounded (max 32 tracks, max 1,000 clips total; text lengths and tag counts limited in schema) to keep strict loading and the UI predictable. JSON `NaN`/`Infinity`, duplicate keys, unknown/missing keys and wrong types are rejected. |
| Timeline integers | Every timeline timing field is a JSON integer (not a boolean, string, or float such as `0.0`); the strict Python reader rejects non-integers even when numerically integral. There are no `_seconds` timing fields in `production.json` v1. |

Cross-field rules enforced by the Python model (not expressible in plain JSON
Schema):

1. `kind` of every `direction`/`default_direction` matches the track role:
   `music→music`, `narration→narration`, `ambient→ambient`, `sfx→sfx`,
   `stem`/`other`→`generic`. Every clip's `direction.kind` must match its
   track's role.
2. Every clip lies inside the explicit project duration:
   `clip_frames = source_out_frame - source_in_frame >= 1`;
   `timeline_end_frame = timeline_start_frame + clip_frames`;
   `timeline_end_frame <= settings.duration_frames`. The source range is
   non-empty and is later checked by the resolver against the probed source
   asset on the canonical 44,100 Hz clock (section 5.4).
3. `fade_in_frames + fade_out_frames <= clip_frames`; fades never overlap
   (section 7.3).
4. `timeline_end_frame <= settings.duration_frames`; no clip is silently
   truncated at the project end.
5. Required Creative Direction keys are all present (nullable fields use
   `null` when unset); tag arrays contain unique non-blank strings.
6. No paths, URLs, licences, audio facts or UI state exist in `production.json`.
   Library availability and file checks are evaluated by the resolver, not
   stored as mutable project state.

### 5.3 Creative Direction blocks

`default_direction` on a track and `direction` on a clip are **saved creative
instructions only**. They are never read by `MixPlan`, `Mixer`, `Renderer` or
the licence report; changing them does not invalidate a preview, start a
render, create a job pack or call any model.

| `kind` | Fields (all required; unset values are `null`) |
| --- | --- |
| `music` | `mood`, `energy` (int 0–100 or null), `tempo_bpm` (number 40–220 or null), `instrumentation` (string array), `vocals` (`none`/`lead`/`choir`/`texture` or null), `notes` |
| `narration` | `script`, `tone`, `language`, `voice_preference`, `pace` (number 0.5–2.0 or null), `pronunciation_notes`, `notes` |
| `ambient` | `environment`, `time_of_day`, `weather`, `intensity` (int 0–100 or null), `elements` (string array), `seamless` (boolean or null), `notes` |
| `sfx` | `description`, `intensity` (int 0–100 or null), `duration_hint_seconds` (number 0–600 or null), `elements` (string array), `notes` |
| `generic` (for `stem`/`other` tracks) | `notes` |

`sfx.duration_hint_seconds` is a descriptive creative note only, not a timeline
field: it is never used for clip placement, fades, preview or render, and
timeline timing remains canonical integer frames (section 5.4).

UI wording rules:

- Section heading: **“Creative Direction”**.
- Persistent helper text: “Saved creative notes for this project. They do not
  generate audio or change preview/export.”
- No “Generate”, “AI Generate”, “Regenerate” or model selector controls in M2.
- New clips copy the track's `default_direction`; later edits to the track
  default do not overwrite existing clips.

### 5.4 Canonical timeline timing (integer audio frames)

**`production.json` v1 stores timeline timing only as integer audio frames at
44,100 Hz.** There are no seconds-valued timing fields. The timeline clock is
44,100 frames per second, zero-based, with half-open spans `[start, end)`.

Fields and validation:

| Field | Type | Rule |
| --- | --- | --- |
| `settings.duration_frames` | integer | `1 <= v <= 635_040_000` (4 h at 44,100 Hz); explicit project duration (section 5.5). |
| Clip `timeline_start_frame` | integer | `>= 0`; first project-timeline frame of the clip. |
| Clip `source_in_frame` | integer | `>= 0`; inclusive start of the source range in canonical 44,100 Hz frames. |
| Clip `source_out_frame` | integer | `> source_in_frame`; exclusive end of the source range in canonical 44,100 Hz frames. |
| Clip `fade_in_frames`, `fade_out_frames` | integer | `>= 0`; `fade_in_frames + fade_out_frames <= clip_frames`. |

Derived values are not stored: `clip_frames = source_out_frame - source_in_frame`
(must be `>= 1`), `timeline_end_frame = timeline_start_frame + clip_frames`
(must be `<= settings.duration_frames`). All stored timing values must be JSON
integers: booleans, strings, fractional numbers and floats with integral values
(such as `1323000.0`) are rejected. Exposure to seconds never changes the
stored model.

Source ranges:

- `source_in_frame`/`source_out_frame` select audio from the referenced asset on
  the same canonical 44,100 Hz clock. The project file stores no source-frame
  values at any other rate and no source duration seconds.
- For an asset probed at native rate `r` with `n` source frames, the canonical
  source length is `canonical_source_frames = floor(n * 44100 / r)` using exact
  integer arithmetic. The resolver requires
  `0 <= source_in_frame < source_out_frame <= canonical_source_frames`; an
  out-of-range span is a typed `source_out_of_range` problem and is never
  clamped.
- The block mixer maps the canonical source range to native source positions
  with one exact-ratio helper shared by preview and export, resamples with SOXR
  streaming to 44,100 Hz, and must write exactly
  `clip_frames = source_out_frame - source_in_frame` frames per clip. If the
  mapping cannot supply that exact count, resolution/render fails explicitly;
  audio is never padded, clamped or silently shortened. Tests cover 44.1, 48
  and 24 kHz sources, trim/reload and exact output frame counts.

Fades:

- `fade_in_frames` and `fade_out_frames` are already integer frames; validation
  requires `fade_in_frames + fade_out_frames <= clip_frames` (section 7.3).
  There is no seconds fade field to convert or round.

UI conversion and edits:

- **Seconds are display only.** The UI derives seconds from canonical frames
  deterministically: `display_seconds = frames / 44100`. Formatting may round
  for display, but the formatted value is never written back to the model.
- When a user enters or drags in seconds, the controller converts once with
  exact decimal rational arithmetic using round-half-up:
  `frames = floor(Fraction(str(value)) * 44100 + 1/2)` (after rejecting
  non-finite/negative input where disallowed), validates the resulting integer
  frame, and commits that frame. The model never stores a rounded seconds
  value and no code path performs repeated `old_seconds + delta` arithmetic.
- Moving a clip computes `timeline_start_frame + delta_frames` in integers.
  Trimming, fade edits and duration edits likewise change integer frame fields
  only. Undo snapshots hold the exact serialized model, so undo/redo restores
  identical frames. Drag gestures compute one candidate frame at gesture end
  and commit once; Esc restores the pre-gesture frame values.
- Tests cover boundary frames (441, 882, 22,050, 44,100, 1,323,000), decimal
  input cases such as 0.1 s/0.3 s converting once to integer frames, a long
  sequence of +1/-1 frame moves returning to the same frame with no drift, and
  trim/reload equality.

Future video FPS/timebases (not part of M2):

- `production.json` v1 has no FPS, video timebase or video-track fields. M2 does
  not convert any timeline field to or from video frames.
- The 44,100 Hz integer audio frame remains the canonical clock. If a later
  milestone adds video, it must define a separate explicit rational timebase
  (for example `fps_num`/`fps_den` such as 24000/1001, never a decimal float)
  and store video positions in that declared video timebase. Video positions
  map to canonical audio frames only through exact rational arithmetic at
  explicit boundaries; existing audio frame fields are never reinterpreted and
  no seconds-valued timeline fields are introduced. Any such schema change is
  a new versioned decision outside M2.

### 5.5 Explicit project duration

- `settings.duration_frames` is always explicit and may be shorter, equal to or
  longer than the last clip's `timeline_end_frame`. It is stored even for an
  **empty project** (0 tracks or tracks with no clips) and for
  **narration-only** projects; there is no requirement for music or any
  particular role.
- Template defaults create a duration in canonical frames (for example, 60 s =
  2,646,000 frames), but the user can change it at any time. The UI displays
  seconds derived from frames; an entered seconds value converts once to
  integer frames (section 5.4). Empty/silent productions preview and export an
  exact-duration silent WAV.
- Saving always keeps the stored `duration_frames`; opening never recomputes it
  from clips. A hand-edited project whose clip `timeline_end_frame` exceeds the
  stored duration is rejected with a clear error (not auto-repaired or
  truncated).
- UI placement: dropping or moving a clip so its `timeline_end_frame` exceeds
  the current `settings.duration_frames` auto-extends `duration_frames` to that
  `timeline_end_frame` as part of the same grouped undoable command. Manually
  reducing the duration below the furthest clip end is rejected with a message
  telling the user to trim/remove the clip first.
- On load, every clip's `timeline_end_frame` must be `<= settings.duration_frames`;
  no active clip is clipped by project duration. The mixer therefore always
  renders the full explicit duration and clip fades are computed on the full
  clip length.

### 5.6 Save, open and versioning

- Strict loader (max 5 MiB file) validates JSON shape then Python invariants.
  Unknown `production_version` or malformed fields produce a clear error; M2
  performs no migration and does not write a repaired file.
- Save writes deterministic UTF-8 JSON to a hidden temporary file in the
  project directory, flushes/closes, then `os.replace` onto `production.json`.
  `updated_at` is refreshed on each successful save. Failure leaves the old
  file untouched and the project dirty.
- On open/save the Studio records a SHA-256 fingerprint of the file bytes. It
  does not store library paths, window geometry, zoom, scroll, selection or
  last-used folders in `production.json`; those belong in `QSettings`.
- External modifications are detected by comparing the current disk bytes
  with the recorded fingerprint before save and via the watcher (section 11.3).

### 5.7 Project portability and missing/changed assets

**Normal mode:** a clip references `asset_id` plus the asset's `asset_sha256`
at placement/relink time. Audio is read from the library resolved from the
current library setting (not from the project file). Projects and libraries
can be moved independently; the project stores no drive letter, absolute path
or username.

**Resolver statuses:** `app/studio/resolver.py` never writes to the library or
project. It loads `AssetManifest` read-only, resolves each referenced asset
and probes/checks the actual file with M1 verification helpers. Errors are
typed and collected per clip:

| Code | Meaning | Behaviour |
| --- | --- | --- |
| `library_unavailable` | No library selected, directory missing, or manifest missing/invalid | Project opens for viewing/editing/saving; preview and render blocked; no empty library is auto-created for an existing project. |
| `asset_missing` | `asset_id` not present in the library manifest | Clip stays with its stored ID/checksum; marked unresolved; no auto-import or replacement. |
| `asset_type_mismatch` | Asset type no longer compatible with the track role | Unresolved; user must relink or move to a compatible track. |
| `asset_changed_in_library` | Manifest checksum for that ID differs from the clip's `asset_sha256` snapshot | Treated as changed; project snapshot is not silently rewritten. User can explicitly relink to the current version. |
| `file_missing` / `audio_unreadable` | Manifest entry exists but file is absent/unprobeable/unsupported | Unresolved, with the underlying error message. |
| `file_checksum_mismatch` | Actual file SHA-256 differs from manifest/clip snapshot | Unresolved; never mixed; original file is not modified. |
| `file_metadata_mismatch` | Probed rate/channels/duration/frames disagree with manifest | Unresolved with details. |
| `source_out_of_range` | Canonical clip source range `[source_in_frame, source_out_frame)` exceeds the probed asset's canonical 44,100 Hz length | Unresolved; trim/relink explicitly; never clamped. |

Policy:

- Unresolved clips are visibly marked on the timeline, inspector and problems
  list. **Any unresolved clip blocks preview and export**, even if its track is
  muted or soloed-out; missing audio is never silently omitted.
- Removing, trimming or relinking the clip resolves the problem. Relinking is
  an explicit undoable command that selects a verified library asset, updates
  `asset_id` and `asset_sha256`, and fails if the existing source span does not
  fit the replacement (the user trims first). Undo restores the old reference
  and snapshot.
- The resolver and relink command **never modify original library audio,
  manifest entries or licence metadata**. The only write path to the library
  remains the existing M1 transactional importer, invoked from the explicit
  Import Audio dialog.
- **Reserved future capability — Collect/Package Project:** not implemented in
  M2. The schema deliberately has no paths, so a later resolver can package
  only referenced assets (by ID + verified checksum) with a library snapshot
  and licence report into a self-contained folder/ZIP. It will be a new
  copy-only export action and will never mutate the source library. M2 tests
  keep resolution behind one interface so this can be added without changing
  `production.json` v1.

## 6. Creative Direction versus generation

This is a product and UI boundary, not just wording:

- Music, Narration, Ambience and SFX fields are saved in `production.json`
  only. They are typed in the inspector, stored, and shown again on reload.
- They are not included in `MixPlan`, not read by the resolver (except
  structural kind validation), not included in preview cache keys and not
  used by any renderer.
- Editing a direction field does **not** mark preview stale, does **not**
  schedule a render, does **not** create/modify a job pack or asset, and never
  calls a model or network service. The only side effect is the normal project
  dirty state (so Save will persist the note).
- The inspector calls these sections **“Creative Direction”** and shows the
  helper text from section 5.3. There are no Generate buttons, model pickers,
  prompts-to-audio actions or fake progress indicators.
- A future generation milestone, only if separately approved, would translate
  saved direction fields into a `job.json` + prompt files and use the existing
  M1 job-pack/result-pack/import flow. M2 does not implement that translation.

## 7. Audio mixing semantics (exact)

All mixing is in linear float64, stereo, 44,100 Hz. The semantics below are the
contract for `app/audio/mixplan.py`, `mixer.py` and `renderer.py`, independent
of Qt and of `production.json` parsing.

### 7.1 Units, gain composition and master

- Web/audio dB values are amplitude dB. Linear conversion:
  `lin(db) = 10 ** (db / 20)` in float64. `0 dB = 1.0`, `-6.0206 dB ≈ 0.5`.
- Three independent gain stages exist: clip `gain_db`, track `gain_db`,
  master `master_gain_db`. There is **no hidden gain** (no loudness
  normalization, no automatic clip gain, no AGC, no default master attenuation
  in the mixer).
- For an audible clip, samples are scaled by
  `g_clip * g_track`, where `g_clip = lin(clip.gain_db)` and
  `g_track = lin(track.gain_db)`. Clip gain applies before track gain; both
  multiply the clip contribution before summing. The summed track bus/output
  is then scaled by the requested master gain `g_master = lin(master_gain_db)`.
- The renderer may reduce the master gain only for safety. Pass 1 measures
  `peak_raw = max |pre_master_mix|` over all samples/channels. In pass 2 the
  applied gain is:
  - `g_applied = g_master` if `peak_raw == 0` (silence) or
    `peak_raw * g_master <= 0.98`;
  - otherwise `g_applied = 0.98 / peak_raw` (attenuation-only).
  So `g_applied = min(g_master, 0.98 / peak_raw)` when `peak_raw > 0`.
  The renderer never boosts above the requested master gain. Reports show
  `requested_master_gain_db`, `applied_master_gain_db` and
  `safety_attenuation_db = applied - requested`.
- Order of operations for each clip contribution (fixed in code and tests):
  1. map the canonical 44,100 Hz source range to native source positions
     (section 5.4) and decode to float64, preserving source channel count;
  2. resample to 44,100 Hz if needed (SOXR streaming, exactly `clip_frames`
     output frames);
  3. channel conversion + **clip pan** (section 7.2);
  4. **fade envelope** (section 7.3);
  5. multiply by `g_clip`;
  6. apply track balance (track pan, stereo law) and `g_track`;
  7. sum into the stereo float64 mix in deterministic order;
  8. after summing all audible clips: multiply by `g_applied` (master/safety).

### 7.2 Pan laws — mono and stereo are different

Pan `p` is in `[-1.0, +1.0]`, negative left, positive right, `0.0` centre.
Every track and clip has its own `pan`. Track pan always operates on the stereo
track signal; clip pan depends on the source channel count.

**Mono source → stereo (clip pan): equal-power law**

- `θ = (p + 1) * π / 4`
- `L = s * cos(θ)`, `R = s * sin(θ)`
- Centre `p=0`: `L = R = s * √0.5 ≈ 0.70710678·s` (−3.01 dB per channel,
  constant total power). `p=-1`: `(s, 0)`. `p=+1`: `(0, s)`. The mono signal is
  distributed to both channels; no channel is simply duplicated after panning.

**Stereo source → stereo (clip pan) and stereo track signal (track pan):
balance law, no crossfeed**

- `p > 0`: `L' = L * cos(p * π / 2)`, `R' = R`
- `p < 0`: `L' = L`, `R' = R * cos(p * π / 2)`
- `p = 0`: `(L', R') = (L, R)`
- Centre is unity on both channels; panning right attenuates only the left
  channel; panning left attenuates only the right channel; no left/right
  channel mixing/crossfeed occurs. `p=+1` leaves only right, `p=-1` only left.

**Composition and order:** clip pan is applied first (mono using equal-power,
stereo using balance); the resulting stereo clip contribution is then passed
through the track's stereo balance law. Clip and track pans are not collapsed
into one formula, so a mono clip's pan law is preserved before track balance.
The track pan gains are:
`bL(p_t) = cos(p_t*π/2)` if `p_t > 0` else `1`;
`bR(p_t) = cos(p_t*π/2)` if `p_t < 0` else `1`.

For a mono source with clip pan `p_c`, local clip frame `k`, track gain `g_t`
and track pan `p_t`:

```text
mono = s[k]
Lclip = mono * cos((p_c + 1) * pi / 4)
Rclip = mono * sin((p_c + 1) * pi / 4)
contrib_L = Lclip * fade[k] * g_clip * g_t * bL(p_t)
contrib_R = Rclip * fade[k] * g_clip * g_t * bR(p_t)
```

For a stereo source with clip pan `p_c`:

```text
Lclip = L[k] * (cos(p_c * pi / 2) if p_c > 0 else 1)
Rclip = R[k] * (cos(p_c * pi / 2) if p_c < 0 else 1)
contrib_L = Lclip * fade[k] * g_clip * g_t * bL(p_t)
contrib_R = Rclip * fade[k] * g_clip * g_t * bR(p_t)
```

The single linear balance V3 used for both channel types is **not** V4's
contract; V4 implements the separate laws above and tests them at centre,
intermediate and extreme positions.

### 7.3 Fades

- Linear fade only in v1; `fade_in_frames` (`Fi`) and `fade_out_frames` (`Fo`)
  are integers `>= 0` validated as `Fi + Fo <= clip_frames` (section 5.4). There
  is no seconds fade field to transform.
- For 0-based clip frame `k` in `[0, clip_frames - 1]`:
  - `env_in(k) = 1` if `Fi == 0`, else `min(1, k / Fi)`;
  - `env_out(k) = 1` if `Fo == 0`, else
    `min(1, (clip_frames - 1 - k) / Fo)`;
  - `fade[k] = env_in(k) * env_out(k)`.
- Thus a fade-in starts at exactly 0 at the first sample and reaches 1 at
  frame `Fi`; a fade-out starts decreasing at `clip_frames - 1 - Fo` and is
  exactly 0 at the last sample. Because `Fi + Fo <= clip_frames`, the two
  ramps do not overlap; there is no hidden fade shape, curve, or auto-fade.
- Fades apply to both channels equally and are computed on the full clip
  length (clips are never truncated by project duration in v1).

### 7.4 Mute, solo and active material

- Clips have no independent mute/solo in v1; a clip is audible only if its
  track is audible.
- Let `any_solo = any(t.solo for t in tracks)` computed **before** mute
  filtering. Track `t` is audible iff:
  `not t.mute and (not any_solo or t.solo)`.
- Consequences, tested explicitly:
  - `mute=True` always wins: a soloed+muted track is silent.
  - If any track (even a muted one) has `solo=True`, non-soloed tracks are
    silent. A soloed+muted track therefore produces silence from all tracks.
  - With no solo flags, all non-muted tracks are audible.
  - Mute/solo affect only mixing; they do not delete clips, and unresolved
    clips on muted/soloed-out tracks still block preview/render.
- Audible clip contributions are summed linearly; overlapping clips on the
  same track and clips on different tracks simply add sample by sample in
  float64. There is no ducking, sidechain, limiter, clip-based priority or
  destructive overlap resolution. Two copies of identical audio at unity
  gain produce twice the amplitude and may trigger safety attenuation.

### 7.5 `MixPlan` contract and determinism

- `MixPlan` is a frozen dataclass (tuples, no mutable fields, no callbacks)
  with `plan_version`, `sample_rate=44100`, `channels=2`, `total_frames`
  (copied directly from `settings.duration_frames`, no seconds conversion),
  `block_frames=1024` (fixed constant for both preview and export),
  `peak_ceiling=0.98`, `master_gain_db`, and ordered `clips: tuple[MixClip,...]`.
- `MixClip` carries only resolved, verified facts and precomputed values:
  source path, verified `source_sha256`, probed source sample rate/channels/
  frames, canonical 44,100 Hz source in/out frames, timeline start/end frames,
  clip frames, fade frames, clip/track linear gains, clip/track pan, plus
  track/clip indexes for deterministic order. It contains no Python `Project`,
  no seconds timeline fields, no manifest licence data and no Creative
  Direction text.
- Builder rules: resolve and verify every referenced asset first; produce
  problems if any fail. If clean, apply mute/solo and include only audible
  clips in track-array order, then clip-array order. No set iteration, random
  data, current time, UI or locale affects the plan.
- `MixPlan.digest()` is SHA-256 over a canonical JSON encoding of the plan's
  deterministic fields (excluding filesystem paths and direction/UI data).
  The block mixer reads with a canonical fixed block size, decodes float64,
  resamples only with SOXR streaming HQ (no linear-interpolation fallback),
  and emits fixed-size float64 stereo blocks covering exactly
  `[0, total_frames)`. The exact same plan and engine version yield identical
  blocks on repeated runs and between preview/export.
- `MixPlan` depends only on `app/audio`/`app/core` types and has no Qt import.

## 8. Preview and render architecture

### 8.1 One shared pipeline

```text
Production snapshot
  -> Resolver (read-only library checks + probe/checksum)         [app/studio]
       unresolved/problem? -> block preview/export with typed problems
  -> MixPlanBuilder -> immutable MixPlan (mix + timeline only)    [app/studio]
  -> RenderService.render(plan, destination, settings, progress, cancel)
       [app/audio/renderer.py; same code for preview and export]
       pass 1: block-mix all frames -> peak_raw
       g_applied = min(g_req, 0.98 / peak_raw)  (or g_req for silence)
       pass 2: block-mix again -> *g_applied -> finite/ceiling checks
               -> explicit PCM_16 quantisation -> streaming WAV temp
       finalize: verify frame count/header, fsync/close, atomic replace
  -> Preview: WAV in LRU cache, then PlaybackService
  -> Export:  WAV at user path + adjacent persistent licence report
```

- Output profile in M2: **44.1 kHz, stereo, PCM_16 WAV**, ceiling 0.98.
  Preview and export share the same fixed block size, SOXR quality, pan/fade
  maths, safety gain and quantiser. For the same plan and engine version the
  preview WAV and exported WAV are byte-identical; tests assert this.
- The renderer has no audio-device dependency and no Qt import. The licence
  report is added only for export, after the WAV render succeeds; it does not
  change audio.

### 8.2 Preview job lifecycle

1. **When:** after any mix-relevant change, a debounce (200 ms, latest wins)
   schedules a preview for the current production snapshot. Pressing
   Play/Stop does not render a new preview if a fresh cached WAV exists.
   Export does not depend on preview state.
2. **Resolve:** worker calls resolver (read-only). Any unresolved clip or
   unavailable library → preview status `blocked`, problems shown, no render.
3. **Key / cache lookup:** `preview_key = SHA-256(canonical {preview_format_version,
   mix_engine_version, plan_digest, 44100, stereo, PCM_16, peak_ceiling})`.
   The cache lives under the user's application cache directory (for example
   `%LOCALAPPDATA%/AbundanceSoundStudioV4/preview/`), never in the project or
   library. A hit is used only after the resolver re-verifies the referenced
   files for the current snapshot. Cache is LRU-limited (default 1 GiB and 20
   files), persistent across sessions, and follows the cleanup, validation,
   eviction and safe-deletion rules in section 8.5. Cached files are not
   project data and may be discarded at any time.
4. **Render:** background worker (`QThreadPool`/Qt worker wrapper around
   Qt-free functions) writes to a temp file, then atomically publishes
   `preview/<key>.wav` only on success. One preview worker at a time; starting
   a newer request cancels/supersedes the older one.
5. **Progress:** stages reported as `preflight`, `peak-pass`, `render-pass`,
   `finalize` with `frames_done / frames_total`; UI displays a determinate
   progress bar (pass 1 = 0–45%, pass 2 = 45–98%, finalize = 100%) and a short
   status line. Progress events carry the request ID; events from stale jobs
   are ignored.
6. **Cancellation:** a cooperative `CancelToken` is checked between blocks
   (every 1,024 frames) and between passes. Cancel/close stops playback,
   removes the partial temp file and never publishes a partial cache entry.
   The worker reports `cancelled`; no error dialog for user-initiated cancel.
7. **Cache invalidation:** a changed plan digest (timing, gains, pans, fades,
   mute/solo, duration, asset IDs/checksums, source file metadata) or a bump
   of `mix_engine_version`/`preview_format_version` produces a different key.
   A manifest/source-file change that fails verification blocks preview and
   the resolver purges matching stale cache entries; cached audio is never
   played as a fallback. Reverting to an earlier state with unchanged verified
   assets may reuse its still-cached WAV.

### 8.3 Stale-preview behaviour

- Mix-relevant edit while playing: playback stops immediately, in-flight
  preview is cancelled, current preview is marked **stale**, and a new render
  is scheduled after debounce. The UI shows “Updating preview…” and does not
  present old audio as current.
- Mix-relevant edit while rendering: the old request is superseded; its
  progress/result is ignored if it cannot be cancelled in time; its temp file
  is deleted; only a result matching the current snapshot and request ID may
  become fresh.
- Pressing Play while the current snapshot is stale/rendering queues a
  “play when ready” request for that snapshot. If another edit changes the
  snapshot, the queued request is cleared. If the render fails/blocks, the
  queue is cleared and the error is shown.
- Playback error (device unplugged/busy) stops playback, shows the error and
  leaves the fresh cache and export path usable.
- Non-mix edits — Creative Direction fields, title, template_id annotation,
  selection, zoom, scroll, window state, save — never change the key and
  never mark a preview stale or start an audio render.
- Failed/cancelled preview leaves the previous cache entry unused for the new
  key; status shows the error or cancellation. Playback is unavailable until
  a fresh preview exists.

### 8.4 Path to partial-range or streaming preview (future)

M2 always renders the complete project range in its background worker. The
architecture keeps a future streaming/partial preview feasible without
rewriting mixing semantics:

- `BlockMixer` is a pure generator over a `MixPlan` and accepts an internal
  `MixWindow(start_frame, end_frame)`; M2 services call it with
  `[0, total_frames)` only.
- `RenderService` keeps peak measurement, safety gain and quantised writing as
  separate stages; peak statistics can later be cached per plan digest or a
  future streaming engine can consume `BlockMixer` blocks directly at the
  playhead.
- Preview keys, request IDs, cancellation and stale-result rules are already
  range/window aware in shape, so a partial-range job is an added job type, not
  a new audio path.
- No real-time DSP in a device callback, no partial-range UI and no streaming
  timeline playback are promised or tested in M2.

### 8.5 Preview cache lifecycle, corruption recovery and safe deletion

- **Layout and ownership.** The cache root is the per-user application cache
  directory (`%LOCALAPPDATA%/AbundanceSoundStudioV4/preview/` on Windows),
  never inside a project or library directory. It contains only published
  `<preview_key>.wav` files (64 lowercase hex characters plus `.wav`), one
  `index.json` metadata file and app-prefixed `.tmp` staging files. Each index
  record stores the key, `size_bytes`, `created_at`, `last_used_at`,
  `preview_format_version`, `mix_engine_version`, `plan_digest` and the
  referenced asset ID/checksum snapshots. No project file, library manifest,
  original audio, export, licence report or UI setting is ever stored there.
- **Atomic publish.** The render writes to a `.tmp` staging file in the cache
  root (same volume), verifies the WAV header, 44.1 kHz/stereo/PCM_16 profile,
  frame count equal to `plan.total_frames` and exact file size, then atomically
  publishes with `os.replace` and updates `index.json` atomically. Only a
  complete verified entry is visible. A failed publish removes its temp file;
  cache failure is reported as a cache/preview status and never affects project
  save or export.
- **Stale-entry cleanup.** At startup, after publish and when the resolver
  reports an asset change/failure, the cache store performs bounded cleanup:
  remove leftover `.tmp`/orphaned partial files; remove entries whose metadata
  or filename is missing, malformed or from an older
  `preview_format_version`/`mix_engine_version`; remove entries not used for 30
  days; and for an asset that fails verification or changed, remove the current
  plan key's entry and entries recorded against that asset ID/checksum
  snapshot. Cached audio is never played as a fallback. Reverting to an earlier
  verified state may reuse its still-cached entry. Cleanup errors are reported
  without blocking startup or editing.
- **Corruption recovery.** A cache hit is validated before playback: expected
  size, WAV header/profile, frame count and readability. A missing, truncated,
  unreadable, wrong-format or oversized entry is deleted through the safe
  deletion path and treated as a miss; a fresh preview is scheduled. A
  playback failure also invalidates that entry. If `index.json` is missing,
  corrupt or partially written, it is ignored and rebuilt by scanning valid
  cache filenames and headers; unvalidatable WAVs are deleted. Cache corruption
  never crashes startup, marks a project dirty or blocks export.
- **Eviction.** Default bounds are 1 GiB total and 20 files, LRU by
  `last_used_at` (updated on successful hit and publish). After publish and at
  startup if over a limit, the oldest entries are evicted until both limits are
  satisfied. An entry in use for playback is not evicted during that session.
  A single preview larger than the byte bound (for example a very long project)
  is not persisted in the bounded cache; it is rendered to one ephemeral temp
  WAV outside the persistent cache and removed when superseded or on close.
  A failed eviction delete is skipped and retried at the next cleanup; it never
  fails preview, project save or export.
- **Safe deletion.** All cache deletion goes through one cache-store helper.
  It resolves the cache root and target, rejects any path outside the cache
  root, directories, symlinks/reparse points/junctions and unexpected names,
  and deletes only regular direct children matching cache filenames
  (`<64 hex>.wav`, `index.json`, app temp prefix). It never recursively deletes
  a user path. Deleting cache files (eviction, stale cleanup, corruption
  recovery, a user "Clear preview cache" action, manual deletion while the app
  is closed, or uninstall) affects only cached preview WAVs, index and temp
  files. It **never** affects `production.json` or any other project file,
  library `manifest.json`, original library audio/assets, exports or licence
  reports. Missing entries are treated as cache misses and re-rendered as
  needed. If the cache directory is unavailable or read-only, the cache is
  disabled gracefully; editing, project open/save and export still work.

## 9. Render safety, PCM_16 and atomic output

### 9.1 What 0.98 means

- `peak_ceiling = 0.98` is a **linear sample-peak ceiling** applied to the
  float64 mixed samples before PCM_16 quantisation. It is **not** a true-peak
  (inter-sample) limiter, not an oversampled peak meter and not a brickwall
  limiter.
- Because no oversampling/limiting is performed, inter-sample peaks can exceed
  the sample peak and true peak may be higher than 0.98. The UI/docs state
  this plainly; users needing a delivery true-peak guarantee must check with
  a separate true-peak tool in a later workflow.
- Two passes are mandatory on every preview and export. Pass 1 mixes the
  complete plan at requested gains and measures the maximum absolute float64
  sample. Pass 2 re-mixes the same plan with `g_applied` (section 7.1), so a
  loud mix is globally attenuated rather than clipped per block. No look-ahead,
  limiter, compressor, normalization boost or dither exists in M2.

### 9.2 PCM_16 quantisation and clipping checks

- Pass 2 rejects non-finite samples immediately. For each sample it checks
  `abs(x) <= 0.98 + 1e-12` before quantisation; a larger deviation aborts the
  render (peak-safety failure) rather than clipping.
- Quantisation is explicit and deterministic (not left to a library's implicit
  float-to-PCM conversion):
  `q = floor(x * 32768.0 + 0.5)`, then assert
  `-32113 <= q <= 32113` for the 0.98 ceiling and `-32768 <= q <= 32767` as
  the hard int16 bound. No clamping or wraparound is allowed; any out-of-range
  value aborts. There is no dither.
- Samples are written as little-endian signed 16-bit PCM blocks into a WAV
  header declaring 44,100 Hz, stereo, PCM_16. Frame count is checked against
  `plan.total_frames`; the finished temp file is closed/flushed and its header/
  frame count verified before it can replace the destination.
- Render result carries: frames, rate, channels, subtype, peak before master
  (`peak_raw`), requested master gain dB, applied master gain dB, safety
  attenuation dB, sample peak after (`<= 0.98`), output SHA-256, destination
  path and engine version.

### 9.3 Atomic output and cancellation

- Export renders to a hidden temp file in the destination directory, not to
  the final path. On success: write report temp (section 9.4), `os.replace`
  the WAV temp onto the destination, then `os.replace` the report temp. If
  replacing the WAV fails, the new report is removed if possible; pre-existing
  destination/report are left untouched until replacement succeeds. On any
  error/cancel, both temp files are removed and the destination is unchanged.
  There is no cross-file transaction guarantee against a hard power loss
  between the two replaces; a visible WAV always has its report placed first
  if the process survives, and a leftover unreferenced report is harmless.
- Export snapshots the `MixPlan` and report source facts at start. Edits made
  while export is running do not affect the in-progress output; the render's
  plan/version is shown in the dialog and report. Cancellation (Cancel button
  or app close after confirmation) stops between blocks, writes no final WAV
  or report, and cleans temps. The UI stays responsive; progress uses the same
  stage/fraction model as preview.
- Destination overwrite is confirmed in the UI before rendering. Export never
  adds the result to the library automatically and never changes the project's
  asset references.

### 9.4 Export flow

1. Preflight: resolve/verify every referenced asset; any problem blocks
   export. Build the licence summary for all clip-referenced assets and
   compute `MixPlan`. Licence preflight is enforced in the Qt-free export
   service as well as the UI: any referenced asset with
   `commercial_use == "not_allowed"` produces a blocking problem and export
   never starts, regardless of track mute/solo or any acknowledgement state.
2. Render dialog: choose destination `.wav`, show fixed 44.1 kHz stereo
   PCM_16 summary, sample-peak ceiling explanation, requested master gain,
   licence summary/warnings and attribution obligations. If any referenced
   asset is `not_allowed`, show the blocking error naming the asset(s) and keep
   Render/Export disabled; no acknowledgement control can override it (section
   10.2). If no `not_allowed` asset is present but any referenced asset is
   `conditional` or `unknown`, show the warning block and require the
   acknowledgement checkbox before Render is enabled (section 10). If only
   `allowed` assets are referenced, export is permitted subject to their
   licence conditions; show attribution text and notes if required, without a
   warning checkbox.
3. Render with progress/cancel using the shared pipeline.
4. On success, write the persistent licence report next to the WAV and show
   the result summary (path, duration, applied gain/attenuation, sample peak,
   SHA-256, report path). On failure/cancel/block, show error/status and leave
   no partial output or report.

## 10. Licensing and the persistent licence report

### 10.1 Status meanings (read verbatim, never inferred)

The Studio reads `LicenceInfo` from the active M1 library manifest; it does
not write or reinterpret it. Model/provider names, licence names or asset
types are never used to infer a status. Each status has a fixed export rule:

| `commercial_use` | UI badge / wording | Export enforcement |
| --- | --- | --- |
| `allowed` | “Commercial use: allowed” plus attribution text if required | Export permitted subject to licence conditions. No warning checkbox; attribution text and any licence notes are shown and recorded. |
| `conditional` | “Commercial use: conditional — review notes” plus `commercial_use_notes` | Warning block with notes; explicit acknowledgement required before export is enabled; licence conditions still apply. |
| `not_allowed` | “Commercial use: not allowed — export blocked” | Hard-block export. Render/Export action is disabled and the export service refuses to start. No acknowledgement can override this status. |
| `unknown` | “Commercial use: unknown — not cleared for commercial use” | Clearly marked as not commercially cleared; warning block and explicit acknowledgement required before export is enabled. Acknowledgement does not clear or change the status. |

- **`unknown` is never displayed or described as cleared, safe, permitted or
  commercially usable.** Unresolved/unavailable library assets are also shown
  as not cleared, with the problem reason.
- `LicenceInfo`'s existing fields are copied and shown verbatim: `name`, `url`
  (if any), `commercial_use`, `commercial_use_notes`, `attribution_required`,
  `attribution_text`. If attribution is required, the text is shown; no
  licence text is invented or edited. Unknown licence rows keep their null
  URL/attribution facts. Existing metadata is preserved without inference or
  modification.
- No silent upgrade, downgrade or normalization of status is performed. No
  “commercial use allowed” default is ever applied to imported/generated
  assets here. Editing licence metadata is not part of M2; it remains M1
  import/manifest territory. `not_allowed` can never be converted to another
  status by acknowledgement, notes, UI state or the Studio at all.
- Export permission never grants permission to ignore licence conditions:
  `allowed` and acknowledged `conditional`/`unknown` exports remain subject to
  attribution, notes and the underlying licence.

### 10.2 Export warnings, acknowledgement and hard block

- Warnings cover **all assets referenced by clips in the production**,
  including clips on muted/soloed-out tracks, because they remain part of the
  project. Each entry states whether it is audible in the current mix.
- **Hard block for `not_allowed`:** if any referenced asset has
  `commercial_use == "not_allowed"`, the entire export is blocked. The UI
  disables Render/Export and displays a blocking message naming the asset(s),
  status, notes and attribution obligations. No acknowledgement checkbox,
  override flag or programmatic acknowledgement can enable or bypass it; the
  export service repeats the check before building/rendering and returns a
  typed blocking problem. No WAV, temp output or licence report is produced.
  The only way to export from the Studio is to remove every clip referencing
  the blocked asset; changing library licence metadata is outside the Studio
  and remains M1 manifest/import territory.
- **Warnings for `conditional` and `unknown`:** when no `not_allowed` asset is
  present, the render dialog shows grouped warnings with asset IDs/filenames,
  status, notes and attribution obligations. `unknown` carries the explicit
  phrase “not cleared for commercial use”. The Render button remains disabled
  until the user ticks “I have reviewed these licence warnings”. The report
  records `warnings_present: true` and `warnings_acknowledged: true` when
  checked, while recording each asset's status and metadata verbatim. This is
  an application acknowledgement, not a signature, clearance or legal
  opinion.
- **`allowed`:** no warning block or acknowledgement checkbox is shown;
  export is permitted subject to licence conditions, with required attribution
  and any notes displayed and recorded.
- The export dialog is not a legal opinion; text says licence facts come from
  the library manifest and must be verified independently.

### 10.3 Persistent licence report

Every **successful final export** writes a versioned UTF-8 JSON file next to
the WAV: `mix.wav` → `mix.licence-report.json` (same base name, atomic
replace, never written for preview, failure, cancel or a `not_allowed` block).
It is a snapshot record, not an input to playback/rendering, and is never
regenerated automatically if the manifest later changes.

Report content (version 1):

- `licence_report_version: 1`, `generated_at` UTC timestamp, report generator
  app/engine version, `production_id`, title, template ID.
- Output facts: filename, SHA-256, frames, `duration_seconds` derived as
  `frames / 44100`, 44,100 Hz, stereo, PCM_16, sample-peak ceiling; render
  facts: raw peak, requested master gain dB, applied master gain dB, safety
  attenuation dB, sample peak after.
- One entry per distinct referenced asset, ordered by first appearance
  (track order, clip order): `asset_id`, `asset_sha256` snapshot, manifest
  filename/title, asset type, provider/model name/version, the complete
  `licence` object copied verbatim from the manifest (name, URL, commercial
  use, notes, attribution required/text), and usage (`track_ids`, `clip_ids`,
  `total_clip_frames`, `audible_at_render`).
- Summary counts by commercial-use status, count of distinct referenced
  assets, attribution-required count, `warnings_present`,
  `warnings_acknowledged`, and the warning texts shown (including the
  “unknown — not cleared for commercial use” wording). A `not_allowed` asset
  never appears in a report because export is blocked before rendering.
- The report is persistent project output; deleting it is the user's choice.
  M2 does not write licence information into `production.json`, does not
  rewrite manifest facts, and does not include library paths in the report
  beyond filenames.

## 11. Application reliability

### 11.1 Playback when no backend is available

- `app/playback/service.py` attempts backends in fixed order: `miniaudio`
  primary, then `sounddevice` (with `soundfile` for WAV reading). Import
  failures, missing devices and initialisation errors are caught and converted
  to a typed `PlaybackUnavailableError` with a reason; they never crash the
  app or spawn background servers.
- If neither backend is usable, or there is no output device: playback is
  unavailable. The UI disables transport controls with a clear status/tooltip
  (“Playback unavailable on this system — offline rendering still works.”).
  No preview render is scheduled while no playback backend is available; the
  user can still edit, save, and export. A manual retry/restart may re-detect a
  device, but M2 does not hot-plug or promise live device recovery.
- If playback fails mid-play, stop, show the error, mark the backend
  unavailable for the session, and keep preview cache/export intact. Tests use
  a fake backend and an import-blocked environment; real device playback is
  checked manually on the Windows laptop.

### 11.2 Offline rendering without an audio device

- `app/audio/renderer.py` imports only core/audio/numpy/soundfile/soxr (no
  playback or audio-device module). Export success is independent of
  `miniaudio`/`sounddevice`/device enumeration. Automated tests run export
  with playback modules blocked and without opening any audio device. The
  renderer writes to a user-selected file path; no device is required.

### 11.3 File-watcher behaviour for the Studio's own saves

- The Studio watches the open `production.json` (and its parent directory for
  atomic-replace notifications) with `QFileSystemWatcher`, filtering events
  to the exact project filename; hidden temp files are ignored.
- After a successful save, the controller records the new content SHA-256 as
  the expected fingerprint and updates the watch path. Watcher events are
  debounced (about 250 ms), then the disk file's SHA-256 is compared with the
  expected fingerprint. **If equal, the event is attributed to our own save
  and ignored** — no reload, prompt or dirty-state change. This content-based
  check is used instead of a fragile timer-only suppression.
- If the disk fingerprint differs from both the expected fingerprint and the
  current in-memory saved fingerprint, the file was changed externally:
  prompt Reload from disk (discards unsaved in-memory edits), Keep editing
  (external change remains on disk; next save asks again), or Save As. No
  silent merge or overwrite. External deletion is treated the same way: prompt
  and do not silently recreate until the user chooses Save/Save As.
- Before every save, the same fingerprint check prevents overwriting an
  external modification. Reload refreshes the model and resets undo/redo
  history to the loaded file. After Save As, the watcher moves to the new
  path. Tests drive the watcher/handler under Qt offscreen and verify no
  spurious prompt after own save, prompt after external edit, and reload
  behavior.

### 11.4 Undo/redo semantics

- Implementation: immutable `Production` values plus a pure-Python history of
  reversible commands/snapshot entries in `app/studio`. Every UI mutation
  goes through a validated command; invalid commands change nothing and add
  no history. History is supplied to the UI as labels/can-undo/can-redo; Qt is
  not imported by the history code.
- **History rules:** initial `new`/open starts empty; a new edit after undo
  clears redo; cap 100 entries; undo/redo leaves the library and disk
  untouched (only in-memory model + dirty state); dirty means current model
  differs from the last saved snapshot, so undo back to the saved point marks
  clean. Save does not clear the stack. External reload resets the stack.
- **Templates:** `New from template` creates a new document with a fresh empty
  history (no undo across documents). M2 has **no** `Apply Template` command
  for an existing production: templates never replace or merge into the open
  project's tracks, settings or direction defaults. Selective template
  application can be considered in a later milestone (section 12).
- **Relinking:** each relink is one undoable command (a multi-selection relink
  is one grouped command). It updates only the selected clip reference fields
  after validation; undo restores the original `asset_id`/`asset_sha256` and
  any resulting problem status. Undo/redo never needs the library to be
  available.
- **Grouped edits:** composite commands (multi-move, multi-delete, paste,
  auto-extend duration when dropping past the end, trimming,
  swapping/relinking multiple clips) are atomic: all child changes apply or
  none do, and undo/redo treats them as one step.
- **Interaction coalescing:** a continuous drag/slider gesture updates the
  model live for feedback but commits one coalesced history entry at gesture
  end; Esc cancels the gesture back to the pre-gesture snapshot with no
  history entry. Text edits coalesce per focus session. The UI marks undo/redo
  availability accordingly.

### 11.5 Save/open interactions

- Open validates first, then installs the model, resets history, sets clean
  state and starts watching.
- Save failure (permissions/disk) leaves the previous file and dirty state
  unchanged and shows the error. Save As to a new path updates fingerprint,
  watcher and recent-files setting. Window/panel/zoom state lives only in
  `QSettings`.

## 12. Templates, panels and timeline scope (retained, refined)

### Templates (`template_id`)

| Template | Default tracks (order) | Default duration (canonical frames @ 44,100 Hz) |
| --- | --- | --- |
| `cinematic` | Music, Narration, Ambience, SFX | 5,292,000 (120 s) |
| `nature` | Ambience bed, Nature details, Music, Narration, SFX | 3,969,000 (90 s) |
| `documentary` | Narration, Music, Ambience, SFX | 5,292,000 (120 s) |
| `meditation` | Ambience, Music, Narration, SFX | 7,938,000 (180 s) |
| `podcast` | Narration, Music, SFX, Ambience | 2,646,000 (60 s) |

Each template sets track names/roles/order, default role gain/pan, canonical
`duration_frames`, `template_id`, and complete default Creative Direction
blocks. No audio, model references or network actions are included. Durations
are defaults, not constraints; every role is optional and empty/narration-only
projects are valid.

**M2 templates create new projects only.** They are available through the New
Project / New from template flow and produce a fresh document with fresh empty
history. There is no Apply Template action on an existing production, no
full-layout replacement and no merge of template tracks/directions into an open
project. Selective application of template elements (for example adding one
template track or copying direction defaults without replacing the project) is
explicitly deferred and can be considered in a later milestone; it is not part
of M2 architecture or tests.

### Inspector panels

- Always: read-only asset card (ID, filename, provider/model, probed facts,
  checksum prefix), licence badge/notes/attribution, clip gain/pan/fades,
  timing fields and track gain/pan/mute/solo.
- Creative Direction sections keyed by selected clip's track role: Music,
  Narration, Ambience, SFX; Stem/Other shows generic notes only. When no clip
  is selected, the selected track's `default_direction` is editable; new
  clips copy it.
- The asset library panel filters by role/type and search, shows licence
  badges, supports drag/Add to compatible track, refresh, and an **Import
  Audio…** dialog reusing M1 `import_audio_file` (unknown licence default,
  same validation/duplicates/errors). No job-pack UI in M2.

### Basic timeline (M2)

- Included: vertical track lanes with headers/role colour/mute/solo, time
  ruler displayed in seconds derived from canonical frames, zoom/scroll,
  custom-painted clip blocks, add from library to compatible role track,
  select/drag/snap/trim/delete track or clip, playhead click-seek, transport,
  project duration control (stored as canonical frames), explicit
  unresolved-asset styling, undo/redo.
- Deferred: waveform display/rendering and waveform/peak caches, time-stretch/
  pitch, automation, effects/EQ/compression, recording/MIDI, crossfade editor,
  loop/scrub tricks, streaming mix monitoring.

## 13. V3 compatibility (updated for M2)

V3 remains read-only and untouched. Nothing below is imported or copied from
the V2/V3 tree; adapted code, if approved, is written fresh in V4 and covered
by V4 tests.

| V3 component | M2 decision | Compatibility notes / changes |
| --- | --- | --- |
| `project.py` | Concept only | Strict immutable JSON + atomic save are adopted in new V4 `production`; V3 raw-path `Clip.source`, fixed 44.1 kHz, no roles/IDs/checksums/dB/track pan/solo mean it is not schema-compatible. |
| `timeline.py` | Adapt timing rules only | V4 stores canonical integer 44,100 Hz audio frames in `production.json` (no seconds timing fields), with immutable spans, explicit duration and clip-ID edits reimplemented in new V4 `production`. Seconds are UI display only with one exact decimal round-half-up conversion on input; V3's seconds-based project/timeline shapes are not reused. |
| `mixer.py` | Adapt algorithm into V4 `app/audio/mixer.py` in M2B | Bounded float64 stereo blocks, SOXR streaming and exact frame mapping are the basis. V4 changes: takes verified `MixPlan` paths and canonical 44,100 Hz source/timeline frames; maps canonical source ranges to native source positions with one exact-ratio helper; separate mono equal-power vs stereo balance pan laws; dB gains; track gain/pan/mute/solo; linear fades; explicit V4 result types. |
| `renderer.py` | Adapt two-pass logic into V4 `app/audio/renderer.py` in M2B | V3 two-pass attenuation-only safety/atomic replace are reused as ideas; V4 adds dB master gain semantics, explicit PCM_16 quantiser/clipping checks, 0.98 sample-peak wording, progress/cancel and licence report orchestration. |
| `engine.py` | Playback backend concept only | M2 plays a cached preview WAV via a V4 `PlaybackBackend` with optional miniaudio/sounddevice; no device is required for export. |
| V3 requirements | Reference | Candidate M2 deps listed in section 14; exact pins fixed only by the compatibility gate. |

## 14. Dependencies and Windows Python 3.11 compatibility gate

Target platform: **Windows 10/11 x64, CPython 3.11 (64-bit)**. No Python 3.12+,
32-bit or other-OS guarantee in M2. The M1 runtime stays stdlib-only; M2 adds
audio/mixing and UI packages after approval.

### Read-only environment inventory (2026-12-26)

This build machine is Windows 10 x64 (10.0.19045) with CPython 3.11.9. Its
global Python currently has (read-only check; **no package was installed for
this proposal**): `PySide6 6.12.1`, `shiboken6 6.12.1`, `PySide6_Essentials
6.12.1`, `numpy 2.4.6`, `soundfile 0.14.0`, `miniaudio 1.73`, `sounddevice
0.5.6`, `cffi 2.1.1`, `pytest 9.2.0`. **Missing:** `soxr`, `pytest-qt`. These
facts are an inventory, not a claim that M2 compatibility has been tested.

### Candidate requirements (to be written only after approval)

```text
# UI (choose one; prefer Essentials)
PySide6-Essentials>=6.8,<7
# audio/mixing/rendering
numpy>=1.26,<3
soundfile>=0.12,<1
soxr>=0.5,<1
# optional playback
miniaudio>=1.61,<2
sounddevice>=0.4,<1
# tests only
pytest>=8,<10
pytest-qt>=4.4,<5
```

`PySide6` full 6.12.1 is installed here and is an acceptable fallback if the
Essentials distribution cannot resolve cleanly; only `QtCore`, `QtGui`,
`QtWidgets` and SVG icon support are used. No WebEngine/QML/Addons, no AI
packages, no cloud SDKs.

### Compatibility gate (must pass before M2A feature code is accepted)

1. Create a V4-local `.venv` with CPython 3.11.9; install the candidate set
   into it only; record exact resolved versions (constraints/lock file and
   `pip freeze` summary) in `docs/m2_dependency_compatibility.md`.
2. Verify at least: `PySide6` Widgets import and an offscreen `QApplication`
   window with SVG icon load; `numpy`/`soundfile`/`soxr` import plus a FLAC/WAV
   decode + streaming resample smoke case; `miniaudio` and `sounddevice`
   import/availability error handling with each missing/blocked; `pytest` +
   `pytest-qt` collection.
3. Run the complete M1 suite plus new M2 tests under Windows 3.11.9 with
   `QT_QPA_PLATFORM=offscreen`; run at least one real window/playback/export
   check manually on the target laptop. Record results and known device
   caveats before M2A review.
4. If `soxr` or `pytest-qt` has no usable CPython 3.11 Windows wheel, stop and
   report the incompatibility rather than silently substituting a different
   resampler/tool. Pin exact versions only after this gate passes.

## 15. Milestone 2 boundaries and gates

### M2A — Foundation and editor (no audio playback/rendering yet)

- `schemas/production.schema.json`; strict `app/production` models, canonical
  integer 44,100 Hz frame timing (no seconds fields), direction blocks,
  new-project-only templates, atomic IO/fingerprint; schema/document tests.
- `app/studio` session/controller/commands/problems/resolver and licence
  summary model with `allowed`/`conditional`/`unknown`/`not_allowed`
  enforcement policy; unresolved-asset handling (read-only library); no relink
  writes to library; no Apply Template command for existing projects.
- PySide6 UI shell/theme, library panel + Import Audio dialog, Creative
  Direction panels, basic multitrack timeline with seconds display derived from
  frames, duration control, save/open, external-change handling/watcher,
  undo/redo, transport/preview/render buttons present but disabled/inactive
  until M2B. New-from-template creates only new documents.
- Headless domain tests and Qt offscreen smoke/binding/watcher tests; M1 tests
  remain green. Dependency compatibility gate passed. Record M2A baseline rows
  of the performance measurement plan (startup, idle RAM/CPU, timeline
  responsiveness; section 4).

### M2B — Audio pipeline

- `MixPlan`/mixer/renderer, canonical source-range mapping, explicit
  PCM_16/ceiling/quantisation checks, progress/cancel, atomic WAV export.
- Preview cache/key/stale/progress/cancel + cache lifecycle tests (stale
  cleanup, corruption recovery, eviction, safe deletion never touching
  projects/library); playback backend service and UI transport;
  playback-unavailable behavior; export dialog/licence warnings +
  acknowledgement + persistent licence report + `not_allowed` hard-block tests
  at service and UI level.
- Preview/export byte-identity tests, pan/fade/mute/solo/gain tests, render
  safety tests, no-device export test, baseline performance measurements
  recorded per section 4 and manual Windows laptop verification.

### Out of scope for all of Milestone 2

AI generation, model downloads/runtime, notebook execution, job-pack creation
UI/workers, waveform display/rendering and waveform/peak caches, real-time
streaming preview, partial-range preview UI, effects/EQ/compression/automation,
time-stretch/MIDI/recording, video FPS/timebase/timeline support, selective or
in-place template application, plugins, multi-window/mobile/web, changes to M1
manifest/job/result schemas, changes to V2 or V3, and any paid/cloud service.

## 16. Remaining unresolved technical issues

The five decisions from this revision are fixed in the architecture above:
canonical 44,100 Hz integer frames, licence enforcement (including the
`not_allowed` hard block), new-project-only templates, the performance
measurement plan, and the bounded persistent preview cache with safe deletion.
The following items remain open for later approval or verification; none is a
claim of untested behaviour:

1. **Exact dependency pins / UI distribution:** `PySide6-Essentials` 6.12.1 vs
   full `PySide6` 6.12.1, and `soxr`/`pytest-qt` availability, are decided by
   the compatibility gate above. No M2 package is declared tested until that
   gate passes.
2. **Target laptop identity and acceptance thresholds:** the baseline
   measurement plan and metrics are fixed in section 4, but the exact target
   laptop hardware details must be recorded and acceptance thresholds agreed
   after actual baseline measurements are taken. No numeric performance
   guarantee is claimed before that.
3. **Non-44.1 kHz source frame mapping:** the canonical 44,100 Hz contract,
   `floor(n * 44100 / r)` source-length rule and exact `clip_frames` output are
   fixed, but the SOXR streaming count/seek mapping must be verified by M2B
   tests (including trim/reload and non-integer rate ratios) before it is
   declared implemented.
4. **M2B dependency/runtime validation:** exact resampler, audio-backend and Qt
   versions remain subject to the compatibility gate and manual Windows laptop
   verification; no device or wheel behaviour is assumed tested.

## 17. Documentation revised in this pass

- This file: `docs/m2_architecture.md` - revised to apply the five decisions:
  canonical integer 44,100 Hz frames for project duration, clip positions,
  source ranges and fades (with future video FPS/timebases kept separate);
  licence enforcement with `not_allowed` hard block; new-project-only
  templates; baseline low-spec measurement plan and honest unmeasured record;
  preview cache stale cleanup, corruption recovery, eviction and safe deletion.
- `docs/architecture.md`: M1-as-built status note and M2 pointer updated to the
  revised proposal awaiting approval; M1 content unchanged.
- `docs/v3_reuse_assessment.md`: M2 sequencing updated to canonical integer
  frame timing and new-project-only templates; V3 remains untouched.
- `README.md`: status note and documentation map updated to the revised M2
  proposal.

No application code, JSON schema, requirements/dependency file or test file was
modified; no V2 or V3 file was modified. M1 remains at 183 passing tests.
