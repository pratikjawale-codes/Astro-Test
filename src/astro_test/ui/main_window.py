"""Main Application Window for ASTRO-TEST Desktop Application."""

import logging
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap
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

from astro_test.config.paths import resolve_resource_path
from astro_test.ui.components.button_effects import install_button_click_effect
from astro_test.ui.multi_monitor_manager import MultiMonitorManager
from astro_test.ui.telemetry_coordinator import TelemetryCoordinator
from astro_test.ui.widgets.event_timeline import EventTimelineWidget
from astro_test.ui.widgets.readiness_inspector import ReadinessInspectorWidget
from astro_test.ui.views import (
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

logger = logging.getLogger("astro_test.ui")


DARK_STYLESHEET = """
QMainWindow {
    background-color: #020203;
    color: #ededed;
}

QWidget {
    color: #ededed;
    font-family: 'Switzer', 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
    font-size: 12px;
}

#safetyBanner {
    background-color: #060709;
    border-bottom: 1px solid rgba(242, 242, 242, 0.18);
    padding: 6px 16px;
}

#safetyBannerText {
    color: #ededed;
    font-family: 'Geist Mono', 'Consolas', monospace;
    font-weight: 600;
    font-size: 11px;
    letter-spacing: 0.8px;
}

#sidebar {
    background-color: #060709;
    border-right: 1px solid rgba(242, 242, 242, 0.18);
    min-width: 250px;
    max-width: 250px;
}

#appLogoContainer {
    border-bottom: 1px solid rgba(242, 242, 242, 0.15);
    background-color: transparent;
}

#appLogoTitle {
    color: #ffffff;
    font-size: 17px;
    font-weight: 800;
    letter-spacing: 2px;
}

#appLogoSubtitle {
    color: #ffb829;
    font-family: 'Geist Mono', 'Consolas', monospace;
    font-size: 9.5px;
    font-weight: 600;
    letter-spacing: 0.6px;
}

QPushButton {
    background-color: rgba(227, 227, 227, 0.05);
    color: #ffffff;
    border: 1px solid rgba(242, 242, 242, 0.35);
    border-radius: 1px;
    padding: 6px 14px;
    font-weight: 600;
    font-size: 11.5px;
    text-transform: uppercase;
    letter-spacing: 0.4px;
}

QPushButton:hover {
    background-color: rgba(255, 255, 255, 0.12);
    border-color: #ffffff;
    color: #ffffff;
}

QPushButton:pressed {
    background-color: rgba(255, 184, 41, 0.15);
    border-color: #ffb829;
    color: #ffb829;
    padding-top: 7px;
    padding-left: 15px;
}

QPushButton:disabled {
    background-color: rgba(255, 255, 255, 0.02);
    border-color: rgba(242, 242, 242, 0.10);
    color: #5e5e5e;
}

QPushButton.navButton {
    background-color: transparent;
    color: #898989;
    border: none;
    border-left: 2px solid transparent;
    padding: 11px 18px;
    text-align: left;
    font-size: 11.5px;
    font-weight: 500;
    text-transform: uppercase;
    letter-spacing: 0.6px;
    border-radius: 0px;
}

QPushButton.navButton:hover {
    background-color: rgba(255, 255, 255, 0.06);
    color: #ffffff;
    border-left: 2px solid rgba(242, 242, 242, 0.40);
}

QPushButton.navButton:pressed {
    background-color: #020203;
    color: #ffb829;
    padding-left: 20px;
}

QPushButton.navButton:checked {
    background-color: #111111;
    color: #ffb829;
    border-left: 2px solid #ffb829;
    font-weight: 700;
}

QScrollBar:vertical {
    border: none;
    background: #020203;
    width: 6px;
    margin: 0px;
}

QScrollBar::handle:vertical {
    background: #373737;
    min-height: 20px;
    border-radius: 1px;
}

QScrollBar::handle:vertical:hover {
    background: #ffb829;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QComboBox {
    background-color: #0d0d0d;
    border: 1px solid rgba(242, 242, 242, 0.25);
    border-radius: 1px;
    color: #ffffff;
    padding: 5px 10px;
    font-size: 11.5px;
}

QComboBox:hover {
    border-color: #ffb829;
}

QComboBox:focus {
    border-color: #ffb829;
}

QComboBox::drop-down {
    border: none;
    width: 20px;
}

QComboBox QAbstractItemView {
    background-color: #0d0d0d;
    border: 1px solid rgba(242, 242, 242, 0.25);
    selection-background-color: #1f1f1f;
    selection-color: #ffb829;
    color: #ededed;
}

QLineEdit, QSpinBox, QDoubleSpinBox {
    background-color: #0d0d0d;
    border: 1px solid rgba(242, 242, 242, 0.25);
    border-radius: 1px;
    color: #ffffff;
    padding: 5px 8px;
    font-family: 'Geist Mono', 'Consolas', monospace;
    font-size: 12px;
}

QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #ffb829;
    background-color: #141414;
}

#placeholderCard {
    background-color: #111111;
    border: 1px solid rgba(242, 242, 242, 0.18);
    border-radius: 1px;
    min-width: 500px;
    max-width: 700px;
}

#placeholderTitle {
    color: #ffffff;
    font-size: 19px;
    font-weight: 700;
    letter-spacing: -0.3px;
}

#placeholderDesc {
    color: #898989;
    font-size: 13px;
    line-height: 1.4;
}

#stageBadge {
    background-color: #141414;
    border: 1px solid #ffb829;
    border-radius: 1px;
    color: #ffb829;
    padding: 6px 12px;
    font-family: 'Geist Mono', 'Consolas', monospace;
    font-weight: 600;
    font-size: 11px;
    letter-spacing: 0.5px;
}

#reqsLabel {
    color: #898989;
    font-size: 11.5px;
}

#statusNote {
    color: #10b981;
    font-style: italic;
    font-size: 11.5px;
    border-top: 1px solid rgba(242, 242, 242, 0.15);
    padding-top: 10px;
}

QStatusBar {
    background-color: #040405;
    border-top: 1px solid rgba(242, 242, 242, 0.15);
    color: #898989;
    font-family: 'Geist Mono', 'Consolas', monospace;
    font-size: 10.5px;
}

QLabel.statusItem {
    padding: 2px 10px;
    color: #898989;
    font-family: 'Geist Mono', 'Consolas', monospace;
    font-size: 10.5px;
}

QLabel.statusItemHighlight {
    padding: 2px 10px;
    color: #ffb829;
    font-family: 'Geist Mono', 'Consolas', monospace;
    font-weight: 600;
    font-size: 10.5px;
}
"""


class MainWindow(QMainWindow):
    """
    Main application shell for ASTRO-TEST Desktop DAQ Prototype.
    """

    def __init__(self, coordinator: TelemetryCoordinator | None = None) -> None:
        super().__init__()
        self.setWindowTitle("ASTRO-TEST — DAQ Telemetry & Advisory Monitoring Prototype (SYNTHETIC)")
        self.resize(1340, 860)
        self.setMinimumSize(1024, 700)

        self.coordinator = coordinator or TelemetryCoordinator(parent=self)

        self.setStyleSheet(DARK_STYLESHEET)
        icon_path = resolve_resource_path("assets/astro_test_icon.ico")
        if not icon_path.exists():
            icon_path = resolve_resource_path("assets/astro_test_icon.png")
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))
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
            "[ + ] ASTRO-TEST // EVEREST FFSC PROPULSION TELEMETRY — PASSIVE ADVISORY MONITOR [ + ]"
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

        # Graphical Logo Header Container
        logo_container = QFrame()
        logo_container.setObjectName("appLogoContainer")
        logo_layout = QHBoxLayout(logo_container)
        logo_layout.setContentsMargins(14, 14, 14, 14)
        logo_layout.setSpacing(10)

        # Graphic Icon Badge
        logo_icon_path = resolve_resource_path("assets/astro_test_icon.png")
        if logo_icon_path.exists():
            lbl_icon = QLabel()
            pix = QPixmap(str(logo_icon_path)).scaled(
                34, 34, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            lbl_icon.setPixmap(pix)
            logo_layout.addWidget(lbl_icon)

        title_vbox = QVBoxLayout()
        title_vbox.setSpacing(1)
        title_vbox.setContentsMargins(0, 0, 0, 0)
        app_title = QLabel("ASTRO-TEST")
        app_title.setObjectName("appLogoTitle")
        title_vbox.addWidget(app_title)

        app_subtitle = QLabel("PROPULSION TELEMETRY")
        app_subtitle.setObjectName("appLogoSubtitle")
        title_vbox.addWidget(app_subtitle)

        logo_layout.addLayout(title_vbox)
        sidebar_layout.addWidget(logo_container)

        # Navigation Buttons Group
        self.nav_button_group = QButtonGroup(self)
        self.nav_button_group.setExclusive(True)

        self.views_stack = QStackedWidget()

        # Multi-Monitor Docking Setup (Phase 7.1)
        self.multi_monitor = MultiMonitorManager(self)

        self.dock_readiness_widget = ReadinessInspectorWidget(coordinator=self.coordinator)
        self.dock_readiness = self.multi_monitor.register_dockable_widget(
            dock_id="readiness",
            title="Pre-Fire Readiness & Terminal Countdown",
            widget=self.dock_readiness_widget,
            default_area=Qt.DockWidgetArea.RightDockWidgetArea,
        )
        self.dock_readiness.hide()

        self.dock_alarms_widget = EventTimelineWidget(coordinator=self.coordinator)
        self.dock_alarms = self.multi_monitor.register_dockable_widget(
            dock_id="alarms",
            title="Alarm Annunciator & Redlines",
            widget=self.dock_alarms_widget,
            default_area=Qt.DockWidgetArea.BottomDockWidgetArea,
        )
        self.dock_alarms.hide()

        # Instantiate 11 formal views in the navigation stack
        self.view_home = HomeDashboardView(self)
        self.view_operations = self.view_home.view_operations
        self.view_operations.set_repository(self.coordinator.repository)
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
            ("01. LIVE MISSION VIEW +", self.view_home),
            ("02. DATA SOURCES & REPLAY +", self.view_acq_setup),
            ("03. ALARMS & EVENTS +", self.view_alarm_centre),
            ("04. REPORTS & EXPORT +", self.view_reports),
            ("05. SIGNAL ANALYSIS +", self.view_run_analysis),
            ("06. RUN COMPARISON +", self.view_run_comparison),
            ("07. RUN HISTORY +", self.view_test_runs),
            ("08. SENSOR REGISTRY +", self.view_sensor_registry),
            ("09. MATERIALS & THERMAL +", self.view_materials),
            ("10. LIVE ML ANOMALY +", self.view_ml_advisory),
            ("11. SYSTEM & AUDIT +", self.view_admin),
        ]

        self.engineering_nav_container = QWidget()
        eng_nav_layout = QVBoxLayout(self.engineering_nav_container)
        eng_nav_layout.setContentsMargins(0, 0, 0, 0)
        eng_nav_layout.setSpacing(0)
        self.engineering_nav_container.setVisible(False)

        self.btn_toggle_engineering = QPushButton("⚙ ENGINEERING & SYSTEM ▸")
        self.btn_toggle_engineering.setProperty("class", "navButton")
        self.btn_toggle_engineering.setCheckable(True)
        self.btn_toggle_engineering.setToolTip("Expand secondary Engineering, Registry, ML, and System Audit views")

        def _toggle_eng_nav(checked: bool) -> None:
            self.engineering_nav_container.setVisible(checked)
            self.btn_toggle_engineering.setText("⚙ ENGINEERING & SYSTEM ▾" if checked else "⚙ ENGINEERING & SYSTEM ▸")

        self.btn_toggle_engineering.toggled.connect(_toggle_eng_nav)

        for index, (label_text, view_widget) in enumerate(nav_items):
            btn = QPushButton(label_text)
            btn.setObjectName(f"navBtn_{index}")
            btn.setProperty("class", "navButton")
            btn.setCheckable(True)
            self.nav_button_group.addButton(btn, index)
            if index < 5:
                sidebar_layout.addWidget(btn)
            else:
                if index == 5:
                    sidebar_layout.addWidget(self.btn_toggle_engineering)
                    sidebar_layout.addWidget(self.engineering_nav_container)
                eng_nav_layout.addWidget(btn)
            self.views_stack.addWidget(view_widget)

        sidebar_layout.addStretch(1)

        # Quick Tools: Unit Converter Button
        btn_quick_converter = QPushButton("🔄 UNIT CONVERTER +")
        btn_quick_converter.setToolTip("Open interactive multi-quantity Engineering Unit Converter")
        btn_quick_converter.setStyleSheet("""
            QPushButton {
                background-color: rgba(255, 184, 41, 0.08);
                color: #ffb829;
                border: 1px solid rgba(255, 184, 41, 0.40);
                border-radius: 1px;
                padding: 8px 12px;
                font-family: 'Geist Mono', 'Consolas', monospace;
                font-size: 10.5px;
                font-weight: 700;
                margin: 4px 12px;
                text-align: center;
            }
            QPushButton:hover {
                background-color: #ffb829;
                color: #000000;
            }
        """)
        btn_quick_converter.clicked.connect(self._open_unit_converter_dialog)
        sidebar_layout.addWidget(btn_quick_converter)

        # Quick Tools: Universal Telemetry Ingestion Wizard Button
        btn_quick_wizard = QPushButton("⚡ INGESTION WIZARD +")
        btn_quick_wizard.setToolTip("Open Universal Ingestion Wizard for automated delimiter detection, preamble stripping, and channel mapping")
        btn_quick_wizard.setStyleSheet("""
            QPushButton {
                background-color: rgba(0, 192, 240, 0.08);
                color: #00c0f0;
                border: 1px solid rgba(0, 192, 240, 0.40);
                border-radius: 1px;
                padding: 8px 12px;
                font-family: 'Geist Mono', 'Consolas', monospace;
                font-size: 10.5px;
                font-weight: 700;
                margin: 2px 12px 6px 12px;
                text-align: center;
            }
            QPushButton:hover {
                background-color: #00c0f0;
                color: #000000;
            }
        """)
        btn_quick_wizard.clicked.connect(self._open_ingestion_wizard_dialog)
        sidebar_layout.addWidget(btn_quick_wizard)

        # Quick Tools: In-Situ Metrology & Recalibration Assistant Button
        btn_quick_recal = QPushButton("⚖️ RECALIBRATION +")
        btn_quick_recal.setToolTip("Open In-Situ Sensor Recalibration Assistant for zero-taring, polynomial curves, and audit logs (informed by ISO/IEC 17025 and GUM practices)")
        btn_quick_recal.setStyleSheet("""
            QPushButton {
                background-color: rgba(16, 185, 129, 0.08);
                color: #10b981;
                border: 1px solid rgba(16, 185, 129, 0.40);
                border-radius: 1px;
                padding: 8px 12px;
                font-family: 'Geist Mono', 'Consolas', monospace;
                font-size: 10.5px;
                font-weight: 700;
                margin: 2px 12px 6px 12px;
                text-align: center;
            }
            QPushButton:hover {
                background-color: #10b981;
                color: #000000;
            }
        """)
        btn_quick_recal.clicked.connect(self._open_sensor_recalibration_dialog)
        sidebar_layout.addWidget(btn_quick_recal)

        footer_label = QLabel("ASTRO-TEST // MISSION ARCHITECTURE")
        footer_label.setStyleSheet("color: #5e5e5e; font-family: 'Geist Mono', 'Consolas', monospace; font-size: 9.5px; font-weight: 600; padding: 16px; letter-spacing: 0.8px;")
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

        self.lbl_alarms = QLabel("ADVISORY ALARMS: 0 ACTIVE (NOMINAL)")
        self.lbl_alarms.setProperty("class", "statusItem")
        status_bar.addWidget(self.lbl_alarms)

        status_bar.addPermanentWidget(QLabel("LOCAL SQLITE WAL | $0 FOSS STACK"))
        status_bar.addPermanentWidget(QLabel("v0.1.0"))

    def _connect_coordinator_signals(self) -> None:
        """Connects the telemetry coordinator signals to views and status bar."""
        # 1. Telemetry samples to pyqtgraph curves (high-throughput coalesced batch) - Thread-Safe QueuedConnection
        self.coordinator.samples_batch_received.connect(
            self.view_live_monitoring.add_samples_batch, Qt.ConnectionType.QueuedConnection
        )
        self.view_home.set_coordinator(self.coordinator)
        self.coordinator.records_batch_received.connect(
            self.view_home.view_workspace.handle_measurements_batch, Qt.ConnectionType.QueuedConnection
        )

        # 2. Telemetry card updates to Operations Overview
        self.coordinator.telemetry_summary_updated.connect(
            self.view_operations.update_channel_data, Qt.ConnectionType.QueuedConnection
        )

        # 3. Counter and quality updates
        self.coordinator.counters_updated.connect(
            self._on_counters_updated, Qt.ConnectionType.QueuedConnection
        )

        # 4. Run State & Source changes
        self.coordinator.run_state_changed.connect(
            self._on_run_state_changed, Qt.ConnectionType.QueuedConnection
        )
        self.coordinator.source_changed.connect(
            self.view_live_monitoring.reset_for_new_source, Qt.ConnectionType.QueuedConnection
        )
        self.coordinator.source_changed.connect(
            self.view_operations.reset_peaks, Qt.ConnectionType.QueuedConnection
        )
        self.coordinator.source_changed.connect(
            self.view_home.view_workspace.reset_active_widgets, Qt.ConnectionType.QueuedConnection
        )

        # 5. Stale channels watchdog
        self.coordinator.channels_stale.connect(
            self.view_operations.mark_channels_stale, Qt.ConnectionType.QueuedConnection
        )
        self.coordinator.channels_stale.connect(
            self.view_live_monitoring.mark_channels_stale, Qt.ConnectionType.QueuedConnection
        )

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
        self.coordinator.alarm_summary_updated.connect(
            self._on_alarm_summary_updated, Qt.ConnectionType.QueuedConnection
        )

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

        # 14. Live Clock Synchronisation Health updates
        self.coordinator.clock_sync_updated.connect(
            self.view_operations.update_clock_sync_status, Qt.ConnectionType.QueuedConnection
        )
        self.view_operations.update_clock_sync_status(self.coordinator.get_clock_sync_snapshot())

    def navigate_to_view(self, target_widget: QWidget) -> None:
        """Navigates to the specified target view widget safely."""
        for idx in range(self.views_stack.count()):
            w = self.views_stack.widget(idx)
            if w == target_widget:
                if idx >= 5 and hasattr(self, "btn_toggle_engineering") and not self.btn_toggle_engineering.isChecked():
                    self.btn_toggle_engineering.setChecked(True)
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
            self.view_operations.lbl_active_preset.setStyleSheet("color: #00c0f0; font-family: 'Geist Mono', monospace; font-weight: 700; font-size: 11px;")
        elif preset_key == "BROWSE_CSV":
            self.view_acq_setup._open_ingestion_wizard()
            if self.view_acq_setup._active_csv_source and hasattr(self.view_acq_setup._active_csv_source, "csv_path") and self.view_acq_setup._active_csv_source.csv_path:
                fname = self.view_acq_setup._active_csv_source.csv_path.name
                self.view_operations.lbl_active_preset.setText(f"● Active CSV: {fname}")
                self.view_operations.lbl_active_preset.setStyleSheet("color: #ffb829; font-weight: 700; font-size: 11px;")

    def _open_ingestion_wizard_dialog(self) -> None:
        """Opens the Universal Telemetry Data Ingestion Wizard dialog."""
        self.view_acq_setup._open_ingestion_wizard()
        if self.view_acq_setup._active_csv_source and hasattr(self.view_acq_setup._active_csv_source, "csv_path") and self.view_acq_setup._active_csv_source.csv_path:
            fname = self.view_acq_setup._active_csv_source.csv_path.name
            self.view_operations.lbl_active_preset.setText(f"● Active CSV: {fname}")
            self.view_operations.lbl_active_preset.setStyleSheet("color: #ffb829; font-weight: 700; font-size: 11px;")

    def _open_sensor_recalibration_dialog(self) -> None:
        """Opens interactive Automated Metrology & Sensor Recalibration Assistant."""
        from astro_test.ui.dialogs.sensor_recalibration_dialog import SensorRecalibrationDialog

        dlg = SensorRecalibrationDialog(repository=self.coordinator.repository, parent=self)
        dlg.calibration_applied.connect(lambda sid: self.view_sensor_registry.refresh_sensors_table())
        dlg.exec()
        self.view_sensor_registry.refresh_sensors_table()

    def _on_start_run_requested(self, run_name: str = "Live Operations Run", operator: str = "Operator") -> None:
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
        if self.coordinator._active_run:
            self.view_operations.run_control.set_run_metadata(
                self.coordinator._active_run.run_id,
                self.coordinator._active_run.name,
                self.coordinator._active_run.operator,
            )
        try:
            self.view_test_runs.refresh_runs_table()
            self.view_reports.refresh_runs_list()
        except Exception as exc:
            logger.debug("Suppressed UI refresh during state transition: %s", exc)
        if state_str == "RUNNING":
            self.lbl_acq_status.setText("SOURCE: STREAMING (50 Hz)")
            if not getattr(self.coordinator, "_channel_sample_counts", None):
                self.view_home.view_workspace.reset_active_widgets()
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

    def save_multi_monitor_layout(self, file_path: str | Path) -> Path:
        """Saves current multi-monitor geometry and dock states into versioned JSON layout file."""
        return self.multi_monitor.save_layout_to_file(file_path)

    def restore_multi_monitor_layout(self, file_path: str | Path) -> bool:
        """Restores window geometry and floating dock states from versioned JSON layout file."""
        return self.multi_monitor.restore_layout_from_file(file_path)

    def detach_panel(self, dock_id: str, screen_index: int = 1) -> bool:
        """Tears off a dock widget onto secondary monitor."""
        return self.multi_monitor.detach_widget(dock_id, screen_index=screen_index)

    def _open_unit_converter_dialog(self) -> None:
        """Opens interactive Engineering Unit Converter dialog."""
        from astro_test.ui.dialogs.unit_converter_dialog import EngineeringUnitConverterDialog
        dlg = EngineeringUnitConverterDialog(parent=self)
        dlg.exec()

    def close(self) -> bool:
        """Gracefully halts coordinator and background threads before closing."""
        if hasattr(self, "coordinator") and self.coordinator:
            self.coordinator.stop_run()
            self.coordinator.close()
        return super().close()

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
