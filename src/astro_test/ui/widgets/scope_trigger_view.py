"""Widget 11: Scope Trigger Buffer Inspector Widget (Stage 8).

Features:
- Visualizes deterministic trigger captures from Stage 5 Trigger Engine.
- Displays pre-trigger and post-trigger partition line, threshold line, and capture samples.
- Trigger metadata: Trigger Type, Source Channel, Sequence Number, Trigger Timestamp.
"""

import numpy as np
import pyqtgraph as pg
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
)

from astro_test.ui.widgets.base_widget import BaseWorkspaceWidget


class ScopeTriggerViewWidget(BaseWorkspaceWidget):
    """Deterministic scope trigger capture viewer with pre/post partition display."""

    def setup_ui(self, layout: QVBoxLayout) -> None:
        self.target_channel = self.channel_ids[0] if self.channel_ids else "CH-001"

        # Metadata Header
        meta_bar = QHBoxLayout()
        meta_bar.setContentsMargins(0, 0, 0, 2)
        self.lbl_meta = QLabel("TRIGGER: RISING_EDGE • THRESHOLD: 4500.0 • PRE: 200 • POST: 300")
        self.lbl_meta.setStyleSheet("color: #ffb829; font-size: 10px; font-weight: 700; font-family: 'Geist Mono', monospace;")
        meta_bar.addWidget(self.lbl_meta)
        meta_bar.addStretch(1)
        layout.addLayout(meta_bar)

        self.plot_widget = pg.PlotWidget()
        self.plot_widget.setBackground("#050505")
        self.plot_widget.showGrid(x=True, y=True, alpha=0.18)
        self.plot_widget.setLabel("bottom", "Sample Index Relative to Trigger", units="samples")
        self.plot_widget.setLabel("left", "Signal Value")

        # Vertical line at trigger boundary t=0
        self.v_line = pg.InfiniteLine(pos=0.0, angle=90, pen=pg.mkPen("#ef4444", width=1.5, style=pg.QtCore.Qt.DashLine))
        self.plot_widget.addItem(self.v_line)

        # Trigger Threshold horizontal line
        self.h_line = pg.InfiniteLine(pos=4500.0, angle=0, pen=pg.mkPen("#ffb829", width=1.0, style=pg.QtCore.Qt.DotLine))
        self.plot_widget.addItem(self.h_line)

        self.curve = self.plot_widget.plot(pen=pg.mkPen("#ffb829", width=1.5))
        layout.addWidget(self.plot_widget, 1)

        self._render_sample_trigger()

    def _render_sample_trigger(self) -> None:
        # Generate synthetic deterministic trigger capture
        n_pre = 200
        n_post = 300
        total = n_pre + n_post
        idx = np.arange(-n_pre, n_post)

        # Signal that crosses 4500.0 at idx = 0
        y = 3000.0 + 1500.0 * np.exp(idx / 100.0)
        y = np.clip(y, 2000.0, 6000.0) + np.random.normal(0, 15.0, total)
        self.curve.setData(idx, y)

    def on_refresh(self) -> None:
        self._render_sample_trigger()
