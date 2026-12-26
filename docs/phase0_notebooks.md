# Phase 0 notebook guide and verified model notes

**Status:** This guide and the four files under [`notebooks/`](../notebooks/)
are Milestone 1 planning artifacts. **No model was run**, no notebook was
executed against a model, and no weights, packages or audio were downloaded
while building Milestone 1. Model facts below were checked against official
repositories, model cards and licence pages on **2026-12-26**; they can change
and are **not legal advice**. Re-check official sources before any run or
release.

Phase 0 is a later, separately approved batch experiment. Its purpose is to
measure whether one or more of these models can produce usable takes for
Abundance Sound Studio V4 on a zero-budget, temporary notebook platform, and
to learn what metadata a real result pack needs.

## 1. Summary

| Model | Main role | Official source | Code / weights licence | V4 `commercial_use` guidance | Open weights / hardware summary | Free T4 suitability |
| --- | --- | --- | --- | --- | --- | --- |
| **ACE-Step 1.5** | Music | [ACE-Step/ACE-Step-1.5](https://github.com/ACE-Step/ACE-Step-1.5) (redirects to [ACE-Music](https://github.com/ACE-Music/ACE-Step-1.5)); [weights](https://huggingface.co/ACE-Step/Ace-Step1.5) | MIT | `allowed` (MIT terms) | 2B base/SFT/turbo DiT and 4B XL variants; Python 3.11-3.12; CUDA recommended, MPS/ROCm/XPU/CPU listed; DiT-only at least 4 GB VRAM, with LM at least 6 GB; XL at least 12 GB with offload/quantization, 20 GB recommended; about 10 GB disk for core models. | **Unverified by us.** Official VRAM notes suggest smaller checkpoints fit a 16 GB T4; measure in Phase 0. |
| **Stable Audio 3** | Ambient, SFX, music | [Stability-AI/stable-audio-3](https://github.com/Stability-AI/stable-audio-3) | Repository code MIT; **weights under Stability AI Community License** | `conditional` | Open weights: `small-music` and `small-sfx` (433M, CPU-capable, up to 120 s), `medium` (1.4B, CUDA, up to 380 s, Flash Attention 2). `large` 2.7B is API/enterprise only. Peak VRAM reported: small about at most 2.40 GB; medium about 5.07-6.52 GB depending on duration and chunked decode. | **Unverified by us.** Small checkpoints are CPU-capable; medium needs CUDA and Flash Attention 2. |
| **Chatterbox Multilingual V3** | Narration / TTS | [resemble-ai/chatterbox](https://github.com/resemble-ai/chatterbox); [weights](https://huggingface.co/ResembleAI/chatterbox) | MIT; project marked retired research as of August 2026 and no longer maintained | `allowed` under MIT terms, subject to dependency, watermark and voice/persona rights | Multilingual support listed for 23 languages; README model size 500M; `ChatterboxMultilingualTTS` with `t3_model="v3"` selects V3; outputs carry PerTh watermark; Python 3.11 tested upstream. | **Unverified by us.** Third-party reports of roughly 3-4 GB use were not confirmed. |
| **Kokoro** | Narration / TTS | [hexgrad/kokoro](https://github.com/hexgrad/kokoro); [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) | Apache-2.0 | `allowed` under Apache-2.0 terms; review voice and training-data notes | 82M parameters, 54 voices, 8 languages, 24 kHz mono output; model card v1.0 (2025-01-27); CPU-capable. | **Unverified by us.** T4 is probably unnecessary for this size; CPU batch run is the sensible first test. |

The model-specific notebook templates are:

- [`notebooks/ace_step/phase0_ace_step.ipynb`](../notebooks/ace_step/phase0_ace_step.ipynb)
- [`notebooks/stable_audio/phase0_stable_audio.ipynb`](../notebooks/stable_audio/phase0_stable_audio.ipynb)
- [`notebooks/chatterbox/phase0_chatterbox.ipynb`](../notebooks/chatterbox/phase0_chatterbox.ipynb)
- [`notebooks/kokoro/phase0_kokoro.ipynb`](../notebooks/kokoro/phase0_kokoro.ipynb)

## 2. Model notes

### 2.1 ACE-Step 1.5 (music)

**Verified facts (2026-12-26):**

- Official repository: `https://github.com/ACE-Step/ACE-Step-1.5` (redirects
  to `https://github.com/ACE-Music/ACE-Step-1.5`). `pyproject.toml` declares
  `license = {text = "MIT"}` and Python `>=3.11,<3.13`.
- Published weights/repository: `https://huggingface.co/ACE-Step/Ace-Step1.5`.
- DiT checkpoints named in official docs: `acestep-v15-base`,
  `acestep-v15-sft`, `acestep-v15-turbo` (2B class; turbo is advertised at
  8 steps), plus XL 4B `acestep-v15-xl-base`, `acestep-v15-xl-sft`,
  `acestep-v15-xl-turbo`.
- LM planners: `acestep-5Hz-lm-0.6B`, `acestep-5Hz-lm-1.7B`,
  `acestep-5Hz-lm-4B`.
- Hardware guidance from official docs: CUDA recommended; MPS, ROCm, XPU and
  CPU also supported. At least 4 GB VRAM for DiT-only, at least 6 GB with the
  LM. XL needs at least 12 GB with offload/quantization and 20 GB is
  recommended. About 10 GB disk for core models.
- Official docs in the repository: `docs/en/INSTALL.md`,
  `docs/en/GPU_COMPATIBILITY.md`, `docs/en/INFERENCE.md`.
- The official install uses `uv sync` / `uv run acestep`, and models download on
  first run. **Milestone 1 did neither**, and the V4 desktop environment was
  not touched.

**V4 job pack convention:** provider `ACE-Step`, model name `ACE-Step 1.5`,
model version `acestep-v15-turbo` (or a named base/SFT/XL checkpoint). Record
the LM planner, offload/quantization settings and actual sample rate/channels
in result notes or manifest facts.

**Unverified / risks:** Free T4 fit, generation time, output quality for
Himalayan/Indian instrumental prompts, actual sample rate/channels and licence
fit of every third-party component are not measured. Start small (turbo,
DiT-only if possible) and stop if the free session cannot fit the checkpoint;
do not use paid compute.

**Licence:** MIT gives broad permission subject to MIT terms. `commercial_use:
"allowed"` is the suggested manifest value when the actual checkpoint and all
components are MIT-compatible. Keep attribution requirements/text accurate.

### 2.2 Stable Audio 3 (ambient, SFX, music)

**Verified facts (2026-12-26):**

- Official repository: `https://github.com/Stability-AI/stable-audio-3`. The
  repository code is MIT, but the README points to the **Stability AI
  Community License** for the model; GitHub's code licence badge is therefore
  not the weights licence.
- Official open-weight models:
  - `stabilityai/stable-audio-3-small-music` (433M, CPU-capable, up to 120 s);
  - `stabilityai/stable-audio-3-small-sfx` (433M, CPU-capable, up to 120 s);
  - `stabilityai/stable-audio-3-medium` (1.4B, CUDA GPU, up to 380 s, Flash
    Attention 2).
  - The 2.7B `large` variant is API/enterprise only and is **not** an
    open-weight target for this zero-budget project.
- Reported peak VRAM: small at most about 2.40 GB; medium about 5.07 GB at
  5 s, 5.49 GB at 30 s, 6.49 GB at 120 s, about 5.14 GB at 120 s with chunked
  decode, and 6.52 GB at 380 s.
- Python API style from the official repository:
  `from stable_audio_3 import StableAudioModel; model =
  StableAudioModel.from_pretrained("medium")` and generation with a prompt and
  duration. This is background, not code used in the templates.
- **Commercial status is conditional, not unconditional permission.** The
  official Community License materials describe free use for individuals and
  organizations under USD 1M annual revenue, with registration and compliance
  obligations for commercial use; organizations above USD 1M require an
  Enterprise licence. Ownership and commercialization of outputs are described
  in the licence and announcement. This summary is not legal advice.
- Links: [Community License](https://stability.ai/community-license),
  [Community License Agreement](https://stability.ai/community-license-agreement),
  [Stable Audio 3 announcement](https://stability.ai/news-updates/meet-stable-audio-3-the-model-family-built-for-artistic-experimentation-with-open-weight-models).

**V4 job pack convention:** provider `Stability AI`, model name
`Stable Audio 3`, model version `stable-audio-3-small-music`,
`stable-audio-3-small-sfx` or `stable-audio-3-medium`.

**Licence recording rule:** never write `MIT` for weights. Record
`licence.name = "Stability AI Community License"`, URL
`https://stability.ai/community-license` and `commercial_use = "conditional"`
with a clear `commercial_use_notes` summary when the user's situation is
understood and the obligation is accepted. If it is not established, record
`commercial_use = "unknown"` (or the licence as `unknown` if facts are
missing); unknown is never converted to permission. Review output ownership
and registration terms before commercial release.

**Unverified / risks:** Free T4 fit for medium with Flash Attention 2, actual
speed, output quality, and the exact licence obligations for the intended use
are not measured here. Prefer the small SFX checkpoint for the first SFX
experiment.

### 2.3 Chatterbox Multilingual V3 (narration)

**Verified facts (2026-12-26):**

- Official repository: `https://github.com/resemble-ai/chatterbox`; model hub
  `https://huggingface.co/ResembleAI/chatterbox`; MIT licence.
- The README marks the project **retired research as of August 2026 and no
  longer maintained**, archived under MIT. It can be evaluated, but dependency
  drift, upstream bugs and security fixes are not guaranteed.
- Multilingual TTS available through `ChatterboxMultilingualTTS`; passing
  `t3_model="v3"` selects the V3 multilingual T3 checkpoint. The source's
  default multilingual checkpoint constant is not the same thing as selecting
  V3; record `v3` explicitly.
- Multilingual support is listed for 23 languages, including English, Hindi,
  Chinese, Spanish, French, German and Japanese. README lists model size
  500M. Optional `audio_prompt_path`, `language_id`, `exaggeration` and
  `cfg_weight` controls are described there.
- Generated files carry Resemble AI's built-in **PerTh watermark**.
- Upstream Python support is tested on Python 3.11; dependency metadata pins
  PyTorch 2.6.0 for Python 3.10-3.13. Do not install these into the V4 desktop
  environment; they belong in a temporary approved batch environment.

**V4 job pack convention:** provider `Resemble AI`, model name
`Chatterbox Multilingual V3`, model version `v3`.

**Voice and consent:** use only your own voice, a licensed reference voice, or
a reference with documented explicit consent. Do not clone or imitate real
people for deceptive or commercial use without permission. Do not remove or
misrepresent the PerTh watermark. Record voice provenance in result notes.

**Unverified / risks:** Free T4 fit (third-party reports of roughly 3-4 GB
PyTorch allocation were **not** verified by this project), generation speed,
quality across Hindi/English and other languages, and compatibility of the
pinned dependencies with current notebook images. Upstream retirement makes
long-term support unlikely.

**Licence:** MIT suggests `commercial_use: "allowed"` subject to MIT terms and
dependency licences; watermark, voice rights and training/voice-reference
rights need separate review before release.

### 2.4 Kokoro (narration)

**Verified facts (2026-12-26):**

- Official repository: `https://github.com/hexgrad/kokoro`; licence
  Apache-2.0.
- Official model: `hexgrad/Kokoro-82M`, v1.0, published 2025-01-27. The model
  card SHA-256 checked on 2026-12-26 is
  `496dba118d1a58f5f3db2efc88dbdc216e0483fc89fe6e47ee1f2c53f18ad1e4`.
  A separate Chinese-focused `v1.1-zh` checkpoint exists; this project targets
  v1.0 unless a later decision changes that.
- 82M parameters; 54 voices; 8 languages (the card lists American and British
  English, Japanese, Mandarin Chinese, Spanish, French, Hindi, Italian and
  Brazilian Portuguese); 24 kHz mono output.
- Official usage: `from kokoro import KPipeline; pipeline =
  KPipeline(lang_code='a')`, generation with a voice such as `af_heart`, speed
  and text; output is saved at 24 kHz with `soundfile`. Installation guidance
  includes the Python package, `soundfile` and an `espeak-ng` system package.
  This is background only; nothing was installed or run for Milestone 1.
- The model card warns that quality varies by voice and language and with text
  length. It notes some CC BY training audio, including Koniwa (CC BY 3.0) and
  SIWIS (CC BY 4.0).

**V4 job pack convention:** provider `hexgrad`, model name `Kokoro`, model
version `v1.0`.

**Licence:** Apache-2.0 suggests `commercial_use: "allowed"` subject to
Apache-2.0 notice/attribution obligations. Review voice-specific guidance and
training-data attribution notes in the model card before commercial release.

**Unverified / risks:** Output quality for Hindi/English and long text,
`espeak-ng` availability in the batch image, the exact package versions pulled
at run time, and any voice-specific restrictions. Free T4 suitability is
unverified; CPU is the sensible first target.

## 3. What the notebook templates do (and do not do)

Every template has the same safe shape:

1. A read-only `MODEL_CARD` dictionary and the model name to target.
2. A cell that reads an **already extracted** job pack folder (`job.json`,
   `prompts/<asset_id>.txt`), checks `job_version == 1`, verifies prompt paths
   resolve inside that folder's `prompts/` directory, and prints a summary.
3. A cell that selects model preferences whose `model_name` equals the
   template's target model, then lists requests whose `asset_type` has such a
   preference. Nothing is executed.
4. A final cell that raises `NotImplementedError("PHASE 0 GATE: ...")`
   intentionally.

The templates contain no package installation, weight download, `from_pretrained`
call, model import, inference call, public server, tunnel, background service
or auto-run behaviour. They use only the Python standard library. Their code
cells can be run with a normal Python 3.11 kernel (no GPU, no extra packages)
to inspect a job pack; the last cell is expected to stop.

The example notebook flow is:

```powershell
# From the V4 root: extract the example to a folder first
py -3.11 -m app extract-job-pack examples/morning_in_the_himalayas/morning_in_the_himalayas_job_pack.zip examples/morning_in_the_himalayas/job_pack
```

Then set `ASS_JOB_DIR` to that folder or place `job_pack/` next to the
notebook. On Kaggle/Colab, upload the extracted `job_pack` folder or write it
from the uploaded job-pack ZIP using the V4 CLI locally first; do not add
archive extraction code to the template.

## 4. Kaggle / Colab Phase 0 workflow (batch only, zero budget)

These platforms are **temporary batch generation environments**, not permanent
V4 backends. Policies, free quotas, GPU availability and installed packages
change without notice; check the platform's current rules. Never bypass
platform restrictions, use paid GPUs/APIs/storage or provide card/billing
details.

1. **Approve the experiment.** Pick one model, one request from a job pack, one
   take and the shortest useful duration. Re-check the official repo, weights
   card and licence. Record the decision outside the notebook.
2. **Prepare the job pack locally.** Validate and extract it with the V4 CLI.
   Check that the model version strings in `job.json` match the intended
   checkpoint.
3. **Create a temporary batch notebook/session.** Use only the free tier
   available to the account. Do not start public Gradio servers or tunnels
   (for example `share=True` or public links); do not install a service,
   daemon, cron loop or background web endpoint.
4. **Install model dependencies only inside that ephemeral environment**,
   following official instructions, with a time limit and storage budget. Do
   not install heavy ML packages into the V4 desktop environment or commit
   them to `requirements.txt`.
5. **Run a small controlled inference script** (a separate working notebook
   prepared for the approved experiment, not these templates). Use a fixed
   seed when available, measure wall time and peak memory, and write outputs to
   the session's local working directory.
6. **Build the result pack contract.** For each take create one manifest
   record: completed records have real audio, metadata, checksum; failed or
   cancelled records have null audio fields. Include `request_asset_id` so the
   take count maps back to the job request. Put only completed audio files and
   `manifest.json` + `result.json` at the archive root. `result.json` should
   record the job pack SHA-256 in `job_pack_checksum`.
7. **Validate and import offline.** Download only the small result pack to the
   desktop, then run:
   - `py -3.11 -m app verify-result-pack results.zip --job-pack pack.zip`
   - `py -3.11 -m app import-result-pack results.zip --library library --job-pack pack.zip`
   - `py -3.11 -m app verify-library --library library`
8. **Stop and clean up.** Terminate the batch session, delete unnecessary
   temporary copies, and record measurements and any schema gaps. Never leave
   a notebook running as a service.

If the free tier cannot run the chosen model (for example VRAM, time limit or
missing system package), record that as the Phase 0 result and stop. Do not
move to paid resources.

## 5. Knowledge to capture from each take

For every completed take, the result manifest should record:

- result `asset_id`, `job_id`, `request_asset_id`; `asset_type`;
  `source_kind="generated"`; `generation_status="completed"`;
- actual `provider`, `model_name`, `model_version` (checkpoint identifier);
- exact `prompt_or_text` copied from the request prompt file;
- `seed` when available, otherwise null;
- licence name/URL, commercial-use status (`allowed`, `conditional`,
  `not_allowed` or `unknown`), attribution requirement and text;
- UTC creation timestamp, probed sample rate, channels, duration, SHA-256
  checksum and root-level audio filename.

For failed/cancelled takes, keep the job/model/prompt/licence/seed metadata
but leave filename, checksum, sample rate, channels and duration null. Extra
experiment facts (Kokoro voice/language/speed, Chatterbox voice reference and
`language_id`, ACE-Step planner/offload, Stable Audio chunking) go in result
notes for now and should inform a future versioned schema rather than being
silently stuffed into v1 fields.

## 6. Schema gaps to revisit after Phase 0

- Job format v1 has no first-class voice, language, speaker-reference, speed
  or exaggeration fields (Chatterbox, Kokoro).
- No planner, LM, offload, quantization or attention-backend fields
  (ACE-Step, Stable Audio medium).
- No explicit 24 kHz mono or platform-specific output requirement; the result
  manifest records actual probed facts, and the future project/render layer
  will decide conversions.
- No job-level licence declaration; licences are recorded on result assets.
- No dedicated workflow for a result pack where every take failed.

Do not change v1 schemas casually: bump the appropriate version and document
migration if these become required.

## 7. Sources checked on 2026-12-26

- ACE-Step: <https://github.com/ACE-Step/ACE-Step-1.5> (redirects to
  <https://github.com/ACE-Music/ACE-Step-1.5>), repository `pyproject.toml`,
  `docs/en/INFERENCE.md`, `docs/en/GPU_COMPATIBILITY.md`, `docs/en/INSTALL.md`,
  and <https://huggingface.co/ACE-Step/Ace-Step1.5>.
- Stable Audio 3: <https://github.com/Stability-AI/stable-audio-3>;
  <https://huggingface.co/stabilityai/stable-audio-3-small-music>;
  <https://stability.ai/community-license>;
  <https://stability.ai/community-license-agreement>;
  <https://stability.ai/news-updates/meet-stable-audio-3-the-model-family-built-for-artistic-experimentation-with-open-weight-models>.
- Chatterbox: <https://github.com/resemble-ai/chatterbox> (README and
  `pyproject.toml`); <https://huggingface.co/ResembleAI/chatterbox>.
- Kokoro: <https://github.com/hexgrad/kokoro>;
  <https://huggingface.co/hexgrad/Kokoro-82M>.

These sources are external and can change after the checked date. Where a
fact was not measured by this project (notably free-T4 performance, output
quality and exact run-time dependency resolution), it is marked **unverified**
above.
