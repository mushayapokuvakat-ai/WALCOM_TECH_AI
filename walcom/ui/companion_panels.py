"""Workspace & Companion Hub: Document Tutor, Opt-In Email Studio, Memory, Routines, Research, Plugins.

Pure Monochrome White-on-Black UI — Zero Icons, Zero Emojis.
"""
from __future__ import annotations

import datetime as dt
import os
from typing import Callable

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..email_client import EMAILS
from ..memory import CATEGORIES, MEMORY
from ..plugins import PLUGINS, user_plugins_dir
from ..research import RESEARCH
from ..routines import ROUTINES
from ..settings import Settings
from ..tools.tutor_tools import export_study_notes_docx
from ..tutor import TUTOR


class CompanionHubDialog(QDialog):
    """Tabbed control center for Tutor, Mail, Memory, Routines, Research, and Plugins."""

    def __init__(
        self,
        initial_tab: int = 0,
        on_voice_prompt: Callable[[str], None] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._on_voice_prompt = on_voice_prompt
        self.setWindowTitle("WALCOM — WORKSPACE & COMPANION HUB")
        self.resize(760, 560)
        self.setModal(False)

        root = QVBoxLayout(self)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        self._build_tutor_tab()
        self._build_mail_tab()
        self._build_memory_tab()
        self._build_routines_tab()
        self._build_research_tab()
        self._build_plugins_tab()

        self.tabs.setCurrentIndex(max(0, min(initial_tab, self.tabs.count() - 1)))
        self.refresh_all()

    def _ask_assistant(self, prompt: str) -> None:
        if self._on_voice_prompt is not None:
            self._on_voice_prompt(prompt)

    def refresh_all(self) -> None:
        self._refresh_tutor()
        self._refresh_mail()
        self._refresh_memory()
        self._refresh_routines()
        self._refresh_research()
        self._refresh_plugins()

    # ── Tab 0: Student Document Tutor ─────────────────────────────────────
    def _build_tutor_tab(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setSpacing(8)

        top = QHBoxLayout()
        self.tutor_status_lbl = QLabel("NO STUDY DOCUMENT LOADED — UPLOAD PDF, WORD, PPTX, OR TXT")
        self.tutor_status_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #ffffff;")
        upload_btn = QPushButton("UPLOAD DOCUMENT")
        upload_btn.setObjectName("sendBtn")
        upload_btn.clicked.connect(self.pick_and_start_document)
        top.addWidget(self.tutor_status_lbl, 1)
        top.addWidget(upload_btn)
        lay.addLayout(top)

        sub = QLabel(
            "WALCOM extracts every topic into a structured syllabus, teaches each topic aloud in real time, "
            "and answers your spoken or typed questions at any moment."
        )
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #a3a3a3; font-size: 11px;")
        lay.addWidget(sub)

        self.tutor_table = QTableWidget(0, 4)
        self.tutor_table.setHorizontalHeaderLabels(["#", "SYLLABUS TOPIC", "STATUS", "ACTION"])
        self.tutor_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tutor_table.verticalHeader().setVisible(False)
        lay.addWidget(self.tutor_table, 1)

        ctrl = QHBoxLayout()
        prev_btn = QPushButton("PREV TOPIC")
        prev_btn.clicked.connect(lambda: self._step_tutor(-1))
        teach_btn = QPushButton("TEACH CURRENT")
        teach_btn.setObjectName("sendBtn")
        teach_btn.clicked.connect(self._teach_current_topic)
        next_btn = QPushButton("NEXT TOPIC")
        next_btn.clicked.connect(lambda: self._step_tutor(1))
        quiz_btn = QPushButton("PRACTICE QUIZ")
        quiz_btn.clicked.connect(
            lambda: self._ask_assistant("Generate a 5-question practice quiz on this study document and test me")
        )
        notes_btn = QPushButton("EXPORT DOCX NOTES")
        notes_btn.clicked.connect(self._export_notes_ui)
        for b in (prev_btn, teach_btn, next_btn, quiz_btn, notes_btn):
            ctrl.addWidget(b)
        lay.addLayout(ctrl)

        self.tabs.addTab(page, "TUTOR")

    def pick_and_start_document(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(
            self,
            "SELECT STUDY DOCUMENT",
            "",
            "Study Documents (*.pdf *.docx *.pptx *.txt *.md);;All Files (*.*)",
        )
        if fp:
            self.load_and_start_file(fp)

    def load_and_start_file(self, fp: str) -> None:
        try:
            sess = TUTOR.load_document(fp)
        except Exception as e:
            self.tutor_status_lbl.setText(f"LOAD FAILED: {e}")
            return
        self._refresh_tutor()
        self._ask_assistant(
            f"I just uploaded '{sess.doc_title}' ({len(sess.topics)} topics) in the Document Tutor. "
            f"Briefly list the syllabus topics and begin teaching Topic 1 ('{sess.topics[0].title}') clearly, "
            "inviting me to ask questions at any time."
        )

    def _jump_to_topic(self, idx_1based: int) -> None:
        topic = TUTOR.set_topic(idx_1based, mark_previous_done=False)
        self._refresh_tutor()
        if topic is not None:
            self._ask_assistant(
                f"Jump to Topic {topic.index} ('{topic.title}') of my study document and teach it to me clearly."
            )

    def _step_tutor(self, delta: int) -> None:
        topic = TUTOR.step_topic(delta)
        self._refresh_tutor()
        if topic is not None:
            self._ask_assistant(
                f"Move to Topic {topic.index} ('{topic.title}') and teach it step by step."
            )

    def _teach_current_topic(self) -> None:
        sess = TUTOR.load_session()
        if sess is None or not sess.topics:
            self.pick_and_start_document()
            return
        cur = sess.topics[max(0, min(sess.current_index - 1, len(sess.topics) - 1))]
        self._ask_assistant(
            f"Teach me Topic {cur.index} ('{cur.title}') from '{sess.doc_title}' and check my understanding."
        )

    def _export_notes_ui(self) -> None:
        res = export_study_notes_docx()
        self.tutor_status_lbl.setText(res.message.upper())

    def _refresh_tutor(self) -> None:
        sess = TUTOR.load_session()
        if sess is None or not sess.topics:
            self.tutor_status_lbl.setText("NO STUDY DOCUMENT LOADED — UPLOAD PDF, WORD, PPTX, OR TXT")
            self.tutor_table.setRowCount(0)
            return
        done_cnt = sum(1 for t in sess.topics if t.completed)
        pct = round((done_cnt / max(1, len(sess.topics))) * 100)
        self.tutor_status_lbl.setText(
            f"DOCUMENT: {sess.doc_title.upper()} | TOPIC {sess.current_index}/{len(sess.topics)} | {pct}% COMPLETE"
        )
        self.tutor_table.setRowCount(len(sess.topics))
        for row, t in enumerate(sess.topics):
            st = "COMPLETED" if t.completed else ("CURRENT" if t.index == sess.current_index else "PENDING")
            self.tutor_table.setItem(row, 0, QTableWidgetItem(str(t.index)))
            self.tutor_table.setItem(row, 1, QTableWidgetItem(t.title))
            self.tutor_table.setItem(row, 2, QTableWidgetItem(st))
            btn = QPushButton("STUDY")
            btn.clicked.connect(lambda _c=False, idx=t.index: self._jump_to_topic(idx))
            self.tutor_table.setCellWidget(row, 3, btn)

    # ── Tab 1: Opt-In Email & Draft Studio ────────────────────────────────
    def _build_mail_tab(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setSpacing(8)

        top = QHBoxLayout()
        self.mail_consent_lbl = QLabel("")
        self.mail_consent_lbl.setStyleSheet("font-size: 11px; font-weight: 700;")
        fetch_btn = QPushButton("READ UNREAD EMAILS")
        fetch_btn.clicked.connect(self._fetch_mail_ui)
        top.addWidget(self.mail_consent_lbl, 1)
        top.addWidget(fetch_btn)
        lay.addLayout(top)

        self.inbox_table = QTableWidget(0, 4)
        self.inbox_table.setHorizontalHeaderLabels(["#", "FROM", "SUBJECT", "DATE"])
        self.inbox_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.inbox_table.verticalHeader().setVisible(False)
        self.inbox_table.setMaximumHeight(165)
        lay.addWidget(self.inbox_table)

        draft_hdr = QLabel("STAGED EMAIL DRAFT (REVIEW & EDIT BEFORE SENDING):")
        draft_hdr.setStyleSheet("font-size: 11px; font-weight: 700; color: #ffffff;")
        lay.addWidget(draft_hdr)

        meta_row = QHBoxLayout()
        self.draft_to_edit = QLineEdit()
        self.draft_to_edit.setPlaceholderText("TO:")
        self.draft_cc_edit = QLineEdit()
        self.draft_cc_edit.setPlaceholderText("CC (OPTIONAL):")
        self.draft_subj_edit = QLineEdit()
        self.draft_subj_edit.setPlaceholderText("SUBJECT:")
        meta_row.addWidget(self.draft_to_edit, 2)
        meta_row.addWidget(self.draft_cc_edit, 1)
        meta_row.addWidget(self.draft_subj_edit, 2)
        lay.addLayout(meta_row)

        self.draft_body_edit = QPlainTextEdit()
        self.draft_body_edit.setPlaceholderText(
            "Ask WALCOM by voice to compile a reply or forward. The draft appears here so you can review or edit before confirming send."
        )
        lay.addWidget(self.draft_body_edit, 1)

        act_row = QHBoxLayout()
        save_dr_btn = QPushButton("SAVE DRAFT EDITS")
        save_dr_btn.clicked.connect(self._save_draft_edits_ui)
        clear_dr_btn = QPushButton("DISCARD DRAFT")
        clear_dr_btn.clicked.connect(self._discard_draft_ui)
        send_dr_btn = QPushButton("SEND EMAIL (CONFIRM)")
        send_dr_btn.setObjectName("sendBtn")
        send_dr_btn.clicked.connect(self._send_draft_ui)
        act_row.addWidget(save_dr_btn)
        act_row.addWidget(clear_dr_btn)
        act_row.addStretch(1)
        act_row.addWidget(send_dr_btn)
        lay.addLayout(act_row)

        self.tabs.addTab(page, "MAIL")

    def _fetch_mail_ui(self) -> None:
        s = Settings.load()
        if not s.email_access_consent:
            self.mail_consent_lbl.setText("CONSENT OFF — ENABLE EMAIL ACCESS IN SETTINGS FIRST")
            return
        self._ask_assistant("Read my latest unread emails and summarize them for me")

    def _save_draft_edits_ui(self) -> None:
        from ..email_client import EmailDraft

        cur = EMAILS.get_draft()
        to_v = self.draft_to_edit.text().strip()
        subj_v = self.draft_subj_edit.text().strip()
        body_v = self.draft_body_edit.toPlainText().strip()
        if not to_v and not body_v:
            return
        dr = EmailDraft(
            action=cur.action if cur else "new",
            to=to_v,
            cc=self.draft_cc_edit.text().strip(),
            subject=subj_v or "Message",
            body=body_v,
            in_reply_to_subject=cur.in_reply_to_subject if cur else "",
            revision=(cur.revision + 1) if cur else 1,
        )
        EMAILS.save_draft(dr)
        self._refresh_mail()

    def _discard_draft_ui(self) -> None:
        EMAILS.clear_draft()
        self._refresh_mail()

    def _send_draft_ui(self) -> None:
        self._save_draft_edits_ui()
        self._ask_assistant("Send the compiled email draft now")

    def _refresh_mail(self) -> None:
        s = Settings.load()
        if s.email_access_consent:
            acct = s.email_address or ("OUTLOOK DESKTOP" if s.email_provider == "outlook_desktop" else "CONFIGURED")
            self.mail_consent_lbl.setText(f"EMAIL ACCESS CONSENT: ENABLED ({acct})")
        else:
            self.mail_consent_lbl.setText("EMAIL ACCESS CONSENT: DISABLED (OPT-IN IN SETTINGS)")

        cached = EMAILS.cached_inbox()
        self.inbox_table.setRowCount(len(cached))
        for row, it in enumerate(cached):
            self.inbox_table.setItem(row, 0, QTableWidgetItem(str(it.number)))
            self.inbox_table.setItem(row, 1, QTableWidgetItem(it.sender or it.sender_email))
            self.inbox_table.setItem(row, 2, QTableWidgetItem(it.subject))
            self.inbox_table.setItem(row, 3, QTableWidgetItem(it.date[:22]))

        dr = EMAILS.get_draft()
        if dr is not None:
            self.draft_to_edit.setText(dr.to)
            self.draft_cc_edit.setText(dr.cc)
            self.draft_subj_edit.setText(dr.subject)
            self.draft_body_edit.setPlainText(dr.body)
        else:
            self.draft_to_edit.clear()
            self.draft_cc_edit.clear()
            self.draft_subj_edit.clear()
            self.draft_body_edit.clear()

    # ── Tab 2: Memory ─────────────────────────────────────────────────────
    def _build_memory_tab(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)

        info = QLabel(
            "Every fact below is encrypted locally with Windows DPAPI. Delete any fact in one click."
        )
        info.setStyleSheet("color: #a3a3a3; font-size: 12px;")
        lay.addWidget(info)

        add_row = QHBoxLayout()
        self.mem_cat = QComboBox()
        self.mem_cat.addItems(list(CATEGORIES))
        self.mem_input = QLineEdit()
        self.mem_input.setPlaceholderText("Add a fact (e.g. Home city is Harare)...")
        self.mem_input.returnPressed.connect(self._add_memory)
        add_btn = QPushButton("SAVE FACT")
        add_btn.clicked.connect(self._add_memory)
        add_row.addWidget(self.mem_cat)
        add_row.addWidget(self.mem_input, 1)
        add_row.addWidget(add_btn)
        lay.addLayout(add_row)

        self.mem_table = QTableWidget(0, 4)
        self.mem_table.setHorizontalHeaderLabels(["CATEGORY", "FACT", "UPDATED", ""])
        self.mem_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.mem_table.verticalHeader().setVisible(False)
        lay.addWidget(self.mem_table, 1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        clear_btn = QPushButton("CLEAR ALL MEMORY")
        clear_btn.setObjectName("cancelBtn")
        clear_btn.clicked.connect(self._clear_all_memory)
        foot.addWidget(clear_btn)
        lay.addLayout(foot)

        self.tabs.addTab(page, "MEMORY")

    def _refresh_memory(self) -> None:
        items = MEMORY.list_all()
        self.mem_table.setRowCount(len(items))
        for row, it in enumerate(items):
            self.mem_table.setItem(row, 0, QTableWidgetItem(it.category))
            self.mem_table.setItem(row, 1, QTableWidgetItem(it.fact))
            self.mem_table.setItem(row, 2, QTableWidgetItem(it.updated_at))
            del_btn = QPushButton("DELETE")
            del_btn.clicked.connect(lambda _c=False, mid=it.id: self._del_memory(mid))
            self.mem_table.setCellWidget(row, 3, del_btn)

    def _add_memory(self) -> None:
        txt = self.mem_input.text().strip()
        if not txt:
            return
        MEMORY.add(txt, self.mem_cat.currentText())
        self.mem_input.clear()
        self._refresh_memory()

    def _del_memory(self, mid: int) -> None:
        MEMORY.delete_by_id(mid)
        self._refresh_memory()

    def _clear_all_memory(self) -> None:
        MEMORY.clear_all()
        self._refresh_memory()

    # ── Tab 3: Routines & Quiet Hours ─────────────────────────────────────
    def _build_routines_tab(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)

        qh_row = QHBoxLayout()
        self.qh_chk = QCheckBox("QUIET HOURS:")
        self.qh_start = QLineEdit("23:00")
        self.qh_start.setFixedWidth(68)
        self.qh_end = QLineEdit("07:00")
        self.qh_end.setFixedWidth(68)
        save_qh = QPushButton("APPLY QUIET HOURS")
        save_qh.clicked.connect(self._apply_qh)
        qh_row.addWidget(self.qh_chk)
        qh_row.addWidget(self.qh_start)
        qh_row.addWidget(QLabel("TO"))
        qh_row.addWidget(self.qh_end)
        qh_row.addWidget(save_qh)
        qh_row.addStretch(1)
        lay.addLayout(qh_row)

        self.rout_table = QTableWidget(0, 5)
        self.rout_table.setHorizontalHeaderLabels(["NAME", "SCHEDULE", "NEXT RUN", "STATE", ""])
        self.rout_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.rout_table.verticalHeader().setVisible(False)
        lay.addWidget(self.rout_table, 1)

        self.tabs.addTab(page, "ROUTINES")

    def _refresh_routines(self) -> None:
        qh, items = ROUTINES.list_all()
        self.qh_chk.setChecked(qh.enabled)
        self.qh_start.setText(qh.start)
        self.qh_end.setText(qh.end)

        self.rout_table.setRowCount(len(items))
        for row, r in enumerate(items):
            nxt = (
                dt.datetime.fromtimestamp(r.next_run_ts).strftime("%a %H:%M")
                if r.enabled and r.next_run_ts > 0
                else "OFF"
            )
            self.rout_table.setItem(row, 0, QTableWidgetItem(r.name))
            self.rout_table.setItem(row, 1, QTableWidgetItem(f"{r.schedule_kind} ({r.action_kind})"))
            self.rout_table.setItem(row, 2, QTableWidgetItem(nxt))

            tog = QPushButton("ON" if r.enabled else "OFF")
            tog.setObjectName("micActiveBtn" if r.enabled else "micMutedBtn")
            tog.clicked.connect(
                lambda _c=False, rid=r.id, cur=r.enabled: self._toggle_routine(rid, not cur)
            )
            self.rout_table.setCellWidget(row, 3, tog)

            del_btn = QPushButton("DELETE")
            del_btn.clicked.connect(lambda _c=False, rid=r.id: self._del_routine(rid))
            self.rout_table.setCellWidget(row, 4, del_btn)

    def _apply_qh(self) -> None:
        try:
            ROUTINES.set_quiet_hours(
                self.qh_chk.isChecked(), self.qh_start.text().strip(), self.qh_end.text().strip()
            )
        except Exception:
            pass
        self._refresh_routines()

    def _toggle_routine(self, rid: str, en: bool) -> None:
        ROUTINES.set_enabled(rid, en)
        self._refresh_routines()

    def _del_routine(self, rid: str) -> None:
        ROUTINES.delete(rid)
        self._refresh_routines()

    # ── Tab 4: Research Reports ───────────────────────────────────────────
    def _build_research_tab(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)

        start_row = QHBoxLayout()
        self.res_input = QLineEdit()
        self.res_input.setPlaceholderText("Start cited background research topic...")
        self.res_input.returnPressed.connect(self._start_research_ui)
        go_btn = QPushButton("START RESEARCH")
        go_btn.setObjectName("sendBtn")
        go_btn.clicked.connect(self._start_research_ui)
        start_row.addWidget(self.res_input, 1)
        start_row.addWidget(go_btn)
        lay.addLayout(start_row)

        self.res_table = QTableWidget(0, 4)
        self.res_table.setHorizontalHeaderLabels(["TOPIC", "STATUS", "DETAIL", "ACTION"])
        self.res_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.res_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.res_table.verticalHeader().setVisible(False)
        lay.addWidget(self.res_table, 1)

        self.tabs.addTab(page, "RESEARCH")

    def _refresh_research(self) -> None:
        tasks = RESEARCH.list_tasks(15)
        self.res_table.setRowCount(len(tasks))
        for row, t in enumerate(tasks):
            self.res_table.setItem(row, 0, QTableWidgetItem(t.topic))
            self.res_table.setItem(row, 1, QTableWidgetItem(t.status.upper()))
            self.res_table.setItem(row, 2, QTableWidgetItem(t.stage_detail))

            if t.status == "done" and t.report_path and os.path.exists(t.report_path):
                btn = QPushButton("OPEN REPORT")
                btn.clicked.connect(lambda _c=False, p=t.report_path: os.startfile(p))  # noqa: S606
                self.res_table.setCellWidget(row, 3, btn)
            elif t.status in ("queued", "planning", "reading", "writing"):
                btn = QPushButton("CANCEL")
                btn.clicked.connect(lambda _c=False, tid=t.id: self._cancel_res(tid))
                self.res_table.setCellWidget(row, 3, btn)
            else:
                self.res_table.setItem(row, 3, QTableWidgetItem("NONE"))

    def _start_research_ui(self) -> None:
        topic = self.res_input.text().strip()
        if not topic:
            return
        self.res_input.clear()
        RESEARCH.start_research(topic, budget_minutes=3.0)
        self._refresh_research()

    def _cancel_res(self, tid: str) -> None:
        RESEARCH.cancel(tid)
        self._refresh_research()

    # ── Tab 5: Plugins ────────────────────────────────────────────────────
    def _build_plugins_tab(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)

        top = QHBoxLayout()
        info = QLabel("Drop single .py files into your Plugins folder to extend WALCOM voice tools.")
        info.setStyleSheet("color: #a3a3a3; font-size: 12px;")
        open_dir_btn = QPushButton("OPEN PLUGINS FOLDER")
        open_dir_btn.clicked.connect(lambda: os.startfile(str(user_plugins_dir())))  # noqa: S606
        reload_btn = QPushButton("RELOAD")
        reload_btn.clicked.connect(self._reload_plugins)
        top.addWidget(info, 1)
        top.addWidget(open_dir_btn)
        top.addWidget(reload_btn)
        lay.addLayout(top)

        self.plug_table = QTableWidget(0, 4)
        self.plug_table.setHorizontalHeaderLabels(["PLUGIN", "TOOLS", "STATUS", "TOGGLE"])
        self.plug_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.plug_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.plug_table.verticalHeader().setVisible(False)
        lay.addWidget(self.plug_table, 1)

        self.tabs.addTab(page, "PLUGINS")

    def _reload_plugins(self) -> None:
        PLUGINS.load_all()
        self._refresh_plugins()

    def _refresh_plugins(self) -> None:
        items = PLUGINS.list_plugins()
        self.plug_table.setRowCount(len(items))
        for row, p in enumerate(items):
            self.plug_table.setItem(row, 0, QTableWidgetItem(f"{p.name} (v{p.version})"))
            self.plug_table.setItem(row, 1, QTableWidgetItem(", ".join(p.tools) or "NONE"))
            status = f"ERROR: {p.error[:40]}" if p.error else ("ACTIVE" if p.enabled else "DISABLED")
            self.plug_table.setItem(row, 2, QTableWidgetItem(status))
            btn = QPushButton("DISABLE" if p.enabled else "ENABLE")
            btn.clicked.connect(lambda _c=False, name=p.name, en=p.enabled: self._toggle_plugin(name, not en))
            self.plug_table.setCellWidget(row, 3, btn)

    def _toggle_plugin(self, name: str, enable: bool) -> None:
        s = Settings.load()
        dis = {d.lower() for d in s.disabled_plugins}
        if enable:
            dis.discard(name.lower())
        else:
            dis.add(name.lower())
        s.disabled_plugins = sorted(dis)
        s.save()
        PLUGINS.load_all(s.disabled_plugins)
        self._refresh_plugins()
