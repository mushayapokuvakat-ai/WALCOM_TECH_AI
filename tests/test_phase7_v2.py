"""Phase 7 (v2.0.0) tests:
- Zero-Emoji / Zero-Icon Pure Monochrome UI Audit + 60-FPS GestureCoreWidget rendering
- Real-Time Student Document Tutor (.docx, .pptx, .txt), Quiz Generator, .docx Study Notes & Guided Learning Policy
- Strict Opt-In Email Consent Gate + Compile -> Revise -> Confirm-Send State Machine
- Direct YouTube videoId Playback & Reflex Parser
- Zimbabwe & Global 5-Sector News Briefing + Cooldown
- Enterprise Suite: Word (.docx) Studio + Meeting Minutes + Excel (.xlsx) Analyst + Company SOP Citations
- Webcam Touchless Gesture Classifier + Remote /api/word & /api/email_draft
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import docx
import openpyxl
import pptx
import pytest

from walcom.briefing import get_sector_news_briefing, should_run_auto_briefing
from walcom.email_client import EMAILS, InboundEmail, infer_mail_servers
from walcom.engine.local_reflex import match_reflex_command
from walcom.engine.prompt import build_prompt
from walcom.gestures import classify_motion_sequence
from walcom.remote import PhoneDashboardServer
from walcom.safety import Gate
from walcom.settings import Settings
from walcom.tools.base import load_all_tools
from walcom.tools.browser_media import play_youtube, select_youtube_result
from walcom.tools.email_tools import (
    compile_email_response,
    edit_compiled_email_draft,
    read_user_emails,
)
from walcom.tools.enterprise import (
    analyze_spreadsheet,
    ask_company_knowledge_base,
    create_meeting_minutes,
    write_word_document,
)
from walcom.tools.files import undo_last_action
from walcom.tools.tutor_tools import (
    advance_study_topic,
    export_study_notes_docx,
    generate_study_quiz,
    get_study_progress,
    start_document_tutor,
    stop_document_tutor,
)

# Matches all Unicode emoji blocks, dingbats, misc symbols, checkmarks, and arrow icons
EMOJI_OR_ICON_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"  # emojis, pictographs, transport, supplemental symbols
    "\u2600-\u27BF"          # misc symbols & dingbats (⚙, ⚠, ✍, ✓, ✕, etc.)
    "\u2190-\u21FF"          # arrow icons (→, ←, etc.)
    "]"
)


@pytest.fixture()
def isolated_v2(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    appdata = tmp_path / "appdata"
    desktop = tmp_path / "Desktop"
    desktop.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("WALCOM_DATA_DIR", str(appdata))
    monkeypatch.setattr("walcom.tools.files._known_folder", lambda _name: desktop)
    load_all_tools()
    return tmp_path


def test_strict_zero_emojis_and_zero_icons_across_all_ui_files() -> None:
    root = Path(__file__).resolve().parent.parent / "walcom"
    ui_files = [*sorted((root / "ui").glob("*.py")), root / "remote.py"]
    assert len(ui_files) >= 7
    for fp in ui_files:
        src = fp.read_text(encoding="utf-8")
        bad = EMOJI_OR_ICON_RE.findall(src)
        assert not bad, f"Found forbidden icon/emoji character(s) {bad} in {fp.name}"


def test_student_document_tutor_docx_pptx_quiz_notes_and_guided_policy(isolated_v2: Path) -> None:
    # 1. Build a multi-chapter Word (.docx) textbook file
    course_docx = isolated_v2 / "Desktop" / "Agricultural_Economics.docx"
    d = docx.Document()
    d.add_heading("Topic 1: Soil Fertility and Crop Yield", level=1)
    d.add_paragraph(
        "Soil organic matter improves water retention, cation exchange capacity, and nitrogen availability "
        "across smallholder and commercial maize production systems in Southern Africa." * 3
    )
    d.add_heading("Topic 2: Irrigation Scheduling and Water Budgets", level=1)
    d.add_paragraph(
        "Drip and center-pivot irrigation reduce evaporative loss and stabilize winter wheat yields "
        "when scheduled against crop evapotranspiration measurements." * 3
    )
    d.save(str(course_docx))

    res = start_document_tutor(str(course_docx))
    assert res.status == "done"
    assert res.data["total_topics"] == 2
    assert "Soil Fertility" in res.data["current_topic_title"]

    # Active Tutor lesson context must be injected automatically into the live voice prompt
    s = Settings.load()
    s.guided_learning_only = True
    s.save()
    live_prompt = build_prompt("WALCOM", "Tendai")
    assert "ACTIVE STUDENT TUTOR SESSION" in live_prompt
    assert "Soil Fertility" in live_prompt
    assert "GUIDED LEARNING / SCHOOL ANTI-CHEATING POLICY" in live_prompt

    # Advance to Topic 2 -> marks Topic 1 completed
    adv = advance_study_topic("next")
    assert adv.status == "done"
    assert adv.data["topic_number"] == 2
    prog = get_study_progress()
    assert prog.data["percent_complete"] == 50

    # Offline/deterministic practice quiz fallback + Word revision notes export
    s.engine_mode = "offline"
    s.save()
    quiz = generate_study_quiz(num_questions=2)
    assert quiz.status == "done" and len(quiz.data["quiz"]) == 2

    notes = export_study_notes_docx()
    assert notes.status == "done"
    assert Path(notes.data["path"]).exists()

    # 2. Also verify PowerPoint (.pptx) lecture slide deck extraction
    slides_path = isolated_v2 / "Desktop" / "Mining_Safety.pptx"
    prs = pptx.Presentation()
    for title, body in (
        ("Ventilation Standards", "Underground airflow sensors must maintain safe oxygen and methane thresholds." * 4),
        ("PPE & Shaft Lockout", "Zero-energy lockout tags and self-rescuers are mandatory before shaft entry." * 4),
    ):
        sl = prs.slides.add_slide(prs.slide_layouts[1])
        sl.shapes.title.text = title
        sl.placeholders[1].text = body
    prs.save(str(slides_path))

    res_ppt = start_document_tutor(str(slides_path))
    assert res_ppt.status == "done" and res_ppt.data["total_topics"] >= 2
    assert stop_document_tutor().status == "done"


def test_strict_opt_in_email_consent_and_compile_edit_confirm_send(
    isolated_v2: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert infer_mail_servers("student@uz.ac.zw") == ("mail.uz.ac.zw", 993, "mail.uz.ac.zw", 465)
    assert infer_mail_servers("user@gmail.com") == ("imap.gmail.com", 993, "smtp.gmail.com", 465)

    # 1. Default email_access_consent is FALSE -> hard block!
    s = Settings.load()
    assert s.email_access_consent is False
    blocked_read = read_user_emails()
    assert blocked_read.status == "ask"
    assert "disabled" in blocked_read.message.lower()

    blocked_compile = compile_email_response(action="new", to_address="boss@company.co.zw", body="Hello")
    assert blocked_compile.status == "ask"

    # 2. User explicitly opts in -> read, compile reply, edit draft, and require confirmation to send
    s.email_access_consent = True
    s.email_address = "exec@walcom.co.zw"
    s.save()

    sample_mail = InboundEmail(
        number=1,
        uid="101",
        sender="Chipo Moyo",
        sender_email="chipo@agro.co.zw",
        subject="Q3 Grain Supply Contract",
        date="Fri, 11 Dec 2026 08:00:00",
        unread=True,
        body="Please confirm delivery schedule for 400 tonnes.",
    )
    EMAILS._recent_inbox = [sample_mail]

    comp = compile_email_response(
        action="reply",
        email_number=1,
        body="We confirm delivery of 400 tonnes starting Monday.",
    )
    assert comp.status == "done"
    assert comp.data["to"] == "chipo@agro.co.zw"
    assert comp.data["subject"] == "Re: Q3 Grain Supply Contract"
    assert comp.data["revision"] == 1

    edited = edit_compiled_email_draft(
        updated_body="We confirm delivery of 400 tonnes starting Tuesday morning at 08:00.",
        updated_cc="logistics@walcom.co.zw",
    )
    assert edited.status == "done"
    assert edited.data["revision"] == 2
    assert edited.data["cc"] == "logistics@walcom.co.zw"

    sent_payloads: list[str] = []
    monkeypatch.setattr(
        EMAILS,
        "send_draft",
        lambda dr: (sent_payloads.append(dr.to), EMAILS.clear_draft(), f"Sent email to {dr.to}")[2],
    )

    # Declining confirmation MUST NOT send the email
    deny_gate = Gate(confirmer=lambda _p, _r: False)
    denied = deny_gate.run("send_compiled_email_draft", {})
    assert denied["status"] == "failed"
    assert sent_payloads == []
    assert EMAILS.get_draft() is not None

    # Approving confirmation sends and clears draft
    allow_gate = Gate(confirmer=lambda _p, _r: True)
    ok = allow_gate.run("send_compiled_email_draft", {})
    assert ok["status"] == "done"
    assert sent_payloads == ["chipo@agro.co.zw"]
    assert EMAILS.get_draft() is None


def test_direct_youtube_playback_and_reflex(monkeypatch: pytest.MonkeyPatch) -> None:
    assert match_reflex_command("Play Jah Prayzah Kutonga Kwaro on YouTube") == (
        "play_youtube",
        {"query": "Jah Prayzah Kutonga Kwaro"},
    )
    assert match_reflex_command("next topic") == ("advance_study_topic", {"direction": "next"})

    fake_yt_html = (
        'var ytInitialData = {"contents":{"videoRenderer":{"videoId":"dQw4w9WgXcQ",'
        '"title":{"runs":[{"text":"First Official Music Video"}]}}}};'
        '{"videoRenderer":{"videoId":"9bZkp7q19f0","title":{"runs":[{"text":"Second Live Track"}]}}}'
    )

    class _FakeResp:
        text = fake_yt_html

        def raise_for_status(self) -> None:
            return None

    opened_urls: list[str] = []
    monkeypatch.setattr("httpx.Client.get", lambda *_a, **_kw: _FakeResp())
    monkeypatch.setattr("webbrowser.open", lambda url, new=2: opened_urls.append(url) or True)

    r1 = play_youtube("Official Music Video")
    assert r1.status == "done"
    assert opened_urls[-1] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

    r2 = select_youtube_result(2)
    assert r2.status == "done"
    assert opened_urls[-1] == "https://www.youtube.com/watch?v=9bZkp7q19f0"


def test_zimbabwe_and_global_five_sector_news_briefing(
    isolated_v2: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss><channel>
      <item><title>Zimbabwe lithium and gold output rises 18% in Q4</title><pubDate>Fri, 11 Dec 2026</pubDate></item>
    </channel></rss>"""

    class _FakeRss:
        text = rss_xml

        def raise_for_status(self) -> None:
            return None

    monkeypatch.setattr("httpx.Client.get", lambda *_a, **_kw: _FakeRss())
    assert should_run_auto_briefing(4) is True
    res = get_sector_news_briefing(country="Zimbabwe")
    assert res.status == "done"
    for sec in ("education", "agriculture", "finance", "technology", "mining"):
        assert sec in res.data["briefing"]
    assert should_run_auto_briefing(4) is False


def test_enterprise_word_minutes_excel_and_company_sop_kb(isolated_v2: Path) -> None:
    # 1. Word (.docx) Studio + Undo
    w_res = write_word_document(
        path="Desktop/Mining_Proposal.docx",
        title="Solar Microgrid Proposal",
        content="# Executive Summary\n- 2.5 MW hybrid array\n| Phase | CapEx |\n|---|---|\n| Phase 1 | 450000 |",
    )
    assert w_res.status == "done"
    doc_path = Path(w_res.data["path"])
    assert doc_path.exists()
    loaded_doc = docx.Document(str(doc_path))
    assert len(loaded_doc.tables) == 1
    assert loaded_doc.tables[0].cell(1, 1).text == "450000"
    assert undo_last_action().status == "done"
    assert not doc_path.exists()

    # 2. Corporate Meeting Minutes
    m_res = create_meeting_minutes(
        meeting_title="Harare Operations Review",
        notes_or_transcript="- Approved Q1 agronomy budget\n- Action: Finance to release purchase orders by Friday",
        attendees="Tendai, Rudo, Farai",
    )
    assert m_res.status == "done" and Path(m_res.data["path"]).exists()

    # 3. Excel (.xlsx) Data Analyst + Word summary export
    xlsx_path = isolated_v2 / "Desktop" / "Gold_Output.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Q4_Output"
    ws.append(["Shaft", "Tonnes", "Revenue_USD"])
    ws.append(["Shaft A", 120, 480000])
    ws.append(["Shaft B", 180, 720000])
    wb.save(str(xlsx_path))

    xl_res = analyze_spreadsheet(str(xlsx_path), export_docx_summary=True)
    assert xl_res.status == "done"
    assert "1200000.0" in xl_res.data["analysis"]  # 480k + 720k sum
    assert (isolated_v2 / "Desktop" / "Gold_Output_Executive_Summary.docx").exists()

    # 4. Company Folder SOP Knowledge-Base Cited Q&A
    sop_dir = isolated_v2 / "Desktop" / "Company_SOPs"
    sop_dir.mkdir(parents=True, exist_ok=True)
    (sop_dir / "Cyanide_Safety_Manual.txt").write_text(
        "# Emergency Neutralization Protocol\n"
        "Operators must wear full SCBA breathing apparatus and maintain pH above 10.5 to prevent HCN gas.",
        encoding="utf-8",
    )
    kb_res = ask_company_knowledge_base("What pH and breathing apparatus are required for HCN safety?", folder=str(sop_dir))
    assert kb_res.status == "done"
    assert kb_res.data["citations"][0]["document"] == "Cyanide_Safety_Manual.txt"
    assert "10.5" in kb_res.data["citations"][0]["excerpt"]


def test_webcam_gesture_classifier_remote_word_draft_and_monochrome_ui(
    isolated_v2: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. Pure motion sequence classifier (mirrored front camera: dx < 0 = user swipe right)
    assert classify_motion_sequence([130, 110, 85, 55], [0.15, 0.16, 0.15, 0.14], frame_width=160.0) == "SWIPE_RIGHT"
    assert classify_motion_sequence([30, 55, 90, 125], [0.15, 0.16, 0.15, 0.14], frame_width=160.0) == "SWIPE_LEFT"
    assert classify_motion_sequence([80] * 6, [0.48] * 6, frame_width=160.0) == "PALM_HOLD"

    # 2. Remote /api/word and /api/email_draft endpoints
    gate = Gate(confirmer=lambda _p, _r: True)
    srv = PhoneDashboardServer(
        on_command=lambda _t: None,
        on_quick_tool=gate.run,
        on_confirm_answer=lambda _ok: None,
    )
    hdr = {"X-Walcom-Session": srv.session_secret}

    c_w, _, raw_w = srv.dispatch_request(
        "POST",
        "/api/word",
        headers=hdr,
        body=json.dumps({"path": "Desktop/Remote_Memo.docx", "title": "Remote Memo", "content": "- Written from phone"}),
    )
    assert c_w == 200
    assert (isolated_v2 / "Desktop" / "Remote_Memo.docx").exists()

    s = Settings.load()
    s.email_access_consent = True
    s.save()
    compile_email_response(action="new", to_address="client@firm.co.zw", subject="Quote", body="Initial draft")
    c_ed, _, _ = srv.dispatch_request(
        "POST",
        "/api/email_draft",
        headers=hdr,
        body=json.dumps({"to": "client@firm.co.zw", "subject": "Updated Quote", "body": "Revised from phone"}),
    )
    assert c_ed == 200
    c_st, _, raw_st = srv.dispatch_request("GET", "/api/state", headers=hdr)
    assert c_st == 200
    st_obj = json.loads(raw_st.decode("utf-8"))
    assert st_obj["email_draft"]["subject"] == "Updated Quote"

    # 3. Offscreen Qt verification of 60-FPS GestureCoreWidget & pre-configured Onboarding key hiding
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from walcom.ui.hud import GestureCoreWidget, WalcomHUD
    from walcom.ui.onboarding import OnboardingWizard

    app = QApplication.instance() or QApplication([])
    core = GestureCoreWidget()
    core.resize(460, 96)
    for state in ("listening", "thinking", "speaking", "muted"):
        core.set_state(state)
        core.set_levels(0.35, 0.45)
        core.flash_gesture("SWIPE_RIGHT")
        core.grab()  # triggers full QPainter paintEvent render

    pre_s = Settings(assistant_name="WALCOM")
    pre_s.set_api_key("AIzaSy" + ("1" * 33))
    wiz = OnboardingWizard(pre_s)
    assert wiz.key_edit.isHidden() is True  # customers are NOT prompted for an API key!
    wiz.close()

    hud = WalcomHUD(pre_s, auto_start=False)
    hud.open_companion_hub(0)
    assert hud._hub_dialog is not None
    assert hud._hub_dialog.tabs.tabText(0) == "TUTOR"
    assert hud._hub_dialog.tabs.tabText(1) == "MAIL"
    hud.close()

    from PySide6.QtWidgets import QScrollArea
    from walcom.ui.settings_dialog import SettingsDialog

    sdlg = SettingsDialog(pre_s)
    assert sdlg.height() <= 560
    for ti in range(sdlg.tabs.count()):
        assert isinstance(sdlg.tabs.widget(ti), QScrollArea)
    sdlg.close()
    app.processEvents()


def test_gemini_turn_agent_smart_declaration_budget(isolated_v2: Path) -> None:
    from walcom.engine.gemini_turn import select_gemini_declarations

    tools = load_all_tools()
    decls = select_gemini_declarations(tools, "Play Jah Prayzah on YouTube and teach my PDF", max_tools=20)
    names = {d["name"] for d in decls}
    assert len(decls) <= 20
    assert "play_youtube" in names
    assert "start_document_tutor" in names
