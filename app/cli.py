"""Milestone 1 command line interface.

Run from the V4 project root::

    python -m app validate-job-pack pack.zip
    python -m app extract-job-pack pack.zip extracted/
    python -m app validate-manifest library/manifest.json
    python -m app verify-result-pack results.zip --job-pack pack.zip
    python -m app import-result-pack results.zip --library library/ --job-pack pack.zip
    python -m app import-audio song.wav --library library/ --asset-type music

The CLI never installs packages, downloads models or calls an AI model.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from .audio.verify import verify_audio_asset
from .core.constants import (
    ASSET_TYPES,
    COMMERCIAL_USE_VALUES,
)
from .core.errors import AssError, AudioImportError, ManifestError
from .importer import import_audio_file, import_result_pack
from .jobs.jobpack import extract_job_pack, validate_job_pack
from .jobs.result_pack import (
    extract_result_pack,
    validate_result_pack,
    verify_result_pack,
)
from .library.library import AssetLibrary
from .project.manifest import LicenceInfo, load_manifest


def _bool_text(value: str) -> bool:
    lowered = value.strip().lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    raise argparse.ArgumentTypeError("expected 'true' or 'false'")


def _print_json(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def _cmd_validate_manifest(args: argparse.Namespace) -> int:
    manifest = load_manifest(args.manifest)
    _print_json(
        {
            "manifest_version": manifest.manifest_version,
            "valid": True,
            "asset_count": len(manifest.assets),
            "asset_ids": [asset.asset_id for asset in manifest.assets],
        }
    )
    return 0


def _cmd_validate_job_pack(args: argparse.Namespace) -> int:
    spec = validate_job_pack(args.pack)
    _print_json(
        {
            "job_version": spec.job_version,
            "valid": True,
            "job_id": spec.job_id,
            "title": spec.title,
            "asset_count": len(spec.assets),
            "total_takes": spec.total_takes,
            "asset_ids": [asset.asset_id for asset in spec.assets],
        }
    )
    return 0


def _cmd_extract_job_pack(args: argparse.Namespace) -> int:
    extracted = extract_job_pack(args.pack, args.destination)
    _print_json(
        {
            "extracted": True,
            "job_id": extracted.spec.job_id,
            "directory": str(extracted.directory),
        }
    )
    return 0


def _cmd_validate_result_pack(args: argparse.Namespace) -> int:
    pack = validate_result_pack(args.pack, job_pack=args.job_pack)
    _print_json(
        {
            "result_version": pack.meta.result_version,
            "valid": True,
            "job_id": pack.meta.job_id,
            "manifest_version": pack.manifest.manifest_version,
            "asset_ids": [asset.asset_id for asset in pack.manifest.assets],
            "audio_files": list(pack.audio_files),
            "note": "Metadata-level validation only; use verify-result-pack or extract-result-pack to check audio.",
        }
    )
    return 0


def _cmd_extract_result_pack(args: argparse.Namespace) -> int:
    extracted = extract_result_pack(args.pack, args.destination, job_pack=args.job_pack)
    _print_json(
        {
            "result_version": extracted.pack.meta.result_version,
            "verified": True,
            "job_id": extracted.pack.meta.job_id,
            "directory": str(extracted.directory),
            "audio_files": [str(path) for _, path in extracted.audio_files],
        }
    )
    return 0


def _cmd_verify_result_pack(args: argparse.Namespace) -> int:
    pack = verify_result_pack(args.pack, job_pack=args.job_pack)
    _print_json(
        {
            "result_version": pack.meta.result_version,
            "verified": True,
            "job_id": pack.meta.job_id,
            "manifest_version": pack.manifest.manifest_version,
            "asset_ids": [asset.asset_id for asset in pack.manifest.assets],
            "audio_files": list(pack.audio_files),
        }
    )
    return 0


def _licence_from_args(args: argparse.Namespace) -> LicenceInfo | None:
    extras = {
        "--licence-url": args.licence_url,
        "--commercial-use": args.commercial_use,
        "--commercial-notes": args.commercial_notes,
        "--attribution-required": args.attribution_required,
        "--attribution-text": args.attribution_text,
    }
    if args.licence_name is None:
        if any(value is not None for value in extras.values()):
            raise ManifestError(
                "--licence-name is required when any other licence option is supplied."
            )
        return None
    return LicenceInfo(
        name=args.licence_name,
        url=args.licence_url,
        commercial_use=args.commercial_use or "unknown",
        commercial_use_notes=args.commercial_notes,
        attribution_required=args.attribution_required,
        attribution_text=args.attribution_text,
    )


def _cmd_import_audio(args: argparse.Namespace) -> int:
    licence = _licence_from_args(args)
    asset = import_audio_file(
        args.library,
        args.source,
        asset_type=args.asset_type,
        prompt_or_text=args.prompt,
        licence=licence,
        asset_id=args.asset_id,
    )
    _print_json({"imported": True, "asset": asset.to_dict()})
    return 0


def _cmd_import_result_pack(args: argparse.Namespace) -> int:
    library = AssetLibrary(args.library)
    report = import_result_pack(library, args.pack, job_pack=args.job_pack)
    _print_json(
        {
            "imported": True,
            "job_id": report.job_id,
            "imported_asset_ids": list(report.imported_ids),
            "inactive_asset_ids": [asset.asset_id for asset in report.inactive],
            "library_manifest": str(library.manifest_path),
        }
    )
    return 0


def _cmd_verify_library(args: argparse.Namespace) -> int:
    library = AssetLibrary(args.library)
    if not library.manifest_path.exists():
        raise AudioImportError(f"Library manifest not found: '{library.manifest_path}'.")
    manifest = library.load()
    failures: list[dict[str, str]] = []
    verified: list[str] = []
    for asset in manifest.assets:
        if not asset.has_audio_file:
            continue
        try:
            verify_audio_asset(asset, library.audio_path(asset))
        except (AssError, OSError) as exc:
            failures.append({"asset_id": asset.asset_id, "error": str(exc)})
        else:
            verified.append(asset.asset_id)
    _print_json(
        {
            "valid": not failures,
            "verified_asset_ids": verified,
            "failures": failures,
        }
    )
    return 0 if not failures else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app",
        description="Abundance Sound Studio V4 - Milestone 1 asset and job-pack tools.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    p = subparsers.add_parser("validate-manifest", help="Validate an asset manifest JSON file.")
    p.add_argument("manifest")
    p.set_defaults(func=_cmd_validate_manifest)

    p = subparsers.add_parser("validate-job-pack", help="Validate a job-pack ZIP archive.")
    p.add_argument("pack")
    p.set_defaults(func=_cmd_validate_job_pack)

    p = subparsers.add_parser("extract-job-pack", help="Validate and extract a job pack.")
    p.add_argument("pack")
    p.add_argument("destination")
    p.set_defaults(func=_cmd_extract_job_pack)

    p = subparsers.add_parser(
        "validate-result-pack",
        help="Validate result-pack layout and metadata (does not decode audio).",
    )
    p.add_argument("pack")
    p.add_argument("--job-pack", default=None)
    p.set_defaults(func=_cmd_validate_result_pack)

    p = subparsers.add_parser(
        "extract-result-pack",
        help="Fully verify a result pack, then extract it to a folder.",
    )
    p.add_argument("pack")
    p.add_argument("destination")
    p.add_argument("--job-pack", default=None)
    p.set_defaults(func=_cmd_extract_result_pack)

    p = subparsers.add_parser(
        "verify-result-pack",
        help="Fully verify a result pack without extracting it permanently.",
    )
    p.add_argument("pack")
    p.add_argument("--job-pack", default=None)
    p.set_defaults(func=_cmd_verify_result_pack)

    p = subparsers.add_parser(
        "import-audio", help="Manually import one audio file into a library."
    )
    p.add_argument("source")
    p.add_argument("--library", required=True)
    p.add_argument("--asset-type", choices=ASSET_TYPES, default="other")
    p.add_argument("--asset-id", default=None)
    p.add_argument("--prompt", default=None, help="Optional description/notes for the asset.")
    p.add_argument("--licence-name", default=None)
    p.add_argument("--licence-url", default=None)
    p.add_argument("--commercial-use", choices=COMMERCIAL_USE_VALUES, default=None)
    p.add_argument("--commercial-notes", default=None)
    p.add_argument("--attribution-required", type=_bool_text, default=None)
    p.add_argument("--attribution-text", default=None)
    p.set_defaults(func=_cmd_import_audio)

    p = subparsers.add_parser(
        "import-result-pack", help="Verify and import a result pack into a library."
    )
    p.add_argument("pack")
    p.add_argument("--library", required=True)
    p.add_argument("--job-pack", default=None)
    p.set_defaults(func=_cmd_import_result_pack)

    p = subparsers.add_parser(
        "verify-library", help="Re-check every library audio file against manifest.json."
    )
    p.add_argument("--library", required=True)
    p.set_defaults(func=_cmd_verify_library)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (AssError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
