"""Phase 8 tests: WALCOM-Core 100%-coverage SFT Dataset Factory, Colab/Kaggle GGUF Trainer Notebook,
and Embedded llama.cpp Native Brain (Option A auto-download + local .gguf import + Settings UI).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from model_factory.generate_dataset import build_training_records
from walcom.engine.native_brain import (
    DEFAULT_CORE_GGUF_URL,
    _select_win_cpu_x64_asset,
    import_local_gguf,
    native_models_dir,
    resolve_active_gguf_path,
)
from walcom.settings import Settings
from walcom.tools.base import load_all_tools


@pytest.fixture()
def isolated_p8(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("WALCOM_DATA_DIR", str(tmp_path / "appdata"))
    load_all_tools()
    return tmp_path


def test_walcom_core_dataset_factory_covers_100_percent_of_tools_and_v2_workflows(isolated_p8: Path) -> None:
    records, stats = build_training_records(scale=1, seed=7)
    assert stats["coverage_percent"] == 100.0
    assert stats["covered_tools"] == stats["registered_tools"]
    assert len(records) >= 340

    tags = {r["tag"] for r in records}
    for required_tag in (
        "youtube",
        "screen_click",
        "document_tutor",
        "guided_learning_policy",
        "email_consent_off",
        "email_compile_revise_send",
        "briefing",
        "enterprise_word",
        "enterprise_minutes",
        "enterprise_excel",
        "enterprise_sop",
        "prompt_injection_defense",
    ):
        assert required_tag in tags, f"Missing flagship workflow tag: {required_tag}"


def test_colab_kaggle_gguf_notebook_is_valid_jupyter_json() -> None:
    nb_path = Path(__file__).resolve().parent.parent / "model_factory" / "WALCOM_Core_3B_Colab_Kaggle_Trainer.ipynb"
    assert nb_path.exists()
    nb = json.loads(nb_path.read_text(encoding="utf-8"))
    assert nb["nbformat"] == 4
    joined_src = "\n".join("".join(c.get("source", [])) for c in nb["cells"])
    assert "Qwen2.5-3B-Instruct" in joined_src
    assert "save_pretrained_gguf" in joined_src
    assert "q4_k_m" in joined_src


def test_native_brain_gguf_import_resolution_and_settings_ui(
    isolated_p8: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert DEFAULT_CORE_GGUF_URL == "https://huggingface.co/engten/walcom-core-3b-gguf/resolve/main/walcom-core-3b-q4_k_m.gguf"
    assert Settings().engine_mode == "walcom_core"
    assert resolve_active_gguf_path() is None

    # Simulate a >10 MB quantized GGUF file imported from user's Downloads / USB
    fake_gguf = isolated_p8 / "walcom-core-custom-q4_k_m.gguf"
    with open(fake_gguf, "wb") as f:
        f.write(b"GGUF")
        f.seek(11_000_000)
        f.write(b"\x00")

    imported = import_local_gguf(fake_gguf)
    assert imported.parent == native_models_dir()
    resolved = resolve_active_gguf_path()
    assert resolved == imported

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from walcom.ui.settings_dialog import SettingsDialog

    app = QApplication.instance() or QApplication([])
    s = Settings(engine_mode="walcom_core", native_model_path=str(imported))
    dlg = SettingsDialog(s)
    assert dlg.engine_combo.currentData() == "walcom_core"
    assert "READY:" in dlg.dl_core_btn.text()
    dlg.close()
    app.processEvents()


def test_llama_cpp_release_asset_selector_handles_modern_naming_and_ci_in_progress() -> None:
    fake_releases = [
        {"tag_name": "b8501", "assets": []},  # brand-new tag still compiling on GitHub Actions
        {
            "tag_name": "b8500",
            "assets": [
                {"name": "llama-b8500-bin-win-cuda-12.4-x64.zip", "browser_download_url": "https://example/cuda.zip"},
                {"name": "llama-b8500-bin-win-vulkan-x64.zip", "browser_download_url": "https://example/vulkan.zip"},
                {"name": "llama-b8500-bin-win-arm64.zip", "browser_download_url": "https://example/arm64.zip"},
                {"name": "llama-b8500-bin-win-x64.zip", "browser_download_url": "https://example/win-x64.zip"},
            ],
        },
    ]
    url, name = _select_win_cpu_x64_asset(fake_releases)
    assert name == "llama-b8500-bin-win-x64.zip"
    assert url == "https://example/win-x64.zip"
