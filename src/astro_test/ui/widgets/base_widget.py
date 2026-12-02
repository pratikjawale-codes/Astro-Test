"""Base workspace widget class for ASTRO-TEST 12-widget catalog (Stage 8).

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 12).
Requirements:
- REQ-UI-001: Decoupled UI rendering, stable channel binding by ID, title bar controls.
"""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.workspace import WidgetConfig


class BaseWorkspaceWidget(QFrame):
    """
    Standard base container for all widgets in the workspace catalog.
    Provides standard header, title, channel binding tags, and close/refresh signals.
    """

    AUTO_REBIND_MAX_CHANNELS: int | None = None
    PREFER_DYNAMIC_CHANNELS: bool = False

    _METADATA_EXACT = frozenset({
        "unit_number", "unit_id", "engine_id", "test_id", "run_id", "sample_id",
        "row_id", "index", "cycle", "cycle_index", "cycle_num",
        "time", "time_s", "time_ms", "timestamp", "timestamp_s", "timestamp_ms",
        "datetime", "utc_time", "elapsed_s", "seq", "sequence", "sequence_number",
    })
    _METADATA_PREFIXES = ("unnamed_col_", "unnamed:", "op_setting_", "setting_")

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
        self._configured_channel_ids = list(config.channel_ids)
        self.channel_ids = list(config.channel_ids)
        self.parameters = dict(config.parameters)
        self._has_received_bound_channel = False
        self._auto_rebound = False
        self.lbl_channels: QLabel | None = None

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

            self.btn_pick_channel = QPushButton("⇄")
            self.btn_pick_channel.setToolTip("Select bound channel manually")
            self.btn_pick_channel.setStyleSheet("QPushButton { background: transparent; color: #888888; border: none; font-weight: 700; font-size: 11px; } QPushButton:hover { color: #ffb829; }")
            self.btn_pick_channel.clicked.connect(self._open_channel_picker)
            header_layout.addWidget(self.btn_pick_channel)
        else:
            self.btn_pick_channel = None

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

    def _is_csv_source(self) -> bool:
        """True when coordinator is bound to a file-based CSV replay source."""
        return bool(self.coordinator and hasattr(getattr(self.coordinator, "source", None), "csv_path"))

    def on_refresh(self) -> None:
        """Override in subclasses to reload data or reset views."""
        self._reset_channel_binding()

    def _on_channels_rebound(self, channel_ids: list[str]) -> None:
        """Hook called after dynamic channel rebinding from placeholder IDs."""
        pass

    def _update_channel_badge(self) -> None:
        if self.lbl_channels is None:
            return
        if not self.channel_ids:
            self.lbl_channels.setText("ALL")
            return
        channels_str = ", ".join(self.channel_ids[:3])
        if len(self.channel_ids) > 3:
            channels_str += f" +{len(self.channel_ids) - 3}"
        self.lbl_channels.setText(channels_str)

    def _reset_channel_binding(self) -> None:
        self.channel_ids = list(self._configured_channel_ids)
        self._has_received_bound_channel = False
        self._auto_rebound = False
        self._update_channel_badge()

    def set_selected_channel(self, channel_id: str) -> None:
        """Manually binds this widget to a specific channel ID, overriding auto-rebind."""
        if not channel_id:
            return
        if self.AUTO_REBIND_MAX_CHANNELS == 2 and len(self.channel_ids) >= 2:
            self.channel_ids = [channel_id, self.channel_ids[1] if self.channel_ids[1] != channel_id else self.channel_ids[0]]
        else:
            self.channel_ids = [channel_id]
        self._has_received_bound_channel = True
        self._auto_rebound = False
        self._update_channel_badge()
        self._on_channels_rebound(self.channel_ids)

    def _open_channel_picker(self) -> None:
        """Opens a popup menu allowing the operator to bind any active channel."""
        available: list[str] = []
        if self.coordinator and hasattr(self.coordinator, "channels") and self.coordinator.channels:
            available = list(self.coordinator.channels.keys())
        for cid in self.channel_ids:
            if cid not in available:
                available.append(cid)
        if not available:
            return

        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { background-color: #111111; color: #f2f2f2; border: 1px solid rgba(242,242,242,0.25); font-family: 'Geist Mono', monospace; font-size: 11px; }"
            "QMenu::item:selected { background-color: #ffb829; color: #000000; }"
        )
        for cid in available[:40]:
            tag = " [meta]" if self._is_metadata_channel(cid) else ""
            prefix = "✓ " if cid in self.channel_ids else "   "
            act = menu.addAction(f"{prefix}{cid}{tag}")
            act.triggered.connect(lambda _chk=False, ch=cid: self.set_selected_channel(ch))
        if self.btn_pick_channel is not None:
            menu.exec(self.btn_pick_channel.mapToGlobal(self.btn_pick_channel.rect().bottomLeft()))

    def _on_close_clicked(self) -> None:
        self.close_requested.emit(self.widget_id)

    def handle_measurement(self, record: MeasurementRecord) -> None:
        """Dispatches incoming measurement to the widget if channel matches."""
        pass

    @classmethod
    def _is_metadata_channel(cls, cid: str) -> bool:
        low = cid.strip().lower()
        return low in cls._METADATA_EXACT or low.startswith(cls._METADATA_PREFIXES)

    @staticmethod
    def _slot_index_for_placeholder(cid: str, fallback: int) -> int:
        if cid.upper().startswith("CH-"):
            tail = cid[3:]
            if tail.isdigit():
                return max(0, int(tail) - 1)
        return fallback

    def _maybe_rebind_channels(self, records: list[MeasurementRecord]) -> None:
        if not records or not self.channel_ids or self._has_received_bound_channel:
            return
        if any(r.channel_id in self.channel_ids for r in records):
            self._has_received_bound_channel = True
            return

        available: list[str] = []
        if self.coordinator and hasattr(self.coordinator, "channels") and self.coordinator.channels:
            available = list(self.coordinator.channels.keys())
        for r in records:
            if r.channel_id not in available:
                available.append(r.channel_id)
        if not available:
            return

        max_ch = self.AUTO_REBIND_MAX_CHANNELS
        if max_ch is None:
            selected = list(available)
        else:
            sensor_pool = [c for c in available if not self._is_metadata_channel(c)]
            pool = sensor_pool if sensor_pool else available

            if self.PREFER_DYNAMIC_CHANNELS:
                val_bounds: dict[str, list[float]] = {}
                for r in records:
                    b = val_bounds.get(r.channel_id)
                    if b is None:
                        val_bounds[r.channel_id] = [r.engineering_value, r.engineering_value]
                    else:
                        if r.engineering_value < b[0]:
                            b[0] = r.engineering_value
                        if r.engineering_value > b[1]:
                            b[1] = r.engineering_value
                dynamic_pool = [
                    c for c in pool
                    if c in val_bounds and val_bounds[c][1] > val_bounds[c][0]
                ]
                if dynamic_pool:
                    pool = dynamic_pool

            selected: list[str] = []
            for idx, orig in enumerate(self._configured_channel_ids[:max_ch]):
                slot = self._slot_index_for_placeholder(orig, idx)
                candidate = pool[slot] if slot < len(pool) else pool[idx % len(pool)]
                if candidate not in selected:
                    selected.append(candidate)
            for cand in pool:
                if len(selected) >= max_ch:
                    break
                if cand not in selected:
                    selected.append(cand)

        if selected:
            self.channel_ids = selected
            self._auto_rebound = True
            self._has_received_bound_channel = True
            self._update_channel_badge()
            self._on_channels_rebound(self.channel_ids)

    def handle_measurements_batch(self, records: list[MeasurementRecord]) -> None:
        """Dispatches batch measurements to the widget, auto-rebinding placeholder channels when needed."""
        self._maybe_rebind_channels(records)
        for r in records:
            if not self.channel_ids or r.channel_id in self.channel_ids:
                self.handle_measurement(r)
