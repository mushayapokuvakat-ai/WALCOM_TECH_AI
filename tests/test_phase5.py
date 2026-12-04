"""Phase 5 tests: Plugin loader + fault isolation, Crash secret scrubbing, Semver/SHA256 updater,
Authenticated Phone Companion server (QR + PIN + lockout), Onboarding Wizard, and Packaging assets."""
from __future__ import annotations

import hashlib
from pathlib import Path

import httpx
import pytest

from walcom.plugins import PLUGINS, user_plugins_dir
from walcom.remote import PhoneDashboardServer
from walcom.safety import Gate
from walcom.settings import Settings
from walcom.telemetry import crashes_dir, record_crash, scrub_sensitive_text
from walcom.tools.base import REGISTRY, load_all_tools
from walcom.updater import is_newer_version, parse_semver, verify_sha256


@pytest.fixture()
def isolated_p5(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("WALCOM_DATA_DIR", str(tmp_path))
    return tmp_path


def test_plugin_system_loads_bundled_and_isolates_broken_plugins(isolated_p5: Path) -> None:
    tools = load_all_tools()
    assert "start_focus_timer" in tools  # from plugins/pomodoro_focus.py

    # Drop a custom user plugin AND a syntax-broken plugin; broken one must NOT crash WALCOM!
    u_dir = user_plugins_dir()
    (u_dir / "custom_greeter.py").write_text(
        "from walcom.plugins import plugin_tool\n"
        "from walcom.tools.base import done\n"
        "@plugin_tool('custom_ping', 'Ping test tool')\n"
        "def custom_ping():\n"
        "    return done('pong from user plugin')\n",
        encoding="utf-8",
    )
    (u_dir / "broken_plugin.py").write_text("def oops(:\n    pass\n", encoding="utf-8")

    loaded = PLUGINS.load_all(disabled=[])
    by_name = {p.name: p for p in loaded}
    assert "custom_greeter" in by_name and by_name["custom_greeter"].error == ""
    assert "broken_plugin" in by_name and by_name["broken_plugin"].error != ""
    assert "custom_ping" in REGISTRY

    gate = Gate()
    out = gate.run("custom_ping", {})
    assert out["status"] == "done" and out["message"] == "pong from user plugin"

    # Disabling the plugin removes its tool from REGISTRY cleanly
    PLUGINS.load_all(disabled=["custom_greeter"])
    assert "custom_ping" not in REGISTRY


def test_opt_in_crash_diagnostics_scrubs_secrets(isolated_p5: Path) -> None:
    fake_key = "AIzaSy" + ("0" * 33)
    dirty = (
        rf"Error in C:\Users\secret_alice\AppData with key {fake_key} "
        "and header Bearer eyJhbGciOiJIUzI1NiJ9.secret and dpapi:AQAAANCMnd8="
    )
    scrubbed = scrub_sensitive_text(dirty)
    assert "AIzaSy" not in scrubbed
    assert "secret_alice" not in scrubbed
    assert "eyJhbGci" not in scrubbed
    assert "AQAAANCM" not in scrubbed
    assert "[REDACTED_GEMINI_KEY]" in scrubbed

    # Privacy by default: opt-in is False -> nothing written
    s = Settings.load()
    s.crash_reports_opt_in = False
    s.save()
    try:
        raise ValueError(f"test secret {fake_key}")
    except ValueError as e:
        assert record_crash(type(e), e, e.__traceback__) is None

    # Opt-in True -> writes scrubbed JSON file
    s.crash_reports_opt_in = True
    s.save()
    try:
        raise RuntimeError(f"boom with {fake_key}")
    except RuntimeError as e:
        saved = record_crash(type(e), e, e.__traceback__)
    assert saved is not None and saved.exists()
    assert "AIzaSy" not in saved.read_text(encoding="utf-8")
    assert len(list(crashes_dir().glob("crash_*.json"))) == 1


def test_semver_and_sha256_updater_verification(isolated_p5: Path) -> None:
    assert parse_semver("v1.2.10") == (1, 2, 10)
    assert is_newer_version("0.6.0", "0.5.0") is True
    assert is_newer_version("0.5.0", "0.5.0") is False
    assert is_newer_version("0.4.9", "0.5.0") is False

    sample = isolated_p5 / "installer.bin"
    sample.write_bytes(b"walcom-binary-payload")
    good_hash = hashlib.sha256(b"walcom-binary-payload").hexdigest()
    assert verify_sha256(sample, good_hash) is True
    assert verify_sha256(sample, "0" * 64) is False


def test_phone_companion_server_auth_pairing_and_lockout() -> None:
    import json as _json

    received_cmds: list[str] = []
    srv = PhoneDashboardServer(
        on_command=lambda t: received_cmds.append(t),
        on_quick_tool=lambda n, _a: {"status": "done", "tool": n},
        on_confirm_answer=lambda _ok: None,
    )

    # 1. Unauthenticated /api/state must return 401
    c1, _, _ = srv.dispatch_request("GET", "/api/state")
    assert c1 == 401

    # 2. QR pairing token sets HttpOnly session cookie and redirects to /
    c_pair, h_pair, _ = srv.dispatch_request("GET", f"/?pair={srv.pair_token}")
    assert c_pair == 302
    cookie = h_pair["Set-Cookie"].split(";")[0]
    assert "HttpOnly" in h_pair["Set-Cookie"]

    # 3. Authenticated page & command succeed
    c_home, _, body_home = srv.dispatch_request("GET", "/", headers={"Cookie": cookie})
    assert c_home == 200 and b"WALCOM Phone Remote" in body_home

    c_cmd, _, _ = srv.dispatch_request(
        "POST",
        "/api/command",
        headers={"Cookie": cookie},
        body=_json.dumps({"text": "open calculator"}),
    )
    assert c_cmd == 200
    assert received_cmds == ["open calculator"]

    # 4. Brute-force PIN lockout after 5 wrong tries
    for _ in range(5):
        c_bad, _, _ = srv.dispatch_request("POST", "/pair", body="pin=000000")
        assert c_bad == 403
    c_locked, _, _ = srv.dispatch_request("POST", "/pair", body=f"pin={srv.pin}")
    assert c_locked == 429


def test_onboarding_wizard_and_qr_dialog_offscreen(
    isolated_p5: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setattr("walcom.ui.onboarding.set_autostart", lambda _en: True)

    from PySide6.QtWidgets import QApplication
    from walcom.memory import MEMORY
    from walcom.ui.onboarding import OnboardingWizard
    from walcom.ui.phone_dialog import render_qr_pixmap

    app = QApplication.instance() or QApplication([])
    pm = render_qr_pixmap("http://127.0.0.1:8765/?pair=test", 180)
    assert pm.width() == 180 and not pm.isNull()

    s = Settings(assistant_name="WALCOM")
    wiz = OnboardingWizard(s)
    wiz.name_edit.setText("Jordan")
    wiz.city_edit.setText("Durban")
    wiz._go_next()  # page 2
    assert wiz.stack.currentIndex() == 1
    wiz._go_next()  # page 3
    assert wiz.stack.currentIndex() == 2
    wiz._go_next()  # finish
    assert s.onboarding_completed is True
    assert s.user_name == "Jordan"
    assert any("Durban" in m.fact for m in MEMORY.list_all())
    wiz.close()
    app.processEvents()


def test_packaging_files_exist() -> None:
    root = Path(__file__).resolve().parent.parent
    assert (root / "packaging" / "walcom.spec").exists()
    assert (root / "packaging" / "installer.iss").exists()
    assert (root / "packaging" / "build_release.py").exists()
