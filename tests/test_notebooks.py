"""Phase 0 notebook templates are valid, safe, read-only setup artifacts."""

from __future__ import annotations

import ast
import io
import json
from contextlib import redirect_stdout
from pathlib import Path

import pytest

from app.jobs.jobpack import extract_job_pack

V4_ROOT = Path(__file__).resolve().parents[1]
NOTEBOOK_DIR = V4_ROOT / "notebooks"
EXPECTED_NOTEBOOKS = {
    "ace_step": ("phase0_ace_step.ipynb", "ACE-Step 1.5", {"ast_morning_music_001"}),
    "stable_audio": (
        "phase0_stable_audio.ipynb",
        "Stable Audio 3",
        {"ast_morning_sfx_001"},
    ),
    "chatterbox": (
        "phase0_chatterbox.ipynb",
        "Chatterbox Multilingual V3",
        {"ast_morning_narration_001"},
    ),
    "kokoro": ("phase0_kokoro.ipynb", "Kokoro", set()),  # no Kokoro request in example
}

# Expressions that would install, download, call or expose a model/service.
BANNED_CODE_FRAGMENTS = (
    "%pip",
    "!pip",
    "pip install",
    "pip3 install",
    "conda install",
    "uv sync",
    "subprocess",
    "os.system",
    "os.popen",
    "eval(",
    "exec(",
    "urllib",
    "requests.",
    "httpx",
    "socket",
    "gradio",
    "ngrok",
    "http.server",
    "flask",
    "fastapi",
    "share=True",
    "from_pretrained",
    ".generate(",
    "generate_music",
    "KPipeline",
    "ChatterboxMultilingualTTS",
    "StableAudioModel",
    "import torch",
    "from torch",
    "import transformers",
    "from transformers",
    "import acestep",
    "from acestep",
    "import stable_audio",
    "from stable_audio",
    "import chatterbox",
    "from chatterbox",
    "import kokoro",
    "from kokoro",
    "import numpy",
    "from numpy",
    "import soundfile",
    "from soundfile",
    "huggingface_hub",
    "snapshot_download",
    "wget ",
    "curl ",
    "git clone",
)

STDLIB_ALLOWED_IMPORTS = {"pathlib", "json", "os", "sys"}


def _notebooks() -> dict[str, tuple[Path, dict]]:
    loaded: dict[str, tuple[Path, dict]] = {}
    for folder, (filename, _, _) in EXPECTED_NOTEBOOKS.items():
        path = NOTEBOOK_DIR / folder / filename
        loaded[folder] = (path, json.loads(path.read_text(encoding="utf-8")))
    return loaded


def _code_cells(notebook: dict) -> list[dict]:
    return [cell for cell in notebook["cells"] if cell["cell_type"] == "code"]


def _markdown_cells(notebook: dict) -> list[dict]:
    return [cell for cell in notebook["cells"] if cell["cell_type"] == "markdown"]


def test_every_expected_notebook_exists_and_is_valid_nbformat_json():
    loaded = _notebooks()
    assert set(loaded) == set(EXPECTED_NOTEBOOKS)
    for folder, (path, notebook) in loaded.items():
        assert path.is_file(), path
        assert notebook["nbformat"] == 4
        assert notebook["nbformat_minor"] == 5
        assert isinstance(notebook["cells"], list) and len(notebook["cells"]) == 8
        assert notebook["metadata"]["kernelspec"]["name"] == "python3"
        assert notebook["metadata"]["language_info"]["name"] == "python"
        ass = notebook["metadata"]["ass"]
        assert ass == {
            "template": True,
            "phase": 0,
            "milestone": "M1",
            "model": EXPECTED_NOTEBOOKS[folder][1],
            "executed": False,
            "auto_install": False,
            "auto_download": False,
        }
        for cell in notebook["cells"]:
            assert cell["cell_type"] in {"markdown", "code"}
            assert isinstance(cell["source"], list)
            assert all(isinstance(line, str) for line in cell["source"])
            if cell["cell_type"] == "code":
                assert cell["execution_count"] is None
                assert cell["outputs"] == []
        text = path.read_text(encoding="utf-8")
        assert "PHASE 0 GATE" in text
        assert "NotImplementedError" in text


def test_code_cells_import_only_stdlib_and_never_install_download_or_call_models():
    for folder, (path, notebook) in _notebooks().items():
        code_cells = _code_cells(notebook)
        assert len(code_cells) == 4, folder
        for index, cell in enumerate(code_cells):
            source = "".join(cell["source"])
            lowered = source.lower()
            for fragment in BANNED_CODE_FRAGMENTS:
                assert fragment.lower() not in lowered, f"{path.name} code cell {index}: {fragment!r}"
            tree = ast.parse(source, filename=f"{path.name}:code[{index}]")
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        assert alias.name.split(".")[0] in STDLIB_ALLOWED_IMPORTS, alias.name
                elif isinstance(node, ast.ImportFrom):
                    assert node.level == 0
                    assert (node.module or "").split(".")[0] in STDLIB_ALLOWED_IMPORTS, node.module
                    for alias in node.names:
                        assert alias.name != "*"
                elif isinstance(node, ast.Call):
                    if isinstance(node.func, ast.Name):
                        assert node.func.id not in {"open", "eval", "exec", "compile", "__import__"}
        # The last code cell is the gate; no code follows it.
        last_code = code_cells[-1]
        gate_source = "".join(last_code["source"])
        assert "raise NotImplementedError(" in gate_source
        assert "PHASE 0 GATE" in gate_source
        code_positions = [
            index for index, cell in enumerate(notebook["cells"]) if cell["cell_type"] == "code"
        ]
        assert code_positions[-1] == notebook["cells"].index(last_code)
        assert any(
            cell["cell_type"] == "markdown" and "PHASE 0 GATE" in "".join(cell["source"])
            for cell in notebook["cells"]
        )


def test_notebook_markdown_documents_licence_and_safety_notes():
    required_by_folder = {
        "ace_step": (
            "ACE-Step/ACE-Step-1.5",
            "MIT",
            "acestep-v15-turbo",
            "Free T4 suitability",
            "Unverified",
            "unverified",
            "official",
        ),
        "stable_audio": (
            "Stability-AI/stable-audio-3",
            "Stability AI Community License",
            "conditional",
            "USD 1M",
            "not MIT",
            "stable-audio-3-small-sfx",
            "unverified",
        ),
        "chatterbox": (
            "resemble-ai/chatterbox",
            "MIT",
            "retired research",
            "August 2026",
            "PerTh",
            "voice",
            "consent",
            "t3_model",
        ),
        "kokoro": (
            "hexgrad/kokoro",
            "Apache-2.0",
            "hexgrad/Kokoro-82M",
            "496dba118d1a58f5f3db2efc88dbdc216e0483fc89fe6e47ee1f2c53f18ad1e4",
            "24 kHz mono",
            "unverified",
            "espeak-ng",
        ),
    }
    for folder, (_, notebook) in _notebooks().items():
        markdown = "\n".join("".join(cell["source"]) for cell in _markdown_cells(notebook))
        for phrase in required_by_folder[folder]:
            assert phrase.lower() in markdown.lower(), f"{folder}: missing {phrase!r}"
        for phrase in (
            "Phase 0 run sheet",
            "result pack",
            "unknown",
            "docs/phase0_notebooks.md",
        ):
            assert phrase.lower() in markdown.lower(), f"{folder}: missing {phrase!r}"
        # No markdown cell should contain an install command copied into run instructions.
        assert "%pip install" not in markdown.lower()
        assert "pip install" not in markdown.lower()


def test_notebook_code_cells_inspect_example_job_pack_then_stop_at_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    archive = (
        V4_ROOT
        / "examples"
        / "morning_in_the_himalayas"
        / "morning_in_the_himalayas_job_pack.zip"
    )
    job_dir = tmp_path / "job_pack"
    extracted = extract_job_pack(archive, job_dir)
    monkeypatch.setenv("ASS_JOB_DIR", str(job_dir))

    for folder, (path, notebook) in _notebooks().items():
        _, model_name, expected_assets = EXPECTED_NOTEBOOKS[folder]
        code_cells = ["".join(cell["source"]) for cell in _code_cells(notebook)]
        namespace: dict = {}
        output = io.StringIO()
        with redirect_stdout(output):
            for source in code_cells[:3]:  # model card, read-only inspection, selection
                exec(compile(source, f"{path.name}:code", "exec"), namespace)
        printed = output.getvalue()
        assert namespace["TARGET_MODEL_NAME"] == model_name
        assert f"Job: {extracted.spec.job_id}" in printed
        assert "Requested assets: 3" in printed
        assert "Created (UTC):" in printed
        for request in extracted.spec.assets:
            assert request.asset_id in printed
            assert len(request.prompt) > 0
        assert model_name in printed
        if expected_assets:
            assert "Matching asset requests:" in printed
            for asset_id in expected_assets:
                assert asset_id in printed
        else:
            assert "Matching asset requests: []" in printed
            assert "No request in this job pack selects this model." in printed
        # No model output/result files are created by the read-only cells.
        assert sorted(p.name for p in job_dir.iterdir()) == ["README.txt", "job.json", "prompts"]

        gate_output = io.StringIO()
        with redirect_stdout(gate_output):
            with pytest.raises(NotImplementedError, match="PHASE 0 GATE"):
                for source in code_cells[3:]:
                    exec(compile(source, f"{path.name}:gate", "exec"), namespace)


def test_notebook_inspection_rejects_missing_job_and_unsafe_prompt_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _, notebook = _notebooks()["ace_step"]
    code_cells = ["".join(cell["source"]) for cell in _code_cells(notebook)]
    namespace: dict = {}
    monkeypatch.setenv("ASS_JOB_DIR", str(tmp_path / "does_not_exist"))
    with pytest.raises(FileNotFoundError, match="Extracted job pack not found"):
        exec(compile(code_cells[1], "inspect", "exec"), namespace)

    bad_dir = tmp_path / "bad_job_pack"
    (bad_dir / "prompts").mkdir(parents=True)
    job_doc = {
        "job_version": 1,
        "job_id": "job_bad_001",
        "title": "Bad",
        "created_at": "2026-12-26T00:00:00Z",
        "notes": None,
        "model_preferences": [],
        "assets": [
            {
                "asset_id": "ast_bad_001",
                "asset_type": "music",
                "title": "Bad",
                "prompt_file": "../outside.txt",
                "requested_duration_seconds": 1,
                "take_count": 1,
                "seed": None,
            }
        ],
    }
    (bad_dir / "job.json").write_text(json.dumps(job_doc), encoding="utf-8")
    (tmp_path / "outside.txt").write_text("secret", encoding="utf-8")
    monkeypatch.setenv("ASS_JOB_DIR", str(bad_dir))
    with pytest.raises(ValueError, match="Unexpected prompt path"):
        exec(compile(code_cells[1], "inspect", "exec"), {})


def test_notebooks_readme_documents_template_status_and_boundaries():
    readme = " ".join((NOTEBOOK_DIR / "README.md").read_text(encoding="utf-8").split())
    for phrase in (
        "templates only",
        "NotImplementedError",
        "no notebook has been run against a model".lower(),
        "phase0_ace_step.ipynb",
        "phase0_stable_audio.ipynb",
        "phase0_chatterbox.ipynb",
        "phase0_kokoro.ipynb",
        "Stability AI Community License",
        "public generation server",
    ):
        assert phrase.lower() in readme.lower(), phrase
