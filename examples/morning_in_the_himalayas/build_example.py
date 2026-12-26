"""Build the deterministic example job pack for Morning in the Himalayas.

Run from the V4 project root (or anywhere; paths are based on this file)::

    python examples/morning_in_the_himalayas/build_example.py

Only the stdlib-based V4 app is imported. Nothing is installed, downloaded or
generated with an AI model; this creates instructions for a future Phase 0 run.
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
V4_ROOT = HERE.parents[1]
if str(V4_ROOT) not in sys.path:
    sys.path.insert(0, str(V4_ROOT))

from app.jobs.jobpack import (  # noqa: E402  (path setup must come first)
    ModelPreference,
    build_job_spec,
    extract_job_pack,
    new_asset_request,
    write_job_pack,
)

ARCHIVE_PATH = HERE / "morning_in_the_himalayas_job_pack.zip"
EXTRACTED_PATH = HERE / "job_pack"


def build() -> None:
    music = new_asset_request(
        asset_id="ast_morning_music_001",
        asset_type="music",
        title="Dawn raga for a Himalayan morning",
        prompt=(
            "Warm, hopeful instrumental for sunrise in the Himalayas. Slow bansuri melody "
            "over a soft tanpura drone and gentle strings, with light tabla entering halfway. "
            "No vocals. Around 30 seconds, clean ending."
        ),
        requested_duration_seconds=30.0,
        take_count=2,
        seed=None,
    )
    narration = new_asset_request(
        asset_id="ast_morning_narration_001",
        asset_type="narration",
        title="Opening narration",
        prompt=(
            "Good morning. Begin this day with one slow breath, and let the quiet of the "
            "mountains settle into your shoulders."
        ),
        requested_duration_seconds=12.0,
        take_count=1,
        seed=None,
    )
    sfx = new_asset_request(
        asset_id="ast_morning_sfx_001",
        asset_type="sfx",
        title="Temple bell and distant birds",
        prompt=(
            "A single soft temple bell at dawn, followed by distant Himalayan birds and a "
            "light mountain breeze. No music, no voices. 8 seconds."
        ),
        requested_duration_seconds=8.0,
        take_count=1,
        seed=42,
    )
    preferences = (
        ModelPreference(
            asset_type="music",
            provider="ACE-Step",
            model_name="ACE-Step 1.5",
            model_version="acestep-v15-turbo",
        ),
        ModelPreference(
            asset_type="narration",
            provider="Resemble AI",
            model_name="Chatterbox Multilingual V3",
            model_version="v3",
        ),
        ModelPreference(
            asset_type="sfx",
            provider="Stability AI",
            model_name="Stable Audio 3",
            model_version="stable-audio-3-small-sfx",
        ),
    )
    spec = build_job_spec(
        job_id="job_morning_himalayas_001",
        title="Morning in the Himalayas",
        notes=(
            "Phase 0 example job. Batch-generation instructions only; no audio is included. "
            "Check docs/phase0_notebooks.md before running any model."
        ),
        created_at="2026-12-26T06:00:00+05:30",
        assets=(music, narration, sfx),
        model_preferences=preferences,
    )
    write_job_pack(ARCHIVE_PATH, spec)
    extract_job_pack(ARCHIVE_PATH, EXTRACTED_PATH)
    print(f"Wrote {ARCHIVE_PATH.name} and extracted it to {EXTRACTED_PATH.name}/")
    print(f"Job {spec.job_id}: {len(spec.assets)} assets, {spec.total_takes} total takes")


if __name__ == "__main__":
    build()
