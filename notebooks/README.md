# Phase 0 notebooks (templates only)

These four notebooks are **non-executing Milestone 1 templates** for planning
Phase 0 batch experiments on temporary notebook platforms (Kaggle, Colab, or
similar). None of them installs packages, downloads model weights, imports a
model, generates audio, opens a server/tunnel, or starts a background service.
Each ends with a deliberate `NotImplementedError` gate. No notebook has been
run against a model.

| Folder | Notebook | Target model | Suggested asset types |
| --- | --- | --- | --- |
| `ace_step/` | `phase0_ace_step.ipynb` | ACE-Step 1.5 | music |
| `stable_audio/` | `phase0_stable_audio.ipynb` | Stable Audio 3 | ambient, sfx, music |
| `chatterbox/` | `phase0_chatterbox.ipynb` | Chatterbox Multilingual V3 | narration |
| `kokoro/` | `phase0_kokoro.ipynb` | Kokoro | narration |

## What the code cells do

1. Print a read-only `MODEL_CARD` fact sheet and set the target model name.
2. Read an **already extracted** job pack folder (`job.json`,
   `README.txt`, `prompts/<asset_id>.txt`), validate `job_version == 1`, and
   print the request summary. Prompt paths must resolve inside that folder's
   `prompts/` directory.
3. List only the model preferences and asset requests whose `asset_type`
   targets that model.
4. Raise `NotImplementedError("PHASE 0 GATE: ...")` on purpose.

The code cells use only the Python standard library. Markdown cells describe
the verified model/licence notes and a Phase 0 run sheet.

## How to open one

From the V4 project root, extract the example (or your own) job pack first:

```powershell
py -3.11 -m app extract-job-pack examples/morning_in_the_himalayas/morning_in_the_himalayas_job_pack.zip examples/morning_in_the_himalayas/job_pack
```

Then either:

- set the `ASS_JOB_DIR` environment variable to the extracted folder, or
- place/link the extracted `job_pack/` folder next to the notebook.

Run the first three code cells to inspect the request. The final cell stops at
the Phase 0 gate. Real model setup and inference belong in a separate,
reviewed Phase 0 working notebook and must not be added by weakening these
templates.

## Model and licence summary

Details, sources and caveats are in
[`docs/phase0_notebooks.md`](../docs/phase0_notebooks.md). Quick summary as of
2026-12-26:

- **ACE-Step 1.5** - MIT; commercial use `allowed` subject to MIT terms.
- **Stable Audio 3** - repository code MIT, **weights under the Stability AI
  Community License**; commercial use `conditional`. Never label these weights
  MIT.
- **Chatterbox Multilingual V3** - MIT; upstream project retired research as of
  August 2026. Generated audio carries a PerTh watermark; voice consent and
  dependency licences still need review.
- **Kokoro** - Apache-2.0; review voice-specific and training-data notes in the
  model card.

The job pack format v1 has no dedicated fields for Chatterbox voice/language
settings, Kokoro voice/speed or ACE-Step planner/offload options. Record those
as result notes in Phase 0 and flag the schema gap for a later job-format
version.

## Security and platform boundaries

- Job packs are uploaded as **extracted folders**; templates do not extract
  ZIP archives they download or find.
- Notebooks are batch-generation environments only. Do not turn one into a
  public generation server, tunnel, persistent backend or background service.
- Do not bypass platform limits or restrictions. If a free tier cannot run a
  chosen model, record the limitation and stop; do not move to paid resources
  (the project budget is zero).
- Do not copy model weights or large generated audio into the V4 desktop
  repository. Import verified result packs into the local library and keep
  only what is needed.
