"""Widget 14: Real-Time Acoustic & Vibration Spectrogram Waterfall Display (Gap 8).

Governing Specifications:
- NASA SP-194 / NASA SP-8000 Series (Combustion Instability in Liquid Rocket Motors)
- ISO 18431 / ISO 13373 (Vibration Condition Monitoring & Diagnostics)
- REQ-UI-001: Decoupled UI Rendering, 30 Hz Real-Time Plotting
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Metrology & Advisory Visualization
"""

from typing import Optional
import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, QTimer, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QSplitter,
    QVBoxLayout,
)

from astro_test.analytics.spectrogram_engine import SpectrogramEngine
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.spectrogram import (
    SpectrogramColorMap,
    SpectrogramConfig,
    SpectrogramWindowType,
)
from astro_test.ui.widgets.base_widget import BaseWorkspaceWidget


class SpectrogramWaterfallWidget(BaseWorkspaceWidget):
    """
    Real-time 2D time-frequency spectrogram waterfall display for rocket dynamic pressure and vibration.
    Displays rolling spectral energy (PSD in dB) against time and frequency,
    extracts resonant peak modes, and highlights Chug (10-150 Hz), Buzz (150-1000 Hz),
    and Screech (1-25 kHz) instability zones.
    """

    AUTO_REBIND_MAX_CHANNELS = 1
    PREFER_DYNAMIC_CHANNELS = True

    def setup_ui(self, layout: QVBoxLayout) -> None:
        self.target_channel = self.channel_ids[0] if self.channel_ids else "PC_DYNAMIC"
        self._last_sink_total = 0

        # Read parameters from config or use defaults
        p = self.parameters
        self._sample_rate_hz = float(p.get("sample_rate_hz", 50000.0))
        self._nfft = int(p.get("nfft", 1024))
        self._noverlap = int(p.get("noverlap", 512))
        self._history_seconds = float(p.get("history_seconds", 10.0))
        self._freq_max_hz = float(p.get("freq_max_hz", 25000.0))
        self._colormap_name = str(p.get("colormap", "inferno"))
        self._db_min = float(p.get("db_min", -80.0))
        self._db_max = float(p.get("db_max", 20.0))

        # Instantiate analytical engine
        self._reinit_engine()

        # 1. Mini Control & Status Bar
        ctrl_bar = QHBoxLayout()
        ctrl_bar.setContentsMargins(2, 0, 2, 4)
        ctrl_bar.setSpacing(6)

        # Channel Selector
        ctrl_bar.addWidget(QLabel("Ch:"))
        self.cb_channel = QComboBox()
        channels = self.channel_ids or ["PC_DYNAMIC", "INJ_OX_DYN", "ACCEL_AXIAL", "ACOUSTIC_MIC"]
        self.cb_channel.addItems(channels)
        self.cb_channel.setCurrentText(self.target_channel)
        self.cb_channel.setStyleSheet("background-color: #0d0d0d; color: #f2f2f2; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; font-family: 'Geist Mono', monospace; font-size: 10px; padding: 2px 4px;")
        self.cb_channel.currentTextChanged.connect(self._on_channel_changed)
        ctrl_bar.addWidget(self.cb_channel)

        # FFT Size
        ctrl_bar.addWidget(QLabel("FFT:"))
        self.cb_nfft = QComboBox()
        self.cb_nfft.addItems(["512", "1024", "2048"])
        self.cb_nfft.setCurrentText(str(self._nfft))
        self.cb_nfft.setStyleSheet("background-color: #0d0d0d; color: #f2f2f2; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; font-family: 'Geist Mono', monospace; font-size: 10px; padding: 2px 4px;")
        self.cb_nfft.currentTextChanged.connect(self._on_nfft_changed)
        ctrl_bar.addWidget(self.cb_nfft)

        # Colormap
        ctrl_bar.addWidget(QLabel("LUT:"))
        self.cb_lut = QComboBox()
        self.cb_lut.addItems(["inferno", "viridis", "magma", "plasma"])
        self.cb_lut.setCurrentText(self._colormap_name)
        self.cb_lut.setStyleSheet("background-color: #0d0d0d; color: #f2f2f2; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; font-family: 'Geist Mono', monospace; font-size: 10px; padding: 2px 4px;")
        self.cb_lut.currentTextChanged.connect(self._on_lut_changed)
        ctrl_bar.addWidget(self.cb_lut)

        # Instability Overlay Toggle
        self.chk_overlay = QCheckBox("Bands")
        self.chk_overlay.setChecked(True)
        self.chk_overlay.setStyleSheet("color: #888888; font-size: 10px; font-family: 'Geist Mono', monospace;")
        self.chk_overlay.toggled.connect(self._on_overlay_toggled)
        ctrl_bar.addWidget(self.chk_overlay)

        ctrl_bar.addStretch(1)

        # Live Peak KPI readout
        self.lbl_peak_kpi = QLabel("Peak: --- Hz (--- dB)")
        self.lbl_peak_kpi.setStyleSheet("color: #ffb829; font-weight: 700; font-size: 10px; font-family: 'Geist Mono', monospace;")
        ctrl_bar.addWidget(self.lbl_peak_kpi)

        # Regime Badge
        self.lbl_regime_badge = QLabel("STABLE")
        self.lbl_regime_badge.setStyleSheet(
            "background-color: rgba(16, 185, 129, 0.12); color: #10b981; border: 1px solid rgba(16, 185, 129, 0.35); font-weight: 800; font-size: 9px; padding: 2px 6px; border-radius: 1px; font-family: 'Geist Mono', monospace;"
        )
        ctrl_bar.addWidget(self.lbl_regime_badge)

        layout.addLayout(ctrl_bar)

        # 2. Main Plot Splitter: Waterfall (Left 80%) + Live Slice (Right 20%)
        splitter = QSplitter(Qt.Horizontal)
        splitter.setStyleSheet("QSplitter::handle { background-color: rgba(242, 242, 242, 0.15); }")

        # Left: Spectrogram Waterfall PlotWidget
        self.waterfall_plot = pg.PlotWidget()
        self.waterfall_plot.setBackground("#050505")
        self.waterfall_plot.showGrid(x=True, y=True, alpha=0.18)
        self.waterfall_plot.getAxis("bottom").setPen("#444444")
        self.waterfall_plot.getAxis("left").setPen("#444444")
        self.waterfall_plot.setLabel("bottom", "Time Window", units="s")
        self.waterfall_plot.setLabel("left", "Frequency", units="kHz")

        self.image_item = pg.ImageItem()
        self.waterfall_plot.addItem(self.image_item)
        self._apply_colormap(self._colormap_name)

        # Instability Band Guide Lines
        self.line_chug = pg.InfiniteLine(
            pos=0.15,
            angle=0,
            pen=pg.mkPen("#ffb829", width=1.2, style=Qt.DashLine),
            label="Chug (150 Hz)",
            labelOpts={"position": 0.05, "color": "#ffb829", "fill": (15, 23, 42, 180)},
        )
        self.line_buzz = pg.InfiniteLine(
            pos=1.0,
            angle=0,
            pen=pg.mkPen("#f97316", width=1.2, style=Qt.DashLine),
            label="Buzz (1 kHz)",
            labelOpts={"position": 0.05, "color": "#f97316", "fill": (15, 23, 42, 180)},
        )
        self.waterfall_plot.addItem(self.line_chug)
        self.waterfall_plot.addItem(self.line_buzz)

        splitter.addWidget(self.waterfall_plot)

        # Right: Instantaneous Slice PSD Profile
        self.slice_plot = pg.PlotWidget()
        self.slice_plot.setBackground("#050505")
        self.slice_plot.showGrid(x=True, y=True, alpha=0.18)
        self.slice_plot.getAxis("bottom").setPen("#444444")
        self.slice_plot.getAxis("left").setPen("#444444")
        self.slice_plot.setLabel("bottom", "PSD", units="dB")
        self.slice_plot.setLabel("left", "Freq", units="kHz")
        self.slice_plot.setXRange(self._db_min, self._db_max)
        self.slice_plot.setYRange(0.0, self._freq_max_hz / 1000.0)

        self.curve_slice = self.slice_plot.plot(
            pen=pg.mkPen("#ffb829", width=1.5),
            fillLevel=self._db_min,
            brush=pg.mkBrush(255, 184, 41, 40),
        )
        splitter.addWidget(self.slice_plot)
        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 1)

        layout.addWidget(splitter, 1)

        # 3. Decoupled 30 Hz GUI Refresh Timer
        self._gui_timer = QTimer(self)
        self._gui_timer.timeout.connect(self._refresh_display)
        self._gui_timer.start(33)  # ~30 FPS

        self._pending_samples: list[float] = []
        self._pending_timestamps: list[int] = []
        self._dirty: bool = True
        self._last_regime: str | None = None

    def _reinit_engine(self) -> None:
        """Instantiates or reconfigures the underlying SpectrogramEngine."""
        cfg = SpectrogramConfig(
            channel_id=self.target_channel,
            sample_rate_hz=self._sample_rate_hz,
            nfft=self._nfft,
            noverlap=self._noverlap,
            window_type=SpectrogramWindowType.HANN,
            history_seconds=self._history_seconds,
            freq_min_hz=0.0,
            freq_max_hz=self._freq_max_hz,
            colormap=SpectrogramColorMap(self._colormap_name),
            db_min=self._db_min,
            db_max=self._db_max,
        )
        self.engine = SpectrogramEngine(cfg)

    def _apply_colormap(self, cm_name: str) -> None:
        """Applies PyQtGraph colormap lookup table and dynamic range boundaries."""
        try:
            cm = pg.colormap.get(cm_name)
            lut = cm.getLookupTable(0.0, 1.0, 256)
            self.image_item.setLookupTable(lut)
            self.image_item.setLevels([self._db_min, self._db_max])
        except Exception:
            pass

    def handle_measurement(self, record: MeasurementRecord) -> None:
        """Handles single-sample measurement stream for bound channel."""
        if record.channel_id == self.target_channel:
            ts_ns = record.receive_monotonic_ns or int(record.receive_timestamp.timestamp() * 1e9)
            self._pending_samples.append(record.engineering_value)
            self._pending_timestamps.append(ts_ns)
            self._dirty = True

    def feed_channel_samples(
        self,
        channel_id: str,
        samples: np.ndarray | list[float],
        timestamps_ns: Optional[np.ndarray | list[int]] = None,
    ) -> None:
        """High-throughput chunk ingestion bypassing single-record queues."""
        if channel_id == self.target_channel:
            self.engine.add_samples(samples, timestamps_ns)
            self._dirty = True

    def _on_channels_rebound(self, channel_ids: list[str]) -> None:
        if channel_ids:
            self.target_channel = channel_ids[0]
            self.engine.reset()
            self._pending_samples.clear()
            self._pending_timestamps.clear()
            self._last_sink_total = 0

    def _refresh_display(self) -> None:
        """Periodic 30 Hz GUI refresh rendering waterfall texture and slice curve."""
        if not self.isVisible():
            return
        sink = getattr(self.coordinator, "_active_stream_sink", None) or (
            getattr(getattr(self.coordinator, "pipeline", None), "direct_stream_sink", None)
        )
        if sink is not None and hasattr(sink, "get_recent_samples"):
            t_sink, y_sink, _ = sink.get_recent_samples(self.target_channel, 2048)
            total_sink = getattr(sink, "_channel_sample_counts", {}).get(self.target_channel, len(y_sink))
            if len(y_sink) > 0 and total_sink > self._last_sink_total:
                new_n = min(len(y_sink), total_sink - self._last_sink_total)
                self._last_sink_total = total_sink
                self.engine.add_samples(y_sink[-new_n:], (t_sink[-new_n:] * 1e9).astype(np.int64))
                self._dirty = True
        if self._pending_samples:
            s_copy = list(self._pending_samples)
            t_copy = list(self._pending_timestamps)
            self._pending_samples.clear()
            self._pending_timestamps.clear()
            self.engine.add_samples(s_copy, t_copy)
            self._dirty = True

        if not self._dirty:
            return
        self._dirty = False

        matrix = self.engine.matrix
        # Coordinate mapping: X = Time (-history_seconds to 0 s), Y = Frequency (0 to freq_max kHz)
        f_max_khz = self._freq_max_hz / 1000.0
        rect = QRectF(-self._history_seconds, 0.0, self._history_seconds, f_max_khz)
        self.image_item.setImage(matrix, autoLevels=False)
        self.image_item.setRect(rect)
        self.waterfall_plot.setXRange(-self._history_seconds, 0.0, padding=0.0)
        self.waterfall_plot.setYRange(0.0, f_max_khz, padding=0.0)

        # Update Live Slice profile and KPI badge
        latest = self.engine.latest_slice
        if latest is not None:
            freqs_khz = np.array(latest.frequencies_hz) / 1000.0
            psd_vals = np.array(latest.psd_db)
            # Plot (PSD, Frequency) so vertical axis is frequency matching waterfall
            self.curve_slice.setData(psd_vals, freqs_khz)

            # Update KPI text
            self.lbl_peak_kpi.setText(f"Peak: {latest.peak_frequency_hz:.1f} Hz ({latest.peak_psd_db:.1f} dB)")

            # Update Regime Badge (only re-apply stylesheet on state change)
            regime = latest.dominant_regime
            if regime != self._last_regime:
                self._last_regime = regime
                self.lbl_regime_badge.setText(regime)
                if regime == "CHUGGING":
                    self.lbl_regime_badge.setStyleSheet("background-color: rgba(255, 184, 41, 0.12); color: #ffb829; border: 1px solid rgba(255, 184, 41, 0.35); font-weight: 800; font-size: 9px; padding: 2px 6px; border-radius: 1px; font-family: 'Geist Mono', monospace;")
                elif regime == "BUZZING":
                    self.lbl_regime_badge.setStyleSheet("background-color: rgba(249, 115, 22, 0.12); color: #f97316; border: 1px solid rgba(249, 115, 22, 0.35); font-weight: 800; font-size: 9px; padding: 2px 6px; border-radius: 1px; font-family: 'Geist Mono', monospace;")
                elif regime == "SCREECH":
                    self.lbl_regime_badge.setStyleSheet("background-color: rgba(239, 68, 68, 0.12); color: #ef4444; border: 1px solid rgba(239, 68, 68, 0.35); font-weight: 800; font-size: 9px; padding: 2px 6px; border-radius: 1px; font-family: 'Geist Mono', monospace;")
                else:
                    self.lbl_regime_badge.setStyleSheet("background-color: rgba(16, 185, 129, 0.12); color: #10b981; border: 1px solid rgba(16, 185, 129, 0.35); font-weight: 800; font-size: 9px; padding: 2px 6px; border-radius: 1px; font-family: 'Geist Mono', monospace;")

    def _on_channel_changed(self, new_channel: str) -> None:
        if new_channel and new_channel != self.target_channel:
            self.target_channel = new_channel
            self.engine.reset()
            self._pending_samples.clear()
            self._pending_timestamps.clear()

    def _on_nfft_changed(self, text: str) -> None:
        try:
            val = int(text)
            if val != self._nfft:
                self._nfft = val
                self._noverlap = val // 2
                self._reinit_engine()
        except ValueError:
            pass

    def _on_lut_changed(self, text: str) -> None:
        if text:
            self._colormap_name = text
            self._apply_colormap(text)

    def _on_overlay_toggled(self, checked: bool) -> None:
        self.line_chug.setVisible(checked)
        self.line_buzz.setVisible(checked)

    def on_refresh(self) -> None:
        """Handles manual widget refresh."""
        self._reset_channel_binding()
        self.target_channel = self.channel_ids[0] if self.channel_ids else "PC_DYNAMIC"
        self._last_sink_total = 0
        self.engine.reset()
        self._pending_samples.clear()
        self._pending_timestamps.clear()
        self._refresh_display()
