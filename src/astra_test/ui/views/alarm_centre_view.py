"""Advisory Alarm & Event Management Centre View."""

import csv
import logging
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from astra_test.contracts.event import EventLifecycleState, EventRecord, EventSeverity

logger = logging.getLogger("astra_test.ui.alarm_centre")


class AlarmCentreView(QWidget):
    """
    Advisory Alarm and Event Management Center.
    Enforces the 4-stage lifecycle: ACTIVE -> ACKNOWLEDGED -> CLEARED -> REVIEWED.
    Reloads persisted event history from SQLite across runs and restarts.
    SAFETY MANDATE: Strictly advisory monitoring. Zero hardware actuation or shutdown authority.
    """
    __test__ = False  # Prevent pytest from collecting this class as a test

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.coordinator = None
        self._events_by_id: dict[str, EventRecord] = {}
        self._filtered_event_ids: list[str] = []
        self._build_ui()

    def set_coordinator(self, coordinator) -> None:
        """Binds the telemetry coordinator, wires real-time signals, and reloads persisted events."""
        self.coordinator = coordinator
        coordinator.alarm_triggered.connect(self._on_alarm_event_updated)
        coordinator.alarm_cleared.connect(self._on_alarm_event_updated)
        coordinator.alarm_acknowledged.connect(self._on_alarm_event_updated)
        coordinator.alarm_reviewed.connect(self._on_alarm_event_updated)
        coordinator.alarm_summary_updated.connect(self._on_summary_updated)
        coordinator.run_state_changed.connect(self._on_run_state_changed)
        coordinator.persistence_error_occurred.connect(self._on_persistence_error)

        # Reload persisted history and run list from SQLite
        self.refresh_runs_list()
        self.load_persisted_events()

    def refresh_runs_list(self) -> None:
        """Refreshes run selector dropdown with all test runs found in SQLite repository."""
        current = self.cb_run.currentText()
        self.cb_run.blockSignals(True)
        self.cb_run.clear()
        self.cb_run.addItem("ALL RUNS")

        if self.coordinator and hasattr(self.coordinator, "repository"):
            try:
                runs = self.coordinator.repository.list_runs()
                for r in runs:
                    self.cb_run.addItem(r.run_id)
            except Exception as exc:
                logger.warning("Failed to query runs list from repository: %s", exc)

        idx = self.cb_run.findText(current)
        if idx >= 0:
            self.cb_run.setCurrentIndex(idx)
        else:
            self.cb_run.setCurrentIndex(0)
        self.cb_run.blockSignals(False)

    def load_persisted_events(self, run_id: str | None = None) -> None:
        """
        Loads persisted advisory events from SQLite.
        If run_id is provided (and != 'ALL RUNS'), filters for that run.
        """
        if not self.coordinator or not hasattr(self.coordinator, "repository"):
            return

        target_run = None
        if run_id and run_id != "ALL RUNS":
            target_run = run_id
        elif self.cb_run.currentText() != "ALL RUNS":
            target_run = self.cb_run.currentText()

        try:
            if target_run:
                events = self.coordinator.repository.get_events_for_run(target_run)
            else:
                events = self.coordinator.repository.get_all_events()

            self._events_by_id = {e.event_id: e for e in events}

            # Hydrate into coordinator's alarm engine so events can be acknowledged/reviewed after restart
            if hasattr(self.coordinator, "alarm_engine"):
                self.coordinator.alarm_engine.hydrate_events(events)

            # Overlay any in-memory active engine events
            if hasattr(self.coordinator, "alarm_engine"):
                for evt in self.coordinator.alarm_engine.all_events:
                    if not target_run or evt.run_id == target_run:
                        self._events_by_id[evt.event_id] = evt

            self._apply_filters()
            self._recalculate_metrics()
        except Exception as exc:
            logger.error("Failed to load persisted events from repository: %s", exc)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(12)

        # 1. Header & Safety Reminder
        header_frame = QFrame()
        header_frame.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 10px 14px;")
        h_layout = QHBoxLayout(header_frame)
        h_layout.setContentsMargins(0, 0, 0, 0)

        title_vbox = QVBoxLayout()
        title_vbox.setSpacing(2)
        lbl_title = QLabel("ADVISORY ALARM & EVENT MANAGEMENT CENTRE")
        lbl_title.setStyleSheet("color: #ffffff; font-size: 13px; font-weight: 700; letter-spacing: 0.8px; text-transform: uppercase;")
        lbl_subtitle = QLabel("Deterministic limit, rate-of-change, and signal dropout alarms • Auditable SQLite history")
        lbl_subtitle.setStyleSheet("color: #898989; font-size: 11px;")
        title_vbox.addWidget(lbl_title)
        title_vbox.addWidget(lbl_subtitle)
        h_layout.addLayout(title_vbox, 1)

        badge_synthetic = QLabel("ADVISORY MONITORING • NO ACTUATION")
        badge_synthetic.setStyleSheet("background-color: #141414; border: 1px solid #ffb829; color: #ffb829; padding: 4px 10px; border-radius: 1px; font-family: 'Geist Mono', monospace; font-size: 10px; font-weight: 700; letter-spacing: 0.5px;")
        h_layout.addWidget(badge_synthetic)
        layout.addWidget(header_frame)

        # 2. Metric Cards
        cards_layout = QHBoxLayout()
        cards_layout.setSpacing(10)

        self.card_active = self._create_metric_card("ACTIVE ALARMS", "0", "#ef4444", "Unresolved advisory conditions")
        self.card_crit = self._create_metric_card("CRITICAL", "0", "#f43f5e", "Priority limit violations")
        self.card_warn = self._create_metric_card("WARNING", "0", "#ffb829", "Advisory threshold warnings")
        self.card_acked = self._create_metric_card("ACKNOWLEDGED", "0", "#00c0f0", "Operator noted awareness")
        self.card_cleared = self._create_metric_card("CLEARED", "0", "#10b981", "Normalized / ready for review")

        cards_layout.addWidget(self.card_active)
        cards_layout.addWidget(self.card_crit)
        cards_layout.addWidget(self.card_warn)
        cards_layout.addWidget(self.card_acked)
        cards_layout.addWidget(self.card_cleared)
        layout.addLayout(cards_layout)

        # 3. Filter & Action Toolbar
        toolbar_frame = QFrame()
        toolbar_frame.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 6px 10px;")
        tb_layout = QHBoxLayout(toolbar_frame)
        tb_layout.setContentsMargins(0, 0, 0, 0)
        tb_layout.setSpacing(8)

        # Run Selector Filter
        tb_layout.addWidget(QLabel("Run:"))
        self.cb_run = QComboBox()
        self.cb_run.addItem("ALL RUNS")
        self.cb_run.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); padding: 4px 8px; border-radius: 1px; font-weight: 600;")
        self.cb_run.currentTextChanged.connect(self._on_run_filter_changed)
        tb_layout.addWidget(self.cb_run)

        # Severity Filter
        tb_layout.addWidget(QLabel("Severity:"))
        self.cb_severity = QComboBox()
        self.cb_severity.addItems(["ALL", "CRITICAL", "WARNING", "INFO"])
        self.cb_severity.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); padding: 4px 8px; border-radius: 1px; font-weight: 600;")
        self.cb_severity.currentTextChanged.connect(self._apply_filters)
        tb_layout.addWidget(self.cb_severity)

        # Status Filter
        tb_layout.addWidget(QLabel("Status:"))
        self.cb_status = QComboBox()
        self.cb_status.addItems(["ALL", "ACTIVE", "ACKNOWLEDGED", "CLEARED", "REVIEWED"])
        self.cb_status.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); padding: 4px 8px; border-radius: 1px; font-weight: 600;")
        self.cb_status.currentTextChanged.connect(self._apply_filters)
        tb_layout.addWidget(self.cb_status)

        # Channel Filter
        tb_layout.addWidget(QLabel("Channel:"))
        self.cb_channel = QComboBox()
        self.cb_channel.addItems(["ALL", "CH-001", "CH-002", "CH-003", "CH-004"])
        self.cb_channel.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); padding: 4px 8px; border-radius: 1px; font-weight: 600;")
        self.cb_channel.currentTextChanged.connect(self._apply_filters)
        tb_layout.addWidget(self.cb_channel)

        # Quick Search
        tb_layout.addWidget(QLabel("Search:"))
        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("Filter ID, rule, actor...")
        self.txt_search.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); padding: 4px 8px; border-radius: 1px;")
        self.txt_search.textChanged.connect(self._apply_filters)
        tb_layout.addWidget(self.txt_search, 1)

        # Action Buttons
        self.btn_ack_all = QPushButton("✓ ACKNOWLEDGE ALL ACTIVE +")
        self.btn_ack_all.setStyleSheet("""
            QPushButton {
                background-color: #ffb829; color: #020203; font-weight: 700; padding: 5px 14px; border: 1px solid #ffb829; border-radius: 1px; font-size: 11px; letter-spacing: 0.4px;
            }
            QPushButton:hover { background-color: #e5a420; border-color: #ffffff; }
        """)
        self.btn_ack_all.clicked.connect(self._on_acknowledge_all_clicked)
        tb_layout.addWidget(self.btn_ack_all)

        self.btn_ack = QPushButton("ACKNOWLEDGE SELECTED +")
        self.btn_ack.setStyleSheet("""
            QPushButton {
                background-color: rgba(227, 227, 227, 0.05); border: 1px solid rgba(242, 242, 242, 0.25); color: #ededed; font-weight: 600; padding: 5px 12px; border-radius: 1px; font-size: 11px;
            }
            QPushButton:hover { background-color: rgba(255, 255, 255, 0.12); border-color: #ffffff; color: #ffffff; }
        """)
        self.btn_ack.clicked.connect(self._on_acknowledge_clicked)
        tb_layout.addWidget(self.btn_ack)

        self.btn_review = QPushButton("ADD REVIEW NOTE +")
        self.btn_review.setStyleSheet("""
            QPushButton {
                background-color: rgba(16, 185, 129, 0.12); border: 1px solid #10b981; color: #10b981; font-weight: 700; padding: 5px 12px; border-radius: 1px; font-size: 11px;
            }
            QPushButton:hover { background-color: #10b981; color: #020203; }
        """)
        self.btn_review.clicked.connect(self._on_review_clicked)
        tb_layout.addWidget(self.btn_review)

        self.btn_export = QPushButton("EXPORT CSV +")
        self.btn_export.setStyleSheet("""
            QPushButton {
                background-color: rgba(227, 227, 227, 0.05); color: #ededed; font-weight: 600; padding: 5px 12px; border: 1px solid rgba(242, 242, 242, 0.25); border-radius: 1px; font-size: 11px;
            }
            QPushButton:hover { background-color: rgba(255, 255, 255, 0.12); border-color: #ffffff; color: #ffffff; }
        """)
        self.btn_export.clicked.connect(self._on_export_clicked)
        tb_layout.addWidget(self.btn_export)

        layout.addWidget(toolbar_frame)

        # 4. Interactive Events Table
        self.table = QTableWidget()
        self.table.setColumnCount(12)
        self.table.setHorizontalHeaderLabels([
            "Event ID",
            "Severity",
            "Channel",
            "Type / Rule",
            "Triggered (UTC)",
            "Observed",
            "Limit",
            "Status",
            "Cleared (UTC)",
            "Ack Operator",
            "Reviewer",
            "Review Remarks",
        ])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setStyleSheet(
            """
            QTableWidget {
                background-color: #060709;
                border: 1px solid rgba(242, 242, 242, 0.15);
                border-radius: 1px;
                gridline-color: rgba(242, 242, 242, 0.10);
                color: #ededed;
                font-size: 11px;
            }
            QHeaderView::section {
                background-color: #111111;
                color: #898989;
                font-weight: 700;
                padding: 6px;
                border: none;
                border-bottom: 1px solid rgba(242, 242, 242, 0.15);
            }
            QTableWidget::item:selected {
                background-color: rgba(255, 184, 41, 0.20);
                color: #ffb829;
            }
            """
        )
        self.table.itemSelectionChanged.connect(self._on_row_selected)
        layout.addWidget(self.table, 1)

        # 5. Detail & Audit Trail Panel
        detail_frame = QFrame()
        detail_frame.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 8px 12px;")
        d_layout = QVBoxLayout(detail_frame)
        d_layout.setContentsMargins(0, 0, 0, 0)
        d_layout.setSpacing(4)

        d_title = QLabel("EVENT AUDIT TRAIL & REMARKS DETAIL")
        d_title.setStyleSheet("color: #ffffff; font-size: 11px; font-weight: 700; letter-spacing: 0.5px;")
        d_layout.addWidget(d_title)

        self.txt_detail = QTextEdit()
        self.txt_detail.setReadOnly(True)
        self.txt_detail.setMaximumHeight(85)
        self.txt_detail.setStyleSheet("background-color: #060709; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 1px; color: #ededed; font-family: 'Geist Mono', monospace; font-size: 11px;")
        self.txt_detail.setPlaceholderText("Select an event row to inspect full lifecycle history, operator acknowledgement, and analytical review remarks.")
        d_layout.addWidget(self.txt_detail)

        layout.addWidget(detail_frame)

    def _create_metric_card(self, title: str, value: str, color: str, desc: str) -> QFrame:
        card = QFrame()
        card.setStyleSheet(f"background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-top: 2px solid {color}; border-radius: 1px; padding: 8px 12px;")
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(0, 0, 0, 0)
        c_layout.setSpacing(2)

        lbl_title = QLabel(title)
        lbl_title.setStyleSheet("color: #898989; font-size: 9px; font-weight: 700; letter-spacing: 0.8px; font-family: 'Geist Mono', monospace; text-transform: uppercase;")
        c_layout.addWidget(lbl_title)

        lbl_val = QLabel(value)
        lbl_val.setStyleSheet(f"color: {color}; font-size: 20px; font-weight: 800; font-family: 'Geist Mono', monospace;")
        c_layout.addWidget(lbl_val)

        lbl_desc = QLabel(desc)
        lbl_desc.setStyleSheet("color: #5e5e5e; font-size: 9px;")
        c_layout.addWidget(lbl_desc)

        card.lbl_val = lbl_val  # Store reference for live updates
        return card

    def _on_run_filter_changed(self, run_text: str) -> None:
        """Invoked when user changes the Run selector dropdown."""
        self.load_persisted_events(run_text)

    def _on_summary_updated(self, summary: dict) -> None:
        """Updates top metric cards with latest counts."""
        active = summary.get("active_count", 0)
        crit = summary.get("critical_count", 0)
        warn = summary.get("warning_count", 0)
        acked = summary.get("acknowledged_count", 0)
        cleared = summary.get("cleared_count", 0)

        self.card_active.lbl_val.setText(str(active))
        self.card_crit.lbl_val.setText(str(crit))
        self.card_warn.lbl_val.setText(str(warn))
        self.card_acked.lbl_val.setText(str(acked))
        self.card_cleared.lbl_val.setText(str(cleared))

    def _recalculate_metrics(self) -> None:
        """Recalculates top metric cards based on currently loaded events in view."""
        active = sum(1 for e in self._events_by_id.values() if e.lifecycle_status in (EventLifecycleState.ACTIVE, EventLifecycleState.ACKNOWLEDGED))
        crit = sum(1 for e in self._events_by_id.values() if e.severity == EventSeverity.CRITICAL and e.lifecycle_status in (EventLifecycleState.ACTIVE, EventLifecycleState.ACKNOWLEDGED))
        warn = sum(1 for e in self._events_by_id.values() if e.severity == EventSeverity.WARNING and e.lifecycle_status in (EventLifecycleState.ACTIVE, EventLifecycleState.ACKNOWLEDGED))
        acked = sum(1 for e in self._events_by_id.values() if e.lifecycle_status == EventLifecycleState.ACKNOWLEDGED)
        cleared = sum(1 for e in self._events_by_id.values() if e.lifecycle_status in (EventLifecycleState.CLEARED, EventLifecycleState.REVIEWED))

        self.card_active.lbl_val.setText(str(active))
        self.card_crit.lbl_val.setText(str(crit))
        self.card_warn.lbl_val.setText(str(warn))
        self.card_acked.lbl_val.setText(str(acked))
        self.card_cleared.lbl_val.setText(str(cleared))

    def _on_alarm_event_updated(self, event: EventRecord) -> None:
        """Handles incoming triggered, cleared, acknowledged, or reviewed events."""
        self._events_by_id[event.event_id] = event
        self._apply_filters()
        self._recalculate_metrics()

    def _on_persistence_error(self, err_msg: str) -> None:
        """Displays persistence errors from background storage worker."""
        logger.error("Alarm persistence error reported: %s", err_msg)
        self.txt_detail.setPlainText(f"[PERSISTENCE ERROR ALERT]\n{err_msg}\nStatus not confirmed in database.")

    def _on_run_state_changed(self, state: str) -> None:
        """Refreshes run dropdown and event list on test run state change."""
        self.refresh_runs_list()
        if state == "RUNNING":
            if self.coordinator and self.coordinator._active_run:
                self.cb_run.setCurrentText(self.coordinator._active_run.run_id)
            self.load_persisted_events()

    def _apply_filters(self) -> None:
        """Filters cached events and populates the table."""
        sev_filter = self.cb_severity.currentText()
        status_filter = self.cb_status.currentText()
        chan_filter = self.cb_channel.currentText()
        run_filter = self.cb_run.currentText()
        search_filter = self.txt_search.text().strip().lower()

        filtered: list[EventRecord] = []
        for evt in self._events_by_id.values():
            if run_filter != "ALL RUNS" and evt.run_id != run_filter:
                continue
            if sev_filter != "ALL" and evt.severity.value != sev_filter:
                continue
            if status_filter != "ALL" and evt.lifecycle_status.value != status_filter:
                continue
            if chan_filter != "ALL" and evt.channel_id != chan_filter:
                continue
            if search_filter:
                match_str = f"{evt.event_id} {evt.rule_id} {evt.channel_id or ''} {evt.acknowledgement_actor or ''} {evt.review_actor or ''} {evt.review_note or ''}".lower()
                if search_filter not in match_str:
                    continue
            filtered.append(evt)

        # Sort by detected_timestamp descending (newest first)
        filtered.sort(key=lambda e: e.detected_timestamp, reverse=True)
        self._filtered_event_ids = [e.event_id for e in filtered]

        self.table.setRowCount(len(filtered))
        for row, evt in enumerate(filtered):
            self._populate_table_row(row, evt)

    def _populate_table_row(self, row: int, evt: EventRecord) -> None:
        # 0: Event ID
        id_item = QTableWidgetItem(evt.event_id)
        id_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.table.setItem(row, 0, id_item)

        # 1: Severity Badge
        sev_item = QTableWidgetItem(evt.severity.value)
        sev_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        if evt.severity == EventSeverity.CRITICAL:
            sev_item.setForeground(Qt.GlobalColor.red)
        elif evt.severity == EventSeverity.WARNING:
            sev_item.setForeground(Qt.GlobalColor.yellow)
        else:
            sev_item.setForeground(Qt.GlobalColor.cyan)
        self.table.setItem(row, 1, sev_item)

        # 2: Channel
        chan_item = QTableWidgetItem(evt.channel_id or "SYS")
        chan_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.table.setItem(row, 2, chan_item)

        # 3: Rule Type
        rule_item = QTableWidgetItem(evt.event_type)
        self.table.setItem(row, 3, rule_item)

        # 4: Triggered Time
        t_trig = evt.detected_timestamp.strftime("%H:%M:%S.%f")[:-3]
        trig_item = QTableWidgetItem(t_trig)
        trig_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.table.setItem(row, 4, trig_item)

        # 5: Observed Value
        obs_val = f"{evt.observed_value:.2f}" if evt.observed_value is not None else "--"
        obs_item = QTableWidgetItem(obs_val)
        obs_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.table.setItem(row, 5, obs_item)

        # 6: Limit Value
        lim_val = f"{evt.configured_limit:.2f}" if evt.configured_limit is not None else "--"
        lim_item = QTableWidgetItem(lim_val)
        lim_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.table.setItem(row, 6, lim_item)

        # 7: Lifecycle Status Badge
        stat_item = QTableWidgetItem(evt.lifecycle_status.value)
        stat_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        if evt.lifecycle_status == EventLifecycleState.ACTIVE:
            stat_item.setForeground(Qt.GlobalColor.red)
        elif evt.lifecycle_status == EventLifecycleState.ACKNOWLEDGED:
            stat_item.setForeground(Qt.GlobalColor.cyan)
        elif evt.lifecycle_status == EventLifecycleState.CLEARED:
            stat_item.setForeground(Qt.GlobalColor.green)
        elif evt.lifecycle_status == EventLifecycleState.REVIEWED:
            stat_item.setForeground(Qt.GlobalColor.magenta)
        self.table.setItem(row, 7, stat_item)

        # 8: Cleared Time
        t_clr = evt.cleared_timestamp.strftime("%H:%M:%S.%f")[:-3] if evt.cleared_timestamp else "--"
        clr_item = QTableWidgetItem(t_clr)
        clr_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.table.setItem(row, 8, clr_item)

        # 9: Ack Operator
        ack_actor = evt.acknowledgement_actor or "--"
        ack_item = QTableWidgetItem(ack_actor)
        ack_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.table.setItem(row, 9, ack_item)

        # 10: Reviewer
        rev_actor = evt.review_actor or "--"
        rev_item = QTableWidgetItem(rev_actor)
        rev_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.table.setItem(row, 10, rev_item)

        # 11: Review Remarks
        notes_item = QTableWidgetItem(evt.review_note or "--")
        self.table.setItem(row, 11, notes_item)

    def _on_row_selected(self) -> None:
        selected_rows = self.table.selectedIndexes()
        if not selected_rows:
            self.txt_detail.clear()
            return
        row = selected_rows[0].row()
        if 0 <= row < len(self._filtered_event_ids):
            event_id = self._filtered_event_ids[row]
            evt = self._events_by_id.get(event_id)
            if evt:
                text = (
                    f"EVENT ID: {evt.event_id} | STATUS: {evt.lifecycle_status.value} | SEVERITY: {evt.severity.value}\n"
                    f"Run ID: {evt.run_id} | Channel: {evt.channel_id or 'SYSTEM'} | Rule: {evt.rule_id} (v{evt.rule_version}) | Type: {evt.event_type}\n"
                    f"Triggered: {evt.detected_timestamp.isoformat()} (Observed: {evt.observed_value:.2f}, Limit: {evt.configured_limit:.2f})\n"
                    f"Cleared: {evt.cleared_timestamp.isoformat() if evt.cleared_timestamp else 'STILL ACTIVE'}\n"
                    f"Acknowledgement: {f'by {evt.acknowledgement_actor} at {evt.acknowledgement_timestamp.isoformat()}' if evt.acknowledgement_actor else 'NONE'}\n"
                    f"Analytical Review: {f'by {evt.review_actor} at {evt.review_timestamp.isoformat()}' if evt.review_actor else 'PENDING'}\n"
                    f"Remarks: {evt.review_note or 'NONE'}"
                )
                self.txt_detail.setPlainText(text)

    def _get_selected_event(self) -> EventRecord | None:
        selected_rows = self.table.selectedIndexes()
        if not selected_rows:
            return None
        row = selected_rows[0].row()
        if 0 <= row < len(self._filtered_event_ids):
            event_id = self._filtered_event_ids[row]
            return self._events_by_id.get(event_id)
        return None

    def acknowledge_selected_with_actor(self, actor: str) -> EventRecord | None:
        """Programmatic helper to acknowledge selected event (used by UI and test suite)."""
        evt = self._get_selected_event()
        if not evt:
            return None
        if not self.coordinator:
            raise RuntimeError("Coordinator not bound.")
        return self.coordinator.acknowledge_alarm(evt.event_id, actor)

    def review_selected_with_note(self, note: str, actor: str) -> EventRecord | None:
        """Programmatic helper to review selected event (used by UI and test suite)."""
        evt = self._get_selected_event()
        if not evt:
            return None
        if not self.coordinator:
            raise RuntimeError("Coordinator not bound.")
        if not actor or not actor.strip():
            raise ValueError("Reviewing engineer identification is mandatory.")
        return self.coordinator.review_alarm(evt.event_id, note, actor=actor.strip())

    def _on_acknowledge_all_clicked(self) -> None:
        """Acknowledges all currently active and unacknowledged alarm events in one click."""
        if not self.coordinator:
            return
        active_evts = [e for e in self._events_by_id.values() if e.lifecycle_status == EventLifecycleState.ACTIVE]
        if not active_evts:
            QMessageBox.information(self, "No Active Alarms", "There are currently no active unacknowledged alarm conditions.")
            return

        actor, ok = QInputDialog.getText(
            self,
            "Acknowledge All Alarms",
            f"Acknowledge all {len(active_evts)} active alarm condition(s)?\nEnter Operator Call-Sign:",
            QLineEdit.EchoMode.Normal,
            "Pratik Jawale",
        )
        if not ok or not actor.strip():
            return
        actor = actor.strip()
        count = 0
        for evt in active_evts:
            try:
                self.coordinator.acknowledge_alarm(evt.event_id, actor)
                count += 1
            except Exception as exc:
                logger.warning("Failed to acknowledge %s: %s", evt.event_id, exc)

        self.load_persisted_events()
        QMessageBox.information(self, "Alarms Acknowledged", f"Successfully acknowledged {count} active alarm condition(s).")

    def _on_acknowledge_clicked(self) -> None:
        evt = self._get_selected_event()
        if not evt:
            QMessageBox.information(self, "No Selection", "Please select an active event from the table to acknowledge.")
            return

        if evt.lifecycle_status != EventLifecycleState.ACTIVE:
            QMessageBox.warning(
                self,
                "Invalid State",
                f"Cannot acknowledge event in '{evt.lifecycle_status.value}' state. Only ACTIVE events may be acknowledged.",
            )
            return

        actor, ok = QInputDialog.getText(
            self,
            "Acknowledge Advisory Event",
            f"Enter Operator ID / Call-sign for {evt.event_id}:",
            QLineEdit.EchoMode.Normal,
            "OP-ENG-01",
        )
        if ok and actor.strip():
            try:
                self.acknowledge_selected_with_actor(actor.strip())
            except Exception as exc:
                QMessageBox.critical(self, "Acknowledgement Error", str(exc))

    def _on_review_clicked(self) -> None:
        evt = self._get_selected_event()
        if not evt:
            QMessageBox.information(self, "No Selection", "Please select a cleared event from the table to review.")
            return

        if evt.lifecycle_status != EventLifecycleState.CLEARED:
            QMessageBox.warning(
                self,
                "Invalid State",
                f"Cannot review event in '{evt.lifecycle_status.value}' state. Event must be CLEARED before post-test analytical review.",
            )
            return

        actor, ok1 = QInputDialog.getText(
            self,
            "Engineering Post-Test Review",
            "Enter Reviewing Engineer ID / Name (Mandatory):",
            QLineEdit.EchoMode.Normal,
            "",
        )
        if not ok1 or not actor.strip():
            QMessageBox.warning(self, "Invalid Reviewer", "Reviewing engineer identification is mandatory.")
            return

        note, ok2 = QInputDialog.getMultiLineText(
            self,
            "Engineering Post-Test Review Remarks",
            f"Enter analytical remarks for {evt.event_id} (Mandatory):",
            "",
        )
        if not ok2 or not note.strip():
            QMessageBox.warning(self, "Invalid Review Remarks", "Analytical review remarks are mandatory.")
            return

        try:
            self.review_selected_with_note(note.strip(), actor=actor.strip())
        except Exception as exc:
            QMessageBox.critical(self, "Review Error", str(exc))

    def _on_export_clicked(self) -> None:
        if not self._events_by_id:
            QMessageBox.information(self, "No Data", "No event records available to export.")
            return

        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Advisory Events Log",
            f"advisory_events_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.csv",
            "CSV Files (*.csv)",
        )
        if file_path:
            self.export_events_to_csv(file_path)

    def export_events_to_csv(self, file_path: Path | str) -> int:
        """Exports all recorded events to a CSV file."""
        events = list(self._events_by_id.values())
        events.sort(key=lambda e: e.detected_timestamp)

        with open(file_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
                "event_id",
                "run_id",
                "channel_id",
                "rule_id",
                "rule_version",
                "event_type",
                "severity",
                "detected_timestamp",
                "cleared_timestamp",
                "observed_value",
                "configured_limit",
                "lifecycle_status",
                "acknowledgement_actor",
                "acknowledgement_timestamp",
                "review_actor",
                "review_timestamp",
                "review_note",
            ])
            for e in events:
                writer.writerow([
                    e.event_id,
                    e.run_id,
                    e.channel_id,
                    e.rule_id,
                    e.rule_version,
                    e.event_type,
                    e.severity.value,
                    e.detected_timestamp.isoformat(),
                    e.cleared_timestamp.isoformat() if e.cleared_timestamp else "",
                    e.observed_value,
                    e.configured_limit,
                    e.lifecycle_status.value,
                    e.acknowledgement_actor or "",
                    e.acknowledgement_timestamp.isoformat() if e.acknowledgement_timestamp else "",
                    e.review_actor or "",
                    e.review_timestamp.isoformat() if e.review_timestamp else "",
                    e.review_note or "",
                ])
        logger.info("Exported %d event records to %s", len(events), file_path)
        return len(events)
