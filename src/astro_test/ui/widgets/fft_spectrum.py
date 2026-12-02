"""Widget 5: FFT & PSD Spectrum Plot Widget (Stage 8).

Features:
- Computes FFT amplitude spectrum or Welch PSD dynamically from sliding buffer.
- Window selection: Hann, Hamming, Blackman, Boxcar.
- Dynamic peak frequency marker and frequency resolution display.
"""

from collections import deque
import numpy as np
import pyqtgraph as pg
from scipy import signal as sp_signal
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
)

from astro_test.contracts.measurement import MeasurementRecord
from astro_test.ui.widgets.base_widget import BaseWorkspaceWidget


class FFTSpectrumWidget(BaseWorkspaceWidget):
    """Real-time / sliding buffer spectral power & amplitude spectrum widget."""

    AUTO_REBIND_MAX_CHANNELS = 1
    PREFER_DYNAMIC_CHANNELS = True

    def setup_ui(self, layout: QVBoxLayout) -> None:
        self.target_channel = self.channel_ids[0] if self.channel_ids else "CH-001"
        self._buf = deque(maxlen=1024)
        self._times = deque(maxlen=1024)

        # Mini Controls
        mini_bar = QHBoxLayout()
        mini_bar.setContentsMargins(0, 0, 0, 4)
        mini_bar.setSpacing(6)

        mini_bar.addWidget(QLabel("Type:"))
        self.cb_mode = QComboBox()
        self.cb_mode.addItems(["FFT Amplitude", "Welch PSD"])
        self.cb_mode.setStyleSheet("background-color: #0d0d0d; color: #f2f2f2; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; font-family: 'Geist Mono', monospace; font-size: 10px; padding: 2px 4px;")
        mini_bar.addWidget(self.cb_mode)

        mini_bar.addWidget(QLabel("Window:"))
        self.cb_win = QComboBox()
        self.cb_win.addItems(["hann", "hamming", "blackman", "boxcar"])
        self.cb_win.setStyleSheet("background-color: #0d0d0d; color: #f2f2f2; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; font-family: 'Geist Mono', monospace; font-size: 10px; padding: 2px 4px;")
        mini_bar.addWidget(self.cb_win)

        mini_bar.addStretch(1)

        self.lbl_peak = QLabel("Peak: --- Hz")
        self.lbl_peak.setStyleSheet("color: #ffb829; font-weight: 700; font-family: 'Geist Mono', monospace; font-size: 10px;")
        mini_bar.addWidget(self.lbl_peak)
        layout.addLayout(mini_bar)

        self.plot_widget = pg.PlotWidget()
        self.plot_widget.setBackground("#050505")
        self.plot_widget.showGrid(x=True, y=True, alpha=0.18)
        self.plot_widget.getAxis("bottom").setPen("#444444")
        self.plot_widget.getAxis("left").setPen("#444444")
        self.plot_widget.setLabel("bottom", "Frequency", units="Hz")
        self.plot_widget.setLabel("left", "Magnitude")

        self.curve = self.plot_widget.plot(
            pen=pg.mkPen("#ffb829", width=1.5),
            fillLevel=0.0,
            brush=pg.mkBrush(255, 184, 41, 40),
        )
        layout.addWidget(self.plot_widget, 1)

        # 10 Hz calculation timer (decoupled from fast acquisition)
        self._calc_timer = QTimer(self)
        self._calc_timer.timeout.connect(self._recalculate_spectrum)
        self._calc_timer.start(100)

    def handle_measurement(self, record: MeasurementRecord) -> None:
        if record.channel_id == self.target_channel:
            self._buf.append(record.engineering_value)
            self._times.append(record.source_timestamp.timestamp())

    def _recalculate_spectrum(self) -> None:
        is_cycle = bool(getattr(self.coordinator, "is_cycle_indexed", False))
        freq_unit = "cycles⁻¹" if is_cycle else "Hz"
        self.plot_widget.setLabel("bottom", "Frequency", units=freq_unit)

        y = None
        t = None
        eff_rate = None
        sink = getattr(self.coordinator, "_active_stream_sink", None) or (
            getattr(getattr(self.coordinator, "pipeline", None), "direct_stream_sink", None)
        )
        if sink is not None and hasattr(sink, "get_recent_samples"):
            t_sink, y_sink, eff_rate = sink.get_recent_samples(self.target_channel, 1024)
            if len(y_sink) >= 16:
                t = t_sink
                y = y_sink

        if y is None:
            if len(self._buf) < 16:
                return
            y = np.array(self._buf, dtype=np.float64)
            t = np.array(self._times, dtype=np.float64)

        dt = float(np.median(np.diff(t))) if len(t) > 1 else 0.01
        if dt <= 0 and eff_rate and eff_rate > 0:
            fs = float(eff_rate)
        else:
            fs = 1.0 / max(dt, 1e-6)

        window = self.cb_win.currentText()
        is_psd = self.cb_mode.currentIndex() == 1

        try:
            if is_psd:
                nperseg = min(256, len(y))
                freqs, psd = sp_signal.welch(y, fs=fs, window=window, nperseg=nperseg)
                self.curve.setData(freqs, psd)
                peak_idx = int(np.argmax(psd))
                peak_freq = freqs[peak_idx]
                self.lbl_peak.setText(f"Peak: {peak_freq:.1f} {freq_unit} (PSD)")
            else:
                n = len(y)
                win = sp_signal.get_window(window, n)
                y_win = (y - np.mean(y)) * win
                fft_vals = np.fft.rfft(y_win)
                freqs = np.fft.rfftfreq(n, d=1.0 / fs)
                amps = (2.0 / n) * np.abs(fft_vals)
                self.curve.setData(freqs, amps)
                peak_idx = int(np.argmax(amps[1:])) + 1 if len(amps) > 1 else 0
                peak_freq = freqs[peak_idx]
                self.lbl_peak.setText(f"Peak: {peak_freq:.1f} {freq_unit} ({amps[peak_idx]:.2f})")
        except Exception:
            pass

    def _on_channels_rebound(self, channel_ids: list[str]) -> None:
        if channel_ids:
            self.target_channel = channel_ids[0]
            self._buf.clear()
            self._times.clear()

    def on_refresh(self) -> None:
        self._reset_channel_binding()
        self.target_channel = self.channel_ids[0] if self.channel_ids else "CH-001"
        self._buf.clear()
        self._times.clear()
        self.curve.clear()
        self.lbl_peak.setText("Peak: --- Hz")
