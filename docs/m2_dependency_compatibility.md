# M2 Dependency Compatibility Gate

Status: **passed** (runtime and development candidates for M2A).

This gate was executed before installing or relying on any third-party
package for M2. Only packages that passed are pinned in `requirements.txt`
and `requirements-dev.txt`.

## Environment

| Item | Value |
| --- | --- |
| Gate date | 2026-12-26 (local time) |
| Host | Dell Latitude 5480 (build host, not the target laptop) |
| OS | Windows 10 Pro, `Windows-10-10.0.19045-SP0`, AMD64 |
| Python | CPython 3.11.9, 64-bit |
| pip | 24.0 |
| Environment | Fresh V4-local `.venv` (`C:\abundance india\abundance_sound_studio_v4\.venv`) |

## Procedure

1. Created a fresh `.venv` with `py -3.11 -m venv .venv`.
2. Verified pip version (24.0).
3. Installed the candidate set **wheel-only** (no source builds, no build
   tools assumed on the target machine):

   ```powershell
   .\.venv\Scripts\python.exe -m pip install --only-binary=:all: `
       PySide6-Essentials==6.12.1 numpy==2.4.6 soundfile==0.14.0 `
       soxr==0.5.0.post1 miniaudio==1.73 sounddevice==0.5.6 `
       pytest==9.2.0 pytest-qt==4.5.0
   ```

4. Ran smoke checks for each capability M2 depends on (below).
5. Ran the existing Milestone 1 test suite inside the new environment with
   `QT_QPA_PLATFORM=offscreen`.

## Installed pins

Direct runtime dependencies (`requirements.txt`):

| Package | Version | Used for |
| --- | --- | --- |
| `PySide6-Essentials` | `6.12.1` | Qt 6 Widgets/Gui/Core/Svg for the Studio UI (`import PySide6` reports `6.12.1`) |
| `numpy` | `2.4.6` | Audio arrays for M2 + probing/resampling checks (not used for waveform drawing in M2A) |
| `soundfile` | `0.14.0` | WAV/FLAC/OGG decoding for playback backends and verification |
| `soxr` | `0.5.0.post1` | High-quality resampling to 44,100 Hz canonical rate (M2B playback/preview) |
| `miniaudio` | `1.73` | Primary playback backend candidate (availability checked only in M2A) |
| `sounddevice` | `0.5.6` | Fallback playback backend candidate (availability checked only in M2A) |

Development/test dependencies (`requirements-dev.txt`):

| Package | Version |
| --- | --- |
| `pytest` | `9.2.0` |
| `pytest-qt` | `4.5.0` |

Transitive packages installed by pip for the pins above:

| Package | Version |
| --- | --- |
| `shiboken6` | `6.12.1` |
| `cffi` | `2.1.1` |
| `pycparser` | `3.12` |
| `colorama` | `0.4.6` |
| `iniconfig` | `2.3.1` |
| `packaging` | `26.4` |
| `pluggy` | `1.7.0` |
| `Pygments` | `2.21.1` |
| `typing_extensions` | `4.16.0` |

`pip` (24.0) and `setuptools` (65.5.0) are environment bootstrap tools
created by `venv`; they are not application dependencies and are not pinned
in the requirements files.

## Smoke results

All checks passed on the gate host:

- **Qt offscreen:** `QApplication` created with `QT_QPA_PLATFORM=offscreen`;
  `QSvgRenderer` loaded an embedded SVG and produced a valid `QIcon`.
- **Audio decode + resample:** `numpy` + `soundfile` decoded a WAV; `soxr.resample`
  converted 48 kHz to 44.1 kHz with the expected output length.
- **Playback availability:** `miniaudio.PlaybackDevice()` constructed;
  `sounddevice.query_devices()` returned devices. (No audio was played.)
- **Import-failure handling:** with both `miniaudio` and `sounddevice` blocked
  from import, the availability probe caught `ImportError` and reported
  playback unavailable instead of crashing.
- **Existing M1 regression:** full M1 suite passed in the new `.venv` with
  `QT_QPA_PLATFORM=offscreen` — **183 passed**.

## Notes and limitations

- Only Windows x64 / CPython 3.11 was gated. Other platforms and Python
  versions are unverified.
- Playback availability probes only prove the modules load and enumerate
  devices on this host; real playback output is M2B scope and was not tested.
- No GPU/model runtime packages were evaluated: M2A uses none, and model
  runtimes remain outside V4 dependencies (see `README.md`).
- The target Windows laptop was not available for this gate; results are
  from the build host above.
- To reproduce the installed set:

  ```powershell
  .\.venv\Scripts\python.exe -m pip install --dry-run --ignore-installed `
      --only-binary=:all: -r requirements.txt -r requirements-dev.txt
  ```
