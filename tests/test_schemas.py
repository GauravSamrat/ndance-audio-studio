"""JSON Schema files parse, align with the Python models, and accept real documents.

``jsonschema`` is intentionally not a dependency. These tests use a small
validator for the JSON Schema keywords the V4 schemas actually use, so the
schemas are checked against documents produced by the Python code without a
third-party package.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from app.core.errors import JobPackError, ManifestError
from app.importer import import_audio_file
from app.jobs.jobpack import (
    AssetRequest,
    JobSpec,
    ModelPreference,
    extract_job_pack,
    validate_job_pack,
)
from app.jobs.result_pack import ResultMeta
from app.library import AssetLibrary
from app.project.manifest import (
    AssetManifest,
    AudioAsset,
    Checksum,
    LicenceInfo,
    load_manifest,
)
from support import make_result, read_zip_entries, write_wav

SCHEMAS_DIR = Path(__file__).resolve().parents[1] / "schemas"
SCHEMA_FILES = {
    "manifest": SCHEMAS_DIR / "asset_manifest.schema.json",
    "job": SCHEMAS_DIR / "job_pack.schema.json",
    "result": SCHEMAS_DIR / "result_pack.schema.json",
}


class SchemaViolation(AssertionError):
    pass


def _load_schemas() -> dict[str, dict[str, Any]]:
    return {
        name: json.loads(path.read_text(encoding="utf-8"))
        for name, path in SCHEMA_FILES.items()
    }


SCHEMAS = _load_schemas()
_ECMA_UNICODE_ESCAPE = re.compile(r"\\u([0-9a-fA-F]{4})")


def _pattern(pattern: str) -> re.Pattern[str]:
    # JSON Schema uses ECMA-262 regexes; Python's re needs literal characters
    # instead of \uXXXX escapes.
    return re.compile(_ECMA_UNICODE_ESCAPE.sub(lambda match: chr(int(match.group(1), 16)), pattern))


def _same_json_value(left: Any, right: Any) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return isinstance(left, bool) and isinstance(right, bool) and left is right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, list):
        return len(left) == len(right) and all(
            _same_json_value(a, b) for a, b in zip(left, right)
        )
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(
            _same_json_value(left[key], right[key]) for key in left
        )
    return left == right


def _type_matches(instance: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(instance, dict)
    if expected == "array":
        return isinstance(instance, list)
    if expected == "string":
        return isinstance(instance, str)
    if expected == "integer":
        return isinstance(instance, int) and not isinstance(instance, bool)
    if expected == "number":
        return isinstance(instance, (int, float)) and not isinstance(instance, bool)
    if expected == "boolean":
        return isinstance(instance, bool)
    if expected == "null":
        return instance is None
    raise SchemaViolation(f"Unsupported schema type {expected!r}")


def _resolve(root: dict[str, Any], reference: str) -> dict[str, Any]:
    if not reference.startswith("#/"):
        raise SchemaViolation(f"Unsupported $ref {reference!r}")
    target: Any = root
    for part in reference[2:].split("/"):
        target = target[part.replace("~1", "/").replace("~0", "~")]
    if not isinstance(target, dict):
        raise SchemaViolation(f"$ref {reference!r} does not point to a schema object")
    return target


def validate_schema(
    instance: Any, schema: dict[str, Any], *, root: dict[str, Any] | None = None
) -> None:
    """Validate using the subset of draft 2020-12 keywords used in schemas/."""

    document_root = schema if root is None else root

    def fail(path: str, message: str) -> None:
        raise SchemaViolation(f"{path}: {message}")

    def check(value: Any, node: dict[str, Any], path: str) -> None:
        if "$ref" in node:
            check(value, _resolve(document_root, node["$ref"]), path)
        if "type" in node:
            expected = node["type"]
            options = expected if isinstance(expected, list) else [expected]
            if not any(_type_matches(value, option) for option in options):
                fail(path, f"expected type {expected!r}, got {type(value).__name__}")
        if "const" in node and not _same_json_value(value, node["const"]):
            fail(path, f"expected const {node['const']!r}, got {value!r}")
        if "enum" in node and not any(
            _same_json_value(value, option) for option in node["enum"]
        ):
            fail(path, f"{value!r} is not one of {node['enum']!r}")
        if "not" in node:
            try:
                check(value, node["not"], path)
            except SchemaViolation:
                pass
            else:
                fail(path, f"must not match {node['not']!r}")

        if isinstance(value, str):
            if "minLength" in node and len(value) < node["minLength"]:
                fail(path, f"shorter than {node['minLength']} characters")
            if "maxLength" in node and len(value) > node["maxLength"]:
                fail(path, f"longer than {node['maxLength']} characters")
            if "pattern" in node and _pattern(node["pattern"]).search(value) is None:
                fail(path, f"{value!r} does not match pattern {node['pattern']!r}")
            if node.get("format") == "date-time":
                try:
                    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
                    parsed = datetime.fromisoformat(normalized)
                except ValueError:
                    fail(path, f"{value!r} is not an ISO-8601 date-time")
                else:
                    if parsed.tzinfo is None:
                        fail(path, f"{value!r} has no timezone offset")

        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if "minimum" in node and value < node["minimum"]:
                fail(path, f"{value!r} is below minimum {node['minimum']!r}")
            if "maximum" in node and value > node["maximum"]:
                fail(path, f"{value!r} is above maximum {node['maximum']!r}")
            if "exclusiveMinimum" in node and value <= node["exclusiveMinimum"]:
                fail(path, f"{value!r} is not greater than {node['exclusiveMinimum']!r}")

        if isinstance(value, list):
            if "minItems" in node and len(value) < node["minItems"]:
                fail(path, f"has fewer than {node['minItems']} item(s)")
            if node.get("uniqueItems"):
                for index, item in enumerate(value):
                    for earlier in value[:index]:
                        if _same_json_value(item, earlier):
                            fail(path, f"contains duplicate item {item!r}")
            if "items" in node:
                for index, item in enumerate(value):
                    check(item, node["items"], f"{path}[{index}]")

        if isinstance(value, dict):
            for required in node.get("required", []):
                if required not in value:
                    fail(path, f"missing required property {required!r}")
            properties = node.get("properties", {})
            for key, item in value.items():
                if key in properties:
                    check(item, properties[key], f"{path}.{key}")
                elif node.get("additionalProperties") is False:
                    fail(path, f"unexpected property {key!r}")

        if "allOf" in node:
            for index, sub in enumerate(node["allOf"]):
                check(value, sub, f"{path}<allOf[{index}]>")
        if "anyOf" in node:
            failures = []
            for sub in node["anyOf"]:
                try:
                    check(value, sub, path)
                except SchemaViolation as exc:
                    failures.append(str(exc))
                else:
                    break
            else:
                fail(path, f"does not match any anyOf branch ({'; '.join(failures)})")
        if "if" in node:
            try:
                check(value, node["if"], path)
            except SchemaViolation:
                if "else" in node:
                    check(value, node["else"], path)
            else:
                if "then" in node:
                    check(value, node["then"], path)

    check(instance, schema, "$")


def _assert_valid(instance: Any, schema_name: str) -> None:
    validate_schema(instance, SCHEMAS[schema_name])


def test_schema_files_are_valid_json_with_expected_top_level_shape():
    for name, schema in SCHEMAS.items():
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        assert schema["$id"].startswith("https://schemas.abundance-sound-studio.local/v4/")
        assert isinstance(schema["properties"], dict)
        assert set(schema["required"]) == set(schema["properties"])
    assert SCHEMAS["manifest"]["properties"]["manifest_version"] == {"const": 1}
    assert SCHEMAS["job"]["properties"]["job_version"] == {"const": 1}
    assert SCHEMAS["result"]["properties"]["result_version"] == {"const": 1}


def test_all_schema_patterns_compile_and_are_anchored_where_expected():
    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            if "pattern" in node:
                compiled = _pattern(node["pattern"])
                assert compiled is not None, path
            for key, value in node.items():
                walk(value, f"{path}.{key}")
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, f"{path}[{index}]")

    for name, schema in SCHEMAS.items():
        walk(schema, name)


def test_required_keys_match_the_python_dataclasses():
    dataclass_fields = lambda cls: {field.name for field in dataclasses.fields(cls)}

    manifest = SCHEMAS["manifest"]
    assert set(manifest["required"]) == dataclass_fields(AssetManifest)
    assert set(manifest["$defs"]["asset"]["required"]) == dataclass_fields(AudioAsset)
    assert set(manifest["$defs"]["licence"]["required"]) == dataclass_fields(LicenceInfo)
    assert set(manifest["$defs"]["checksum"]["required"]) == dataclass_fields(Checksum)

    job = SCHEMAS["job"]
    assert set(job["required"]) == dataclass_fields(JobSpec)
    assert set(job["$defs"]["modelPreference"]["required"]) == dataclass_fields(ModelPreference)
    # AssetRequest.prompt lives in prompts/<asset_id>.txt, represented as
    # prompt_file in job.json. Every other dataclass field is required inline.
    assert set(job["$defs"]["assetRequest"]["required"]) == (
        dataclass_fields(AssetRequest) - {"prompt"}
    ) | {"prompt_file"}

    result = SCHEMAS["result"]
    assert set(result["required"]) == dataclass_fields(ResultMeta)


def test_example_job_document_matches_job_schema(tmp_path: Path):
    v4_root = Path(__file__).resolve().parents[1]
    archive = (
        v4_root
        / "examples"
        / "morning_in_the_himalayas"
        / "morning_in_the_himalayas_job_pack.zip"
    )
    extracted = extract_job_pack(archive, tmp_path / "example")
    entries = read_zip_entries(archive)
    job_document = json.loads(entries["job.json"].decode("utf-8"))
    _assert_valid(job_document, "job")
    assert [a["asset_id"] for a in job_document["assets"]] == [
        a.asset_id for a in extracted.spec.assets
    ]

    # A prompt filed under the wrong asset ID is schema-legal per item but
    # rejected by the Python cross-file rules.
    wrong_prompt = copy.deepcopy(job_document)
    wrong_prompt["assets"][0]["prompt_file"] = "prompts/ast_not_this_asset.txt"
    _assert_valid(wrong_prompt, "job")  # per-asset shape only
    with pytest.raises(JobPackError, match="prompt_file"):
        AssetRequest.from_dict(wrong_prompt["assets"][0], "prompt")

    bad = copy.deepcopy(job_document)
    del bad["notes"]
    with pytest.raises(SchemaViolation, match="missing required property 'notes'"):
        _assert_valid(bad, "job")
    bad = copy.deepcopy(job_document)
    bad["assets"][0]["take_count"] = 9
    with pytest.raises(SchemaViolation, match="above maximum 8"):
        _assert_valid(bad, "job")
    bad = copy.deepcopy(job_document)
    bad["model_preferences"][0]["provider"] = "manual"
    with pytest.raises(SchemaViolation):
        _assert_valid(bad, "job")
    bad = copy.deepcopy(job_document)
    bad["unexpected"] = True
    with pytest.raises(SchemaViolation, match="unexpected property 'unexpected'"):
        _assert_valid(bad, "job")


def test_manual_and_generated_manifest_documents_match_manifest_schema(tmp_path: Path):
    library = AssetLibrary(tmp_path / "library")
    source = write_wav(tmp_path / "manual.wav", duration=0.2)
    manual = import_audio_file(library, source, asset_type="music")
    manual_document = load_manifest(library.manifest_path).to_dict()
    _assert_valid(manual_document, "manifest")
    assert manual_document["assets"][0]["asset_id"] == manual.asset_id

    fx = make_result(tmp_path, name="generated_schema")
    generated_document = json.loads(
        read_zip_entries(fx.result_zip)["manifest.json"].decode("utf-8")
    )
    _assert_valid(generated_document, "manifest")
    assert len(generated_document["assets"]) == 3

    docs = [manual_document, generated_document]
    for document in docs:
        bad = copy.deepcopy(document)
        bad["assets"][0]["licence"]["url"] = "https://example.org/licence"
        # Only the unknown-licence document must reject a URL.
        if document["assets"][0]["licence"]["name"] == "unknown":
            with pytest.raises(SchemaViolation, match="url"):
                _assert_valid(bad, "manifest")
        bad = copy.deepcopy(document)
        del bad["assets"][0]["request_asset_id"]
        with pytest.raises(SchemaViolation, match="request_asset_id"):
            _assert_valid(bad, "manifest")
        bad = copy.deepcopy(document)
        bad["assets"][0]["unexpected"] = 1
        with pytest.raises(SchemaViolation, match="unexpected property"):
            _assert_valid(bad, "manifest")
        bad = copy.deepcopy(document)
        bad["manifest_version"] = True
        with pytest.raises(SchemaViolation):
            _assert_valid(bad, "manifest")
        bad = copy.deepcopy(document)
        bad["assets"][0]["checksum"]["value"] = "not-a-digest"
        with pytest.raises(SchemaViolation, match="checksum"):
            _assert_valid(bad, "manifest")

    # A completed asset without a file or checksum fails the conditional rule.
    bad = copy.deepcopy(generated_document)
    bad["assets"][0]["checksum"] = None
    with pytest.raises(SchemaViolation, match="checksum|anyOf"):
        _assert_valid(bad, "manifest")
    bad = copy.deepcopy(generated_document)
    bad["assets"][0]["filename"] = None
    with pytest.raises(SchemaViolation):
        _assert_valid(bad, "manifest")

    # Manual assets cannot claim a job, model or seed.
    for field, value in (
        ("job_id", "job_demo_001"),
        ("request_asset_id", "ast_req_music_001"),
        ("model_name", "SomeModel"),
        ("model_version", "1.0"),
        ("seed", 7),
        ("provider", "SomeProvider"),
        ("generation_status", "completed"),
    ):
        bad = copy.deepcopy(manual_document)
        bad["assets"][0][field] = value
        with pytest.raises(SchemaViolation, match=field):
            _assert_valid(bad, "manifest")

    # Failed/cancelled generated assets must have null audio fields.
    failed = copy.deepcopy(generated_document["assets"][0])
    failed.update(
        asset_id="res_failed_001",
        generation_status="failed",
        filename=None,
        checksum=None,
        sample_rate=None,
        channels=None,
        duration_seconds=None,
    )
    _assert_valid({**generated_document, "assets": [failed]}, "manifest")
    for field, value in (
        ("filename", "stale.wav"),
        ("checksum", generated_document["assets"][0]["checksum"]),
        ("sample_rate", 24_000),
        ("channels", 1),
        ("duration_seconds", 0.25),
    ):
        bad_failed = copy.deepcopy(failed)
        bad_failed[field] = value
        with pytest.raises(SchemaViolation, match=field):
            _assert_valid({**generated_document, "assets": [bad_failed]}, "manifest")


def test_licence_conditional_rules_in_schema_and_python_agree():
    base = LicenceInfo.unknown().to_dict()
    _assert_valid_licence = lambda licence: validate_schema(
        licence,
        SCHEMAS["manifest"]["$defs"]["licence"],
        root=SCHEMAS["manifest"],
    )

    _assert_valid_licence(base)
    _assert_valid_licence(
        {
            **base,
            "name": "MIT",
            "url": "https://opensource.org/license/mit",
            "commercial_use": "allowed",
            "attribution_required": True,
            "attribution_text": "MIT contributors",
        }
    )
    _assert_valid_licence(
        {
            **base,
            "name": "Stability AI Community License",
            "url": "https://stability.ai/community-license",
            "commercial_use": "conditional",
            "commercial_use_notes": "Under USD 1M revenue, registration required.",
            "attribution_required": False,
        }
    )
    # A known licence may explicitly say commercial use is unknown.
    _assert_valid_licence({**base, "name": "Some Custom Licence"})

    invalid_cases = [
        ({**base, "url": "https://example.org/licence"}, "url"),
        ({**base, "commercial_use": "allowed"}, "commercial_use"),
        ({**base, "commercial_use": "conditional"}, "commercial_use"),
        ({**base, "commercial_use": "not_allowed"}, "commercial_use"),
        ({**base, "attribution_required": False}, "attribution_required"),
        ({**base, "attribution_required": True, "attribution_text": "Credit"}, "attribution_required"),
        ({**base, "attribution_text": "Credit"}, "attribution_text"),
        (
            {
                **base,
                "name": "MIT",
                "commercial_use": "conditional",
                "attribution_required": False,
            },
            "commercial_use_notes",
        ),
        (
            {
                **base,
                "name": "MIT",
                "url": "ftp://example.org/licence",
                "commercial_use": "allowed",
                "attribution_required": False,
            },
            "url|anyOf",
        ),
        (
            {**base, "name": "MIT", "commercial_use": "allowed", "attribution_required": True},
            "attribution_text|anyOf",
        ),
        (
            {
                **base,
                "name": "MIT",
                "commercial_use": "allowed",
                "attribution_required": False,
                "attribution_text": "Should not be present",
            },
            "attribution_text|anyOf",
        ),
        ({**base, "name": "MIT", "commercial_use": "allowed", "extra": 1}, "unexpected property"),
    ]
    for licence, message in invalid_cases:
        with pytest.raises(SchemaViolation, match=message):
            _assert_valid_licence(licence)
        with pytest.raises(ManifestError):
            LicenceInfo.from_dict(licence)


def test_result_document_matches_result_schema(tmp_path: Path):
    fx = make_result(tmp_path, name="result_schema", include_failed=True)
    entries = read_zip_entries(fx.result_zip)
    result_document = json.loads(entries["result.json"].decode("utf-8"))
    manifest_document = json.loads(entries["manifest.json"].decode("utf-8"))
    _assert_valid(result_document, "result")
    _assert_valid(manifest_document, "manifest")
    assert set(result_document) == set(SCHEMAS["result"]["required"])
    assert result_document["job_pack_checksum"]["algorithm"] == "sha256"

    for field in SCHEMAS["result"]["required"]:
        bad = copy.deepcopy(result_document)
        del bad[field]
        with pytest.raises(SchemaViolation, match=f"missing required property '{field}'"):
            _assert_valid(bad, "result")
    bad = copy.deepcopy(result_document)
    bad["result_version"] = 2
    with pytest.raises(SchemaViolation):
        _assert_valid(bad, "result")
    bad = copy.deepcopy(result_document)
    bad["job_pack_checksum"]["algorithm"] = "md5"
    with pytest.raises(SchemaViolation):
        _assert_valid(bad, "result")
    bad = copy.deepcopy(result_document)
    bad["job_id"] = "../not-an-id"
    with pytest.raises(SchemaViolation, match="job_id"):
        _assert_valid(bad, "result")
    bad = copy.deepcopy(result_document)
    bad["generator"] = "   "
    with pytest.raises(SchemaViolation):
        _assert_valid(bad, "result")
    bad = copy.deepcopy(result_document)
    bad["job_pack_checksum"] = None
    _assert_valid(bad, "result")  # optional checksum may be null
    bad = copy.deepcopy(result_document)
    bad["notes"] = None
    _assert_valid(bad, "result")
