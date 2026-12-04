"""Phase 6 tests: Vertical Packs, Multilingual/SA languages, Scam Guardian, Encrypted CRM,
Invoice Generator + Undo, ROI Time-Saved Analytics, Policy Lock, and /admin Web Console."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from walcom.engine.prompt import build_prompt
from walcom.packs import LANGUAGES, PACKS, language_instruction
from walcom.remote import PhoneDashboardServer
from walcom.safety import Gate
from walcom.settings import Settings
from walcom.tools.base import load_all_tools
from walcom.tools.files import undo_last_action
from walcom.tools.verticals import (
    add_client_contact,
    analyze_scam_signals,
    check_for_scam,
    generate_invoice,
    get_roi_summary,
    list_client_followups,
    log_client_note,
    log_wellness_checkin,
    set_language_preference,
    switch_vertical_pack,
)


@pytest.fixture()
def isolated_p6(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data = tmp_path / "appdata"
    monkeypatch.setenv("WALCOM_DATA_DIR", str(data))
    return tmp_path


def test_multilingual_and_south_african_languages(isolated_p6: Path) -> None:
    codes = {c for c, _ in LANGUAGES}
    # Verify South African official languages + global languages are built in
    assert {"zu", "xh", "af", "st", "tn", "nso", "sw", "en", "fr", "pt", "es", "ar"}.issubset(codes)

    res = set_language_preference("zu")
    assert res.status == "done"
    assert "isiZulu" in language_instruction("zu")
    assert "isiZulu" in build_prompt("WALCOM", "Sipho")


def test_scam_and_phishing_guardian(isolated_p6: Path) -> None:
    scam_msg = (
        "URGENT: Your bank account is suspended within 24 hours! "
        "Install AnyDesk and send your OTP verification code or pay via Steam gift card "
        "at http://192.168.55.2/login.exe"
    )
    verdict, score, reasons = analyze_scam_signals(scam_msg)
    assert verdict == "HIGH_SCAM_RISK"
    assert score >= 75
    assert len(reasons) >= 3

    tool_res = check_for_scam(scam_msg)
    assert tool_res.status == "done"
    assert tool_res.data["verdict"] == "HIGH_SCAM_RISK"

    benign_verdict, benign_score, _ = analyze_scam_signals("Hi Mom, dinner is ready at 7pm!")
    assert benign_verdict == "NO_OBVIOUS_RED_FLAGS" and benign_score == 0


def test_encrypted_crm_and_voice_invoice_generator(
    isolated_p6: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Redirect Desktop inside isolated tmp_path so invoice lands cleanly in temp workspace
    fake_desktop = isolated_p6 / "Desktop"
    fake_desktop.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("walcom.tools.files._known_folder", lambda _name: fake_desktop)

    c1 = add_client_contact(
        name="Nandi Mokoena",
        company="Ubuntu Solar",
        phone="+27829990000",
        email="nandi@ubuntusolar.co.za",
        followup_date="2026-01-01",
        notes="Interested in 50-seat voice rollout",
    )
    assert c1.status == "done"

    # Verify CRM SQLite file on disk holds ZERO plaintext client details!
    crm_raw = (isolated_p6 / "appdata" / "crm.sqlite3").read_bytes()
    assert b"Nandi Mokoena" not in crm_raw
    assert b"Ubuntu Solar" not in crm_raw

    assert log_client_note("Nandi", "Sent proposal PDF").status == "done"
    due = list_client_followups(due_only=True)
    assert len(due.data["clients"]) == 1
    assert "Sent proposal PDF" in due.data["clients"][0]["latest_note"]

    # Generate VAT invoice -> verify math -> undo removes generated HTML
    inv = generate_invoice(
        client_name="Ubuntu Solar",
        items_description="Voice AI Setup: 4000; 2x Training Workshop @ 1500",
        doc_type="Invoice",
        currency="ZAR",
        tax_percent=15,
    )
    assert inv.status == "done"
    # Subtotal = 4000 + 3000 = 7000; 15% VAT = 1050; Total = 8050
    assert inv.data["total"] == 8050.0
    inv_path = Path(inv.data["path"])
    assert inv_path.exists()
    assert "8,050.00" in inv_path.read_text(encoding="utf-8")

    assert undo_last_action().status == "done"
    assert not inv_path.exists()


def test_roi_analytics_and_policy_lock(isolated_p6: Path) -> None:
    load_all_tools()
    gate = Gate(confirmer=lambda _p, _r: True)
    gate.run("get_datetime", {})
    gate.run("start_focus_timer", {"minutes": 10})

    roi = get_roi_summary(days=7)
    assert roi.status == "done"
    assert roi.data["completed_actions"] >= 2
    assert roi.data["minutes_saved"] > 0

    # Enable Care / School Policy Lock -> blocks shutdown_pc even if confirmer says True!
    s = Settings.load()
    s.policy_lock_critical = True
    s.save()
    locked = gate.run("shutdown_pc", {"delay_seconds": 60})
    assert locked["status"] == "failed"
    assert "Policy Profile" in locked["message"]


def test_admin_and_care_web_console_and_hud_packs(
    isolated_p6: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    log_wellness_checkin("Had breakfast and took blood pressure tablet")

    srv = PhoneDashboardServer(
        on_command=lambda _t: None,
        on_quick_tool=lambda n, _a: {"status": "done", "tool": n},
        on_confirm_answer=lambda _ok: None,
    )
    # Unauthenticated /api/admin must be blocked (401)
    assert srv.dispatch_request("GET", "/api/admin")[0] == 401

    hdr = {"X-Walcom-Session": srv.session_secret}
    code, _, raw = srv.dispatch_request("GET", "/api/admin", headers=hdr)
    assert code == 200
    payload = json.loads(raw.decode("utf-8"))
    assert len(payload["wellness"]) == 1

    # Update policy & pack remotely via /api/policy
    c_pol, _, _ = srv.dispatch_request(
        "POST",
        "/api/policy",
        headers=hdr,
        body=json.dumps({"active_pack": "elder_care", "policy_lock_critical": True}),
    )
    assert c_pol == 200
    assert Settings.load().active_pack == "elder_care"

    # Verify HUD switches cleanly between Accessibility High-Contrast & Elder-Care Senior Bar
    from PySide6.QtWidgets import QApplication
    from walcom.ui.hud import WalcomHUD

    app = QApplication.instance() or QApplication([])
    hud = WalcomHUD(Settings.load(), auto_start=False)
    assert not hud.senior_bar.isHidden()  # visible in elder_care!
    switch_vertical_pack("accessibility")
    app.processEvents()
    assert hud.senior_bar.isHidden()
    assert "#000000" in hud.styleSheet()
    hud.close()
    app.processEvents()
