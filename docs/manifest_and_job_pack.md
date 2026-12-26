# Asset manifest, job pack, result pack and library design

This document describes the Milestone 1 data contracts. JSON Schemas are in
[`schemas/`](../schemas/); Python validators in `app` are authoritative where a
rule cannot be expressed (or is not expressed) in JSON Schema.

## 1. Asset manifest (`manifest_version` 1)

An `AssetManifest` is a JSON object:

```json
{
  "manifest_version": 1,
  "assets": []
}
```

- `manifest_version` must be the integer `1` (booleans are rejected).
- `assets` is a list of asset records with **unique `asset_id` values**.
- An empty manifest is valid and represents a new library.
- Unknown top-level, asset or licence keys, missing keys, wrong types and
  non-standard JSON constants (`NaN`, `Infinity`) are rejected.
- Timestamps must be ISO-8601 with a timezone and are normalized to UTC `Z`.
- Floating-point durations must be finite and greater than zero.

### 1.1 Asset record

Every asset record has **all 18 keys present**; facts that are unavailable
must be explicitly `null` where allowed. Nothing is inferred silently.

| Field | Type | Rules and meaning |
| --- | --- | --- |
| `asset_id` | string | Unique in the manifest. Matches `[A-Za-z0-9][A-Za-z0-9_-]{2,63}`. Generated IDs look like `ast_<32 hex>`. |
| `job_id` | string or null | Required non-null for generated assets; `null` for manual imports. |
| `request_asset_id` | string or null | Optional link from a generated result record to the job's request `asset_id`; required in practice for job-bound result import. Must be `null` for manual imports. |
| `filename` | string or null | Portable leaf filename (no directories, drive, traversal, control characters, reserved Windows device names, trailing dot/space). Required for active assets; `null` for failed/cancelled. In a library manifest this is the stored library filename. |
| `asset_type` | string | `music`, `narration`, `ambient`, `sfx`, `stem`, `other`. |
| `source_kind` | string | `manual_import` or `generated`. |
| `provider` | string | `manual` for manual imports; a non-`manual` provider name for generated assets (for example `ACE-Step`). |
| `model_name` | string or null | Null for manual imports (manual imports do not claim model info); required for generated assets. |
| `model_version` | string or null | As above; record the exact checkpoint/version used. |
| `prompt_or_text` | string or null | Null allowed for manual imports; required non-empty for generated assets. Must equal the job request prompt for job-bound results. |
| `seed` | integer or null | `0..2^63-1` when present. Null when not fixed. Manual imports must be null. Job-bound results must equal a fixed request seed. |
| `licence` | object | Six-key licence object; see below. |
| `created_at` | string | ISO-8601 timestamp with timezone; normalized to UTC `Z`. |
| `sample_rate` | integer or null | Greater than 0 for active assets; `null` for inactive. |
| `channels` | integer or null | Greater than 0 for active assets; `null` for inactive. Probing during import accepts mono/stereo only. |
| `duration_seconds` | number or null | Greater than 0 and finite for active assets; `null` for inactive. |
| `checksum` | object or null | `{"algorithm": "sha256", "value": "<64 hex>"}` for active assets; `null` for inactive. Uppercase hex is normalized to lowercase. |
| `generation_status` | string | `imported` (manual), `completed` (generated with audio), `failed` or `cancelled` (generated without audio). |

#### Source, status and audio-field consistency

| Source / status | Meaning | Audio fields (`filename`, `checksum`, `sample_rate`, `channels`, `duration_seconds`) |
| --- | --- | --- |
| `source_kind="manual_import"`, `generation_status="imported"` | A local file imported by the user; `provider="manual"`, no job/model/seed/request. | All non-null. |
| `source_kind="generated"`, `generation_status="completed"` | A generated take produced for a V4 job. `job_id`, `provider`, `model_name`, `model_version`, `prompt_or_text` non-null. | All non-null. |
| `source_kind="generated"`, `generation_status="failed"` or `"cancelled"` | A requested take that produced no audio. Job/model/prompt metadata still present. | All must be `null`. |
| `source_kind="generated"` with `generation_status="imported"` | Invalid. | - |
| `source_kind="manual_import"` with any status other than `imported` | Invalid. | - |

Loading or validating a manifest checks record consistency; it does **not**
open audio files. Use `verify_audio_asset()` or `AssetLibrary.verify_asset()`
to recompute SHA-256 and probe metadata.

### 1.2 Licence object and unknown-licence rule

The `licence` object has exactly these six keys (nullable keys must still be
present):

| Field | Type | Meaning |
| --- | --- | --- |
| `name` | non-empty string | Licence name, or the literal `unknown`. Case variants of "unknown" are normalized to `unknown`. |
| `url` | `http(s)` URL or null | Official licence URL. Must be null when `name` is `unknown`. |
| `commercial_use` | string | `allowed`, `conditional`, `not_allowed` or `unknown`. |
| `commercial_use_notes` | string or null | Conditions/notes. Required non-empty for a known licence with `conditional`. |
| `attribution_required` | boolean or null | Must be null when licence is `unknown`. True requires `attribution_text`; false/null requires `attribution_text` to be null. |
| `attribution_text` | string or null | Required when `attribution_required` is true; otherwise null. |

**Unknown is never permission.** `LicenceInfo()` and `LicenceInfo.unknown()`
produce:

```json
{
  "name": "unknown",
  "url": null,
  "commercial_use": "unknown",
  "commercial_use_notes": null,
  "attribution_required": null,
  "attribution_text": null
}
```

The validator rejects an unknown licence that sets a URL, sets
`commercial_use` to `allowed`/`conditional`/`not_allowed`, or sets
`attribution_required`/`attribution_text` to anything other than `null`. A
known licence name may still conservatively use `commercial_use="unknown"`
when that status has not been established. Summaries in docs/notebooks are
metadata guidance, not legal advice.

### 1.3 Example: generated asset record

```json
{
  "asset_id": "res_001_music",
  "job_id": "job_morning_himalayas_001",
  "request_asset_id": "ast_morning_music_001",
  "filename": "ast_morning_music_001_take1.wav",
  "asset_type": "music",
  "source_kind": "generated",
  "provider": "ACE-Step",
  "model_name": "ACE-Step 1.5",
  "model_version": "acestep-v15-turbo",
  "prompt_or_text": "Warm, hopeful instrumental for sunrise in the Himalayas...",
  "seed": 1234,
  "licence": {
    "name": "MIT",
    "url": "https://opensource.org/license/mit",
    "commercial_use": "allowed",
    "commercial_use_notes": null,
    "attribution_required": true,
    "attribution_text": "ACE-Step 1.5 contributors, MIT License"
  },
  "created_at": "2026-12-26T00:30:00Z",
  "sample_rate": 24000,
  "channels": 2,
  "duration_seconds": 30.0,
  "checksum": {
    "algorithm": "sha256",
    "value": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
  },
  "generation_status": "completed"
}
```

## 2. Job pack (`job_version` 1)

A job pack is a deterministic ZIP archive containing **text instructions
only**:

```text
job.json
README.txt                         (generated; optional when reading)
prompts/<asset_id>.txt             (one per requested asset)
```

No audio, model weights or executables are included. No audio is generated by
creating or validating a pack.

### 2.1 `job.json`

```json
{
  "job_version": 1,
  "job_id": "job_morning_himalayas_001",
  "title": "Morning in the Himalayas",
  "created_at": "2026-12-26T00:30:00Z",
  "notes": "Phase 0 example job. Batch-generation instructions only.",
  "model_preferences": [
    {
      "asset_type": "music",
      "provider": "ACE-Step",
      "model_name": "ACE-Step 1.5",
      "model_version": "acestep-v15-turbo"
    }
  ],
  "assets": [
    {
      "asset_id": "ast_morning_music_001",
      "asset_type": "music",
      "title": "Dawn raga for a Himalayan morning",
      "prompt_file": "prompts/ast_morning_music_001.txt",
      "requested_duration_seconds": 30.0,
      "take_count": 2,
      "seed": null
    }
  ]
}
```

Rules:

- `job_id` and every request `asset_id` use the ID pattern above. IDs are
  generated as `job_<32 hex>` / `ast_<32 hex>` when not supplied. Requests in
  a pack must have unique `asset_id` values.
- `title`, preference strings, model names/versions and `notes` (if present)
  are non-empty strings without leading/trailing whitespace.
- `model_preferences`: at least one entry; at most one per `asset_type`; the
  provider cannot be `manual`. Every requested asset's `asset_type` must have
  a preference. Unused preferences are allowed.
- `assets`: at least one request. Each has:
  - `asset_type`: one of the six asset types;
  - `prompt_file`: exactly `prompts/<asset_id>.txt` matching the request;
  - `requested_duration_seconds`: finite number, `0 < d <= 600`;
  - `take_count`: integer `1..8`;
  - `seed`: null or integer `0..2^63-1`.
- Prompt/narration text is stored **only** in the prompt file: UTF-8, not
  blank, trimmed of leading/trailing whitespace when parsed, at most 20,000
  characters. It is never inline in `job.json`.
- `job.json`, prompt files and `README.txt` are UTF-8 without a BOM.
- `created_at` is timezone-aware ISO-8601, normalized to UTC `Z`.

### 2.2 Model preference conventions

The pack format accepts any non-manual provider/model strings; it does not
enforce a model allowlist. For the models researched for Phase 0:

| Asset type | Provider | Model name | Model version examples |
| --- | --- | --- | --- |
| music | `ACE-Step` | `ACE-Step 1.5` | `acestep-v15-turbo`, `acestep-v15-base`, `acestep-v15-sft`, `acestep-v15-xl-turbo` |
| narration | `Resemble AI` | `Chatterbox Multilingual V3` | `v3` |
| narration | `hexgrad` | `Kokoro` | `v1.0` |
| ambient / sfx / music | `Stability AI` | `Stable Audio 3` | `stable-audio-3-small-sfx`, `stable-audio-3-small-music`, `stable-audio-3-medium` |

A result's `provider`, `model_name` and `model_version` must exactly match the
preference for its asset type when validated against a job pack. Use result
notes or a later schema version for extra choices (planner, language, voice,
offload mode, etc.).

### 2.3 Archive safety and validation

V4 never calls `ZipFile.extractall` on an input archive. Before reading member
contents it verifies:

- file exists and parses as a ZIP; archive is non-empty;
- at most 1,000 entries and 10 MiB expanded in total; each member at most
  512 KiB declared;
- no directory entries, duplicate names, encryption or unsupported compression;
- every name is relative, uses `/` separators and has no empty, `.` or `..`
  segment, drive/colon, backslash, leading `/` or control character;
- `job.json` exists at the root;
- every other member is `README.txt` or `prompts/<asset_id>.txt`; the exact
  member set equals `job.json` + optional `README.txt` + prompts referenced by
  the requests;
- reads are bounded and lengths are checked; CRC failures surface as
  `JobPackError`.

`extract_job_pack()` validates the complete archive first, then resolves each
known member under the destination (rejecting any resolution that leaves the
destination) and writes it atomically. Invalid packs create no files.

## 3. Result pack (`result_version` 1)

A result pack is a root-level-only ZIP:

```text
result.json
manifest.json
<audio files for completed manifest assets>
```

### 3.1 `result.json`

All six keys are required:

```json
{
  "result_version": 1,
  "job_id": "job_morning_himalayas_001",
  "completed_at": "2026-12-26T01:00:00Z",
  "generator": "phase0-batch-worker/0.1",
  "notes": "Two music takes and one narration take.",
  "job_pack_checksum": {
    "algorithm": "sha256",
    "value": "<sha256 of the job pack ZIP>"
  }
}
```

- `job_id` must equal every asset's `job_id` in `manifest.json`.
- `generator` and `notes` are non-empty strings or null.
- `job_pack_checksum` is a SHA-256 `Checksum` object or null. It is optional
  for general validation but recommended; when present and a job-pack **path**
  is supplied, it must match that archive's SHA-256.
- `manifest.json` is a normal asset manifest. Its assets must all have
  `source_kind="generated"`, belong to `result.job_id`, and include at least
  one `completed` asset. Completed assets must use allowed audio extensions
  and unique root-level filenames.

### 3.2 Take accounting with a job pack

When validating against a job pack (path or `JobSpec`), every manifest record
must have a `request_asset_id` naming a request in that job. For each request
the number of manifest records (completed + failed + cancelled) must equal its
`take_count`. Each record must additionally match the request's:

- `asset_type`;
- provider, model name and model version from the job's model preference for
  that asset type;
- `prompt_or_text` (exact match to the prompt file's trimmed text);
- `seed` when the request fixes a non-null seed.

Result asset IDs are separate from request IDs. For example a request
`ast_morning_music_001` with two takes might produce `res_001_music` and
`res_002_music`, both with `request_asset_id="ast_morning_music_001"`.
Failed/cancelled records count toward takes but have no audio file and are not
stored as library audio. Their result asset IDs must still be unique.

### 3.3 Verification levels

| Function | Reads metadata | Decodes audio / SHA-256 | Job binding | Writes files |
| --- | --- | --- | --- | --- |
| `validate_result_pack` / `read_result_pack` | yes | no | optional | no |
| `verify_result_pack` | yes | yes, in temp storage | optional | no permanent files |
| `extract_result_pack` | yes | yes, in staging first | optional | moves verified files to destination |
| `import_result_pack` | yes | yes, in temp storage | optional | adds verified audio + manifest entries to library |
| `write_result_pack` | yes | yes, source files | caller supplies consistent data | writes deterministic ZIP |

Checks in the audio-verifying functions:

1. Every completed asset's SHA-256 equals `manifest.checksum.value`; otherwise
   `ChecksumMismatchError`.
2. The actual file extension is allowed and the file probes as audio; otherwise
   `UnsupportedAudioError` (an `AudioImportError`).
3. Probed `sample_rate` and `channels` must match exactly; duration must match
   within `0.05 s`; otherwise `AssetVerificationError`.
4. Two completed assets with the same SHA-256 are rejected with
   `DuplicateAssetError`.
5. Missing, extra, nested, traversal, duplicate or encrypted archive members
   are rejected with `ImportArchiveError`.

`write_result_pack(path, manifest, result_meta, audio_files)` builds a result
pack from verified files. `audio_files` maps the manifest `filename` of every
completed asset to its source file and must contain exactly those names. It
does not run a job; callers are responsible for generating the audio and
providing truthful metadata.

`job_pack_checksum` cannot be checked against a `JobSpec` object because a
spec has no archive bytes. Pass the job-pack path when byte-level binding is
required; job-level field checks still run with a spec.

### 3.4 Result import behaviour

`import_result_pack(library, pack_path, job_pack=None)`:

- validates and verifies the archive in temporary storage before touching the
  library;
- rejects repeated asset IDs or repeated audio content (SHA-256) against the
  existing library and within the result;
- renames stored library audio to
  `<asset_id>__<sanitised-original-filename>` (max 180 characters, lowercase
  extension) while preserving all manifest metadata including the original
  prompt, job, request, model, licence, seed and checksum;
- stores only completed assets and returns an `ImportReport` with `imported`
  and `inactive` (failed/cancelled) records;
- on any failure removes files copied by that call and leaves the previous
  manifest unchanged.

## 4. Asset library layout

```text
<library>/
  manifest.json
  audio/
    <asset_id>__<sanitised-name>.<ext>
```

- `manifest.json` is the source of truth; if it does not exist the library is
  treated as empty.
- `AssetLibrary.load()`, `verify_asset(id)`, `store_verified_assets()` and
  `store_verified_asset()` implement read, per-asset verification and
  transactional storage. The CLI `verify-library` command loops over all
  active assets and reports every failure.
- Duplicate detection is by exact `asset_id` and by SHA-256. The same audio
  bytes under a new name/ID are a duplicate. Duplicate content in a batch or
  result pack is also rejected, never silently skipped or auto-renamed.
- A stray file already present at the target audio path without a manifest
  entry causes an error instead of overwrite.

## 5. CLI reference

Run from the V4 root with Python 3.11 (`py -3.11 -m app` on Windows,
`python3.11 -m app` elsewhere):

| Command | Purpose |
| --- | --- |
| `validate-manifest MANIFEST` | Parse and validate a manifest JSON file. |
| `validate-job-pack PACK` | Validate a job-pack archive; print summary. |
| `extract-job-pack PACK DEST` | Validate and safely extract a job pack. |
| `validate-result-pack PACK [--job-pack JOB]` | Validate result-pack layout and JSON metadata only; does not decode audio. |
| `verify-result-pack PACK [--job-pack JOB]` | Fully verify layout, metadata, checksums and audio facts without keeping extracted files. |
| `extract-result-pack PACK DEST [--job-pack JOB]` | Fully verify a result pack, then extract its verified files to `DEST`. |
| `import-audio SOURCE --library LIB [options]` | Import one local audio file. Without licence options the licence is recorded as explicit `unknown`. |
| `import-result-pack PACK --library LIB [--job-pack JOB]` | Verify and import a result pack into a library. |
| `verify-library --library LIB` | Re-check every active asset's file, SHA-256 and metadata; exit code 1 if any fail. |

Successful commands print JSON to stdout and exit 0. Domain or I/O errors print
`error: ...` to stderr and exit 1. The CLI never installs packages, downloads
models or calls a model.

Manual licence options: `--licence-name`, `--licence-url`,
`--commercial-use {allowed,conditional,not_allowed,unknown}`,
`--commercial-notes`, `--attribution-required {true,false}`,
`--attribution-text`. `--licence-name` is required whenever any other licence
option is supplied; combinations are validated by `LicenceInfo`.

## 6. Known format limitations in Milestone 1

- No dedicated language, voice, speed, planner, offload or quantization fields
  in job format v1.
- Take outputs are not named by the job pack; the worker chooses filenames,
  records them in the manifest, and validates against take counts.
- Job packs do not carry licence facts; licences belong to the result manifest
  (and are not inferred from model preference).
- A result pack with zero completed assets is invalid; a fully failed job needs
  a later explicit workflow for recording failures.
- `soundfile` is optional. Without it, only PCM WAV can be probed/imported;
  FLAC/OGG/MP3 and float/extensible WAV fail with a clear message.
- There is no GUI, editor, queue, model runner, playback, mixing or rendering
  in Milestone 1.
