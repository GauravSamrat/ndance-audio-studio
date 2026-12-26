# Maa Tara Hostel Advertisement — Production Package

**Client / Subject:** Maa Tara Hostel, Dumdum, Kolkata  
**Studio:** Abundance Sound Studio  
**Target Duration:** ~60.0 seconds (with a 14.0-second prototype slice)  
**Primary Language:** English-first (with Hindi/Bengali cultural hook)

---

## 1. Creative Brief

### Core Hook
> **"Aa Gaya, Aa Gaya, Aa Gaya!"**

### Core Message
Maa Tara Hostel in Dumdum, Kolkata offers affordable and comfortable accommodation with good food—helping students, job seekers, and business visitors focus on their studies, careers, and dreams while staying in Kolkata.

### Musical Direction
- **Energy & Identity:** Bengali festival/folk-inspired energy fused with modern electronic music.
- **Rhythmic Anchor:** `"Dhan-te-na-na, dhum-dhum-dhoom"` (122 BPM, 4/4).
- **Arc:** Energetic opening -> gradual build -> powerful musical drop -> emotional climax -> memorable ending.
- **Stem Separation:** Instrumental music and voiceover **must remain separate** at all times (separate tracks in the mix plan, with music gain ducked under voiceover rather than baked together).

---

## 2. Package Contents

All creative timings in this package are authored in **seconds** and stored in editable JSON/Markdown files:

1. [`ad_script.md`](file:///c:/abundance%20india/abundance_sound_studio_v4/examples/maa_tara_hostel_ad/ad_script.md) — Complete ~60s English-first voiceover script with hook, timestamps, delivery notes, and business-info placeholders.
2. [`music_arrangement.json`](file:///c:/abundance%20india/abundance_sound_studio_v4/examples/maa_tara_hostel_ad/music_arrangement.json) — Timestamped musical sections, tempo, energy curve, `"Dhan-te-na-na, dhum-dhum-dhoom"` rhythm patterns, instrument roles, and transitions.
3. [`production_cues.json`](file:///c:/abundance%20india/abundance_sound_studio_v4/examples/maa_tara_hostel_ad/production_cues.json) — Track layout and cue timings for voiceover, music, ambience, and SFX, tagged for both the 14s prototype and 60s full ad.
4. [`asset_requirements.json`](file:///c:/abundance%20india/abundance_sound_studio_v4/examples/maa_tara_hostel_ad/asset_requirements.json) — Required audio assets, WAV format specs, and licensing/authenticity requirements.

---

## 3. Strict Production Policies

- **No Invented Business Facts:** Do not invent hostel prices, phone numbers, facilities, guarantees, or exact address details. Replace `[PLACEHOLDER]` tokens in `ad_script.md` only with verified client information before recording the final voiceover.
- **Percussion Authenticity:** Do **not** present synthetic percussion as an authentic recorded *dhak* or *khol*. Real folk percussion requires live-recorded or properly licensed recorded *dhak* / *khol* / *kanshi* stems. Any synthetic percussion used during early timing mockups must be explicitly labeled as a temporary placeholder.
- **Licensing:** Do not use copyrighted music or unlicensed samples. Every asset must be original, commissioned, or cleared for commercial broadcast/digital ad use.
- **No Fake Audio:** This package defines the creative blueprint and cue architecture; no audio files have been rendered yet.

---

## 4. Prototype-First Workflow (10–15s -> 60s)

We recommend producing a **14.0-second musical + hook prototype** first before recording and mixing the full 60-second spot:

1. **Prototype Slice (`0.0s – 14.0s`):**
   - Filter `production_cues.json` for cues with `"in_prototype": true` (and apply `prototype_overrides` for the clean `11.5s – 14.0s` resolve tail).
   - Covers `sec_01_opening_hook` (`0.0s – 6.0s`) and the first half of `sec_02_gradual_build` (`6.0s – 14.0s`), including the `"Aa Gaya, Aa Gaya, Aa Gaya!"` hook and the `"Dhan-te-na-na, dhum-dhum-dhoom"` groove.
   - Validate groove energy, hook punch, and voiceover-to-music separation.
2. **Full 60-Second Expansion (`0.0s – 60.0s`):**
   - Once the 14s prototype is approved, record the remaining voiceover cues (`12.0s – 57.5s`), produce sections `sec_03_pre_drop_riser` through `sec_06_memorable_ending`, and render the full 60.0s timeline.

---

## 5. Converting Seconds to the Existing Production Model

The Abundance Sound Studio engine (`app/production/model.py` and `app/audio/`) operates on **immutable frame-based timelines** at a canonical sample rate of **44,100 Hz**, **2-channel stereo**, **16-bit PCM WAV** (`PCM_16`), with a peak ceiling of `0.98`.

### Frame Conversion Formula
```text
frames = round(seconds * 44100)
```

| Milestone | Seconds | Frames (`@ 44,100 Hz`) |
|---|---|---|
| Prototype Duration | `14.0 s` | `617,400` |
| Full Ad Duration | `60.0 s` | `2,646,000` |
| Typical Short Fade | `0.05 s` | `2,205` |
| Musical Tail Fade | `2.5 s` | `110,250` |

### Mapping to `app/production/model.py` & `app/audio/*`
1. **`Production` (`app/production/model.py`):**
   - `production_version`: `1`
   - `settings`: `ProjectSettings(duration_frames=617400)` for the 14s prototype (or `2646000` for the 60s ad), `sample_rate=44100`, `channels=2`, `render=RenderSettings(format="wav", subtype="PCM_16", peak_ceiling=0.98)`.
   - `tracks`: Up to 32 `Track` objects (`track_id`, `name`, `role`, `gain_db` in `[-60.0, 12.0]`, `pan` in `[-1.0, 1.0]`, `mute`, `solo`, `default_direction`, `clips`). Keep `voice`, `music`, `ambience`, and `sfx` on separate `Track` instances.
   - `clips`: Each cue in `production_cues.json` becomes a `Clip` with `timeline_start_frame`, `source_in_frame`, `source_out_frame`, `fade_in_frames`, `fade_out_frames` (where `fade_in_frames + fade_out_frames <= source_out_frame - source_in_frame`), `asset_id`, and `asset_sha256` (64-char hex digest of the registered WAV file).
2. **`MixPlan` (`app/audio/mixplan.py`):**
   - `build_mix_plan(production, resolver)` filters muted/non-soloed tracks, resolves each `asset_id` via `AssetResolver.get_asset()`, and converts `clip.gain_db` and `track.gain_db` to linear gain (`10 ** (db / 20)`), applying clip gain before track gain.
3. **Reading & Mixing (`app/audio/reader.py`, `processor.py`, `mixer.py`):**
   - `AudioSourceReader` opens WAV files via Python's `wave` module; `read_decoded_block()` decodes PCM samples to `list[float]`.
   - `apply_gain()`, `apply_pan()` (equal-power stereo panning), and `mix_blocks()` process and sum the separate track blocks deterministically.
