# Example job pack: Morning in the Himalayas

This folder is a Milestone 1 example of a **job pack**: a small ZIP archive of
text instructions for a future batch-generation session. It contains **no
audio**, no model weights and no executable code.

Files:

- `morning_in_the_himalayas_job_pack.zip` - the job pack to upload or hand to a
  batch worker.
- `job_pack/` - the same files extracted to a folder for inspection (`job.json`,
  `README.txt`, `prompts/*.txt`).
- `build_example.py` - rebuilds both deterministically using only the V4 app
  and the Python standard library.

## Contents

| Asset request | Type | Preferred model | Duration | Takes | Seed |
| --- | --- | --- | ---: | ---: | --- |
| `ast_morning_music_001` | music | ACE-Step 1.5 (`acestep-v15-turbo`) | 30 s | 2 | not fixed |
| `ast_morning_narration_001` | narration | Chatterbox Multilingual V3 (`v3`) | 12 s | 1 | not fixed |
| `ast_morning_sfx_001` | sfx | Stable Audio 3 (`stable-audio-3-small-sfx`) | 8 s | 1 | 42 |

Total: 3 requests, 4 requested takes. Prompt and narration text lives in
`prompts/<asset_id>.txt`, never inline in `job.json`.

`ModelPreference` values are **preferences**, not a guarantee that a model is
installed, available on a free notebook GPU, or licensed for a particular use.
See [`docs/phase0_notebooks.md`](../../docs/phase0_notebooks.md) for the
verified model/licence notes and Phase 0 limits.

## Verify or extract with the V4 CLI

From the V4 project root:

```powershell
py -3.11 -m app validate-job-pack examples/morning_in_the_himalayas/morning_in_the_himalayas_job_pack.zip
py -3.11 -m app extract-job-pack examples/morning_in_the_himalayas/morning_in_the_himalayas_job_pack.zip examples/morning_in_the_himalayas/job_pack
```

The example deliberately does not contain a result pack: no model has been run.
A future Phase 0 result pack must add `manifest.json` and `result.json` plus
the generated audio files, with matching job ID, request IDs, model metadata,
prompts, take counts and SHA-256 checksums. See
[`docs/manifest_and_job_pack.md`](../../docs/manifest_and_job_pack.md).

## Rebuild

```powershell
py -3.11 examples/morning_in_the_himalayas/build_example.py
```

The archive is deterministic: rebuilding with the same code produces the same
bytes (fixed ZIP timestamps and a fixed job `created_at`).
