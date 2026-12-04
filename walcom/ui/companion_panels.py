"""Companion Hub Dialog: Memory Viewer, Routines/Quiet Hours Manager, and Deep Research Monitor."""
from __future__ import annotations

import datetime as dt
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..memory import CATEGORIES, MEMORY
from ..plugins import PLUGINS, user_plugins_dir
from ..research import RESEARCH
from ..routines import ROUTINES
from ..settings import Settings


class CompanionHubDialog(QDialog):
    """Tabbed control center for Memory, Routines & Reminders, and Research Reports."""

    def __init__(self, initial_tab: int = 0, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("WALCOM — Memory, Routines & Research")
        self.resize(680, 480)
        self.setModal(False)

        root = QVBoxLayout(self)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        self._build_memory_tab()
        self._build_routines_tab()
        self._build_research_tab()
        self._build_plugins_tab()

        self.tabs.setCurrentIndex(max(0, min(initial_tab, 3)))
        self.refresh_all()

    def refresh_all(self) -> None:
        self._refresh_memory()
        self._refresh_routines()
        self._refresh_research()
        self._refresh_plugins()

    # ── Tab 1: Memory ─────────────────────────────────────────────────────
    def _build_memory_tab(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)

        info = QLabel(
            "Every fact below is encrypted locally with Windows DPAPI. Delete any fact in one click."
        )
        info.setStyleSheet("color: #94a3b8; font-size: 12px;")
        lay.addWidget(info)

        add_row = QHBoxLayout()
        self.mem_cat = QComboBox()
        self.mem_cat.addItems(list(CATEGORIES))
        self.mem_input = QLineEdit()
        self.mem_input.setPlaceholderText("Add a fact (e.g. Home city is Cape Town)…")
        self.mem_input.returnPressed.connect(self._add_memory)
        add_btn = QPushButton("Save Fact")
        add_btn.clicked.connect(self._add_memory)
        add_row.addWidget(self.mem_cat)
        add_row.addWidget(self.mem_input, 1)
        add_row.addWidget(add_btn)
        lay.addLayout(add_row)

        self.mem_table = QTableWidget(0, 4)
        self.mem_table.setHorizontalHeaderLabels(["Category", "Fact", "Updated", ""])
        self.mem_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.mem_table.verticalHeader().setVisible(False)
        lay.addWidget(self.mem_table, 1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        clear_btn = QPushButton("Clear All Memory")
        clear_btn.setObjectName("cancelBtn")
        clear_btn.clicked.connect(self._clear_all_memory)
        foot.addWidget(clear_btn)
        lay.addLayout(foot)

        self.tabs.addTab(page, "🧠 Memory")

    def _refresh_memory(self) -> None:
        items = MEMORY.list_all()
        self.mem_table.setRowCount(len(items))
        for row, it in enumerate(items):
            self.mem_table.setItem(row, 0, QTableWidgetItem(it.category))
            self.mem_table.setItem(row, 1, QTableWidgetItem(it.fact))
            self.mem_table.setItem(row, 2, QTableWidgetItem(it.updated_at))
            del_btn = QPushButton("Delete")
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

    # ── Tab 2: Routines & Quiet Hours ─────────────────────────────────────
    def _build_routines_tab(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)

        qh_row = QHBoxLayout()
        self.qh_chk = QCheckBox("Quiet Hours:")
        self.qh_start = QLineEdit("23:00")
        self.qh_start.setFixedWidth(68)
        self.qh_end = QLineEdit("07:00")
        self.qh_end.setFixedWidth(68)
        save_qh = QPushButton("Apply Quiet Hours")
        save_qh.clicked.connect(self._apply_qh)
        qh_row.addWidget(self.qh_chk)
        qh_row.addWidget(self.qh_start)
        qh_row.addWidget(QLabel("to"))
        qh_row.addWidget(self.qh_end)
        qh_row.addWidget(save_qh)
        qh_row.addStretch(1)
        lay.addLayout(qh_row)

        self.rout_table = QTableWidget(0, 5)
        self.rout_table.setHorizontalHeaderLabels(["Name", "Schedule", "Next Run", "Toggle", ""])
        self.rout_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.rout_table.verticalHeader().setVisible(False)
        lay.addWidget(self.rout_table, 1)

        self.tabs.addTab(page, "🗓 Routines")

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
                else "Off"
            )
            self.rout_table.setItem(row, 0, QTableWidgetItem(r.name))
            self.rout_table.setItem(row, 1, QTableWidgetItem(f"{r.schedule_kind} ({r.action_kind})"))
            self.rout_table.setItem(row, 2, QTableWidgetItem(nxt))

            tog = QPushButton("On" if r.enabled else "Off")
            tog.setObjectName("micActiveBtn" if r.enabled else "micMutedBtn")
            tog.clicked.connect(
                lambda _c=False, rid=r.id, cur=r.enabled: self._toggle_routine(rid, not cur)
            )
            self.rout_table.setCellWidget(row, 3, tog)

            del_btn = QPushButton("Delete")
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

    # ── Tab 3: Research Reports ───────────────────────────────────────────
    def _build_research_tab(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)

        start_row = QHBoxLayout()
        self.res_input = QLineEdit()
        self.res_input.setPlaceholderText("Start background research topic…")
        self.res_input.returnPressed.connect(self._start_research_ui)
        go_btn = QPushButton("Start Research")
        go_btn.setObjectName("sendBtn")
        go_btn.clicked.connect(self._start_research_ui)
        start_row.addWidget(self.res_input, 1)
        start_row.addWidget(go_btn)
        lay.addLayout(start_row)

        self.res_table = QTableWidget(0, 4)
        self.res_table.setHorizontalHeaderLabels(["Topic", "Status", "Detail", "Action"])
        self.res_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.res_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.res_table.verticalHeader().setVisible(False)
        lay.addWidget(self.res_table, 1)

        self.tabs.addTab(page, "🔬 Research")

    def _refresh_research(self) -> None:
        tasks = RESEARCH.list_tasks(15)
        self.res_table.setRowCount(len(tasks))
        for row, t in enumerate(tasks):
            self.res_table.setItem(row, 0, QTableWidgetItem(t.topic))
            self.res_table.setItem(row, 1, QTableWidgetItem(t.status))
            self.res_table.setItem(row, 2, QTableWidgetItem(t.stage_detail))

            if t.status == "done" and t.report_path and os.path.exists(t.report_path):
                btn = QPushButton("Open Report")
                btn.clicked.connect(lambda _c=False, p=t.report_path: os.startfile(p))  # noqa: S606
                self.res_table.setCellWidget(row, 3, btn)
            elif t.status in ("queued", "planning", "reading", "writing"):
                btn = QPushButton("Cancel")
                btn.clicked.connect(lambda _c=False, tid=t.id: self._cancel_res(tid))
                self.res_table.setCellWidget(row, 3, btn)
            else:
                self.res_table.setItem(row, 3, QTableWidgetItem("—"))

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

    # ── Tab 4: Plugins ────────────────────────────────────────────────────
    def _build_plugins_tab(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)

        top = QHBoxLayout()
        info = QLabel("Drop single `.py` files into your Plugins folder to teach WALCOM new voice skills.")
        info.setStyleSheet("color: #94a3b8; font-size: 12px;")
        open_dir_btn = QPushButton("Open Plugins Folder")
        open_dir_btn.clicked.connect(lambda: os.startfile(str(user_plugins_dir())))  # noqa: S606
        reload_btn = QPushButton("Reload")
        reload_btn.clicked.connect(self._reload_plugins)
        top.addWidget(info, 1)
        top.addWidget(open_dir_btn)
        top.addWidget(reload_btn)
        lay.addLayout(top)

        self.plug_table = QTableWidget(0, 4)
        self.plug_table.setHorizontalHeaderLabels(["Plugin", "Tools", "Status", "Toggle"])
        self.plug_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.plug_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.plug_table.verticalHeader().setVisible(False)
        lay.addWidget(self.plug_table, 1)

        self.tabs.addTab(page, "🧩 Plugins")

    def _reload_plugins(self) -> None:
        PLUGINS.load_all()
        self._refresh_plugins()

    def _refresh_plugins(self) -> None:
        items = PLUGINS.list_plugins()
        self.plug_table.setRowCount(len(items))
        for row, p in enumerate(items):
            self.plug_table.setItem(row, 0, QTableWidgetItem(f"{p.name} (v{p.version})"))
            self.plug_table.setItem(row, 1, QTableWidgetItem(", ".join(p.tools) or "—"))
            status = f"Error: {p.error[:40]}" if p.error else ("Active" if p.enabled else "Disabled")
            self.plug_table.setItem(row, 2, QTableWidgetItem(status))
            btn = QPushButton("Disable" if p.enabled else "Enable")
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
