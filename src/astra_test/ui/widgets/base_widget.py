"""Base workspace widget class for ASTRA-TEST 12-widget catalog (Stage 8).

Governing Specification: ASTRA-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 12).
Requirements:
- REQ-UI-001: Decoupled UI rendering, stable channel binding by ID, title bar controls.
"""

from typing import Any
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from astra_test.contracts.measurement import MeasurementRecord
from astra_test.contracts.workspace import WidgetConfig, WidgetCatalogType


class BaseWorkspaceWidget(QFrame):
    """
    Standard base container for all widgets in the workspace catalog.
    Provides standard header, title, channel binding tags, and close/refresh signals.
    """

    close_requested = Signal(str)  # widget_id
    config_changed = Signal(object)  # WidgetConfig

    def __init__(
        self,
        config: WidgetConfig,
        coordinator=None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self.coordinator = coordinator
        self.widget_id = config.widget_id
        self.widget_type = config.widget_type
        self.channel_ids = list(config.channel_ids)
        self.parameters = dict(config.parameters)

        self.setObjectName("workspaceWidgetFrame")
        self.setStyleSheet("""
            #workspaceWidgetFrame {
                background-color: #111111;
                border: 1px solid rgba(242, 242, 242, 0.18);
                border-radius: 1px;
            }
        """)

        self._root_layout = QVBoxLayout(self)
        self._root_layout.setContentsMargins(6, 6, 6, 6)
        self._root_layout.setSpacing(6)

        # 1. Header Toolbar
        self._header = QFrame()
        self._header.setStyleSheet("background-color: #141414; border-bottom: 1px solid rgba(242, 242, 242, 0.12); border-radius: 1px; padding: 3px 6px;")
        header_layout = QHBoxLayout(self._header)
        header_layout.setContentsMargins(4, 2, 4, 2)
        header_layout.setSpacing(6)

        self.lbl_title = QLabel(self.config.title)
        self.lbl_title.setStyleSheet("color: #ffffff; font-family: 'Geist Mono', 'Consolas', monospace; font-weight: 700; font-size: 11px; letter-spacing: 0.6px; text-transform: uppercase;")
        header_layout.addWidget(self.lbl_title)

        # Channel tags
        if self.channel_ids:
            channels_str = ", ".join(self.channel_ids[:3])
            if len(self.channel_ids) > 3:
                channels_str += f" +{len(self.channel_ids)-3}"
            self.lbl_channels = QLabel(channels_str)
            self.lbl_channels.setStyleSheet("background-color: rgba(255, 184, 41, 0.12); color: #ffb829; border: 1px solid rgba(255, 184, 41, 0.35); border-radius: 1px; padding: 1px 5px; font-family: 'Geist Mono', monospace; font-size: 9.5px; font-weight: 700;")
            header_layout.addWidget(self.lbl_channels)

        header_layout.addStretch(1)

        # Reload / Refresh button
        self.btn_refresh = QPushButton("⟳")
        self.btn_refresh.setToolTip("Refresh widget data")
        self.btn_refresh.setStyleSheet("QPushButton { background: transparent; color: #888888; border: none; font-weight: 800; font-size: 12px; } QPushButton:hover { color: #ffb829; }")
        self.btn_refresh.clicked.connect(self.on_refresh)
        header_layout.addWidget(self.btn_refresh)

        # Close button
        self.btn_close = QPushButton("✕")
        self.btn_close.setToolTip("Remove widget from workspace")
        self.btn_close.setStyleSheet("QPushButton { background: transparent; color: #888888; border: none; font-weight: 800; font-size: 11px; } QPushButton:hover { color: #ef4444; }")
        self.btn_close.clicked.connect(self._on_close_clicked)
        header_layout.addWidget(self.btn_close)

        self._root_layout.addWidget(self._header)

        # 2. Content Area
        self._content_widget = QWidget()
        self._content_layout = QVBoxLayout(self._content_widget)
        self._content_layout.setContentsMargins(0, 0, 0, 0)
        self._content_layout.setSpacing(0)
        self._root_layout.addWidget(self._content_widget, 1)

        self.setup_ui(self._content_layout)

    def setup_ui(self, layout: QVBoxLayout) -> None:
        """Override in subclasses to construct the widget's internal UI."""
        pass

    def on_refresh(self) -> None:
        """Override in subclasses to reload data or reset views."""
        pass

    def _on_close_clicked(self) -> None:
        self.close_requested.emit(self.widget_id)

    def handle_measurement(self, record: MeasurementRecord) -> None:
        """Dispatches incoming measurement to the widget if channel matches."""
        pass

    def handle_measurements_batch(self, records: list[MeasurementRecord]) -> None:
        """Dispatches batch measurements to the widget."""
        for r in records:
            if not self.channel_ids or r.channel_id in self.channel_ids:
                self.handle_measurement(r)
