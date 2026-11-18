"""Main Application Window for ASTRA-TEST Desktop Application."""

import logging
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from astra_test.ui.views import (
    AcquisitionSetupView,
    AdminAuditView,
    AlarmCentreView,
    LiveMonitoringView,
    OperationsOverviewView,
    ReportsView,
    RunAnalysisView,
    SensorRegistryView,
    TestRunsView,
)

logger = logging.getLogger("astra_test.ui")


DARK_STYLESHEET = """
QMainWindow {
    background-color: #0f172a;
}

QWidget {
    color: #f1f5f9;
    font-family: 'Segoe UI', -apple-system, BlinkMacSystemFont, Roboto, sans-serif;
    font-size: 13px;
}

/* Safety Warning Banner */
#safetyBanner {
    background-color: #1e293b;
    border-bottom: 2px solid #0284c7;
    padding: 6px 16px;
}

#safetyBannerText {
    color: #38bdf8;
    font-weight: 700;
    font-size: 11px;
    letter-spacing: 0.8px;
}

/* Sidebar Navigation */
#sidebar {
    background-color: #111827;
    border-right: 1px solid #1f2937;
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
    border-bottom: 1px solid #1f2937;
}

/* Nav Buttons */
QPushButton.navButton {
    background-color: transparent;
    color: #94a3b8;
    border: none;
    border-left: 3px solid transparent;
    padding: 12px 18px;
    text-align: left;
    font-size: 13px;
    font-weight: 500;
}

QPushButton.navButton:hover {
    background-color: #1e293b;
    color: #f8fafc;
}

QPushButton.navButton:checked {
    background-color: #1e293b;
    color: #38bdf8;
    border-left: 3px solid #38bdf8;
    font-weight: 600;
}

/* Center Content & Cards */
#placeholderCard {
    background-color: #1e293b;
    border: 1px solid #334155;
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
    background-color: #0f172a;
    border: 1px solid #0284c7;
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
    border-top: 1px solid #334155;
    padding-top: 10px;
}

/* Status Bar */
QStatusBar {
    background-color: #0b0f19;
    border-top: 1px solid #1f2937;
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

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("ASTRA-TEST — DAQ Telemetry & Advisory Monitoring Prototype (SYNTHETIC)")
        self.resize(1280, 820)
        self.setMinimumSize(1024, 680)

        self.setStyleSheet(DARK_STYLESHEET)
        self._build_ui()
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

        nav_items = [
            ("01. Operations Overview", OperationsOverviewView),
            ("02. Acquisition Setup", AcquisitionSetupView),
            ("03. Test Runs", TestRunsView),
            ("04. Live Monitoring", LiveMonitoringView),
            ("05. Alarm & Event Centre", AlarmCentreView),
            ("06. Sensor Registry", SensorRegistryView),
            ("07. Run Analysis", RunAnalysisView),
            ("08. Reports & Export", ReportsView),
            ("09. Administration & Audit", AdminAuditView),
        ]

        for index, (label_text, view_class) in enumerate(nav_items):
            btn = QPushButton(label_text)
            btn.setObjectName(f"navBtn_{index}")
            btn.setProperty("class", "navButton")
            btn.setCheckable(True)
            self.nav_button_group.addButton(btn, index)
            sidebar_layout.addWidget(btn)

            view_instance = view_class(self)
            self.views_stack.addWidget(view_instance)

        sidebar_layout.addStretch(1)

        # Sidebar footer note
        footer_label = QLabel("SYNTHETIC DATA MODE")
        footer_label.setStyleSheet("color: #475569; font-size: 10px; font-weight: 700; padding: 16px;")
        sidebar_layout.addWidget(footer_label)

        work_layout.addWidget(sidebar)
        work_layout.addWidget(self.views_stack, 1)
        main_layout.addWidget(work_area, 1)

        # 3. Connect Navigation Signal
        self.nav_button_group.idClicked.connect(self._on_navigation_clicked)

        # Select first tab by default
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

        self.lbl_acq_status = QLabel("SOURCE: DISCONNECTED")
        self.lbl_acq_status.setProperty("class", "statusItem")
        status_bar.addWidget(self.lbl_acq_status)

        self.lbl_quality = QLabel("QUALITY: N/A")
        self.lbl_quality.setProperty("class", "statusItem")
        status_bar.addWidget(self.lbl_quality)

        self.lbl_alarms = QLabel("ADVISORY ALARMS: 0 ACTIVE")
        self.lbl_alarms.setProperty("class", "statusItem")
        status_bar.addWidget(self.lbl_alarms)

        status_bar.addPermanentWidget(QLabel("ENV: DESKTOP LOCAL | $0 FOSS STACK"))
        status_bar.addPermanentWidget(QLabel("v0.1.0"))

    def _on_navigation_clicked(self, view_id: int) -> None:
        if 0 <= view_id < self.views_stack.count():
            self.views_stack.setCurrentIndex(view_id)
            view_widget = self.views_stack.currentWidget()
            logger.debug("Navigated to view index %d (%s)", view_id, type(view_widget).__name__)
