"""Phase 1 unit & integration tests for WALCOM."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from google.genai import types

from walcom import paths, secrets
from walcom.engine.live_session import LiveEngine
from walcom.safety import ConfirmRequest, Gate, judge_spoken
from walcom.settings import Settings
from walcom.tools import winapi
from walcom.tools.base import Risk, coerce_args, load_all_tools


@pytest.fixture()
def isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("WALCOM_DATA_DIR", str(tmp_path))
    return tmp_path


def test_dpapi_secret_roundtrip_and_settings(isolated_data_dir: Path) -> None:
    s = Settings(user_name="Alex", assistant_name="WALCOM", voice="Kore")
    s.set_api_key("AIzaTestSecretKey123456")
    s.save()

    raw_json = (isolated_data_dir / "settings.json").read_text(encoding="utf-8")
    assert "AIzaTestSecretKey123456" not in raw_json  # never stored in plaintext!

    loaded = Settings.load()
    assert loaded.user_name == "Alex"
    assert loaded.voice == "Kore"
    assert loaded.api_key == "AIzaTestSecretKey123456"
    assert secrets.unprotect("corrupt:token") == ""


def test_all_tool_declarations_validate_against_genai() -> None:
    tools = load_all_tools()
    assert len(tools) >= 18
    for name, t in tools.items():
        decl = t.declaration()
        validated = types.FunctionDeclaration.model_validate(decl)
        assert validated.name == name


def test_coerce_args_handles_model_quirks() -> None:
    tools = load_all_tools()
    vol_tool = tools["set_volume"]
    assert coerce_args(vol_tool, {"level": "45%", "extra_ignored": 1}) == {"level": 45}

    open_tool = tools["open_app"]
    assert coerce_args(open_tool, {"name": "notepad", "new_window": "yes"}) == {
        "name": "notepad",
        "new_window": True,
    }


def test_safety_gate_blocks_critical_tools_and_audits(isolated_data_dir: Path) -> None:
    load_all_tools()
    events: list[tuple[str, str]] = []
    gate = Gate(
        confirmer=lambda _prompt, _risk: False,  # user says NO
        on_event=lambda name, _args, res: events.append((name, res["status"])),
    )

    # Safe tool executes directly
    dt = gate.run("get_datetime", {})
    assert dt["status"] == "done"

    # Missing required arg returns 'ask'
    missing = gate.run("open_app", {})
    assert missing["status"] == "ask"

    # Critical tool (shutdown_pc) MUST be blocked when confirmer returns False
    blocked = gate.run("shutdown_pc", {"delay_seconds": 60})
    assert blocked["status"] == "failed"
    assert "did not confirm" in blocked["message"]

    # Unknown tool refused cleanly
    unk = gate.run("nonexistent_tool", {})
    assert unk["status"] == "failed"

    audit_lines = paths.audit_file().read_text(encoding="utf-8").strip().splitlines()
    assert len(audit_lines) == 4
    records = [json.loads(line) for line in audit_lines]
    assert [r["tool"] for r in records] == [
        "get_datetime",
        "open_app",
        "shutdown_pc",
        "nonexistent_tool",
    ]
    assert records[2]["confirmed"] is False


def test_spoken_confirmation_matching() -> None:
    # Sensitive: 'yes' approves, 'cancel' denies
    assert judge_spoken("yes go ahead", Risk.SENSITIVE, "tiger") is True
    assert judge_spoken("no stop", Risk.SENSITIVE, "tiger") is False
    assert judge_spoken("hmm wait a moment", Risk.SENSITIVE, "tiger") is None

    # Critical: plain 'yes' is NOT enough — must say 'confirm <code>'
    assert judge_spoken("yes please do it", Risk.CRITICAL, "tiger") is None
    assert judge_spoken("confirm garden", Risk.CRITICAL, "tiger") is None
    assert judge_spoken("okay confirm tiger", Risk.CRITICAL, "tiger") is True
    assert judge_spoken("never mind cancel", Risk.CRITICAL, "tiger") is False

    req = ConfirmRequest(prompt="Shut down?", risk=Risk.CRITICAL, code="rocket")
    req.hear("confirm")
    assert not req.event.is_set()
    req.hear("rocket")
    assert req.event.is_set()
    assert req.answer is True


def test_key_combo_parser() -> None:
    vks = winapi.parse_combo("ctrl+shift+s")
    assert vks == [0x11, 0x10, ord("S")]
    assert winapi.parse_combo("alt+f4") == [0x12, 0x73]
    with pytest.raises(ValueError):
        winapi.parse_combo("ctrl+notakey")


def test_live_connect_config_schema_validates(isolated_data_dir: Path) -> None:
    s = Settings(assistant_name="WALCOM", user_name="Tester")
    eng = LiveEngine(s)
    for rich in (True, False):
        cfg = eng._build_config(rich=rich)
        validated = types.LiveConnectConfig.model_validate(cfg)
        assert validated.response_modalities == [types.Modality.AUDIO]


def test_hud_renders_offscreen(isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from walcom.ui.hud import WalcomHUD

    app = QApplication.instance() or QApplication([])
    s = Settings(assistant_name="WALCOM")  # empty key -> no network connect
    hud = WalcomHUD(s, auto_start=False)
    # Exercise transcript, verified badge, and confirmation banner
    hud._on_status("listening", "Listening · test")
    hud._on_transcript("user", "open notepad", False)
    hud._on_transcript("user", "open notepad and type hi", True)
    hud._on_tool_event("open_app", {"name": "notepad"}, {"status": "done", "message": "Opened Notepad."})
    req = ConfirmRequest(prompt="Restart PC?", risk=Risk.CRITICAL, code="silver")
    hud._on_confirm(req)
    assert not hud.confirm_frame.isHidden()
    hud._resolve_confirm(False)
    assert req.answer is False
    hud._on_confirm(None)
    assert hud.confirm_frame.isHidden()
    hud.close()
    app.processEvents()
