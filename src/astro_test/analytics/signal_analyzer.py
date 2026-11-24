"""Deterministic Signal Analysis, Spectral Estimation, and Statistical Diagnostics Core."""

import csv
import json
import logging
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

import numpy as np
from scipy import signal as sp_signal
from scipy import stats as sp_stats

from astro_test.contracts.analysis import (
    CrossChannelCorrelationResult,
    FFTAnalysisResult,
    RunAnalysisSummary,
    SignalStatisticsResult,
    SpectralAnalysisResult,
)
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.quality_status import QualityStatus

logger = logging.getLogger("astro_test.analytics.analyzer")


class SignalAnalyzer:
    """
    Mathematical signal analysis engine implementing standard DAQ statistics,
    Single-sided FFT Amplitude Spectrum, Welch Power Spectral Density (PSD) estimation,
    and timestamp-aligned cross-channel correlation.
    Strictly conforms to REQ-009 requirements.
    """

    @staticmethod
    def _extract_val(r: MeasurementRecord, use_canonical_si: bool = False) -> float:
        """Extracts numerical value: canonical SI if requested and available, else engineering value."""
        if use_canonical_si and getattr(r, "canonical_value", None) is not None:
            return r.canonical_value
        return r.engineering_value

    @staticmethod
    def _extract_unit(r: MeasurementRecord, use_canonical_si: bool = False) -> str:
        """Extracts unit string: canonical SI if requested and available, else engineering unit."""
        if use_canonical_si and getattr(r, "canonical_unit", None):
            return r.canonical_unit
        return r.engineering_unit

    @classmethod
    def _filter_records(
        cls,
        records: Sequence[MeasurementRecord],
        filter_invalid: bool = True,
        use_canonical_si: bool = False,
    ) -> tuple[list[MeasurementRecord], int, int]:
        """
        Filters measurement records by quality and finite values.
        Returns: (valid_records, total_count, invalid_count).
        """
        total_count = len(records)
        if not filter_invalid:
            valid_recs = [r for r in records if math.isfinite(cls._extract_val(r, use_canonical_si))]
        else:
            valid_recs = [
                r for r in records
                if math.isfinite(cls._extract_val(r, use_canonical_si))
                and (r.quality_status == QualityStatus.GOOD or r.quality_status == 0)
            ]
        invalid_count = total_count - len(valid_recs)
        return valid_recs, total_count, invalid_count

    @classmethod
    def _prepare_uniform_signal(
        cls,
        valid_records: Sequence[MeasurementRecord],
        use_canonical_si: bool = False,
    ) -> tuple[np.ndarray, float]:
        """
        Prepares a uniformly sampled signal from valid records.
        If quality filtering removed samples (causing time gaps or non-uniform intervals),
        the signal is resampled onto a documented regular time grid using linear interpolation
        spanning [t_start, t_end] at the nominal sampling rate fs = 1 / median(dt).
        This prevents artificial spectral frequency shifting caused by missing/dropped samples.
        Returns: (y_uniform, fs_nominal).
        """
        t0 = valid_records[0].source_timestamp
        t_sources = np.array([(r.source_timestamp - t0).total_seconds() for r in valid_records], dtype=np.float64)
        y_vals = np.array([cls._extract_val(r, use_canonical_si) for r in valid_records], dtype=np.float64)

        order = np.argsort(t_sources)
        t_sources = t_sources[order]
        y_vals = y_vals[order]

        n_samples = len(y_vals)
        duration_s = max(0.0, float(t_sources[-1] - t_sources[0]))

        if n_samples < 2 or duration_s <= 0.0:
            raise ValueError(
                f"Cannot determine physical sampling rate: valid samples count ({n_samples}) < 2 "
                f"or signal duration ({duration_s:.6f}s) <= 0. Valid sequential timestamps are required."
            )

        dts = np.diff(t_sources)
        dts_pos = dts[dts > 1e-7]
        if len(dts_pos) > 0:
            median_dt = float(np.median(dts_pos))
        else:
            median_dt = duration_s / max(1, n_samples - 1)

        if median_dt <= 0.0:
            raise ValueError(
                "Cannot determine physical sampling rate: sample timestamps are identical or non-increasing. "
                "Valid sequential timestamps are required."
            )

        fs_nominal = 1.0 / median_dt

        # Check for gaps or non-uniform spacing (> 25% variation from median interval)
        max_gap = float(np.max(dts)) if len(dts) > 0 else 0.0
        min_gap = float(np.min(dts)) if len(dts) > 0 else 0.0

        if max_gap > 1.25 * median_dt or min_gap < 0.75 * median_dt:
            # Resample onto documented regular uniform time grid
            n_grid = max(4, int(round(duration_s * fs_nominal)) + 1)
            t_grid = np.linspace(t_sources[0], t_sources[-1], n_grid)
            y_uniform = np.interp(t_grid, t_sources, y_vals)
            fs_actual = float((n_grid - 1) / duration_s)
            return y_uniform, fs_actual

        return y_vals, fs_nominal

    @classmethod
    def compute_channel_statistics(
        cls,
        records: Sequence[MeasurementRecord],
        filter_invalid: bool = True,
        is_truncated: bool = False,
        use_canonical_si: bool = False,
    ) -> SignalStatisticsResult:
        """
        Calculates comprehensive summary statistics for a sequence of measurement records:
        - Mean, Sample Variance, Standard Deviation, RMS, Min, Max, Peak-to-Peak
        - Linear Regression Slope (Rate of Change in units/sec)
        - Median and Median Absolute Deviation (MAD)
        - Observed average sampling rate fs = 1/dt
        - Accounting of total, valid, and excluded invalid records.
        """
        if not records:
            raise ValueError("Cannot compute statistics on empty measurement records.")

        valid_records, total_count, invalid_count = cls._filter_records(
            records, filter_invalid=filter_invalid, use_canonical_si=use_canonical_si
        )
        if not valid_records:
            raise ValueError(
                f"No valid measurement records remain after quality filtering (total={total_count}, invalid={invalid_count})."
            )

        channel_id = valid_records[0].channel_id
        sensor_id = valid_records[0].sensor_id or f"SENSOR-{channel_id}"
        unit = cls._extract_unit(valid_records[0], use_canonical_si=use_canonical_si)

        # Extract values and timestamps
        y = np.array([cls._extract_val(r, use_canonical_si=use_canonical_si) for r in valid_records], dtype=np.float64)
        t_sources = [r.source_timestamp for r in valid_records]
        n_samples = len(y)

        t_start = t_sources[0]
        t_end = t_sources[-1]
        duration_s = max(0.0, (t_end - t_start).total_seconds())

        # Observed sampling frequency fs = (N - 1) / duration
        if n_samples > 1 and duration_s > 0.0:
            observed_fs: float | None = float((n_samples - 1) / duration_s)
        else:
            observed_fs = None

        # 1. Arithmetic Mean: x_bar = sum(x) / N
        mean_val = float(np.mean(y))

        # 2. Sample Variance: s^2 = sum(x - x_bar)^2 / (N - 1)
        if n_samples > 1:
            var_val = float(np.var(y, ddof=1))
        else:
            var_val = 0.0

        # 3. Standard Deviation: s = sqrt(s^2)
        std_val = float(np.sqrt(var_val))

        # 4. Root Mean Square (RMS): x_rms = sqrt(sum(x^2) / N)
        rms_val = float(np.sqrt(np.mean(np.square(y))))

        # 5. Extrema and Peak-to-Peak
        min_val = float(np.min(y))
        max_val = float(np.max(y))
        pk_to_pk = float(max_val - min_val)

        # 6. Linear Regression Slope: dx/dt over elapsed seconds
        t_rel = np.array([(ts - t_start).total_seconds() for ts in t_sources], dtype=np.float64)
        if n_samples >= 2 and duration_s > 0.0 and not np.all(t_rel == t_rel[0]):
            res = sp_stats.linregress(t_rel, y)
            slope_val = float(res.slope)
        else:
            slope_val = 0.0

        # 7. Robust Statistics: Median & MAD = median(|x - median(x)|)
        med_val = float(np.median(y))
        mad_val = float(np.median(np.abs(y - med_val)))

        return SignalStatisticsResult(
            channel_id=channel_id,
            sensor_id=sensor_id,
            sample_count=n_samples,
            sampling_rate_hz=observed_fs,
            mean=mean_val,
            variance=var_val,
            std_dev=std_val,
            rms=rms_val,
            min_value=min_val,
            max_value=max_val,
            peak_to_peak=pk_to_pk,
            slope=slope_val,
            median=med_val,
            mad=mad_val,
            engineering_unit=unit,
            start_timestamp=t_start,
            end_timestamp=t_end,
            duration_seconds=duration_s,
            total_records=total_count,
            invalid_sample_count=invalid_count,
            is_truncated=is_truncated,
        )

    @classmethod
    def compute_fft_amplitude_spectrum(
        cls,
        records: Sequence[MeasurementRecord],
        window: str = "boxcar",
        detrend: bool = True,
        filter_invalid: bool = True,
        use_canonical_si: bool = False,
    ) -> FFTAnalysisResult:
        """
        Computes the single-sided Discrete Fourier Transform (FFT) amplitude spectrum:
        X[k] = sum(x[n] * exp(-j * 2*pi*k*n / N))
        Single-sided amplitude: A[k] = 2 * |X[k]| / coherent_gain
        Conforms to signal processing specifications.
        """
        if len(records) < 4:
            raise ValueError("At least 4 samples required to compute FFT amplitude spectrum.")

        valid_records, total_count, invalid_count = cls._filter_records(
            records, filter_invalid=filter_invalid, use_canonical_si=use_canonical_si
        )
        if len(valid_records) < 4:
            raise ValueError(
                f"At least 4 valid samples required after quality filtering to compute FFT spectrum (valid={len(valid_records)}, total={total_count})."
            )

        channel_id = valid_records[0].channel_id
        unit = cls._extract_unit(valid_records[0], use_canonical_si=use_canonical_si)

        # Prepare uniform signal (resampling onto documented uniform time grid if dropouts/missing samples exist)
        y, fs = cls._prepare_uniform_signal(valid_records, use_canonical_si=use_canonical_si)
        n_samples = len(y)

        # Detrend constant (mean subtraction to suppress DC leakage into AC bins)
        if detrend:
            y_proc = y - np.mean(y)
        else:
            y_proc = y.copy()

        # Windowing and coherent gain normalization
        win_func = sp_signal.get_window(window, n_samples, fftbins=False)
        coherent_gain = float(np.sum(win_func))
        if coherent_gain < 1e-12:
            coherent_gain = float(n_samples)

        y_win = y_proc * win_func

        # Discrete Fourier Transform
        Y = np.fft.rfft(y_win)
        freqs = np.fft.rfftfreq(n_samples, d=1.0 / fs)

        # Single-sided amplitude spectrum
        amplitudes = (2.0 / coherent_gain) * np.abs(Y)
        amplitudes[0] = (1.0 / coherent_gain) * np.abs(Y[0])

        freqs_list = freqs.tolist()
        amps_list = amplitudes.tolist()

        # Dominant AC frequency detection (ignoring DC bin at index 0 if len > 1)
        if len(amplitudes) > 1:
            peak_idx = int(np.argmax(amplitudes[1:]) + 1)
        else:
            peak_idx = 0

        peak_freq = float(freqs[peak_idx])
        peak_amp = float(amplitudes[peak_idx])
        freq_res = float(fs / n_samples)

        return FFTAnalysisResult(
            channel_id=channel_id,
            frequencies=freqs_list,
            amplitudes=amps_list,
            peak_frequency_hz=peak_freq,
            peak_amplitude=peak_amp,
            sampling_rate_hz=fs,
            window=window,
            frequency_resolution_hz=freq_res,
            engineering_unit=unit,
        )

    @classmethod
    def compute_welch_psd(
        cls,
        records: Sequence[MeasurementRecord],
        nperseg: int = 256,
        window: str = "hann",
        noverlap: int | None = None,
        overlap_ratio: float = 0.5,
        filter_invalid: bool = True,
        use_canonical_si: bool = False,
    ) -> SpectralAnalysisResult:
        """
        Computes the Power Spectral Density (PSD) using Welch's averaged periodogram method:
        P_welch(f) = (1/K) * sum(|X_k(f)|^2)
        Documents frequency bins, peak dominant frequency, and sampling parameters.
        """
        if len(records) < 4:
            raise ValueError("At least 4 samples required to compute spectral PSD.")

        valid_records, total_count, invalid_count = cls._filter_records(
            records, filter_invalid=filter_invalid, use_canonical_si=use_canonical_si
        )
        if len(valid_records) < 4:
            raise ValueError(
                f"At least 4 valid samples required after quality filtering to compute spectral PSD (valid={len(valid_records)}, total={total_count})."
            )

        channel_id = valid_records[0].channel_id
        unit = cls._extract_unit(valid_records[0], use_canonical_si=use_canonical_si)

        # Prepare uniform signal (resampling onto documented uniform time grid if dropouts/missing samples exist)
        y, fs = cls._prepare_uniform_signal(valid_records, use_canonical_si=use_canonical_si)
        n_samples = len(y)

        # Adapt segment length if fewer samples than requested nperseg
        actual_nperseg = min(nperseg, n_samples)
        if actual_nperseg < 4:
            actual_nperseg = 4

        # Calculate overlap
        if noverlap is not None:
            actual_noverlap = min(noverlap, actual_nperseg - 1)
            actual_noverlap = max(0, actual_noverlap)
            actual_ratio = float(actual_noverlap / actual_nperseg)
        else:
            ratio = max(0.0, min(0.95, overlap_ratio))
            actual_noverlap = int(actual_nperseg * ratio)
            actual_ratio = ratio

        freqs, psd = sp_signal.welch(
            y,
            fs=fs,
            window=window,
            nperseg=actual_nperseg,
            noverlap=actual_noverlap,
            detrend="constant",
        )

        freqs_list = freqs.tolist()
        psd_list = psd.tolist()

        # Dominant frequency detection (ignoring DC bin at index 0 if len > 1)
        if len(psd) > 1:
            peak_idx = int(np.argmax(psd[1:]) + 1)
        else:
            peak_idx = 0

        peak_freq = float(freqs[peak_idx])
        peak_pwr = float(psd[peak_idx])
        freq_res = float(fs / actual_nperseg)

        return SpectralAnalysisResult(
            channel_id=channel_id,
            frequencies=freqs_list,
            psd=psd_list,
            peak_frequency_hz=peak_freq,
            peak_power=peak_pwr,
            sampling_rate_hz=fs,
            window=window,
            nperseg=actual_nperseg,
            noverlap=actual_noverlap,
            overlap_ratio=actual_ratio,
            frequency_resolution_hz=freq_res,
            engineering_unit=unit,
        )

    @classmethod
    def compute_cross_correlation(
        cls,
        records_a: Sequence[MeasurementRecord],
        records_b: Sequence[MeasurementRecord],
        filter_invalid: bool = True,
        use_canonical_si: bool = False,
    ) -> CrossChannelCorrelationResult | None:
        """
        Computes the pairwise Pearson correlation coefficient between two synchronized channels:
        rho_xy = Cov(x, y) / (sigma_x * sigma_y)
        Aligns records by timestamp using a common regular resampling grid across their mutual time window.
        Returns None if either channel has fewer than 2 valid samples after filtering.
        """
        if not records_a or not records_b:
            raise ValueError("Both record sequences must be non-empty for cross-channel correlation.")

        valid_a, _, _ = cls._filter_records(records_a, filter_invalid=filter_invalid, use_canonical_si=use_canonical_si)
        valid_b, _, _ = cls._filter_records(records_b, filter_invalid=filter_invalid, use_canonical_si=use_canonical_si)

        if len(valid_a) < 2 or len(valid_b) < 2:
            channel_a = valid_a[0].channel_id if valid_a else (records_a[0].channel_id if records_a else "unknown")
            channel_b = valid_b[0].channel_id if valid_b else (records_b[0].channel_id if records_b else "unknown")
            logger.warning(
                "Skipping cross-correlation between %s (%d valid) and %s (%d valid): minimum 2 valid samples required.",
                channel_a,
                len(valid_a),
                channel_b,
                len(valid_b),
            )
            return None

        channel_a = valid_a[0].channel_id
        channel_b = valid_b[0].channel_id

        # Convert timestamps to float seconds relative to earliest start timestamp
        t0 = min(valid_a[0].source_timestamp, valid_b[0].source_timestamp)
        t_a = np.array([(r.source_timestamp - t0).total_seconds() for r in valid_a], dtype=np.float64)
        y_a = np.array([cls._extract_val(r, use_canonical_si=use_canonical_si) for r in valid_a], dtype=np.float64)
        t_b = np.array([(r.source_timestamp - t0).total_seconds() for r in valid_b], dtype=np.float64)
        y_b = np.array([cls._extract_val(r, use_canonical_si=use_canonical_si) for r in valid_b], dtype=np.float64)

        # Enforce temporal sort order
        order_a = np.argsort(t_a)
        t_a, y_a = t_a[order_a], y_a[order_a]
        order_b = np.argsort(t_b)
        t_b, y_b = t_b[order_b], y_b[order_b]

        # Determine overlapping time interval
        t_start = max(float(t_a[0]), float(t_b[0]))
        t_end = min(float(t_a[-1]), float(t_b[-1]))
        overlap_duration = t_end - t_start

        if overlap_duration <= 0.0:
            raise ValueError(
                f"No temporal overlap between {channel_a} [{t_a[0]:.3f}s, {t_a[-1]:.3f}s] "
                f"and {channel_b} [{t_b[0]:.3f}s, {t_b[-1]:.3f}s]."
            )

        # Estimate sampling frequencies of both channels
        dur_a = t_a[-1] - t_a[0]
        dur_b = t_b[-1] - t_b[0]
        if dur_a <= 0.0 or dur_b <= 0.0 or len(t_a) < 2 or len(t_b) < 2:
            raise ValueError(
                f"Cannot compute cross-correlation: non-positive duration or insufficient samples "
                f"({channel_a}: {len(t_a)} samples, {dur_a:.3f}s; {channel_b}: {len(t_b)} samples, {dur_b:.3f}s)."
            )
        fs_a = (len(t_a) - 1) / dur_a
        fs_b = (len(t_b) - 1) / dur_b

        # Target regular grid rate: use min fs to prevent oversampling beyond slower channel
        fs_common = max(1.0, min(fs_a, fs_b))
        n_grid = max(2, int(round(overlap_duration * fs_common)) + 1)
        t_grid = np.linspace(t_start, t_end, n_grid)

        # 1D Linear Interpolation onto synchronized temporal grid
        y_a_interp = np.interp(t_grid, t_a, y_a)
        y_b_interp = np.interp(t_grid, t_b, y_b)

        std_x = float(np.std(y_a_interp, ddof=1))
        std_y = float(np.std(y_b_interp, ddof=1))

        if std_x < 1e-12 or std_y < 1e-12:
            rho = 0.0
        else:
            cov = float(np.cov(y_a_interp, y_b_interp, ddof=1)[0, 1])
            rho = float(cov / (std_x * std_y))
            rho = max(-1.0, min(1.0, rho))

        return CrossChannelCorrelationResult(
            channel_a=channel_a,
            channel_b=channel_b,
            correlation_coefficient=rho,
            sample_count=n_grid,
        )

    @classmethod
    def analyze_run(
        cls,
        records_by_channel: dict[str, Sequence[MeasurementRecord]],
        run_id: str,
        nperseg: int = 256,
        window: str = "hann",
        overlap_ratio: float = 0.5,
        fft_window: str = "boxcar",
        filter_invalid: bool = True,
        is_truncated: bool = False,
        use_canonical_si: bool = False,
    ) -> RunAnalysisSummary:
        """
        Conducts a complete end-to-end signal analysis for an entire test run across all channels:
        - Per-channel statistics with invalid sample filtering
        - Per-channel Welch PSD with configurable window, segment length, and overlap
        - Per-channel single-sided FFT amplitude spectrum
        - Pairwise cross-channel correlation aligned on a common regular timestamp grid
        """
        channel_stats: dict[str, SignalStatisticsResult] = {}
        spectral_results: dict[str, SpectralAnalysisResult] = {}
        fft_results: dict[str, FFTAnalysisResult] = {}
        correlations: list[CrossChannelCorrelationResult] = []

        # 1. Per-channel statistics, PSD, and FFT
        for cid, recs in records_by_channel.items():
            if recs:
                try:
                    channel_stats[cid] = cls.compute_channel_statistics(
                        recs, filter_invalid=filter_invalid, is_truncated=is_truncated, use_canonical_si=use_canonical_si
                    )
                except ValueError as exc:
                    logger.warning("Could not compute statistics for %s: %s", cid, exc)

                if len(recs) >= 4:
                    try:
                        spectral_results[cid] = cls.compute_welch_psd(
                            recs,
                            nperseg=nperseg,
                            window=window,
                            overlap_ratio=overlap_ratio,
                            filter_invalid=filter_invalid,
                            use_canonical_si=use_canonical_si,
                        )
                    except ValueError as exc:
                        logger.warning("Could not compute Welch PSD for %s: %s", cid, exc)

                    try:
                        fft_results[cid] = cls.compute_fft_amplitude_spectrum(
                            recs,
                            window=fft_window,
                            filter_invalid=filter_invalid,
                            use_canonical_si=use_canonical_si,
                        )
                    except ValueError as exc:
                        logger.warning("Could not compute FFT spectrum for %s: %s", cid, exc)

        # 2. Pairwise cross-channel correlations
        channels = list(records_by_channel.keys())
        for i in range(len(channels)):
            for j in range(i + 1, len(channels)):
                ca, cb = channels[i], channels[j]
                recs_a = records_by_channel.get(ca, [])
                recs_b = records_by_channel.get(cb, [])
                if recs_a and recs_b:
                    try:
                        corr = cls.compute_cross_correlation(
                            recs_a, recs_b, filter_invalid=filter_invalid, use_canonical_si=use_canonical_si
                        )
                        if corr is not None:
                            correlations.append(corr)
                        else:
                            logger.info(
                                "Skipping correlation pair %s vs %s: insufficient valid samples after quality filtering.",
                                ca,
                                cb,
                            )
                    except ValueError as exc:
                        logger.debug("Cross-channel correlation skipped for %s vs %s: %s", ca, cb, exc)

        return RunAnalysisSummary(
            run_id=run_id,
            channel_stats=channel_stats,
            spectral_results=spectral_results,
            fft_results=fft_results,
            correlations=correlations,
            analyzed_timestamp=datetime.now(timezone.utc),
        )

    @staticmethod
    def export_analysis_to_csv(summary: RunAnalysisSummary, file_path: Path | str) -> int:
        """
        Exports the statistical summary and correlation matrix to a standardized CSV file.
        Returns the count of data rows written.
        """
        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)

        rows_written = 0
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            # Header metadata
            writer.writerow(["# ASTRO-TEST Signal Analysis Summary"])
            writer.writerow(["Run ID", summary.run_id])
            writer.writerow(["Analyzed Timestamp", summary.analyzed_timestamp.isoformat()])
            writer.writerow(["Software Version", summary.software_version])
            writer.writerow([])

            # Section 1: Channel Summary Statistics
            writer.writerow(["--- CHANNEL SUMMARY STATISTICS ---"])
            writer.writerow([
                "channel_id",
                "sensor_id",
                "valid_sample_count",
                "total_records",
                "invalid_samples",
                "is_truncated",
                "sampling_rate_hz",
                "mean",
                "std_dev",
                "variance",
                "rms",
                "min_value",
                "max_value",
                "peak_to_peak",
                "slope",
                "median",
                "mad",
                "unit",
                "duration_seconds",
            ])
            for st in summary.channel_stats.values():
                writer.writerow([
                    st.channel_id,
                    st.sensor_id,
                    st.sample_count,
                    st.total_records,
                    st.invalid_sample_count,
                    st.is_truncated,
                    f"{st.sampling_rate_hz:.2f}" if st.sampling_rate_hz is not None else "N/A",
                    f"{st.mean:.4f}",
                    f"{st.std_dev:.4f}",
                    f"{st.variance:.4f}",
                    f"{st.rms:.4f}",
                    f"{st.min_value:.4f}",
                    f"{st.max_value:.4f}",
                    f"{st.peak_to_peak:.4f}",
                    f"{st.slope:.4f}",
                    f"{st.median:.4f}",
                    f"{st.mad:.4f}",
                    st.engineering_unit,
                    f"{st.duration_seconds:.3f}",
                ])
                rows_written += 1

            writer.writerow([])

            # Section 2: Spectral PSD Peaks
            writer.writerow(["--- DOMINANT SPECTRAL FREQUENCIES (WELCH PSD) ---"])
            writer.writerow(["channel_id", "peak_frequency_hz", "peak_power", "resolution_hz", "window", "nperseg", "overlap_ratio", "unit"])
            for spec in summary.spectral_results.values():
                writer.writerow([
                    spec.channel_id,
                    f"{spec.peak_frequency_hz:.2f}",
                    f"{spec.peak_power:.6e}",
                    f"{spec.frequency_resolution_hz:.2f}",
                    spec.window,
                    spec.nperseg,
                    f"{spec.overlap_ratio:.2f}",
                    f"{spec.engineering_unit}^2/Hz",
                ])
                rows_written += 1

            writer.writerow([])

            # Section 3: FFT Amplitude Spectrum Peaks
            writer.writerow(["--- DOMINANT SPECTRAL FREQUENCIES (FFT AMPLITUDE) ---"])
            writer.writerow(["channel_id", "peak_frequency_hz", "peak_amplitude", "resolution_hz", "window", "unit"])
            for fft in summary.fft_results.values():
                writer.writerow([
                    fft.channel_id,
                    f"{fft.peak_frequency_hz:.2f}",
                    f"{fft.peak_amplitude:.6f}",
                    f"{fft.frequency_resolution_hz:.2f}",
                    fft.window,
                    fft.engineering_unit,
                ])
                rows_written += 1

            writer.writerow([])

            # Section 4: Pairwise Correlations
            writer.writerow(["--- CROSS-CHANNEL CORRELATIONS (PEARSON) ---"])
            writer.writerow(["channel_a", "channel_b", "correlation_coefficient", "aligned_sample_count"])
            for corr in summary.correlations:
                writer.writerow([
                    corr.channel_a,
                    corr.channel_b,
                    f"{corr.correlation_coefficient:.4f}",
                    corr.sample_count,
                ])
                rows_written += 1

        logger.info("Exported analysis summary for run %s to %s (%d rows)", summary.run_id, path, rows_written)
        return rows_written

    @staticmethod
    def export_analysis_to_json(summary: RunAnalysisSummary, file_path: Path | str) -> None:
        """Exports the complete analysis summary (including full PSD arrays) to JSON."""
        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(summary.model_dump_json(indent=2))
        logger.info("Exported JSON analysis summary for run %s to %s", summary.run_id, path)
