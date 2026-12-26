# V4 Milestone 1 architecture (as built)

> **Current status:** Milestone 1 is approved and built (183 passing tests).
> Milestone 2 (standalone desktop Studio) is **not implemented**. Its revised
> architecture proposal in [`m2_architecture.md`](m2_architecture.md) applies
> the five approval decisions: canonical integer 44,100 Hz audio frames (UI
> seconds display only), a non-overridable `not_allowed` export hard block,
> new-project-only templates, a baseline low-spec measurement plan and a
> bounded preview cache with safe deletion. It awaits approval. The Phase 0
> model experiment is deferred. The Milestone 1 record below remains the
> as-built description of the current code.

## Scope and non-goals

Milestone 1 builds the offline foundation for **Abundance Sound Studio V4**:

- a versioned audio **asset manifest** with provenance and licence facts;
- **job packs** for batch generation instructions (create, validate, safely
  extract);
- a **result pack** contract plus verification and atomic local-library import;
- manual audio import with conservative unknown-licence defaults;
- JSON schemas, Phase 0 notebook templates, an example job pack, tests and docs.

It deliberately does **not** include: PySide6/any UI, timeline editor, audio
playback engine, mixer/renderer integration, an AI assistant, model runtime,
model downloads, public generation servers, tunnels, background notebook
services, paid APIs or any cloud billing. The desktop foundation runs offline
using the Python 3.11 standard library.

Milestone 1 was built at `C:\abundance india\abundance_sound_studio_v4`.
V2 and V3 were inspected read-only and left untouched; see
[`v3_reuse_assessment.md`](v3_reuse_assessment.md).

## Directory map

```text
abundance_sound_studio_v4/
├── app/
│   ├── __init__.py, __main__.py, cli.py   Milestone 1 CLI (python -m app)
│   ├── core/
│   │   ├── constants.py                   Versions, enums and size/count limits
│   │   ├── errors.py                      Exception hierarchy
│   │   ├── validation.py                  Small explicit field validators
│   │   ├── utils.py                       IDs, UTC timestamps, SHA-256, strict JSON, atomic writes
│   │   ├── archives.py                    Safe ZIP member-name checks
│   │   └── ziputil.py                     Bounded ZIP inspection/read/stream and deterministic write
│   ├── project/
│   │   ├── manifest.py                    LicenceInfo, Checksum, AudioAsset, AssetManifest
│   │   └── __init__.py
│   ├── audio/
│   │   ├── probe.py                       AudioInfo + WAV/soundfile probing
│   │   ├── verify.py                      Checksum + probed metadata verification
│   │   └── __init__.py
│   ├── jobs/
│   │   ├── jobpack.py                     ModelPreference, AssetRequest, JobSpec, pack I/O
│   │   ├── result_pack.py                 ResultMeta, ResultPack, write/validate/verify/extract
│   │   └── __init__.py
│   ├── library/
│   │   ├── library.py                     AssetLibrary, stored_filename, transactional store
│   │   └── __init__.py
│   └── importer/
│       ├── manual.py                      Manual audio import
│       ├── result_import.py               Verified result import + ImportReport
│       ├── _common.py
│       └── __init__.py
├── schemas/
│   ├── asset_manifest.schema.json
│   ├── job_pack.schema.json
│   └── result_pack.schema.json
├── notebooks/{ace_step,stable_audio,chatterbox,kokoro}/phase0_*.ipynb
├── examples/morning_in_the_himalayas/
├── tests/
├── docs/
├── requirements.txt, requirements-dev.txt, pytest.ini, .gitignore
└── README.md
```

The folder split is deliberate: `core` has no dependency on other app
packages; `audio` depends on `core` and (for verification) `project`;
`project` depends on `core`; `jobs` depends on `core`, `project` and `audio`;
`library` depends on `core`, `audio` and `project`; `importer` composes
`library`, `jobs` and `audio`; `cli` composes all of them. `library` never
imports `importer`, and `jobs` never imports `library`/`importer`.

## Core design decisions

1. **Stdlib-only runtime.** WAV files are probed with `wave`; JSON, ZIP,
   hashing, timestamps and CLI use the standard library. `soundfile` is an
   optional import for FLAC/OGG/MP3 or float/extensible WAV. No third-party
   validation framework is required.
2. **Frozen, explicit models.** `LicenceInfo`, `Checksum`, `AudioAsset`,
   `AssetManifest`, `ModelPreference`, `AssetRequest`, `JobSpec`, `ResultMeta`
   and `ResultPack` are frozen dataclasses. Constructors validate immediately;
   `from_dict` rejects missing, unknown or mistyped fields. Nothing is silently
   repaired.
3. **Licence facts are conservative by construction.** The default and
   zero-argument `LicenceInfo()` is `name="unknown"`, `commercial_use="unknown"`,
   null URL/attribution facts. An unknown licence cannot assert
   `allowed`/`conditional`/`not_allowed`, cannot have a URL and must leave
   attribution undecided. Unknown is never treated as permission.
4. **Versioned documents with strict readers.** Manifest `manifest_version=1`,
   job `job_version=1`, result `result_version=1`. Readers reject unknown
   fields and non-standard JSON constants (`NaN`, `Infinity`) and require
   timezone-aware ISO-8601 timestamps, normalized to UTC `Z`.
5. **Atomic persistence.** JSON manifests and library audio copies are written
   via same-directory temporary files and `os.replace`. Job/result ZIPs are
   built in a temporary file and atomically replaced. Result extraction stages
   files in a private folder and moves them into place only after every check
   passes.
6. **No `extractall` on untrusted archives.** V4 inspects ZIP directories
   first, validates each member name, and then reads/streams only expected
   members with bounds:
   - job packs: at most 1,000 entries / 10 MiB expanded; only `job.json`,
     optional `README.txt`, and `prompts/<asset_id>.txt`; no directories,
     duplicates, encryption, absolute paths, drive letters, backslashes,
     `.`/`..` segments or other traversal forms.
   - result packs: at most 256 entries / 2 GiB expanded; root-level files only
     (`result.json`, `manifest.json`, and completed audio files, each up to
     512 MiB); metadata JSON limits (5 MiB manifest, 512 KiB result); no
     extra, missing, duplicate or unsupported members. Audio extensions are
     `.wav`, `.flac`, `.ogg`, `.mp3`, then the actual file must probe as audio.
   - extraction paths are resolved and checked to stay inside the destination.
7. **Deterministic archives.** Fixed ZIP timestamps (`1980-01-01 00:00:00`),
   fixed Unix permissions, static entry order and deflated text / stored audio
   make job packs and result packs byte-stable for identical inputs.
8. **Content duplicate detection.** SHA-256 is mandatory for active assets.
   The library rejects a repeated asset ID or a repeated SHA-256 against
   existing assets and within a batch/result pack. Duplicate content is an
   error, never a silent skip. Failed/cancelled records are metadata-only.
9. **Transactional library updates.** A batch import verifies every file,
   checks duplicates and stray target files first, copies all files, then
   atomically replaces `manifest.json`. On any failure, files copied by that
   call are removed and the previous manifest stays. (A hard process crash
   between copies and manifest replacement can leave orphan files; they are
   not referenced by the manifest and will be reported as stray collisions if
   ever targeted again.)
10. **No implicit model or platform coupling.** Job packs store model
    preferences as data only. `app` has no model imports, no network code, no
    server, no download code and no package installation code.

## Data flows

### Manual import

```text
source audio
  -> extension check (.wav/.flac/.ogg/.mp3)
  -> probe audio facts (stdlib WAV; optional soundfile for others)
  -> SHA-256
  -> build manual AudioAsset (provider="manual", no job/model/seed,
     licence = explicit caller licence or LicenceInfo.unknown())
  -> AssetLibrary.store_verified_asset()
       -> re-probe + checksum verify
       -> reject duplicate asset ID / SHA-256 / stray target
       -> atomic copy to audio/<asset_id>__<sanitised-name>.<ext>
       -> atomic manifest.json update (rollback copied file on failure)
```

### Job pack create / validate / extract

```text
build_job_spec(...) or create_job_pack(...)
  -> fixed/unique IDs, model preferences cover every request asset_type
  -> job.json (prompts referenced, not inline) + README.txt + prompts/<id>.txt
  -> deterministic atomic ZIP

read_job_pack(path) / validate_job_pack(path)
  -> bounded ZIP directory inspection and member-name checks
  -> read job.json, README.txt, prompt files (bounded, strict UTF-8/JSON)
  -> JobSpec validation + exact member-set cross-check

extract_job_pack(path, destination)
  -> validate fully first (no output on invalid input)
  -> resolve each known member below destination and write atomically
```

### Result pack write / verify / import

```text
write_result_pack(path, manifest, result_meta, audio_files)
  -> manifest + ResultMeta validation
  -> result job_id agrees with every generated manifest asset
  -> all completed files supplied, verified (SHA-256 + probed metadata)
  -> reject duplicate SHA-256, root-only audio names, unsupported extensions
  -> deterministic atomic ZIP: result.json, manifest.json, audio files

validate_result_pack(path, job_pack=None)
  -> metadata/archive-level validation only (no audio decoding)
  -> manifest assets generated, same job_id, at least one completed asset
  -> exact member set; optional job binding:
       job_pack_checksum, request IDs, per-request take counts, asset types,
       provider/model name/version, prompt text, fixed seeds

verify_result_pack(path, job_pack=None)
  -> validate_result_pack + extract to temp + SHA-256 & audio metadata checks
     + duplicate-content check within the pack

extract_result_pack(path, destination, job_pack=None)
  -> validate -> extract to private staging folder -> verify all -> move files

import_result_pack(library, path, job_pack=None)
  -> validate -> extract to temp -> full verify
  -> rename manifest filenames to library convention
  -> AssetLibrary.store_verified_assets() (duplicate checks + rollback)
  -> ImportReport(imported completed assets, inactive failed/cancelled records)
```

The job pack is **not required** to validate a result pack, but supplying it
enables the full binding checks. When a job-pack path is given and
`result.json.job_pack_checksum` is present, the SHA-256 of the job-pack archive
must match. A `JobSpec` object can be given instead of a path for all binding
checks except the archive-byte checksum (a spec has no ZIP bytes).

## Controlled vocabularies (version 1)

| Concept | Values |
| --- | --- |
| Asset type | `music`, `narration`, `ambient`, `sfx`, `stem`, `other` |
| Source kind | `manual_import`, `generated` |
| Generation status | `imported`, `completed`, `failed`, `cancelled` |
| Commercial-use status | `allowed`, `conditional`, `not_allowed`, `unknown` |
| Checksum | `sha256` only |
| Allowed audio extensions | `.wav`, `.flac`, `.ogg`, `.mp3`; maximum 2 channels |

## Error hierarchy

```text
AssError
├── ValidationError (ValueError)
│   ├── ManifestError
│   └── JobPackError
└── AudioImportError
    ├── UnsupportedAudioError
    ├── AssetVerificationError
    ├── ChecksumMismatchError
    ├── ImportArchiveError
    └── DuplicateAssetError (carries existing_asset_id)
```

CLI catches `AssError`/`OSError`, prints `error: ...` to stderr and returns 1;
successful commands print JSON to stdout and return 0. Invalid CLI arguments
use argparse's exit code 2.

## Dependencies

- **Runtime:** Python 3.11+ standard library only for Milestone 1. Optional
  `soundfile>=0.12` enables FLAC/OGG/MP3 and float/extensible WAV probing and
  import; all other formats fail clearly without it.
- **Development/tests:** `pytest>=8` only (`requirements-dev.txt`).
- **Not installed/required for Milestone 1:** numpy, torch, diffusers,
  transformers, PySide6, miniaudio, sounddevice, soxr, notebook runtimes,
  model weights. Notebook dependencies are installed only inside a temporary
  approved batch environment in a later phase.

## Limitations and next milestone

Milestone 1 limitations are intentional:

- No audio generation, model runtime, job execution worker or notebook
  execution. Notebook templates stop at a Phase 0 gate.
- No UI, timeline, editor, mixer, renderer, playback or project format beyond
  the asset manifest.
- Job format v1 has no dedicated fields for voice, language, speaker prompt,
  speed, planner or offload options; those are preferences/notes only.
- Result take accounting maps each result record to a request via
  `request_asset_id`; request IDs themselves are not reused as result asset
  IDs. A result pack with only failed/cancelled records is rejected as having
  no completed audio.
- Manifest channels are not capped at 2 at schema level, but probing/import
  rejects anything other than mono/stereo. Only formats that actually probe
  are accepted; `.m4a`, `.aac`, `.aiff`, `.opus` etc. are rejected.
- Library updates are atomic at the manifest level with rollback on handled
  errors, not a crash-consistent two-phase transaction.
- Model facts and licence summaries in docs/notebooks were checked against
  official sources on 2026-12-26 and are not legal advice; re-verify before any
  run or release.

The Phase 0 batch worker/model experiment is deferred by the user's direction;
it is not part of Milestone 2 and needs a separate later approval. The next
planned work is Milestone 2: the standalone desktop Studio (production
project format with canonical integer 44,100 Hz audio frames, new-project-only
templates, Creative Direction panels, basic timeline, preview/export and
licence reporting with `not_allowed` export hard block). Its revised
architecture proposal is [`m2_architecture.md`](m2_architecture.md); see
[`v3_reuse_assessment.md`](v3_reuse_assessment.md) for how V3 concepts would
be adapted only inside new V4 code. No Milestone 2 code, schema, dependency or
test file has been written yet.
