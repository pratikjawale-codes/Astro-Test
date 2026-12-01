"""Advisory Alarm & Event Management Centre View."""

import csv
import logging
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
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
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from astro_test.contracts.alarm_rule import AlarmRule, AlarmRuleType
from astro_test.contracts.event import EventLifecycleState, EventRecord, EventSeverity

logger = logging.getLogger("astro_test.ui.alarm_centre")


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
        if hasattr(coordinator, "alarm_rules_changed"):
            coordinator.alarm_rules_changed.connect(self._on_rules_or_channels_changed)

        # Reload persisted history, channels, and alarm rules from SQLite/coordinator
        self.refresh_runs_list()
        self.load_persisted_events()
        self.refresh_channel_selectors()
        self.refresh_rules_table()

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

        self.btn_edit_limits = QPushButton("⚙ CONFIGURE LIMITS +")
        self.btn_edit_limits.setToolTip("Open Alarm Rules & Custom Limit Editor")
        self.btn_edit_limits.setStyleSheet(
            "QPushButton { background-color: rgba(0, 192, 240, 0.12); border: 1px solid #00c0f0; color: #00c0f0; "
            "font-weight: 700; padding: 4px 10px; border-radius: 1px; font-size: 10px; } "
            "QPushButton:hover { background-color: #00c0f0; color: #020203; }"
        )
        self.btn_edit_limits.clicked.connect(lambda: self.tabs.setCurrentIndex(1))
        h_layout.addWidget(self.btn_edit_limits)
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

        # 3. Tabbed Workspace: Event Log & Custom Alarm Limit Editor
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet(
            """
            QTabWidget::pane {
                border: 1px solid rgba(242, 242, 242, 0.18);
                background-color: #0b0b0c;
            }
            QTabBar::tab {
                background-color: #111111;
                color: #898989;
                padding: 7px 16px;
                border: 1px solid rgba(242, 242, 242, 0.15);
                font-weight: 700;
                font-size: 11px;
                letter-spacing: 0.4px;
            }
            QTabBar::tab:selected {
                background-color: #191a1e;
                color: #ffb829;
                border-bottom: 2px solid #ffb829;
            }
            """
        )
        events_tab = QWidget()
        events_layout = QVBoxLayout(events_tab)
        events_layout.setContentsMargins(8, 8, 8, 8)
        events_layout.setSpacing(10)

        # Filter & Action Toolbar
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

        events_layout.addWidget(toolbar_frame)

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
        events_layout.addWidget(self.table, 1)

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

        events_layout.addWidget(detail_frame)
        self.tabs.addTab(events_tab, "ADVISORY EVENT LOG")

        # --- Tab 2: Custom Alarm Rules & Limit Editor ---
        rules_tab = QWidget()
        rules_layout = QVBoxLayout(rules_tab)
        rules_layout.setContentsMargins(8, 8, 8, 8)
        rules_layout.setSpacing(10)

        rules_bar = QFrame()
        rules_bar.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 6px 10px;")
        rb_layout = QHBoxLayout(rules_bar)
        rb_layout.setContentsMargins(0, 0, 0, 0)
        rb_layout.setSpacing(8)

        lbl_rules_hdr = QLabel("CHANNEL ALARM RULES & THRESHOLD LIMITS")
        lbl_rules_hdr.setStyleSheet("color: #ffffff; font-size: 11px; font-weight: 700; letter-spacing: 0.5px;")
        rb_layout.addWidget(lbl_rules_hdr)
        rb_layout.addStretch()

        self.btn_new_rule = QPushButton("+ NEW RULE")
        self.btn_new_rule.setStyleSheet(
            "QPushButton { background-color: rgba(16, 185, 129, 0.12); border: 1px solid #10b981; color: #10b981; font-weight: 700; padding: 4px 12px; font-size: 11px; }"
            "QPushButton:hover { background-color: #10b981; color: #020203; }"
        )
        self.btn_new_rule.clicked.connect(self.prepare_new_rule)
        rb_layout.addWidget(self.btn_new_rule)

        self.btn_toggle_rule = QPushButton("ENABLE / DISABLE")
        self.btn_toggle_rule.setStyleSheet(
            "QPushButton { background-color: rgba(0, 192, 240, 0.12); border: 1px solid #00c0f0; color: #00c0f0; font-weight: 700; padding: 4px 12px; font-size: 11px; }"
            "QPushButton:hover { background-color: #00c0f0; color: #020203; }"
        )
        self.btn_toggle_rule.clicked.connect(self._on_toggle_rule_clicked)
        rb_layout.addWidget(self.btn_toggle_rule)

        self.btn_delete_rule = QPushButton("REMOVE SELECTED")
        self.btn_delete_rule.setStyleSheet(
            "QPushButton { background-color: rgba(239, 68, 68, 0.12); border: 1px solid #ef4444; color: #ef4444; font-weight: 700; padding: 4px 12px; font-size: 11px; }"
            "QPushButton:hover { background-color: #ef4444; color: #ffffff; }"
        )
        self.btn_delete_rule.clicked.connect(self._on_delete_rule_clicked)
        rb_layout.addWidget(self.btn_delete_rule)

        self.btn_reset_defaults = QPushButton("RESTORE DEMO DEFAULTS")
        self.btn_reset_defaults.setStyleSheet(
            "QPushButton { background-color: rgba(227, 227, 227, 0.05); border: 1px solid rgba(242, 242, 242, 0.25); color: #cbd5e1; font-weight: 600; padding: 4px 10px; font-size: 11px; }"
            "QPushButton:hover { border-color: #ffffff; color: #ffffff; }"
        )
        self.btn_reset_defaults.clicked.connect(self._on_reset_defaults_clicked)
        rb_layout.addWidget(self.btn_reset_defaults)
        rules_layout.addWidget(rules_bar)

        self.rules_table = QTableWidget()
        self.rules_table.setColumnCount(10)
        self.rules_table.setHorizontalHeaderLabels([
            "Rule ID",
            "Channel",
            "Type",
            "Severity",
            "Threshold",
            "Hysteresis",
            "Persistence (s)",
            "Window (s)",
            "Enabled",
            "Description",
        ])
        self.rules_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.rules_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.rules_table.setAlternatingRowColors(True)
        self.rules_table.verticalHeader().setVisible(False)
        self.rules_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.rules_table.horizontalHeader().setStretchLastSection(True)
        self.rules_table.setStyleSheet(self.table.styleSheet())
        self.rules_table.itemSelectionChanged.connect(self._on_rule_row_selected)
        rules_layout.addWidget(self.rules_table, 1)

        editor_frame = QFrame()
        editor_frame.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 10px 14px;")
        ed_outer = QVBoxLayout(editor_frame)
        ed_outer.setContentsMargins(0, 0, 0, 0)
        ed_outer.setSpacing(8)

        lbl_ed = QLabel("CUSTOM RULE & LIMIT PARAMETERS (ADVISORY ONLY)")
        lbl_ed.setStyleSheet("color: #ffb829; font-size: 11px; font-weight: 700; letter-spacing: 0.5px;")
        ed_outer.addWidget(lbl_ed)

        form_row = QHBoxLayout()
        form_row.setSpacing(16)

        form_left = QFormLayout()
        form_left.setSpacing(6)
        input_style = "background-color: #060709; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.20); padding: 4px 8px; border-radius: 1px; font-size: 11px;"

        self.txt_rule_id = QLineEdit()
        self.txt_rule_id.setPlaceholderText("Auto-generated or custom Rule ID...")
        self.txt_rule_id.setStyleSheet(input_style)
        form_left.addRow("Rule ID:", self.txt_rule_id)

        self.cb_rule_channel = QComboBox()
        self.cb_rule_channel.setEditable(True)
        self.cb_rule_channel.addItems(["CH-001", "CH-002", "CH-003", "CH-004", "*"])
        self.cb_rule_channel.setStyleSheet(input_style)
        form_left.addRow("Channel:", self.cb_rule_channel)

        self.cb_rule_type = QComboBox()
        self.cb_rule_type.addItems([rt.value for rt in AlarmRuleType])
        self.cb_rule_type.setStyleSheet(input_style)
        form_left.addRow("Rule Type:", self.cb_rule_type)

        self.cb_rule_severity = QComboBox()
        self.cb_rule_severity.addItems([EventSeverity.WARNING.value, EventSeverity.CRITICAL.value, EventSeverity.INFO.value])
        self.cb_rule_severity.setStyleSheet(input_style)
        form_left.addRow("Severity:", self.cb_rule_severity)

        self.chk_rule_active = QCheckBox("Rule Enabled (Active during runs)")
        self.chk_rule_active.setChecked(True)
        self.chk_rule_active.setStyleSheet("color: #ededed; font-size: 11px;")
        form_left.addRow("State:", self.chk_rule_active)

        form_right = QFormLayout()
        form_right.setSpacing(6)

        self.spin_threshold = QDoubleSpinBox()
        self.spin_threshold.setRange(-1_000_000_000.0, 1_000_000_000.0)
        self.spin_threshold.setDecimals(4)
        self.spin_threshold.setValue(100.0)
        self.spin_threshold.setStyleSheet(input_style)
        form_right.addRow("Threshold Limit:", self.spin_threshold)

        self.spin_hysteresis = QDoubleSpinBox()
        self.spin_hysteresis.setRange(0.0, 1_000_000_000.0)
        self.spin_hysteresis.setDecimals(4)
        self.spin_hysteresis.setValue(0.0)
        self.spin_hysteresis.setStyleSheet(input_style)
        form_right.addRow("Hysteresis Deadband:", self.spin_hysteresis)

        self.spin_persistence = QDoubleSpinBox()
        self.spin_persistence.setRange(0.0, 3600.0)
        self.spin_persistence.setDecimals(3)
        self.spin_persistence.setSingleStep(0.05)
        self.spin_persistence.setValue(0.1)
        self.spin_persistence.setStyleSheet(input_style)
        form_right.addRow("Persistence (s):", self.spin_persistence)

        self.spin_window = QDoubleSpinBox()
        self.spin_window.setRange(0.01, 3600.0)
        self.spin_window.setDecimals(2)
        self.spin_window.setValue(1.0)
        self.spin_window.setStyleSheet(input_style)
        form_right.addRow("Window (s):", self.spin_window)

        self.txt_rule_desc = QLineEdit()
        self.txt_rule_desc.setPlaceholderText("Limit description or engineering note...")
        self.txt_rule_desc.setStyleSheet(input_style)
        form_right.addRow("Description:", self.txt_rule_desc)

        form_row.addLayout(form_left, 1)
        form_row.addLayout(form_right, 1)
        ed_outer.addLayout(form_row)

        save_row = QHBoxLayout()
        save_row.addStretch()
        self.btn_save_rule = QPushButton("✓ SAVE ALARM RULE +")
        self.btn_save_rule.setStyleSheet(
            "QPushButton { background-color: #ffb829; color: #020203; font-weight: 700; padding: 6px 18px; border: 1px solid #ffb829; border-radius: 1px; font-size: 11px; }"
            "QPushButton:hover { background-color: #e5a420; border-color: #ffffff; }"
        )
        self.btn_save_rule.clicked.connect(self._on_save_rule_clicked)
        save_row.addWidget(self.btn_save_rule)
        ed_outer.addLayout(save_row)

        rules_layout.addWidget(editor_frame)
        self.tabs.addTab(rules_tab, "ALARM RULES & LIMIT EDITOR")
        layout.addWidget(self.tabs, 1)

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
            "",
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
            "",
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

    # -------------------------------------------------------------------------
    # Custom Alarm Rules & Limit Editor
    # -------------------------------------------------------------------------

    def _on_rules_or_channels_changed(self) -> None:
        self.refresh_channel_selectors()
        self.refresh_rules_table()

    def refresh_channel_selectors(self) -> None:
        """Populates channel filter and rule editor channel dropdowns from live coordinator channels, rules, and events."""
        discovered: list[str] = []
        seen: set[str] = set()

        def _add_cid(cid: str | None) -> None:
            if cid and cid not in seen:
                seen.add(cid)
                discovered.append(cid)

        if self.coordinator:
            for cid in getattr(self.coordinator, "channels", {}) or {}:
                _add_cid(cid)
            if hasattr(self.coordinator, "alarm_engine"):
                for rule in self.coordinator.alarm_engine.rules.values():
                    _add_cid(rule.channel_id)
        for evt in self._events_by_id.values():
            _add_cid(evt.channel_id)

        cur_filter = self.cb_channel.currentText()
        self.cb_channel.blockSignals(True)
        self.cb_channel.clear()
        self.cb_channel.addItem("ALL")
        for cid in discovered:
            self.cb_channel.addItem(cid)
        idx = self.cb_channel.findText(cur_filter)
        self.cb_channel.setCurrentIndex(idx if idx >= 0 else 0)
        self.cb_channel.blockSignals(False)

        cur_edit_ch = self.cb_rule_channel.currentText()
        self.cb_rule_channel.blockSignals(True)
        self.cb_rule_channel.clear()
        for cid in discovered:
            self.cb_rule_channel.addItem(cid)
        self.cb_rule_channel.addItem("*")
        if cur_edit_ch:
            self.cb_rule_channel.setCurrentText(cur_edit_ch)
        self.cb_rule_channel.blockSignals(False)

    def refresh_rules_table(self) -> None:
        """Populates the rules table from the active AlarmEngine."""
        if not self.coordinator or not hasattr(self.coordinator, "alarm_engine"):
            self.rules_table.setRowCount(0)
            return

        rules = sorted(
            self.coordinator.alarm_engine.rules.values(),
            key=lambda r: ((r.channel_id or "~"), r.rule_id),
        )
        self.rules_table.setRowCount(len(rules))
        for r_idx, rule in enumerate(rules):
            values = [
                rule.rule_id,
                rule.channel_id or "*",
                rule.rule_type.value,
                rule.severity.value,
                f"{rule.threshold_value:.4g}",
                f"{rule.hysteresis_value:.4g}",
                f"{rule.persistence_seconds:.3g}",
                f"{rule.window_seconds:.2g}",
                "ENABLED" if rule.is_active else "DISABLED",
                rule.description or "",
            ]
            for c_idx, txt in enumerate(values):
                item = QTableWidgetItem(txt)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if c_idx == 8:
                    item.setForeground(Qt.GlobalColor.green if rule.is_active else Qt.GlobalColor.gray)
                elif c_idx == 3 and rule.severity == EventSeverity.CRITICAL:
                    item.setForeground(Qt.GlobalColor.red)
                self.rules_table.setItem(r_idx, c_idx, item)

    def _get_selected_rule_id(self) -> str | None:
        sel = self.rules_table.selectedItems()
        if not sel:
            return None
        row = sel[0].row()
        item = self.rules_table.item(row, 0)
        return item.text() if item else None

    def _on_rule_row_selected(self) -> None:
        rule_id = self._get_selected_rule_id()
        if not rule_id or not self.coordinator or not hasattr(self.coordinator, "alarm_engine"):
            return
        rule = self.coordinator.alarm_engine.rules.get(rule_id)
        if rule:
            self._load_rule_into_editor(rule)

    def _load_rule_into_editor(self, rule: AlarmRule) -> None:
        self.txt_rule_id.setText(rule.rule_id)
        self.cb_rule_channel.setCurrentText(rule.channel_id or "*")
        self.cb_rule_type.setCurrentText(rule.rule_type.value)
        self.cb_rule_severity.setCurrentText(rule.severity.value)
        self.spin_threshold.setValue(float(rule.threshold_value))
        self.spin_hysteresis.setValue(float(rule.hysteresis_value))
        self.spin_persistence.setValue(float(rule.persistence_seconds))
        self.spin_window.setValue(float(rule.window_seconds))
        self.chk_rule_active.setChecked(bool(rule.is_active))
        self.txt_rule_desc.setText(rule.description or "")

    def prepare_new_rule(self) -> None:
        """Clears the rule editor form for creating a fresh custom rule."""
        self.rules_table.clearSelection()
        self.txt_rule_id.clear()
        self.spin_threshold.setValue(100.0)
        self.spin_hysteresis.setValue(0.0)
        self.spin_persistence.setValue(0.1)
        self.spin_window.setValue(1.0)
        self.chk_rule_active.setChecked(True)
        self.txt_rule_desc.clear()

    def build_rule_from_editor(self) -> AlarmRule:
        """Constructs an AlarmRule from the current editor widget values."""
        raw_ch = self.cb_rule_channel.currentText().strip()
        channel_id = None if (not raw_ch or raw_ch == "*") else raw_ch
        r_type = AlarmRuleType(self.cb_rule_type.currentText())
        sev = EventSeverity(self.cb_rule_severity.currentText())

        rule_id = self.txt_rule_id.text().strip()
        if not rule_id:
            ch_tok = (channel_id or "SYS").replace(" ", "_")
            base_id = f"RULE-{ch_tok}-{r_type.value}-{sev.value}"
            rule_id = base_id
            if self.coordinator and hasattr(self.coordinator, "alarm_engine"):
                suffix = 1
                while rule_id in self.coordinator.alarm_engine.rules:
                    suffix += 1
                    rule_id = f"{base_id}-{suffix}"
            self.txt_rule_id.setText(rule_id)

        desc = self.txt_rule_desc.text().strip() or f"{channel_id or 'System'} {r_type.value} ({self.spin_threshold.value():.4g})"
        return AlarmRule(
            rule_id=rule_id,
            rule_version="1.0.0",
            channel_id=channel_id,
            rule_type=r_type,
            severity=sev,
            threshold_value=float(self.spin_threshold.value()),
            persistence_seconds=float(self.spin_persistence.value()),
            hysteresis_value=float(self.spin_hysteresis.value()),
            window_seconds=float(self.spin_window.value()),
            description=desc,
            is_active=bool(self.chk_rule_active.isChecked()),
            is_synthetic=False,
        )

    def save_rule_from_editor(self, actor: str = "Operator") -> AlarmRule:
        """Saves or updates the rule defined in the editor through TelemetryCoordinator."""
        if not self.coordinator:
            raise RuntimeError("No coordinator attached to AlarmCentreView.")
        rule = self.build_rule_from_editor()
        self.coordinator.save_alarm_rule(rule, actor=actor)
        self.refresh_channel_selectors()
        self.refresh_rules_table()
        return rule

    def delete_selected_rule(self, actor: str = "Operator") -> str | None:
        """Removes or deactivates the selected rule from coordinator & repository."""
        if not self.coordinator:
            return None
        rule_id = self._get_selected_rule_id() or self.txt_rule_id.text().strip()
        if not rule_id:
            return None
        outcome = self.coordinator.delete_alarm_rule(rule_id, actor=actor)
        self.refresh_rules_table()
        return outcome

    def toggle_selected_rule(self, actor: str = "Operator") -> AlarmRule | None:
        """Toggles is_active state on the currently selected rule."""
        if not self.coordinator:
            return None
        rule_id = self._get_selected_rule_id() or self.txt_rule_id.text().strip()
        if not rule_id:
            return None
        existing = self.coordinator.alarm_engine.rules.get(rule_id)
        if not existing:
            return None
        toggled = existing.model_copy(update={"is_active": not existing.is_active})
        self.coordinator.save_alarm_rule(toggled, actor=actor)
        self._load_rule_into_editor(toggled)
        self.refresh_rules_table()
        return toggled

    def _on_save_rule_clicked(self) -> None:
        try:
            self.save_rule_from_editor()
        except Exception as exc:
            QMessageBox.warning(self, "Invalid Alarm Rule", str(exc))

    def _on_toggle_rule_clicked(self) -> None:
        if self.toggle_selected_rule() is None:
            QMessageBox.information(self, "No Selection", "Select an alarm rule row first.")

    def _on_delete_rule_clicked(self) -> None:
        outcome = self.delete_selected_rule()
        if outcome is None:
            QMessageBox.information(self, "No Selection", "Select an alarm rule row to remove.")
        elif outcome == "deactivated":
            QMessageBox.information(
                self,
                "Rule Deactivated",
                "This rule is referenced by historical alarm events, so it was disabled to preserve audit traceability.",
            )

    def _on_reset_defaults_clicked(self) -> None:
        if self.coordinator:
            self.coordinator.reset_default_alarm_rules()
            self.refresh_channel_selectors()
            self.refresh_rules_table()
