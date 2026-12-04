"""Phase 3 tests: Offline Ollama client + tool budget, Local Reflex, Wake Word, VAD/Speech, Hybrid Failover."""
from __future__ import annotations

import json
from pathlib import Path

import httpx
import numpy as np
import pytest

from walcom.engine.hybrid_engine import HybridEngine
from walcom.engine.live_session import EngineCallbacks
from walcom.engine.local_reflex import match_reflex_command
from walcom.engine.local_speech import SpeechSegmenter, resample_int16, split_sentences
from walcom.engine.ollama_client import (
    OfflineChatAgent,
    ProbeResult,
    normalize_base_url,
    select_tools_for_turn,
    strip_thinking,
)
from walcom.engine.wake_word import match_wake_phrase
from walcom.settings import Settings
from walcom.tools.base import load_all_tools


def test_offline_packages_installed() -> None:
    import faster_whisper  # noqa: F401
    import openwakeword  # noqa: F401
    import piper_tts  # noqa: F401


def test_normalize_base_url_handles_windows_ipv6_and_lan() -> None:
    url, local = normalize_base_url("localhost:11434")
    assert url == "http://127.0.0.1:11434/v1"
    assert local is True

    lan_url, lan_local = normalize_base_url("http://192.168.1.42:8080/v1/")
    assert lan_url == "http://192.168.1.42:8080/v1"
    assert lan_local is True

    cloud_url, cloud_local = normalize_base_url("https://api.groq.com/openai/v1")
    assert cloud_url == "https://api.groq.com/openai/v1"
    assert cloud_local is False


def test_strip_thinking_blocks() -> None:
    raw = "<think>\nThe user wants Notepad.\nLet me respond concisely.\n</think>\nOpened Notepad for you."
    assert strip_thinking(raw) == "Opened Notepad for you."
    # Unclosed mid-stream think block
    assert strip_thinking("Hello<think>still reasoning...") == "Hello"


def test_cpu_smart_tool_budget() -> None:
    tools = load_all_tools()
    selected = select_tools_for_turn(tools, "move my invoice file from downloads to desktop", max_tools=16)
    assert len(selected) <= 16
    names = {s["function"]["name"] for s in selected}
    assert "move_or_rename_file" in names
    assert "list_files" in names
    assert "describe_screen" not in names  # cloud vision omitted offline


def test_offline_agent_deduplicates_repeated_tool_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    tools = load_all_tools()
    monkeypatch.setattr(
        "walcom.engine.ollama_client.probe_local_llm",
        lambda *_a, **_kw: ProbeResult(True, "ok", ["qwen2.5:3b"], "qwen2.5:3b"),
    )

    # Simulate a small local model calling get_datetime TWICE with identical args before answering
    responses = [
        {
            "choices": [
                {
                    "message": {
                        "content": "<think>checking time</think>",
                        "tool_calls": [
                            {"id": "c1", "function": {"name": "get_datetime", "arguments": "{}"}}
                        ],
                    }
                }
            ]
        },
        {
            "choices": [
                {
                    "message": {
                        "content": "",
                        "tool_calls": [
                            {"id": "c2", "function": {"name": "get_datetime", "arguments": "{}"}}
                        ],
                    }
                }
            ]
        },
        {"choices": [{"message": {"content": "<think>done</think>It is noon."}}]},
    ]
    call_idx = {"i": 0}
    real_executions = {"n": 0}

    def fake_post(self, url, **kwargs):
        idx = min(call_idx["i"], len(responses) - 1)
        call_idx["i"] += 1
        return httpx.Response(200, json=responses[idx], request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.Client, "post", fake_post)

    def counted_runner(name: str, args: dict) -> dict:
        real_executions["n"] += 1
        return {"status": "done", "message": "12:00"}

    agent = OfflineChatAgent(
        base_url="http://127.0.0.1:11434/v1",
        model="qwen2.5:3b",
        system_prompt_fn=lambda: "You are WALCOM.",
        tools=tools,
        run_tool_fn=counted_runner,
    )
    ans = agent.run_turn("what time is it")
    assert ans == "It is noon."
    assert real_executions["n"] == 1  # executed ONCE despite model asking twice!


def test_local_reflex_commands() -> None:
    assert match_reflex_command("open notepad") == ("open_app", {"name": "notepad"})
    assert match_reflex_command("Set volume to 35%") == ("set_volume", {"level": 35})
    assert match_reflex_command("turn volume down by 15") == ("change_volume", {"amount": -15})
    assert match_reflex_command("snap window left") == ("window_control", {"action": "snap_left"})
    assert match_reflex_command("click grid 22") == (
        "click_mouse_grid",
        {"cell": 22, "action": "left_click"},
    )
    assert match_reflex_command("undo that") == ("undo_last_action", {})
    # Multi-step request must pass through to LLM (None)
    assert match_reflex_command("open notepad and type hello") is None


def test_wake_word_matching_and_trailing_command() -> None:
    assert match_wake_phrase("Hey WALCOM", "WALCOM") == (True, "")
    # Whisper homophone 'welcome' with greeting prefix + one-breath command
    assert match_wake_phrase("Hey welcome, open calculator", "WALCOM") == (
        True,
        "open calculator",
    )
    assert match_wake_phrase("Wake up walcom set volume to 20", "WALCOM") == (
        True,
        "set volume to 20",
    )
    # Ordinary TV/room speech with 'welcome' without wake prefix must NOT false-wake
    assert match_wake_phrase("welcome back to our channel everyone", "WALCOM") == (False, "")
    assert match_wake_phrase("please pass the water", "WALCOM") == (False, "")


def test_vad_segmenter_and_sentence_splitter() -> None:
    seg = SpeechSegmenter()
    quiet_pcm = np.zeros(640, dtype=np.int16).tobytes()
    loud_pcm = (np.ones(640, dtype=np.int16) * 6000).tobytes()

    for _ in range(5):
        assert seg.feed(quiet_pcm, 0.002) is None
    for _ in range(8):
        assert seg.feed(loud_pcm, 0.18) is None

    emitted = None
    for _ in range(20):
        out = seg.feed(quiet_pcm, 0.002)
        if out is not None:
            emitted = out
            break
    assert emitted is not None and len(emitted) > 640 * 8

    # Sentence splitter preserves v3.14 decimals and splits CJK/English cleanly
    sents = split_sentences("Python 3.14 is ready. Done! 完了しました。次へ。")
    assert sents == ["Python 3.14 is ready.", "Done!", "完了しました。", "次へ。"]

    # Resampler scales frame count proportionally
    pcm_22k = np.zeros(2205, dtype=np.int16).tobytes()
    pcm_24k = resample_int16(pcm_22k, 22050, 24000)
    assert abs(len(pcm_24k) // 2 - 2400) <= 2


def test_hybrid_failover_and_settings_dialog_offscreen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WALCOM_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")

    events: list[str] = []
    s = Settings(assistant_name="WALCOM", engine_mode="hybrid")
    s.set_api_key("AIzaTest")

    switched: list[str] = []
    hyb = HybridEngine(
        s,
        EngineCallbacks(on_tool_event=lambda n, _a, _r: events.append(n)),
    )
    monkeypatch.setattr(hyb, "_switch_to", lambda target, failed_over: switched.append(target))

    # Simulate cloud session reporting a network drop
    cb = hyb._wrapped_callbacks("cloud")
    cb.on_status("error", "Connection failed: [Errno 11001] getaddrinfo failed")
    import time

    for _ in range(20):
        if switched:
            break
        time.sleep(0.02)
    assert switched == ["offline"]
    assert "engine_failover" in events

    # Offscreen SettingsDialog smoke check for Phase 3 fields
    from PySide6.QtWidgets import QApplication
    from walcom.ui.settings_dialog import SettingsDialog

    app = QApplication.instance() or QApplication([])
    dlg = SettingsDialog(s)
    dlg.wake_chk.setChecked(True)
    dlg.ollama_model_combo.setCurrentText("qwen3:4b")
    dlg._save_and_accept()
    loaded = Settings.load()
    assert loaded.wake_word_enabled is True
    assert loaded.ollama_model == "qwen3:4b"
    dlg.close()
    app.processEvents()
