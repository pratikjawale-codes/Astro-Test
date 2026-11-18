"""Deterministic Signal Analysis, Spectral Estimation, and Statistical Diagnostics Core."""

import csv
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

import numpy as np
from scipy import signal as sp_signal
from scipy import stats as sp_stats

from astra_test.contracts.analysis import (
    CrossChannelCorrelationResult,
    RunAnalysisSummary,
    SignalStatisticsResult,
    SpectralAnalysisResult,
)
from astra_test.contracts.measurement import MeasurementRecord

logger = logging.getLogger("astra_test.analytics.analyzer")


class SignalAnalyzer:
    """
    Mathematical signal analysis engine implementing standard DAQ statistics,
    Welch Power Spectral Density (PSD) estimation, and cross-channel correlation.
    Strictly conforms to REQ-009 and Section 09 of the ASTRA-TEST Blueprint.
    """

    @staticmethod
    def compute_channel_statistics(records: Sequence[MeasurementRecord]) -> SignalStatisticsResult:
        """
        Calculates comprehensive summary statistics for a sequence of measurement records:
        - Mean, Sample Variance, Standard Deviation, RMS, Min, Max, Peak-to-Peak
        - Linear Regression Slope (Rate of Change in units/sec)
        - Median and Median Absolute Deviation (MAD)
        - Observed average sampling rate fs = 1/dt
        """
        if not records:
            raise ValueError("Cannot compute statistics on empty measurement records.")

        channel_id = records[0].channel_id
        sensor_id = records[0].sensor_id
        unit = records[0].engineering_unit

        # Extract values and timestamps
        y = np.array([r.engineering_value for r in records], dtype=np.float64)
        t_sources = [r.source_timestamp for r in records]
        n_samples = len(y)

        t_start = t_sources[0]
        t_end = t_sources[-1]
        duration_s = max(0.0, (t_end - t_start).total_seconds())

        # Observed sampling frequency fs = (N - 1) / duration
        if n_samples > 1 and duration_s > 0.0:
            observed_fs = float((n_samples - 1) / duration_s)
        else:
            observed_fs = 50.0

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
        )

    @staticmethod
    def compute_welch_psd(
        records: Sequence[MeasurementRecord],
        nperseg: int = 256,
        window: str = "hann",
    ) -> SpectralAnalysisResult:
        """
        Computes the Power Spectral Density (PSD) using Welch's averaged periodogram method:
        P_welch(f) = (1/K) * sum(|X_k(f)|^2)
        Documents frequency bins, peak dominant frequency, and sampling parameters.
        """
        if len(records) < 4:
            raise ValueError("At least 4 samples required to compute spectral PSD.")

        channel_id = records[0].channel_id
        unit = records[0].engineering_unit

        y = np.array([r.engineering_value for r in records], dtype=np.float64)
        t_sources = [r.source_timestamp for r in records]
        n_samples = len(y)

        duration_s = max(0.0, (t_sources[-1] - t_sources[0]).total_seconds())
        fs = float((n_samples - 1) / duration_s) if duration_s > 0 else 50.0

        # Adapt segment length if fewer samples than requested nperseg
        actual_nperseg = min(nperseg, n_samples)
        if actual_nperseg < 4:
            actual_nperseg = 4

        actual_noverlap = actual_nperseg // 2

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
            frequency_resolution_hz=freq_res,
            engineering_unit=unit,
        )

    @staticmethod
    def compute_cross_correlation(
        records_a: Sequence[MeasurementRecord],
        records_b: Sequence[MeasurementRecord],
    ) -> CrossChannelCorrelationResult:
        """
        Computes the pairwise Pearson correlation coefficient between two synchronized channels:
        rho_xy = Cov(x, y) / (sigma_x * sigma_y)
        Aligns records by matching sequence numbers.
        """
        if not records_a or not records_b:
            raise ValueError("Both record sequences must be non-empty for cross-channel correlation.")

        channel_a = records_a[0].channel_id
        channel_b = records_b[0].channel_id

        # Align by sequence_number
        dict_b = {r.sequence_number: r.engineering_value for r in records_b}
        aligned_pairs: list[tuple[float, float]] = []
        for ra in records_a:
            if ra.sequence_number in dict_b:
                aligned_pairs.append((ra.engineering_value, dict_b[ra.sequence_number]))

        if len(aligned_pairs) < 2:
            raise ValueError(f"Fewer than 2 synchronized sample pairs found between {channel_a} and {channel_b}.")

        x = np.array([p[0] for p in aligned_pairs], dtype=np.float64)
        y = np.array([p[1] for p in aligned_pairs], dtype=np.float64)

        std_x = np.std(x, ddof=1)
        std_y = np.std(y, ddof=1)

        if std_x < 1e-12 or std_y < 1e-12:
            rho = 0.0
        else:
            cov = np.cov(x, y, ddof=1)[0, 1]
            rho = float(cov / (std_x * std_y))
            rho = max(-1.0, min(1.0, rho))

        return CrossChannelCorrelationResult(
            channel_a=channel_a,
            channel_b=channel_b,
            correlation_coefficient=rho,
            sample_count=len(aligned_pairs),
        )

    @classmethod
    def analyze_run(
        cls,
        records_by_channel: dict[str, Sequence[MeasurementRecord]],
        run_id: str,
        nperseg: int = 256,
        window: str = "hann",
    ) -> RunAnalysisSummary:
        """
        Conducts a complete end-to-end signal analysis for an entire test run across all channels:
        - Per-channel statistics
        - Per-channel Welch PSD
        - Pairwise cross-channel correlation
        """
        channel_stats: dict[str, SignalStatisticsResult] = {}
        spectral_results: dict[str, SpectralAnalysisResult] = {}
        correlations: list[CrossChannelCorrelationResult] = []

        # 1. Per-channel statistics & PSD
        for cid, recs in records_by_channel.items():
            if recs:
                channel_stats[cid] = cls.compute_channel_statistics(recs)
                if len(recs) >= 4:
                    spectral_results[cid] = cls.compute_welch_psd(recs, nperseg=nperseg, window=window)

        # 2. Pairwise cross-channel correlations
        channels = list(records_by_channel.keys())
        for i in range(len(channels)):
            for j in range(i + 1, len(channels)):
                ca, cb = channels[i], channels[j]
                recs_a = records_by_channel.get(ca, [])
                recs_b = records_by_channel.get(cb, [])
                if recs_a and recs_b:
                    try:
                        corr = cls.compute_cross_correlation(recs_a, recs_b)
                        correlations.append(corr)
                    except ValueError:
                        pass

        return RunAnalysisSummary(
            run_id=run_id,
            channel_stats=channel_stats,
            spectral_results=spectral_results,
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
            writer.writerow(["# ASTRA-TEST Signal Analysis Summary"])
            writer.writerow(["Run ID", summary.run_id])
            writer.writerow(["Analyzed Timestamp", summary.analyzed_timestamp.isoformat()])
            writer.writerow(["Software Version", summary.software_version])
            writer.writerow([])

            # Section 1: Channel Summary Statistics
            writer.writerow(["--- CHANNEL SUMMARY STATISTICS ---"])
            writer.writerow([
                "channel_id",
                "sensor_id",
                "sample_count",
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
                    f"{st.sampling_rate_hz:.2f}",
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
            writer.writerow(["channel_id", "peak_frequency_hz", "peak_power", "resolution_hz", "window", "nperseg", "unit"])
            for spec in summary.spectral_results.values():
                writer.writerow([
                    spec.channel_id,
                    f"{spec.peak_frequency_hz:.2f}",
                    f"{spec.peak_power:.6e}",
                    f"{spec.frequency_resolution_hz:.2f}",
                    spec.window,
                    spec.nperseg,
                    f"{spec.engineering_unit}^2/Hz",
                ])
                rows_written += 1

            writer.writerow([])

            # Section 3: Pairwise Correlations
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
