"""Phase 4 tests: DPAPI Memory, Routines & Quiet Hours, SSRF + Quote Verification, Agenda/WhatsApp, Companion Hub."""
from __future__ import annotations

import datetime as dt
import sqlite3
from pathlib import Path

import pytest

from walcom.memory import MEMORY
from walcom.research import (
    Finding,
    RESEARCH,
    ResearchTask,
    SSRFBlockedError,
    assert_public_url,
    extract_readable_text,
    verify_quote_in_page,
)
from walcom.routines import ROUTINES, QuietHours
from walcom.safety import Gate
from walcom.tools.base import load_all_tools
from walcom.tools.comms import (
    _resolve_phone_from_memory,
    add_calendar_event,
    delete_calendar_event,
    list_upcoming_events,
)
from walcom.tools.memory_tools import forget_memory, recall_memories, remember_fact
from walcom.tools.weather import _infer_city_from_memory


@pytest.fixture()
def isolated_p4(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("WALCOM_DATA_DIR", str(tmp_path))
    return tmp_path


def test_encrypted_memory_store_and_tools(isolated_p4: Path) -> None:
    r1 = remember_fact("Home city is Cape Town", category="location")
    assert r1.status == "done"
    remember_fact("Mom's phone is +27 82 555 0199", category="person")

    # Verify raw SQLite database on disk contains ZERO plaintext!
    db_file = isolated_p4 / "memory.sqlite3"
    raw_bytes = db_file.read_bytes()
    assert b"Cape Town" not in raw_bytes
    assert b"555 0199" not in raw_bytes

    # Recall & prompt summary
    rec = recall_memories("Cape")
    assert len(rec.data["memories"]) == 1
    assert "Cape Town" in MEMORY.prompt_summary()

    # Cross-module inference (weather & WhatsApp contact lookup)
    assert _infer_city_from_memory() == "Cape Town"
    assert _resolve_phone_from_memory("Mom") == "27825550199"

    # Forget by keyword
    fg = forget_memory("Cape Town")
    assert fg.status == "done"
    assert len(MEMORY.search("Cape Town")) == 0


def test_routines_quiet_hours_and_explicit_reminders(isolated_p4: Path) -> None:
    qh = QuietHours(enabled=True, start="23:00", end="07:00")
    assert qh.is_quiet_now(dt.datetime(2026, 12, 4, 23, 30)) is True
    assert qh.is_quiet_now(dt.datetime(2026, 12, 5, 2, 15)) is True
    assert qh.is_quiet_now(dt.datetime(2026, 12, 5, 12, 0)) is False

    fired_names: list[str] = []
    ROUTINES.set_handlers(on_fire=lambda r: fired_names.append(r.name))

    # 1. Interval routine due at 02:00 inside Quiet Hours -> suppressed & rescheduled
    r_int = ROUTINES.add_routine(
        name="Stretch Check",
        schedule_kind="interval",
        action_kind="say",
        payload="Stand up",
        interval_minutes=30,
        respect_quiet_hours=True,
    )
    # 2. Explicit one-shot reminder due at 02:00 inside Quiet Hours -> MUST STILL RING!
    night_dt = dt.datetime(2026, 12, 5, 2, 0)
    r_once = ROUTINES.add_routine(
        name="Airport Wakeup",
        schedule_kind="once",
        action_kind="say",
        payload="Catch flight",
        at_iso=night_dt.isoformat(timespec="minutes"),
        respect_quiet_hours=False,
    )
    # Force r_int due right before night_dt
    _qh, all_r = ROUTINES.list_all()
    for item in all_r:
        if item.id == r_int.id:
            item.next_run_ts = (night_dt - dt.timedelta(minutes=1)).timestamp()
    ROUTINES._save_state(_qh, all_r)

    ROUTINES.tick(now=night_dt + dt.timedelta(seconds=5))
    assert "Airport Wakeup" in fired_names
    assert "Stretch Check" not in fired_names  # held back by Quiet Hours!

    # One-shot reminder auto-disables after firing
    _, after_r = ROUTINES.list_all()
    once_after = next(x for x in after_r if x.id == r_once.id)
    assert once_after.enabled is False
    ROUTINES.set_handlers(None, None)


def test_ssrf_guard_blocks_loopback_private_and_metadata() -> None:
    for bad_url in (
        "http://localhost:11434/api/tags",
        "http://127.0.0.1:8080/secret",
        "http://169.254.169.254/latest/meta-data/",
        "http://192.168.1.1/admin",
        "http://10.0.0.5/internal",
        "file:///C:/Windows/win.ini",
    ):
        with pytest.raises(SSRFBlockedError):
            assert_public_url(bad_url)


def test_html_extraction_quote_verification_and_citation_sanitization(
    isolated_p4: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    html = """
    <html><head><title>Solar Study 2026</title><script>evil()</script></head>
    <body><nav>Menu</nav><main>
      <p>Grid-scale battery storage costs fell by 38 percent between 2023 and 2026 across major markets.</p>
    </main></body></html>
    """
    title, text = extract_readable_text(html)
    assert title == "Solar Study 2026"
    assert "evil()" not in text

    # Exact quote passes (case/whitespace normalized)
    assert verify_quote_in_page(
        "battery storage costs fell by 38 percent between 2023 and 2026", text
    ) is True
    # Paraphrased / hallucinated quote is rejected in code!
    assert verify_quote_in_page(
        "battery costs dropped by roughly forty percent since 2023", text
    ) is False

    # Citation sanitizer turns out-of-range [9] into [?] while keeping valid [1]
    monkeypatch.setattr(
        RESEARCH,
        "_ask_llm",
        lambda _p: "Battery storage fell 38% [1], while unverified claim [9] is sanitized.",
    )
    task = ResearchTask(
        id="t1",
        topic="Battery Storage",
        findings=[
            Finding(
                claim="Costs fell 38%",
                url="https://example.org/solar",
                title="Solar Study 2026",
                exact_quote="battery storage costs fell by 38 percent",
                verified=True,
            ),
            Finding(
                claim="Hallucinated",
                url="https://example.org/fake",
                title="Fake",
                exact_quote="not in page",
                verified=False,
            ),
        ],
    )
    md, summary = RESEARCH._write_report(task)
    assert "[1]" in md
    assert "[?]" in md and "[9]" not in md
    assert "https://example.org/fake" not in md  # unverified finding excluded!
    assert "Battery storage fell 38%" in summary


def test_encrypted_agenda_and_whatsapp_confirmation_gate(isolated_p4: Path) -> None:
    load_all_tools()
    tomorrow = (dt.datetime.now() + dt.timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
    res = add_calendar_event("Board Strategy Call", tomorrow.isoformat(timespec="minutes"), duration_minutes=45)
    assert res.status == "done"

    # Encrypted on disk
    raw_agenda = (isolated_p4 / "agenda.sqlite3").read_bytes()
    assert b"Board Strategy Call" not in raw_agenda

    upcoming = list_upcoming_events(days_ahead=7)
    assert upcoming.status == "done"
    assert any(e["title"] == "Board Strategy Call" for e in upcoming.data["events"])

    assert delete_calendar_event("Board Strategy").status == "done"
    assert len(list_upcoming_events(7).data["events"]) == 0

    # WhatsApp send MUST be blocked if user declines confirmation
    deny_gate = Gate(confirmer=lambda _p, _r: False)
    blocked = deny_gate.run(
        "send_whatsapp_message", {"contact_or_phone": "+27825550199", "message": "Hello"}
    )
    assert blocked["status"] == "failed"
    assert "did not confirm" in blocked["message"]


def test_companion_hub_dialog_offscreen(
    isolated_p4: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from walcom.ui.companion_panels import CompanionHubDialog

    app = QApplication.instance() or QApplication([])
    dlg = CompanionHubDialog(initial_tab=0)
    dlg.mem_input.setText("Prefers dark roast coffee")
    dlg._add_memory()
    assert dlg.mem_table.rowCount() == 1
    dlg._clear_all_memory()
    assert dlg.mem_table.rowCount() == 0
    dlg.close()
    app.processEvents()
