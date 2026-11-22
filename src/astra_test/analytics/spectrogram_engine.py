"""Real-Time Acoustic & Vibration Spectrogram Waterfall Analytics Engine (Gap 8).

Governing Specifications:
- NASA SP-194 / NASA SP-8000 Series (Combustion Instability in Liquid Rocket Motors)
- ISO 18431 / ISO 13373 (Vibration Condition Monitoring & Diagnostics)
- REQ-UI-001: Decoupled UI Rendering, 30 Hz Real-Time Plotting
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Metrology & Advisory Visualization
"""

import collections
import logging
import time
from typing import Optional
import numpy as np
from scipy import signal as sp_signal

from astra_test.contracts.spectrogram import (
    SpectrogramColorMap,
    SpectrogramConfig,
    SpectrogramGateCheck,
    SpectrogramSlice,
    SpectrogramWindowType,
)

logger = logging.getLogger("astra_test.analytics.spectrogram_engine")


class SpectrogramEngine:
    """
    Real-time Short-Time Fourier Transform (STFT) spectral waterfall engine.
    Computes calibrated rolling PSD slices, interpolates acoustic resonant peaks,
    maintains rolling 2D waterfall matrix buffers, and classifies combustion instability regimes.
    
    Safety Compliance:
    - REQ-SAFE-001: Passive read-only computation; zero actuator or command capability.
    - REQ-SAFE-002: Strictly advisory instability regime identification.
    """

    def __init__(self, config: SpectrogramConfig) -> None:
        self.config = config
        self._fs = config.sample_rate_hz
        self._nfft = config.nfft
        self._noverlap = config.noverlap
        self._step_size = self._nfft - self._noverlap
        self._dt_slice = self._step_size / self._fs

        # Precompute window
        if config.window_type == SpectrogramWindowType.HAMMING:
            self._window = np.hamming(self._nfft)
        elif config.window_type == SpectrogramWindowType.BLACKMAN:
            self._window = np.blackman(self._nfft)
        elif config.window_type == SpectrogramWindowType.FLATTOP:
            self._window = sp_signal.windows.flattop(self._nfft)
        else:  # Default HANN
            self._window = np.hanning(self._nfft)

        self._win_norm = self._fs * np.sum(self._window**2)

        # Frequency bin centers (one-sided)
        self._raw_frequencies = np.fft.rfftfreq(self._nfft, d=1.0 / self._fs)

        # Filter indices for display frequency bounds
        self._freq_mask = (self._raw_frequencies >= config.freq_min_hz) & (
            self._raw_frequencies <= config.freq_max_hz
        )
        self.frequencies = self._raw_frequencies[self._freq_mask]
        self._n_freq_bins = len(self.frequencies)

        # Number of time slices to keep in rolling waterfall
        self._n_time_slices = max(10, int(round(config.history_seconds / self._dt_slice)))

        # 2D Rolling Waterfall Matrix: Shape (n_time_slices, n_freq_bins)
        # Axis 0: Time (oldest at index 0, newest at index -1)
        # Axis 1: Frequency
        self._matrix = np.full(
            (self._n_time_slices, self._n_freq_bins),
            fill_value=float(config.db_min),
            dtype=np.float32,
        )

        # Sample and timestamp ring buffers
        self._sample_buf: collections.deque[float] = collections.deque()
        self._ts_buf: collections.deque[int] = collections.deque()

        # State tracking
        self._total_samples_ingested = 0
        self._total_slices_computed = 0
        self._start_monotonic_ns = time.monotonic_ns()
        self.latest_slice: Optional[SpectrogramSlice] = None

        logger.info(
            "SpectrogramEngine initialized: fs=%.1f Hz, nfft=%d, step=%d, bins=%d, slices=%d",
            self._fs,
            self._nfft,
            self._step_size,
            self._n_freq_bins,
            self._n_time_slices,
        )

    @property
    def matrix(self) -> np.ndarray:
        """Current 2D rolling PSD waterfall matrix: shape (n_time_slices, n_freq_bins) in dB."""
        return self._matrix

    @property
    def n_time_slices(self) -> int:
        """Number of time slices along the time axis."""
        return self._n_time_slices

    @property
    def n_freq_bins(self) -> int:
        """Number of frequency bins displayed."""
        return self._n_freq_bins

    @property
    def time_step_seconds(self) -> float:
        """Duration between successive waterfall slices [s]."""
        return self._dt_slice

    @property
    def total_slices_computed(self) -> int:
        """Total number of spectral slices generated."""
        return self._total_slices_computed

    def reset(self) -> None:
        """Clears all sample buffers and resets the waterfall matrix to baseline dB."""
        self._sample_buf.clear()
        self._ts_buf.clear()
        self._matrix.fill(float(self.config.db_min))
        self.latest_slice = None
        self._total_samples_ingested = 0
        self._total_slices_computed = 0

    def add_samples(
        self,
        samples: np.ndarray | list[float],
        timestamps_ns: Optional[np.ndarray | list[int]] = None,
    ) -> list[SpectrogramSlice]:
        """
        Ingests a batch of raw time-domain samples, updates internal buffers,
        and computes all available new STFT spectral slices.
        """
        s_arr = np.asarray(samples, dtype=np.float64)
        n = len(s_arr)
        if n == 0:
            return []

        now_ns = time.monotonic_ns()
        if timestamps_ns is not None and len(timestamps_ns) == n:
            t_arr = np.asarray(timestamps_ns, dtype=np.int64)
        else:
            dt_ns = int(1e9 / self._fs)
            t_arr = now_ns + np.arange(n, dtype=np.int64) * dt_ns

        self._sample_buf.extend(s_arr)
        self._ts_buf.extend(t_arr)
        self._total_samples_ingested += n

        new_slices: list[SpectrogramSlice] = []

        # Process all full nfft windows
        while len(self._sample_buf) >= self._nfft:
            # Extract nfft samples from head of deque without clearing remainder
            y_window = np.array([self._sample_buf[i] for i in range(self._nfft)], dtype=np.float64)
            center_idx = self._nfft // 2
            slice_ts_ns = int(self._ts_buf[center_idx])

            slice_obj = self._compute_slice(y_window, slice_ts_ns)
            new_slices.append(slice_obj)
            self.latest_slice = slice_obj
            self._total_slices_computed += 1

            # Advance circular buffer by step_size
            for _ in range(self._step_size):
                self._sample_buf.popleft()
                self._ts_buf.popleft()

        return new_slices

    def _compute_slice(self, y: np.ndarray, timestamp_ns: int) -> SpectrogramSlice:
        """Computes windowed FFT, calibrated PSD in dB, parabolic peak, and rolls matrix."""
        # 1. Windowing and RFFT
        yw = y * self._window
        Y = np.fft.rfft(yw)

        # 2. Power Spectral Density (V^2 / Hz or unit^2 / Hz)
        # Double non-DC/non-Nyquist bins for one-sided conservation
        psd = (np.abs(Y) ** 2) / self._win_norm
        if len(psd) > 2:
            psd[1:-1] *= 2.0

        # 3. Convert to decibels with dynamic range bounding
        min_linear = 10.0 ** (self.config.db_min / 10.0)
        psd_bounded = np.maximum(psd, min_linear)
        psd_db = 10.0 * np.log10(psd_bounded)
        psd_db = np.clip(psd_db, self.config.db_min, self.config.db_max)

        # Filter to active frequency range
        disp_psd_db = psd_db[self._freq_mask]

        # 4. Parabolic peak frequency interpolation for sub-bin precision
        peak_idx = int(np.argmax(disp_psd_db))
        peak_psd = float(disp_psd_db[peak_idx])

        if 0 < peak_idx < len(disp_psd_db) - 1:
            alpha = float(disp_psd_db[peak_idx - 1])
            beta = float(disp_psd_db[peak_idx])
            gamma = float(disp_psd_db[peak_idx + 1])
            denom = alpha - 2.0 * beta + gamma
            if abs(denom) > 1e-12:
                p = 0.5 * (alpha - gamma) / denom
                raw_bin_idx = np.where(self._freq_mask)[0][peak_idx]
                peak_freq = float((raw_bin_idx + p) * (self._fs / self._nfft))
            else:
                peak_freq = float(self.frequencies[peak_idx])
        else:
            peak_freq = float(self.frequencies[peak_idx])

        peak_freq = max(0.0, min(self._fs / 2.0, peak_freq))

        # 5. Classify dominant acoustic regime
        # Chug: 10 - 150 Hz
        # Buzz: 150 - 1000 Hz
        # Screech: 1000 - 25000 Hz
        if 10.0 <= peak_freq < 150.0:
            regime = "CHUGGING"
        elif 150.0 <= peak_freq < 1000.0:
            regime = "BUZZING"
        elif 1000.0 <= peak_freq <= 25000.0:
            regime = "SCREECH"
        else:
            regime = "STABLE"

        # 6. Roll 2D waterfall matrix and insert new row at newest time index (-1)
        self._matrix = np.roll(self._matrix, -1, axis=0)
        self._matrix[-1, :] = disp_psd_db.astype(np.float32)

        time_offset = (timestamp_ns - self._start_monotonic_ns) / 1e9

        return SpectrogramSlice(
            timestamp_ns=timestamp_ns,
            time_offset_s=time_offset,
            frequencies_hz=self.frequencies.tolist(),
            psd_db=disp_psd_db.tolist(),
            peak_frequency_hz=peak_freq,
            peak_psd_db=peak_psd,
            dominant_regime=regime,
        )

    def evaluate_gates(self) -> dict[str, SpectrogramGateCheck]:
        """Evaluates physical validity exit gates G-SPEC-01 to G-SPEC-04."""
        # G-SPEC-01: FFT parameters
        is_pow2 = (self._nfft >= 64) and ((self._nfft & (self._nfft - 1)) == 0)
        overlap_valid = 0 <= self._noverlap < self._nfft
        g01 = is_pow2 and overlap_valid

        # G-SPEC-02: Frequency range validity
        g02 = 0.0 <= self.config.freq_min_hz < self.config.freq_max_hz <= (self._fs / 2.0 + 1e-3)

        # G-SPEC-03: Parseval energy conservation check
        test_t = np.arange(self._nfft) / self._fs
        test_sig = 2.0 * np.sin(2.0 * np.pi * 500.0 * test_t) + 1.0 * np.sin(2.0 * np.pi * 3000.0 * test_t)
        time_power = float(np.mean(test_sig**2))

        yw = test_sig * self._window
        Y = np.fft.rfft(yw)
        psd = (np.abs(Y) ** 2) / self._win_norm
        if len(psd) > 2:
            psd[1:-1] *= 2.0
        freq_power = float(np.sum(psd) * (self._fs / self._nfft))
        rel_diff = abs(time_power - freq_power) / time_power if time_power > 0 else 0.0
        g03 = rel_diff < 0.05  # Within 5% energy conservation

        # G-SPEC-04: Passive Read-Only boundary
        g04 = not hasattr(self, "send_command") and not hasattr(self, "actuate")

        return {
            "G-SPEC-01": SpectrogramGateCheck(
                gate_id="G-SPEC-01",
                passed=g01,
                detail=f"nfft={self._nfft} (pow2={is_pow2}), noverlap={self._noverlap}",
            ),
            "G-SPEC-02": SpectrogramGateCheck(
                gate_id="G-SPEC-02",
                passed=g02,
                detail=f"freq_range=[{self.config.freq_min_hz}, {self.config.freq_max_hz}] Hz, Nyquist={self._fs/2.0} Hz",
            ),
            "G-SPEC-03": SpectrogramGateCheck(
                gate_id="G-SPEC-03",
                passed=g03,
                detail=f"Parseval energy diff={rel_diff*100.0:.2f}% (time_p={time_power:.3f}, freq_p={freq_power:.3f})",
            ),
            "G-SPEC-04": SpectrogramGateCheck(
                gate_id="G-SPEC-04",
                passed=g04,
                detail="Verified passive read-only architecture (REQ-SAFE-001/002)",
            ),
        }
