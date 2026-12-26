# Abundance Sound Studio V4

**Milestone 1 - offline asset, job-pack and import foundation.**

> **Current status:** Milestone 1 is approved. Milestone 2 implementation has
> not started; the revised architecture proposal (standalone desktop Studio)
> is in [`docs/m2_architecture.md`](docs/m2_architecture.md) and awaits
> approval. It applies the five approval decisions: canonical integer
> 44,100 Hz audio-frame timing, non-overridable `not_allowed` export hard
> block, new-project-only templates, a baseline low-spec measurement plan and
> a bounded preview cache with safe deletion. The Phase 0 model experiment is
> deferred.

This repository is a new, modular Python 3.11 foundation for an independent
Abundance Sound Studio V4. Milestone 1 defines and tests the data contracts
that later generation, editing and mixing work will depend on:

- a versioned **asset manifest** with provenance, audio facts, checksums and a
  conservative licence model;
- **job packs** for batch-generation instructions (create, validate, safely
  extract);
- **result packs** with checksum/metadata verification and job binding;
- a local **asset library** with duplicate detection and transactional import;
- manual audio import, including explicit `unknown` licence defaults;
- JSON Schemas, an example job pack, Phase 0 notebook templates, docs and
  tests.

Milestone 1 deliberately stops here for approval. It does **not** include a
PySide6/UI, timeline editor, playback engine, mixer, renderer, AI assistant,
model runtime, model download, public generation server, tunnel, background
notebook service, paid API or cloud billing. The desktop foundation works
offline and its runtime is standard-library-only.

Existing V2/V3 were inspected read-only and remain untouched; see
[`docs/v3_reuse_assessment.md`](docs/v3_reuse_assessment.md).

## Quick start

Use Python 3.11 from this folder (`py -3.11` on Windows; `python3.11`
elsewhere). Nothing needs to be installed to run the app itself.

```powershell
# Validate and extract the example job pack
py -3.11 -m app validate-job-pack examples/morning_in_the_himalayas/morning_in_the_himalayas_job_pack.zip
py -3.11 -m app extract-job-pack examples/morning_in_the_himalayas/morning_in_the_himalayas_job_pack.zip examples/morning_in_the_himalayas/job_pack

# Import an existing WAV (licence defaults to an explicit unknown)
py -3.11 -m app import-audio path\to\song.wav --library library --asset-type music

# Validate and re-check the local library
py -3.11 -m app validate-manifest library\manifest.json
py -3.11 -m app verify-library --library library

# Rebuild the deterministic example job pack (optional)
py -3.11 examples/morning_in_the_himalayas/build_example.py
```

Successful CLI commands print JSON and return exit code `0`; domain or I/O
errors print `error: ...` to stderr and return `1`; invalid command arguments
return `2`. The CLI never installs packages or calls a model.

### Result packs

No model was run for Milestone 1, so the example has no result pack.
`app.jobs.result_pack.write_result_pack(...)` is the contract for a future
worker, and the CLI can validate, verify, extract and import a real result:

```powershell
py -3.11 -m app validate-result-pack results.zip --job-pack pack.zip
py -3.11 -m app verify-result-pack results.zip --job-pack pack.zip
py -3.11 -m app extract-result-pack results.zip extracted_results --job-pack pack.zip
py -3.11 -m app import-result-pack results.zip --library library --job-pack pack.zip
```

`validate-result-pack` checks archive layout and JSON metadata only. Use
`verify-result-pack`, `extract-result-pack` or `import-result-pack` to also
check SHA-256 checksums, probed audio facts, duplicate content and job binding.

## Tests

Tests cover manifest validation, required/optional metadata, the unknown
licence rule, job-pack creation/validation/extraction, result-pack checksums
and metadata, duplicate asset detection, unsupported files, CLI behaviour,
schema/document alignment and the notebook templates' safety constraints.

```powershell
# Runtime is stdlib-only; pytest is the only test dependency
py -3.11 -m pytest -q
```

Last run in this build environment (Python 3.11.9, pytest 9.x): **183 passed**.
See [`requirements.txt`](requirements.txt) (no required packages; optional
`soundfile` documented) and [`requirements-dev.txt`](requirements-dev.txt).
The tests use only files under this V4 folder for writes and fixtures.

## Project layout

```text
abundance_sound_studio_v4/
  app/
    core/       constants, errors, validators, hashing/JSON/timestamp utilities, safe ZIP tools
    project/    LicenceInfo, Checksum, AudioAsset, AssetManifest, load/save
    audio/      audio probing (stdlib WAV; optional soundfile) and asset verification
    jobs/       job-pack and result-pack models, archive creation, validation, extraction
    library/    AssetLibrary layout, stored filenames, duplicate checks, transactional store
    importer/   manual import and verified result-pack import
    cli.py      python -m app commands
  schemas/      asset_manifest.schema.json, job_pack.schema.json, result_pack.schema.json
  examples/     morning_in_the_himalayas/ example job pack + deterministic builder
  notebooks/    Phase 0 templates for ACE-Step, Stable Audio, Chatterbox and Kokoro
  docs/         architecture, manifest/job/result design, Phase 0 guide, V3 assessment
  tests/        pytest suite
  requirements.txt, requirements-dev.txt, pytest.ini, .gitignore
```

## Manifest in brief

A manifest is strict JSON (`manifest_version: 1`, `assets: [...]`). Every
asset has all 18 fields, including:

`asset_id`, `job_id`, `request_asset_id`, `filename`, `asset_type`,
`source_kind`, `provider`, `model_name`, `model_version`, `prompt_or_text`,
`seed`, `licence`, `created_at`, `sample_rate`, `channels`,
`duration_seconds`, `checksum`, `generation_status`.

Key rules:

- IDs are unique; SHA-256 digests identify file content.
- Manual imports record `source_kind: "manual_import"`, `provider: "manual"`,
  `generation_status: "imported"` and `null` job/model/seed facts.
- Generated assets record the job, provider, model name/version, exact prompt
  or narration text, and for results `request_asset_id` to map back to the job.
- Active assets (imported/completed) require a filename, checksum, sample rate,
  channels and duration. Failed/cancelled generated records are metadata-only
  and must have those fields `null`.
- The licence object has `name`, `url`, `commercial_use`,
  `commercial_use_notes`, `attribution_required` and `attribution_text`.
  `name: "unknown"` forces `commercial_use: "unknown"`, a null URL and null
  attribution fields. **Unknown is never treated as permission.** A conditional
  known licence requires notes; attribution text is required exactly when
  attribution is required.
- Unknown keys, missing keys, wrong types and inconsistent field combinations
  are rejected, not repaired.

Full rules and examples: [`docs/manifest_and_job_pack.md`](docs/manifest_and_job_pack.md)
and [`schemas/`](schemas/).

## Job pack, result pack and library in brief

**Job pack** (`job_version: 1`) is a deterministic ZIP containing only
`job.json`, a generated `README.txt`, and `prompts/<asset_id>.txt` per request.
Prompt/narration text lives only in the prompt file. Each request has an
`asset_type`, duration, `take_count` (1-8), optional fixed seed and title.
Model preferences are listed per asset type. A job pack contains no audio.

**Result pack** (`result_version: 1`) is a root-level-only ZIP containing
`result.json`, `manifest.json` and one audio file per completed manifest asset.
Failed/cancelled records stay in `manifest.json` with null audio fields and no
file. When a job pack (path or `JobSpec`) is supplied, validation checks the
result's job ID, optional job-pack SHA-256, every `request_asset_id`, take
counts, asset types, provider/model name/version, prompt text and fixed seeds.

**Importing a result pack** verifies the archive in temporary storage before
touching the library, rejects repeated IDs or repeated audio SHA-256 (existing
or within the batch), stores only completed takes, reports inactive records,
and rolls back copied files if a copy or manifest update fails. Audio formats
accepted in Milestone 1 are `.wav`, `.flac`, `.ogg` and `.mp3`, mono or stereo,
with actual probing required. Without optional `soundfile`, only PCM WAV is
probed.

**Library layout** is `manifest.json` plus
`audio/<asset_id>__<sanitised-name>.<ext>`. `manifest.json` is the source of
truth; a missing manifest means an empty library.

## Phase 0 notebooks and models

The four notebooks under [`notebooks/`](notebooks/) are **non-executing
Milestone 1 templates**. They use only the standard library to inspect an
already extracted job pack and end at a deliberate `NotImplementedError`
"PHASE 0 GATE". They contain no package installation, weight download, model
import, inference call, public server, tunnel or background service. No
notebook has been run against a model.

| Template | Target model | Role | Licence summary checked 2026-12-26 |
| --- | --- | --- | --- |
| `notebooks/ace_step/phase0_ace_step.ipynb` | ACE-Step 1.5 | music | MIT; commercial use `allowed` subject to MIT terms |
| `notebooks/stable_audio/phase0_stable_audio.ipynb` | Stable Audio 3 | ambient / SFX / music | code MIT; **weights Stability AI Community License**; commercial use `conditional` |
| `notebooks/chatterbox/phase0_chatterbox.ipynb` | Chatterbox Multilingual V3 | narration | MIT; upstream retired research as of August 2026; PerTh watermark; voice consent required |
| `notebooks/kokoro/phase0_kokoro.ipynb` | Kokoro | narration | Apache-2.0; review voice and training-data notes |

Model facts, official source URLs, checkpoint names, VRAM/CPU notes, licence
caveats, unverified items and the batch-only Kaggle/Colab workflow are in
[`docs/phase0_notebooks.md`](docs/phase0_notebooks.md) and
[`notebooks/README.md`](notebooks/README.md). These summaries are planning
metadata checked against official sources on 2026-12-26, not legal advice.
Re-check official sources before any run or commercial release.

## Constraints honoured

- **Zero budget:** no paid API, model, subscription, cloud GPU, billing or card
  details; no paid fallback when a free session cannot run a model.
- **Offline desktop foundation:** V4 app code has no model/network/server code;
  notebook platforms are future temporary batch environments only, never a
  permanent backend.
- **No restriction bypass:** no tunnels, public generation servers, background
  notebook services or platform limit workarounds.
- **V2/V3 untouched:** all V4 writes/tests occurred under
  `C:\abundance india\abundance_sound_studio_v4`; V2 tree hashes matched the
  pre-work baseline after the build. V3 components are assessed in
  [`docs/v3_reuse_assessment.md`](docs/v3_reuse_assessment.md).
- **Minimal dependencies:** stdlib runtime, `pytest` for tests, optional
  `soundfile` only for non-WAV probing/import. No heavy AI libraries installed
  in the desktop environment.

## Documentation map

- [`docs/architecture.md`](docs/architecture.md) - Milestone 1 as-built
  components, decisions, data flows and limits.
- [`docs/m2_architecture.md`](docs/m2_architecture.md) - revised Milestone 2
  proposal (for approval, not implemented): canonical 44,100 Hz integer-frame
  production format, UI, low-spec measurement plan, mixing semantics, preview
  cache/export, licence enforcement (`not_allowed` hard block), new-project-only
  templates, portability and reliability.
- [`docs/manifest_and_job_pack.md`](docs/manifest_and_job_pack.md) - full
  manifest, job pack, result pack and library contracts plus CLI reference.
- [`docs/phase0_notebooks.md`](docs/phase0_notebooks.md) - verified model and
  licence notes, notebook template behaviour, Phase 0 workflow and open schema
  questions.
- [`docs/v3_reuse_assessment.md`](docs/v3_reuse_assessment.md) - V3 components
  inspected, reuse suitability and recommended sequencing.
- [`examples/morning_in_the_himalayas/README.md`](examples/morning_in_the_himalayas/README.md)
  - example job-pack contents and rebuild instructions.

## Known limitations (Milestone 1)

- No generation, model execution, worker or notebook run.
- No UI, timeline, project format, mixer, renderer, playback or AI assistant.
- Job format v1 has no first-class fields for voice, language, speed,
  exaggeration, planner, offload or quantization options; these stay result
  notes until a later versioned schema change.
- A result pack with only failed/cancelled records is rejected (no completed
  audio workflow yet).
- Non-WAV formats need optional `soundfile`; `.m4a`, `.aac`, `.aiff`, `.opus`
  and other formats are rejected in Milestone 1.
- Library rollback covers handled failures, not a hard process crash between
  audio copies and manifest replacement; stray files are never overwritten.
- Model/licence notes are dated summaries, not legal advice; free-T4 fit and
  output quality were not measured.

**Next milestone (not started):** Milestone 2, the standalone desktop Studio,
only after approval of the revised [`docs/m2_architecture.md`](docs/m2_architecture.md).
Milestone 2 covers the production project format with canonical integer
44,100 Hz audio frames, new-project-only templates, Creative Direction panels,
basic timeline, preview/export, licence reporting with `not_allowed` hard
block, a baseline performance measurement plan and a bounded preview cache
with safe deletion, split into M2A and M2B gates. The Phase 0 model experiment
and result-pack worker are deferred and need separate approval. No Milestone 2
code has been written.
