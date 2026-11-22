"""Main Application Window for ASTRA-TEST Desktop Application."""

import logging
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from astra_test.ui.components.button_effects import install_button_click_effect
from astra_test.ui.telemetry_coordinator import TelemetryCoordinator
from astra_test.ui.views import (
    AcquisitionSetupView,
    AdminAuditView,
    AlarmCentreView,
    HomeDashboardView,
    MaterialRegistryView,
    MLAdvisoryView,
    ReportsView,
    RunAnalysisView,
    RunComparisonView,
    SensorRegistryView,
    TestRunsView,
)

logger = logging.getLogger("astra_test.ui")


DARK_STYLESHEET = """
QMainWindow {
    background-color: #0b0e14;
}

QWidget {
    color: #f1f5f9;
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
    font-size: 13px;
}

#safetyBanner {
    background-color: #0f141f;
    border-bottom: 2px solid #2563eb;
    padding: 6px 16px;
}

#safetyBannerText {
    color: #38bdf8;
    font-weight: 700;
    font-size: 11px;
    letter-spacing: 0.8px;
}

#sidebar {
    background-color: #10151f;
    border-right: 1px solid #1c2433;
    min-width: 240px;
    max-width: 240px;
}

#appLogoTitle {
    color: #f8fafc;
    font-size: 18px;
    font-weight: 800;
    letter-spacing: 1.5px;
    padding: 18px 16px 4px 16px;
}

#appLogoSubtitle {
    color: #64748b;
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.5px;
    padding: 0px 16px 18px 16px;
    border-bottom: 1px solid #1c2433;
}

QPushButton {
    background-color: #18202e;
    color: #f8fafc;
    border: 1px solid #2b374c;
    border-radius: 5px;
    padding: 6px 14px;
    font-weight: 600;
    font-size: 12px;
}

QPushButton:hover {
    background-color: #222c40;
    border-color: #38bdf8;
    color: #ffffff;
}

QPushButton:pressed {
    background-color: #1d4ed8;
    border-color: #1d4ed8;
    color: #ffffff;
    padding-top: 8px;
    padding-left: 16px;
}

QPushButton:disabled {
    background-color: #0f141f;
    border-color: #1c2433;
    color: #475569;
}

QPushButton.navButton {
    background-color: transparent;
    color: #94a3b8;
    border: none;
    border-left: 3px solid transparent;
    padding: 12px 18px;
    text-align: left;
    font-size: 13px;
    font-weight: 500;
    border-radius: 0px;
}

QPushButton.navButton:hover {
    background-color: #161c28;
    color: #f8fafc;
    border-left: 3px solid #64748b;
}

QPushButton.navButton:pressed {
    background-color: #0b0e14;
    color: #38bdf8;
    padding-left: 21px;
}

QPushButton.navButton:checked {
    background-color: #182232;
    color: #38bdf8;
    border-left: 3px solid #38bdf8;
    font-weight: 700;
}

QScrollBar:vertical {
    border: none;
    background: #0b0e14;
    width: 7px;
    margin: 0px;
}

QScrollBar::handle:vertical {
    background: #2b374c;
    min-height: 20px;
    border-radius: 3px;
}

QScrollBar::handle:vertical:hover {
    background: #38bdf8;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QComboBox {
    background-color: #0f141f;
    border: 1px solid #263246;
    border-radius: 5px;
    color: #f8fafc;
    padding: 5px 10px;
    font-size: 12px;
}

QComboBox:hover {
    border-color: #38bdf8;
}

QComboBox:focus {
    border-color: #2563eb;
}

QComboBox::drop-down {
    border: none;
    width: 20px;
}

QLineEdit, QSpinBox, QDoubleSpinBox {
    background-color: #0f141f;
    border: 1px solid #263246;
    border-radius: 5px;
    color: #f8fafc;
    padding: 5px 8px;
    font-size: 12px;
}

QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #38bdf8;
    background-color: #141b29;
}

#placeholderCard {
    background-color: #151c28;
    border: 1px solid #222c3d;
    border-radius: 8px;
    min-width: 500px;
    max-width: 700px;
}

#placeholderTitle {
    color: #f8fafc;
    font-size: 20px;
    font-weight: 700;
}

#placeholderDesc {
    color: #94a3b8;
    font-size: 14px;
    line-height: 1.4;
}

#stageBadge {
    background-color: #0b0e14;
    border: 1px solid #2563eb;
    border-radius: 4px;
    color: #38bdf8;
    padding: 6px 12px;
    font-weight: 600;
    font-size: 12px;
}

#reqsLabel {
    color: #64748b;
    font-size: 12px;
}

#statusNote {
    color: #10b981;
    font-style: italic;
    font-size: 12px;
    border-top: 1px solid #2b374c;
    padding-top: 10px;
}

QStatusBar {
    background-color: #090c12;
    border-top: 1px solid #1c2433;
    color: #64748b;
    font-size: 11px;
}

QLabel.statusItem {
    padding: 2px 10px;
    color: #94a3b8;
    font-size: 11px;
}

QLabel.statusItemHighlight {
    padding: 2px 10px;
    color: #38bdf8;
    font-weight: 600;
    font-size: 11px;
}
"""


class MainWindow(QMainWindow):
    """
    Main application shell for ASTRA-TEST Desktop DAQ Prototype.
    """

    def __init__(self, coordinator: TelemetryCoordinator | None = None) -> None:
        super().__init__()
        self.setWindowTitle("ASTRA-TEST — DAQ Telemetry & Advisory Monitoring Prototype (SYNTHETIC)")
        self.resize(1340, 860)
        self.setMinimumSize(1024, 700)

        self.coordinator = coordinator or TelemetryCoordinator(parent=self)

        self.setStyleSheet(DARK_STYLESHEET)
        self._build_ui()
        install_button_click_effect(self)
        self._connect_coordinator_signals()
        logger.info("MainWindow initialized successfully.")

    def _build_ui(self) -> None:
        central_widget = QWidget(self)
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # 1. Top Safety Separation Banner
        safety_banner = QFrame()
        safety_banner.setObjectName("safetyBanner")
        banner_layout = QHBoxLayout(safety_banner)
        banner_layout.setContentsMargins(16, 6, 16, 6)

        banner_text = QLabel(
            "INDEPENDENT PROTOTYPE • SYNTHETIC DATA FIRST • ADVISORY MONITORING ONLY • NO ENGINE CONTROL / SHUTDOWN AUTHORITY"
        )
        banner_text.setObjectName("safetyBannerText")
        banner_layout.addWidget(banner_text)
        main_layout.addWidget(safety_banner)

        # 2. Main Work Area (Sidebar + Stacked Views)
        work_area = QWidget()
        work_layout = QHBoxLayout(work_area)
        work_layout.setContentsMargins(0, 0, 0, 0)
        work_layout.setSpacing(0)

        # 2A. Sidebar
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        sidebar_layout.setSpacing(0)

        app_title = QLabel("ASTRA-TEST")
        app_title.setObjectName("appLogoTitle")
        sidebar_layout.addWidget(app_title)

        app_subtitle = QLabel("DAQ TELEMETRY SUITE v0.1.0")
        app_subtitle.setObjectName("appLogoSubtitle")
        sidebar_layout.addWidget(app_subtitle)

        # Navigation Buttons Group
        self.nav_button_group = QButtonGroup(self)
        self.nav_button_group.setExclusive(True)

        self.views_stack = QStackedWidget()

        # Instantiate 11 formal views in the navigation stack
        self.view_home = HomeDashboardView(self)
        self.view_operations = self.view_home.view_operations
        self.view_live_monitoring = self.view_home.view_live_monitoring
        self.view_acq_setup = AcquisitionSetupView(self)
        self.view_test_runs = TestRunsView(repository=self.coordinator.repository, coordinator=self.coordinator, parent=self)
        self.view_sensor_registry = SensorRegistryView(repository=self.coordinator.repository, parent=self)
        self.view_materials = MaterialRegistryView(self)
        self.view_run_analysis = RunAnalysisView(self)
        self.view_run_comparison = RunComparisonView(self)
        self.view_ml_advisory = MLAdvisoryView(self)
        self.view_alarm_centre = AlarmCentreView(self)
        self.view_reports = ReportsView(self)
        self.view_admin = AdminAuditView(repository=self.coordinator.repository, coordinator=self.coordinator, parent=self)

        nav_items = [
            ("01. 🚀 Operations Dashboard", self.view_home),
            ("02. ⚡ Sources & Acquisition", self.view_acq_setup),
            ("03. 🚨 Event & Diagnostics", self.view_alarm_centre),
            ("04. 📄 Report Builder & Export", self.view_reports),
            ("05. 🔬 Signal Analysis Workspace", self.view_run_analysis),
            ("06. ⚖️ Run Comparison", self.view_run_comparison),
            ("07. 📋 Run Manager & History", self.view_test_runs),
            ("08. 🔌 Channel & Sensor Registry", self.view_sensor_registry),
            ("09. 🧱 Material & Thermal Registry", self.view_materials),
            ("10. 🤖 ML Advisory & Diagnostics", self.view_ml_advisory),
            ("11. ⚙️ Settings & System Audit", self.view_admin),
        ]

        for index, (label_text, view_widget) in enumerate(nav_items):
            btn = QPushButton(label_text)
            btn.setObjectName(f"navBtn_{index}")
            btn.setProperty("class", "navButton")
            btn.setCheckable(True)
            self.nav_button_group.addButton(btn, index)
            sidebar_layout.addWidget(btn)
            self.views_stack.addWidget(view_widget)

        sidebar_layout.addStretch(1)

        footer_label = QLabel("SYNTHETIC DATA MODE")
        footer_label.setStyleSheet("color: #475569; font-size: 10px; font-weight: 700; padding: 16px;")
        sidebar_layout.addWidget(footer_label)

        work_layout.addWidget(sidebar)
        work_layout.addWidget(self.views_stack, 1)
        main_layout.addWidget(work_area, 1)

        # 3. Connect Navigation Signal
        self.nav_button_group.idClicked.connect(self._on_navigation_clicked)

        first_btn = self.nav_button_group.button(0)
        if first_btn:
            first_btn.setChecked(True)
        self.views_stack.setCurrentIndex(0)

        # 4. Status Bar
        self._setup_status_bar()

    def _setup_status_bar(self) -> None:
        status_bar = QStatusBar(self)
        self.setStatusBar(status_bar)

        self.lbl_run_state = QLabel("RUN: IDLE")
        self.lbl_run_state.setProperty("class", "statusItemHighlight")
        status_bar.addWidget(self.lbl_run_state)

        self.lbl_acq_status = QLabel("SOURCE: CONNECTED")
        self.lbl_acq_status.setProperty("class", "statusItem")
        status_bar.addWidget(self.lbl_acq_status)

        self.lbl_quality = QLabel("QUALITY: 100% NOMINAL")
        self.lbl_quality.setProperty("class", "statusItem")
        status_bar.addWidget(self.lbl_quality)

        self.lbl_alarms = QLabel("ADVISORY ALARMS: 0 ACTIVE")
        self.lbl_alarms.setProperty("class", "statusItem")
        status_bar.addWidget(self.lbl_alarms)

        status_bar.addPermanentWidget(QLabel("LOCAL SQLITE WAL | $0 FOSS STACK"))
        status_bar.addPermanentWidget(QLabel("v0.1.0"))

    def _connect_coordinator_signals(self) -> None:
        """Connects the telemetry coordinator signals to views and status bar."""
        # 1. Telemetry samples to pyqtgraph curves (with raw volts support)
        self.coordinator.sample_received[str, float, float, float].connect(self.view_live_monitoring.add_sample)
        self.view_home.set_coordinator(self.coordinator)
        self.coordinator.record_received.connect(self.view_home.view_workspace.handle_measurement)

        # 2. Telemetry card updates to Operations Overview
        self.coordinator.telemetry_summary_updated.connect(self.view_operations.update_channel_data)

        # 3. Counter and quality updates
        self.coordinator.counters_updated.connect(self._on_counters_updated)

        # 4. Run State changes
        self.coordinator.run_state_changed.connect(self._on_run_state_changed)

        # 5. Stale channels watchdog
        self.coordinator.channels_stale.connect(self.view_operations.mark_channels_stale)
        self.coordinator.channels_stale.connect(self.view_live_monitoring.mark_channels_stale)

        # 6. Operations View Run Controls
        self.view_operations.run_control.start_requested.connect(self._on_start_run_requested)
        self.view_operations.run_control.pause_requested.connect(self.coordinator.pause_run)
        self.view_operations.run_control.resume_requested.connect(self.coordinator.resume_run)
        self.view_operations.run_control.stop_requested.connect(self.coordinator.stop_run)
        self.view_operations.navigate_to_reports_requested.connect(lambda: self.navigate_to_view(self.view_reports))
        self.view_operations.navigate_to_analysis_requested.connect(lambda: self.navigate_to_view(self.view_run_analysis))
        if hasattr(self.view_operations, "navigate_to_sources_requested"):
            self.view_operations.navigate_to_sources_requested.connect(lambda: self.navigate_to_view(self.view_acq_setup))
        if hasattr(self.view_operations, "navigate_to_alarms_requested"):
            self.view_operations.navigate_to_alarms_requested.connect(lambda: self.navigate_to_view(self.view_alarm_centre))
        if hasattr(self.view_operations, "quick_preset_requested"):
            self.view_operations.quick_preset_requested.connect(self._on_operations_quick_preset)

        # 7. Test Runs View creation signal
        self.view_test_runs.create_run_requested.connect(self._on_create_run_custom)

        # 8. Alarm Centre View binding and status bar updates
        self.view_alarm_centre.set_coordinator(self.coordinator)
        self.coordinator.alarm_summary_updated.connect(self._on_alarm_summary_updated)

        # 9. Run Analysis View binding
        self.view_run_analysis.set_coordinator(self.coordinator)

        # 10. Run Comparison View binding (UI-07)
        self.view_run_comparison.set_coordinator(self.coordinator)

        # 11. ML Advisory View binding (UI-08)
        self.view_ml_advisory.set_coordinator(self.coordinator)

        # 12. Reports & Export View binding (Stage 8 / UI-10)
        self.view_reports.set_coordinator(self.coordinator)

        # 13. Acquisition Setup View binding (UI-02)
        self.view_acq_setup.set_coordinator(self.coordinator)

    def navigate_to_view(self, target_widget: QWidget) -> None:
        """Navigates to the specified target view widget safely."""
        for idx in range(self.views_stack.count()):
            w = self.views_stack.widget(idx)
            if w == target_widget:
                btn = self.nav_button_group.button(idx)
                if btn:
                    btn.setChecked(True)
                self._on_navigation_clicked(idx)
                return

    def _on_navigation_clicked(self, view_id: int) -> None:
        if 0 <= view_id < self.views_stack.count():
            self.views_stack.setCurrentIndex(view_id)
            target = self.views_stack.widget(view_id)
            if target == self.view_acq_setup:
                self.view_acq_setup.refresh_runs_list()
            elif target == self.view_test_runs:
                self.view_test_runs.refresh_runs_table()
            elif target == self.view_sensor_registry:
                self.view_sensor_registry.refresh_sensors_table()
            elif target == self.view_run_analysis:
                self.view_run_analysis.refresh_runs_list()
            elif target == self.view_run_comparison:
                self.view_run_comparison.refresh_runs()
            elif target == self.view_ml_advisory:
                self.view_ml_advisory.refresh_runs()
            elif target == self.view_alarm_centre:
                self.view_alarm_centre.refresh_runs_list()
            elif target == self.view_reports:
                self.view_reports.refresh_runs_list()
                self.view_reports.refresh_history_table()
            elif target == self.view_admin and hasattr(self.view_admin, "refresh_audit_table"):
                self.view_admin.refresh_audit_table()

    def _on_operations_quick_preset(self, preset_key: str) -> None:
        """Handles 1-click test dataset presets directly from the Operations Dashboard."""
        if preset_key == "7PHASE":
            self.view_acq_setup._load_7phase_preset()
            self.view_operations.lbl_active_preset.setText("● Active: 7-Phase Multi-Regime Hotfire (21.0s, 7 Regimes)")
            self.view_operations.lbl_active_preset.setStyleSheet("color: #a855f7; font-weight: 700; font-size: 11px;")
        elif preset_key == "NOMINAL":
            self.view_acq_setup._load_hotfire_preset()
            self.view_operations.lbl_active_preset.setText("● Active: Nominal Hot-Fire (5.0s, 50 Hz)")
            self.view_operations.lbl_active_preset.setStyleSheet("color: #10b981; font-weight: 700; font-size: 11px;")
        elif preset_key == "ALARM":
            self.view_acq_setup._load_alarm_preset()
            self.view_operations.lbl_active_preset.setText("● Active: Alarm Stress Test (10.0s, Limits Exceeded)")
            self.view_operations.lbl_active_preset.setStyleSheet("color: #f59e0b; font-weight: 700; font-size: 11px;")
        elif preset_key == "SIM":
            self.view_acq_setup._reset_to_simulator()
            self.view_operations.lbl_active_preset.setText("● Active: Continuous Physics Simulator")
            self.view_operations.lbl_active_preset.setStyleSheet("color: #38bdf8; font-weight: 700; font-size: 11px;")

    def _on_start_run_requested(self, run_name: str = "Live Operations Run", operator: str = "Pratik Jawale") -> None:
        try:
            self.coordinator.start_new_run(run_name, operator)
        except Exception as exc:
            logger.error("Failed to start run: %s", exc)
            QMessageBox.critical(self, "Run Start Blocked", f"Could not start run:\n\n{exc}")

    def _on_create_run_custom(self, name: str, operator: str, seed: int) -> None:
        try:
            self.coordinator.simulator.seed = seed
            self.coordinator.start_new_run(name, operator)
            # Switch to Operations Overview
            self.nav_button_group.button(0).setChecked(True)
            self.views_stack.setCurrentIndex(0)
        except Exception as exc:
            logger.error("Failed to start custom run: %s", exc)
            QMessageBox.critical(self, "Run Start Blocked", f"Could not start run:\n\n{exc}")

    def _on_run_state_changed(self, state_str: str) -> None:
        self.lbl_run_state.setText(f"RUN: {state_str}")
        self.view_operations.update_run_state(state_str)
        self.view_test_runs.refresh_runs_table()
        self.view_reports.refresh_runs_list()
        if state_str == "RUNNING":
            self.lbl_acq_status.setText("SOURCE: STREAMING (50 Hz)")
        elif state_str == "COMPLETED":
            self.lbl_acq_status.setText("SOURCE: CONNECTED (IDLE)")

    def _on_counters_updated(self, total_samples: int, total_defects: int) -> None:
        self.view_operations.update_counters(total_samples, total_defects)
        if total_samples > 0:
            pct = 100.0 * (1.0 - (total_defects / total_samples))
            self.lbl_quality.setText(f"QUALITY: {pct:.1f}% NOMINAL")

    def _on_alarm_summary_updated(self, summary: dict) -> None:
        """Updates the status bar advisory alarms badge."""
        active = summary.get("active_count", 0)
        crit = summary.get("critical_count", 0)
        warn = summary.get("warning_count", 0)
        if active == 0:
            self.lbl_alarms.setText("ADVISORY ALARMS: 0 ACTIVE (NOMINAL)")
            self.lbl_alarms.setStyleSheet("color: #10b981; font-weight: 600; padding: 2px 10px;")
        else:
            text = f"ADVISORY ALARMS: {active} ACTIVE ({crit} CRIT, {warn} WARN)"
            color = "#ef4444" if crit > 0 else "#f59e0b"
            self.lbl_alarms.setText(text)
            self.lbl_alarms.setStyleSheet(f"color: {color}; font-weight: 700; padding: 2px 10px;")

    def closeEvent(self, event) -> None:
        """Gracefully halts background streaming and cleans up on close."""
        stop_ok = self.coordinator.stop_run()
        close_ok = self.coordinator.close()
        if stop_ok and close_ok:
            event.accept()
        else:
            logger.warning("Application close rejected: background persistence worker is still active.")
            self.lbl_acq_status.setText("SHUTDOWN BLOCKED: Storage worker active")
            event.ignore()
