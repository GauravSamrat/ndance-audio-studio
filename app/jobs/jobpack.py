"""Job pack (``job_version`` 1): portable batch-generation instructions.

A job pack is a ZIP archive containing only text instructions::

    job.json
    README.txt                 (generated, optional when reading)
    prompts/<asset_id>.txt     (one prompt/narration per requested asset)

The archive never contains audio, model weights or executable code. Model
preferences are recorded as data for a batch notebook/worker; nothing in this
module installs packages, downloads weights or calls a model.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from ..core.constants import (
    ASSET_TYPES,
    JOB_PACK_MAX_ENTRIES,
    JOB_PACK_MAX_UNCOMPRESSED_BYTES,
    JOB_VERSION,
    MAX_JOB_JSON_BYTES,
    MAX_PROMPT_CHARS,
    MAX_REQUESTED_DURATION_SECONDS,
    MAX_TEXT_FILE_BYTES,
    SEED_MAX,
    TAKES_MAX,
    TAKES_MIN,
)
from ..core.errors import JobPackError
from ..core.utils import (
    atomic_write_bytes,
    decode_utf8_text,
    json_loads_strict,
    json_text,
    new_id,
    normalize_timestamp,
    utc_now_iso,
)
from ..core.validation import (
    optional_int,
    optional_nonempty_str,
    require_id,
    require_int,
    require_nonempty_str,
    require_number,
)
from ..core.ziputil import (
    ZipMember,
    inspect_zip_archive,
    read_zip_member,
    write_zip_atomic,
)

__all__ = [
    "JobPackError",
    "ModelPreference",
    "AssetRequest",
    "JobSpec",
    "ExtractedJobPack",
    "new_asset_request",
    "build_job_spec",
    "write_job_pack",
    "create_job_pack",
    "read_job_pack",
    "validate_job_pack",
    "extract_job_pack",
    "job_pack_files",
]

_PREFERENCE_KEYS = ("asset_type", "provider", "model_name", "model_version")
_REQUEST_KEYS = (
    "asset_id",
    "asset_type",
    "title",
    "prompt_file",
    "requested_duration_seconds",
    "take_count",
    "seed",
)
_JOB_KEYS = (
    "job_version",
    "job_id",
    "title",
    "created_at",
    "notes",
    "model_preferences",
    "assets",
)


def _require_mapping_keys(
    data: Any, keys: tuple[str, ...], label: str
) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise JobPackError(f"{label} must be a JSON object.")
    unknown = sorted(set(data) - set(keys))
    if unknown:
        raise JobPackError(f"{label} has unknown field(s): {', '.join(unknown)}.")
    missing = [key for key in keys if key not in data]
    if missing:
        raise JobPackError(f"{label} is missing required field(s): {', '.join(missing)}.")
    return data


def _as_sequence(value: Any, label: str) -> Sequence[Any]:
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, (list, tuple)):
        raise JobPackError(f"{label} must be a list.")
    return value


@dataclass(frozen=True)
class ModelPreference:
    """Preferred provider/model for one asset type (advisory job metadata)."""

    asset_type: str
    provider: str
    model_name: str
    model_version: str

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        if self.asset_type not in ASSET_TYPES:
            raise JobPackError(
                "model_preferences.asset_type must be one of: " + ", ".join(ASSET_TYPES) + "."
            )
        require_nonempty_str(self.provider, "model_preferences.provider", error=JobPackError)
        require_nonempty_str(self.model_name, "model_preferences.model_name", error=JobPackError)
        require_nonempty_str(
            self.model_version, "model_preferences.model_version", error=JobPackError
        )
        if self.provider == "manual":
            raise JobPackError("A generation job cannot prefer the 'manual' provider.")

    def to_dict(self) -> dict[str, str]:
        return {
            "asset_type": self.asset_type,
            "provider": self.provider,
            "model_name": self.model_name,
            "model_version": self.model_version,
        }

    @classmethod
    def from_dict(cls, data: Any) -> "ModelPreference":
        checked = _require_mapping_keys(data, _PREFERENCE_KEYS, "model_preferences entry")
        return cls(
            asset_type=checked["asset_type"],
            provider=checked["provider"],
            model_name=checked["model_name"],
            model_version=checked["model_version"],
        )


@dataclass(frozen=True)
class AssetRequest:
    """One requested asset, its prompt text, duration and requested take count."""

    asset_id: str
    asset_type: str
    title: str
    prompt: str
    requested_duration_seconds: float
    take_count: int = 1
    seed: int | None = None

    def __post_init__(self) -> None:
        require_id(self.asset_id, "asset_id", error=JobPackError)
        if self.asset_type not in ASSET_TYPES:
            raise JobPackError(
                "asset_type must be one of: " + ", ".join(ASSET_TYPES) + "."
            )
        require_nonempty_str(self.title, "title", error=JobPackError)
        if not isinstance(self.prompt, str):
            raise JobPackError("prompt must be a string.")
        prompt = self.prompt.strip()
        if not prompt:
            raise JobPackError("prompt must not be empty or whitespace only.")
        if len(prompt) > MAX_PROMPT_CHARS:
            raise JobPackError(
                f"prompt is {len(prompt)} characters; the limit is {MAX_PROMPT_CHARS}."
            )
        object.__setattr__(self, "prompt", prompt)
        duration = require_number(
            self.requested_duration_seconds,
            "requested_duration_seconds",
            exclusive_min=0.0,
            maximum=MAX_REQUESTED_DURATION_SECONDS,
            error=JobPackError,
        )
        object.__setattr__(self, "requested_duration_seconds", duration)
        require_int(
            self.take_count,
            "take_count",
            minimum=TAKES_MIN,
            maximum=TAKES_MAX,
            error=JobPackError,
        )
        optional_int(self.seed, "seed", minimum=0, maximum=SEED_MAX, error=JobPackError)

    @property
    def prompt_file(self) -> str:
        return f"prompts/{self.asset_id}.txt"

    def to_dict(self) -> dict[str, Any]:
        """The job.json form: prompt text lives in ``prompt_file``, not inline."""
        return {
            "asset_id": self.asset_id,
            "asset_type": self.asset_type,
            "title": self.title,
            "prompt_file": self.prompt_file,
            "requested_duration_seconds": self.requested_duration_seconds,
            "take_count": self.take_count,
            "seed": self.seed,
        }

    @classmethod
    def from_dict(cls, data: Any, prompt: str) -> "AssetRequest":
        checked = _require_mapping_keys(data, _REQUEST_KEYS, "assets entry")
        if checked["prompt_file"] != f"prompts/{checked['asset_id']}.txt":
            raise JobPackError(
                "assets[].prompt_file must be 'prompts/<asset_id>.txt' for the same asset_id."
            )
        return cls(
            asset_id=checked["asset_id"],
            asset_type=checked["asset_type"],
            title=checked["title"],
            prompt=prompt,
            requested_duration_seconds=checked["requested_duration_seconds"],
            take_count=checked["take_count"],
            seed=checked["seed"],
        )


@dataclass(frozen=True)
class JobSpec:
    """A validated job: identity, preferences and requested assets."""

    job_id: str
    title: str
    model_preferences: tuple[ModelPreference, ...]
    assets: tuple[AssetRequest, ...]
    created_at: str = field(default_factory=utc_now_iso)
    notes: str | None = None
    job_version: int = JOB_VERSION

    def __post_init__(self) -> None:
        if not isinstance(self.model_preferences, tuple):
            try:
                object.__setattr__(
                    self, "model_preferences", tuple(self.model_preferences)
                )
            except TypeError as exc:
                raise JobPackError("model_preferences must be a sequence.") from exc
        if not isinstance(self.assets, tuple):
            try:
                object.__setattr__(self, "assets", tuple(self.assets))
            except TypeError as exc:
                raise JobPackError("assets must be a sequence.") from exc
        normalized_time = normalize_timestamp(
            self.created_at, "created_at", error=JobPackError
        )
        object.__setattr__(self, "created_at", normalized_time)
        self.validate()

    def validate(self) -> None:
        if isinstance(self.job_version, bool) or self.job_version != JOB_VERSION:
            raise JobPackError(
                f"Unsupported job_version {self.job_version!r}; expected {JOB_VERSION}."
            )
        require_id(self.job_id, "job_id", error=JobPackError)
        require_nonempty_str(self.title, "title", error=JobPackError)
        optional_nonempty_str(self.notes, "notes", error=JobPackError)
        if not self.model_preferences:
            raise JobPackError("A job needs at least one model preference.")
        if not self.assets:
            raise JobPackError("A job needs at least one requested asset.")

        preferences: dict[str, ModelPreference] = {}
        for preference in self.model_preferences:
            if not isinstance(preference, ModelPreference):
                raise JobPackError("model_preferences must contain ModelPreference objects.")
            preference.validate()
            if preference.asset_type in preferences:
                raise JobPackError(
                    f"Duplicate model preference for asset_type '{preference.asset_type}'."
                )
            preferences[preference.asset_type] = preference

        seen_assets: set[str] = set()
        for asset in self.assets:
            if not isinstance(asset, AssetRequest):
                raise JobPackError("assets must contain AssetRequest objects.")
            if asset.asset_id in seen_assets:
                raise JobPackError(f"Job has duplicate asset_id '{asset.asset_id}'.")
            seen_assets.add(asset.asset_id)
            if asset.asset_type not in preferences:
                raise JobPackError(
                    f"No model preference is defined for asset_type '{asset.asset_type}' "
                    f"(requested by '{asset.asset_id}')."
                )

    @property
    def total_takes(self) -> int:
        return sum(asset.take_count for asset in self.assets)

    @property
    def preferences_by_type(self) -> dict[str, ModelPreference]:
        return {preference.asset_type: preference for preference in self.model_preferences}

    def to_job_dict(self) -> dict[str, Any]:
        return {
            "job_version": self.job_version,
            "job_id": self.job_id,
            "title": self.title,
            "created_at": self.created_at,
            "notes": self.notes,
            "model_preferences": [
                preference.to_dict() for preference in self.model_preferences
            ],
            "assets": [asset.to_dict() for asset in self.assets],
        }

    @classmethod
    def from_job_dict(
        cls, data: Any, prompts: Mapping[str, str]
    ) -> "JobSpec":
        checked = _require_mapping_keys(data, _JOB_KEYS, "job.json")
        if not isinstance(prompts, Mapping):
            raise JobPackError("prompts must be a mapping of prompt_file to text.")
        raw_preferences = _as_sequence(checked["model_preferences"], "model_preferences")
        raw_assets = _as_sequence(checked["assets"], "assets")
        requests: list[AssetRequest] = []
        used_prompts: set[str] = set()
        for index, raw_asset in enumerate(raw_assets):
            if not isinstance(raw_asset, dict):
                raise JobPackError(f"assets[{index}] must be a JSON object.")
            prompt_file = raw_asset.get("prompt_file")
            if not isinstance(prompt_file, str):
                raise JobPackError(f"assets[{index}].prompt_file must be a string.")
            if prompt_file not in prompts:
                raise JobPackError(f"Missing prompt file '{prompt_file}' in job pack.")
            prompt = prompts[prompt_file]
            if not isinstance(prompt, str):
                raise JobPackError(f"Prompt file '{prompt_file}' must decode to text.")
            requests.append(AssetRequest.from_dict(raw_asset, prompt))
            used_prompts.add(prompt_file)
        extra_prompts = sorted(set(prompts) - used_prompts)
        if extra_prompts:
            raise JobPackError(
                "Job pack contains prompt file(s) not referenced by any asset: "
                + ", ".join(extra_prompts)
                + "."
            )
        return cls(
            job_version=checked["job_version"],
            job_id=checked["job_id"],
            title=checked["title"],
            created_at=checked["created_at"],
            notes=checked["notes"],
            model_preferences=tuple(
                ModelPreference.from_dict(item) for item in raw_preferences
            ),
            assets=tuple(requests),
        )


def new_asset_request(
    *,
    asset_type: str,
    title: str,
    prompt: str,
    requested_duration_seconds: float,
    take_count: int = 1,
    seed: int | None = None,
    asset_id: str | None = None,
) -> AssetRequest:
    """Create a request with a fresh unique asset ID unless one is supplied."""
    return AssetRequest(
        asset_id=asset_id if asset_id is not None else new_id("ast"),
        asset_type=asset_type,
        title=title,
        prompt=prompt,
        requested_duration_seconds=requested_duration_seconds,
        take_count=take_count,
        seed=seed,
    )


def build_job_spec(
    *,
    title: str,
    assets: Sequence[AssetRequest],
    model_preferences: Sequence[ModelPreference],
    job_id: str | None = None,
    notes: str | None = None,
    created_at: str | None = None,
) -> JobSpec:
    """Validate a request and assign fresh IDs when not provided."""
    return JobSpec(
        job_id=job_id if job_id is not None else new_id("job"),
        title=title,
        model_preferences=tuple(model_preferences),
        assets=tuple(assets),
        created_at=created_at if created_at is not None else utc_now_iso(),
        notes=notes,
    )


def _job_readme(spec: JobSpec) -> str:
    lines = [
        "Abundance Sound Studio V4 - Job Pack",
        "====================================",
        "",
        f"Job ID: {spec.job_id}",
        f"Title: {spec.title}",
        f"Created (UTC): {spec.created_at}",
        f"Job format version: {spec.job_version}",
        f"Requested assets: {len(spec.assets)}",
        f"Total requested takes: {spec.total_takes}",
        "",
    ]
    if spec.notes:
        lines.extend(["Notes:", spec.notes, ""])
    lines.append("Model preferences:")
    for preference in spec.model_preferences:
        lines.append(
            f"- {preference.asset_type}: {preference.provider} / "
            f"{preference.model_name} / {preference.model_version}"
        )
    lines.extend(["", "Requested assets:"])
    for asset in spec.assets:
        lines.append(
            f"- {asset.asset_id} [{asset.asset_type}] {asset.title}: "
            f"{asset.requested_duration_seconds:g}s x {asset.take_count} take(s); "
            f"prompt: {asset.prompt_file}; seed: "
            f"{asset.seed if asset.seed is not None else '(not fixed)'}"
        )
    lines.extend(
        [
            "",
            "This archive contains instructions only. It contains no audio.",
            "A model preference is not a licence grant; check each model's licence before use.",
            "",
        ]
    )
    return "\n".join(lines)


def job_pack_files(spec: JobSpec) -> dict[str, bytes]:
    """Return the exact file map that :func:`write_job_pack` archives."""
    if not isinstance(spec, JobSpec):
        raise JobPackError("job_pack_files expects a JobSpec instance.")
    spec.validate()
    job_bytes = json_text(spec.to_job_dict()).encode("utf-8")
    if len(job_bytes) > MAX_JOB_JSON_BYTES:
        raise JobPackError("job.json would exceed the maximum allowed size.")
    files: dict[str, bytes] = {"job.json": job_bytes, "README.txt": _job_readme(spec).encode("utf-8")}
    for asset in spec.assets:
        prompt_bytes = asset.prompt.encode("utf-8")
        if len(prompt_bytes) > MAX_TEXT_FILE_BYTES:
            raise JobPackError(
                f"Prompt for '{asset.asset_id}' is too large once UTF-8 encoded."
            )
        files[asset.prompt_file] = prompt_bytes
    return files


def write_job_pack(archive_path: Path | str, spec: JobSpec) -> Path:
    """Write a validated spec as a deterministic job-pack ZIP (atomically)."""
    files = job_pack_files(spec)
    return write_zip_atomic(archive_path, list(files.items()))


def create_job_pack(
    archive_path: Path | str,
    *,
    title: str,
    assets: Sequence[AssetRequest],
    model_preferences: Sequence[ModelPreference],
    job_id: str | None = None,
    notes: str | None = None,
    created_at: str | None = None,
) -> JobSpec:
    """Build a spec and write it as a job pack in one call."""
    spec = build_job_spec(
        title=title,
        assets=assets,
        model_preferences=model_preferences,
        job_id=job_id,
        notes=notes,
        created_at=created_at,
    )
    write_job_pack(archive_path, spec)
    return spec


def _read_json_member(
    zf: zipfile.ZipFile, member: ZipMember, *, limit: int, label: str
) -> Any:
    raw = read_zip_member(zf, member, max_bytes=limit, error=JobPackError)
    text = decode_utf8_text(raw, error=JobPackError, label=label)
    return json_loads_strict(text, error=JobPackError, label=label)


def _load_job_archive(path: Path | str) -> tuple[JobSpec, dict[str, bytes]]:
    archive_path, members = inspect_zip_archive(
        path,
        error=JobPackError,
        max_entries=JOB_PACK_MAX_ENTRIES,
        max_uncompressed_bytes=JOB_PACK_MAX_UNCOMPRESSED_BYTES,
        max_member_bytes=MAX_JOB_JSON_BYTES,
    )
    by_name = {member.name: member for member in members}
    if "job.json" not in by_name:
        raise JobPackError("Job pack is missing 'job.json' at the archive root.")

    files: dict[str, bytes] = {}
    with zipfile.ZipFile(archive_path, "r") as zf:
        job_data = _read_json_member(
            zf, by_name["job.json"], limit=MAX_JOB_JSON_BYTES, label="job.json"
        )
        files["job.json"] = read_zip_member(
            zf, by_name["job.json"], max_bytes=MAX_JOB_JSON_BYTES, error=JobPackError
        )
        if "README.txt" in by_name:
            readme_raw = read_zip_member(
                zf, by_name["README.txt"],
                max_bytes=MAX_TEXT_FILE_BYTES,
                error=JobPackError,
            )
            decode_utf8_text(readme_raw, error=JobPackError, label="README.txt")
            files["README.txt"] = readme_raw
        prompts: dict[str, str] = {}
        for name, member in by_name.items():
            if name in {"job.json", "README.txt"}:
                continue
            if not (name.startswith("prompts/") and name.endswith(".txt")):
                raise JobPackError(f"Unexpected file in job pack: '{name}'.")
            raw = read_zip_member(
                zf, member, max_bytes=MAX_TEXT_FILE_BYTES, error=JobPackError
            )
            prompts[name] = decode_utf8_text(
                raw, error=JobPackError, label=f"prompt file '{name}'"
            )
            files[name] = raw

    spec = JobSpec.from_job_dict(job_data, prompts)
    expected = {"job.json"} | {asset.prompt_file for asset in spec.assets}
    if "README.txt" in files:
        expected.add("README.txt")
    actual = set(files)
    extra = sorted(actual - expected)
    missing = sorted(expected - actual)
    if extra:
        raise JobPackError("Unexpected file(s) in job pack: " + ", ".join(extra) + ".")
    if missing:
        raise JobPackError("Job pack is missing file(s): " + ", ".join(missing) + ".")
    return spec, files


def read_job_pack(path: Path | str) -> JobSpec:
    """Read and fully validate a job pack, returning its :class:`JobSpec`."""
    spec, _ = _load_job_archive(path)
    return spec


def validate_job_pack(path: Path | str) -> JobSpec:
    """Alias for :func:`read_job_pack`; validation has no side effects."""
    return read_job_pack(path)


@dataclass(frozen=True)
class ExtractedJobPack:
    spec: JobSpec
    directory: Path


def extract_job_pack(path: Path | str, destination: Path | str) -> ExtractedJobPack:
    """Validate a job pack, then write only its known text files to a folder.

    No ZIP path is ever passed to an extractor. The destination is created if
    needed; existing known files are replaced atomically. Known files from a
    previous different job pack are not deleted.
    """
    spec, files = _load_job_archive(path)
    dest = Path(destination)
    if dest.exists() and not dest.is_dir():
        raise JobPackError(f"Extraction destination is not a directory: '{dest}'.")
    try:
        dest.mkdir(parents=True, exist_ok=True)
        base = dest.resolve()
    except OSError as exc:
        raise JobPackError(f"Cannot create extraction directory '{dest}': {exc}") from exc

    targets: list[tuple[Path, bytes]] = []
    for name in sorted(files):
        target = dest.joinpath(*name.split("/"))
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            resolved = target.resolve()
        except OSError as exc:
            raise JobPackError(f"Cannot prepare extraction path for '{name}': {exc}") from exc
        if resolved != base and base not in resolved.parents:
            raise JobPackError(
                f"Refusing to extract '{name}' outside the destination directory."
            )
        if resolved.exists() and resolved.is_dir():
            raise JobPackError(f"Extraction target for '{name}' is a directory.")
        targets.append((resolved, files[name]))

    for target, data in targets:
        try:
            atomic_write_bytes(target, data)
        except OSError as exc:
            raise JobPackError(f"Cannot write extracted file '{target}': {exc}") from exc
    return ExtractedJobPack(spec=spec, directory=base)
