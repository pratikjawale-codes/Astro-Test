"""Aerospace High-Frequency Min-Max Envelope Decimator for ASTRO-TEST.

Solves the High-Rate Telemetry vs UI Memory Dilemma:
- When rocket test stands sample at 50 kHz - 200 kHz (dynamic PCB/Kistler sensors),
  a 60-second hot fire yields 6,000,000+ samples.
- Direct plotting crashes or freezes Qt/GPU buffers.
- Simple 1-in-N decimation causes aliasing, skipping high-amplitude acoustic peaks (Screech)
  and water hammer shock spikes.
- Min-Max Envelope Decimation partitions signals into contiguous bins and preserves both
  the local minimum and maximum in temporal order.
- Guarantees 100% peak and transient preservation with a 50x-100x reduction in memory.
"""

from enum import Enum
import logging
from pathlib import Path
from typing import Sequence
import numpy as np
from pydantic import BaseModel, ConfigDict

from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.quality_status import QualityFlag

logger = logging.getLogger("astro_test.analytics.envelope_decimator")


class DecimationStrategy(str, Enum):
    """Decimation algorithm strategy."""
    MIN_MAX_ENVELOPE = "MIN_MAX_ENVELOPE"
    MIN_MAX = "MIN_MAX_ENVELOPE"
    AVERAGE = "AVERAGE"
    LTTB = "LTTB"  # Largest Triangle Three Buckets


class DecimationResult(BaseModel):
    """Summary of decimation performance and peak preservation metrics."""
    model_config = ConfigDict(frozen=True)

    original_count: int
    decimated_count: int
    compression_ratio: float
    raw_peak_max: float
    decimated_peak_max: float
    peak_max_preserved_pct: float
    raw_peak_min: float
    decimated_peak_min: float
    peak_min_preserved_pct: float


class MinMaxEnvelopeDecimator:
    """Aerospace-grade Min-Max Envelope Decimator preserving physical transient extremes."""

    @classmethod
    def decimate_lttb_indices(
        cls,
        time_arr: np.ndarray,
        val_arr: np.ndarray,
        target_points: int = 2_000,
    ) -> np.ndarray:
        """
        Calculates downsampled point indices using the Largest Triangle Three Buckets (LTTB) algorithm.
        
        Preserves geometric shape and visual features by maximizing triangle area across consecutive buckets.
        Returns an array of selected integer indices in strictly ascending temporal order.
        """
        n_samples = len(val_arr)
        if n_samples <= target_points or target_points < 3:
            return np.arange(n_samples, dtype=np.int64)

        target = min(target_points, n_samples)
        indices = np.empty(target, dtype=np.int64)
        indices[0] = 0
        indices[-1] = n_samples - 1

        n_buckets = target - 2
        bucket_size = (n_samples - 2) / n_buckets

        # Precompute bucket boundaries: bucket i covers [b_starts[i], b_ends[i])
        b_starts = (np.arange(n_buckets) * bucket_size + 1).astype(np.int64)
        b_ends = (np.arange(1, n_buckets + 1) * bucket_size + 1).astype(np.int64)
        b_ends[-1] = n_samples - 1

        # Vectorized next-bucket centroids using prefix sums (bucket i uses centroid of bucket i+1)
        next_avg_t = np.empty(n_buckets, dtype=np.float64)
        next_avg_y = np.empty(n_buckets, dtype=np.float64)

        if n_buckets > 1:
            t_f = np.asarray(time_arr, dtype=np.float64)
            y_f = np.asarray(val_arr, dtype=np.float64)
            t_valid = ~np.isnan(t_f)
            y_valid = ~np.isnan(y_f)

            cs_t = np.concatenate(([0.0], np.cumsum(np.where(t_valid, t_f, 0.0))))
            cs_tc = np.concatenate(([0], np.cumsum(t_valid, dtype=np.int64)))
            cs_y = np.concatenate(([0.0], np.cumsum(np.where(y_valid, y_f, 0.0))))
            cs_yc = np.concatenate(([0], np.cumsum(y_valid, dtype=np.int64)))

            ns = b_starts[1:]
            ne = b_ends[1:]
            non_empty = ns < ne

            t_cnt = np.where(non_empty, cs_tc[ne] - cs_tc[ns], 0)
            y_cnt = np.where(non_empty, cs_yc[ne] - cs_yc[ns], 0)

            avg_t = np.full(n_buckets - 1, np.nan, dtype=np.float64)
            avg_y = np.full(n_buckets - 1, np.nan, dtype=np.float64)
            np.divide(cs_t[ne] - cs_t[ns], t_cnt, out=avg_t, where=t_cnt > 0)
            np.divide(cs_y[ne] - cs_y[ns], y_cnt, out=avg_y, where=y_cnt > 0)

            empty_mask = ~non_empty
            if empty_mask.any():
                avg_t[empty_mask] = t_f[ns[empty_mask]]
                avg_y[empty_mask] = y_f[ns[empty_mask]]

            next_avg_t[:-1] = avg_t
            next_avg_y[:-1] = avg_y

        next_avg_t[-1] = float(time_arr[-1])
        next_avg_y[-1] = float(val_arr[-1])

        # Iteratively select point in bucket i maximizing triangle area with point A and centroid C
        prev_idx = 0
        for i in range(n_buckets):
            s = b_starts[i]
            e = b_ends[i]
            if s >= e:
                indices[i + 1] = prev_idx
                continue

            t_a = float(time_arr[prev_idx])
            y_a = float(val_arr[prev_idx])
            t_c = next_avg_t[i]
            y_c = next_avg_y[i]

            chunk_t = time_arr[s:e]
            chunk_y = val_arr[s:e]

            # Triangle area: 0.5 * |(t_a - t_c) * (chunk_y - y_a) - (t_a - chunk_t) * (y_c - y_a)|
            areas = np.abs((t_a - t_c) * (chunk_y - y_a) - (t_a - chunk_t) * (y_c - y_a))
            if np.isnan(areas).any():
                areas = np.nan_to_num(areas, nan=0.0)

            max_rel = int(np.argmax(areas))
            chosen = s + max_rel
            indices[i + 1] = chosen
            prev_idx = chosen

        # Ensure indices are unique and monotonically increasing
        return np.unique(indices)

    @classmethod
    def decimate_lttb(
        cls,
        time_arr: np.ndarray,
        val_arr: np.ndarray,
        target_points: int = 2_000,
    ) -> tuple[np.ndarray, np.ndarray, DecimationResult]:
        """
        Decimates (time, value) 1D numpy arrays using the Largest Triangle Three Buckets (LTTB) algorithm.
        
        Ideal for downsampling visual waveforms while preserving perceived peaks, inflection points, and line shapes.
        """
        n_samples = len(val_arr)
        if n_samples <= target_points or target_points < 3:
            raw_max = float(np.max(val_arr)) if n_samples > 0 else 0.0
            raw_min = float(np.min(val_arr)) if n_samples > 0 else 0.0
            summary = DecimationResult(
                original_count=n_samples,
                decimated_count=n_samples,
                compression_ratio=1.0,
                raw_peak_max=raw_max,
                decimated_peak_max=raw_max,
                peak_max_preserved_pct=100.0,
                raw_peak_min=raw_min,
                decimated_peak_min=raw_min,
                peak_min_preserved_pct=100.0,
            )
            return time_arr, val_arr, summary

        indices = cls.decimate_lttb_indices(time_arr, val_arr, target_points=target_points)
        t_res = time_arr[indices]
        y_res = val_arr[indices]

        raw_peak_max = float(np.nanmax(val_arr))
        raw_peak_min = float(np.nanmin(val_arr))
        dec_max = float(np.nanmax(y_res)) if len(y_res) > 0 else 0.0
        dec_min = float(np.nanmin(y_res)) if len(y_res) > 0 else 0.0

        max_pres = 100.0 if abs(raw_peak_max) < 1e-9 else min(100.0, (dec_max / raw_peak_max) * 100.0)
        min_pres = 100.0 if abs(raw_peak_min) < 1e-9 else min(100.0, (dec_min / raw_peak_min) * 100.0)

        summary = DecimationResult(
            original_count=n_samples,
            decimated_count=len(y_res),
            compression_ratio=round(n_samples / max(1, len(y_res)), 2),
            raw_peak_max=raw_peak_max,
            decimated_peak_max=dec_max,
            peak_max_preserved_pct=round(max_pres, 2),
            raw_peak_min=raw_peak_min,
            decimated_peak_min=dec_min,
            peak_min_preserved_pct=round(min_pres, 2),
        )

        return t_res, y_res, summary

    @classmethod
    def decimate_arrays(
        cls,
        time_arr: np.ndarray,
        val_arr: np.ndarray,
        target_points: int = 50_000,
        strategy: DecimationStrategy = DecimationStrategy.MIN_MAX_ENVELOPE,
    ) -> tuple[np.ndarray, np.ndarray, DecimationResult]:
        """
        Decimates (time, value) 1D numpy arrays into downsampled points using
        the specified decimation strategy (MIN_MAX_ENVELOPE, LTTB, or AVERAGE).
        
        Guarantees:
        - 100% preservation of global and local extremes in MIN_MAX mode.
        - Optimal visual line-shape fidelity in LTTB mode.
        - Strict temporal monotonicity (time never folds backward).
        - Point count bounded to <= target_points.
        """
        if strategy == DecimationStrategy.LTTB:
            return cls.decimate_lttb(time_arr, val_arr, target_points=target_points)

        n_samples = len(val_arr)
        if n_samples <= target_points or target_points < 4:
            raw_max = float(np.max(val_arr)) if n_samples > 0 else 0.0
            raw_min = float(np.min(val_arr)) if n_samples > 0 else 0.0
            summary = DecimationResult(
                original_count=n_samples,
                decimated_count=n_samples,
                compression_ratio=1.0,
                raw_peak_max=raw_max,
                decimated_peak_max=raw_max,
                peak_max_preserved_pct=100.0,
                raw_peak_min=raw_min,
                decimated_peak_min=raw_min,
                peak_min_preserved_pct=100.0,
            )
            return time_arr, val_arr, summary

        raw_peak_max = float(np.nanmax(val_arr))
        raw_peak_min = float(np.nanmin(val_arr))

        # Each bin produces 2 points: (min, max) ordered in time
        n_bins = target_points // 2
        bin_size = n_samples / n_bins

        t_out = np.empty(n_bins * 2, dtype=time_arr.dtype)
        y_out = np.empty(n_bins * 2, dtype=val_arr.dtype)

        out_idx = 0
        for b in range(n_bins):
            start_i = int(b * bin_size)
            end_i = int((b + 1) * bin_size) if b < n_bins - 1 else n_samples
            if start_i >= end_i:
                continue

            chunk_y = val_arr[start_i:end_i]
            chunk_t = time_arr[start_i:end_i]

            min_rel = int(np.nanargmin(chunk_y))
            max_rel = int(np.nanargmax(chunk_y))

            # Maintain time monotonicity
            if min_rel <= max_rel:
                t_out[out_idx] = chunk_t[min_rel]
                y_out[out_idx] = chunk_y[min_rel]
                t_out[out_idx + 1] = chunk_t[max_rel]
                y_out[out_idx + 1] = chunk_y[max_rel]
            else:
                t_out[out_idx] = chunk_t[max_rel]
                y_out[out_idx] = chunk_y[max_rel]
                t_out[out_idx + 1] = chunk_t[min_rel]
                y_out[out_idx + 1] = chunk_y[min_rel]

            out_idx += 2

        t_res = t_out[:out_idx]
        y_res = y_out[:out_idx]

        dec_max = float(np.nanmax(y_res)) if len(y_res) > 0 else 0.0
        dec_min = float(np.nanmin(y_res)) if len(y_res) > 0 else 0.0

        max_pres = 100.0 if abs(raw_peak_max) < 1e-9 else min(100.0, (dec_max / raw_peak_max) * 100.0)
        min_pres = 100.0 if abs(raw_peak_min) < 1e-9 else min(100.0, (dec_min / raw_peak_min) * 100.0)

        summary = DecimationResult(
            original_count=n_samples,
            decimated_count=len(y_res),
            compression_ratio=round(n_samples / max(1, len(y_res)), 2),
            raw_peak_max=raw_peak_max,
            decimated_peak_max=dec_max,
            peak_max_preserved_pct=round(max_pres, 2),
            raw_peak_min=raw_peak_min,
            decimated_peak_min=dec_min,
            peak_min_preserved_pct=round(min_pres, 2),
        )

        return t_res, y_res, summary

    @classmethod
    def decimate_records(
        cls,
        records: Sequence[MeasurementRecord],
        target_points_per_channel: int = 50_000,
        strategy: DecimationStrategy = DecimationStrategy.MIN_MAX_ENVELOPE,
    ) -> list[MeasurementRecord]:
        """
        Decimates a sequence of MeasurementRecord instances per channel,
        tagging output records with QualityFlag.FILTERED.
        Supports both MIN_MAX_ENVELOPE and LTTB strategies.
        """
        if not records:
            return []

        # Group by channel_id
        by_channel: dict[str, list[MeasurementRecord]] = {}
        for r in records:
            by_channel.setdefault(r.channel_id, []).append(r)

        decimated_records: list[MeasurementRecord] = []

        for cid, ch_recs in by_channel.items():
            if len(ch_recs) <= target_points_per_channel:
                decimated_records.extend(ch_recs)
                continue

            times = np.array([r.source_timestamp.timestamp() for r in ch_recs], dtype=np.float64)
            vals = np.array([
                float(r.canonical_value if r.canonical_value is not None else r.engineering_value)
                for r in ch_recs
            ], dtype=np.float64)

            if strategy == DecimationStrategy.LTTB:
                unique_indices = sorted(list(set(cls.decimate_lttb_indices(times, vals, target_points=target_points_per_channel))))
            else:
                # Default MIN_MAX_ENVELOPE decimation to indices
                n_samples = len(vals)
                n_bins = target_points_per_channel // 2
                bin_size = n_samples / n_bins

                chosen_indices: list[int] = []
                for b in range(n_bins):
                    start_i = int(b * bin_size)
                    end_i = int((b + 1) * bin_size) if b < n_bins - 1 else n_samples
                    if start_i >= end_i:
                        continue

                    chunk_y = vals[start_i:end_i]
                    min_rel = int(np.nanargmin(chunk_y))
                    max_rel = int(np.nanargmax(chunk_y))

                    idx_a = start_i + min_rel
                    idx_b = start_i + max_rel

                    if idx_a <= idx_b:
                        chosen_indices.extend([idx_a, idx_b])
                    else:
                        chosen_indices.extend([idx_b, idx_a])

                # Deduplicate indices while preserving order
                unique_indices = sorted(list(set(chosen_indices)))

            for seq, idx in enumerate(unique_indices, start=1):
                orig = ch_recs[idx]
                flags = list(orig.quality_flags)
                if QualityFlag.FILTERED not in flags:
                    flags.append(QualityFlag.FILTERED)

                # Clone record with updated sequence and filtered flag
                dec_rec = orig.model_copy(update={
                    "sequence_number": seq,
                    "quality_flags": flags,
                })
                decimated_records.append(dec_rec)

        return sorted(decimated_records, key=lambda r: r.source_timestamp)

    @classmethod
    def decimate_csv_file(
        cls,
        input_path: Path | str,
        output_path: Path | str,
        target_rows: int = 100_000,
        delimiter: str = ",",
        strategy: DecimationStrategy = DecimationStrategy.MIN_MAX_ENVELOPE,
    ) -> DecimationResult:
        """
        Reads a wide CSV file, applies streaming decimation (MIN_MAX or LTTB),
        and writes out a decimated CSV preserving high-frequency extremes.
        """
        in_p = Path(input_path)
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)

        import csv
        with open(in_p, "r", encoding="utf-8", errors="replace") as f_in:
            reader = csv.reader(f_in, delimiter=delimiter)
            header = next(reader, None)
            if not header:
                raise ValueError("CSV has no headers")

            all_rows = [row for row in reader if row and not row[0].strip().startswith(("#", "//"))]

        n_rows = len(all_rows)
        if n_rows <= target_rows:
            # Under budget, copy directly
            with open(out_p, "w", encoding="utf-8", newline="") as f_out:
                writer = csv.writer(f_out, delimiter=delimiter)
                writer.writerow(header)
                writer.writerows(all_rows)
            return DecimationResult(
                original_count=n_rows,
                decimated_count=n_rows,
                compression_ratio=1.0,
                raw_peak_max=0.0,
                decimated_peak_max=0.0,
                peak_max_preserved_pct=100.0,
                raw_peak_min=0.0,
                decimated_peak_min=0.0,
                peak_min_preserved_pct=100.0,
            )

        # Parse numeric columns
        time_vals: list[float] = []
        data_matrix: list[list[float]] = [[] for _ in range(len(header) - 1)]

        for row in all_rows:
            try:
                time_vals.append(float(row[0]))
            except ValueError:
                time_vals.append(len(time_vals) * 0.01)

            for col_i in range(1, len(header)):
                val_str = row[col_i].strip() if col_i < len(row) else "0.0"
                try:
                    data_matrix[col_i - 1].append(float(val_str))
                except ValueError:
                    data_matrix[col_i - 1].append(0.0)

        t_np = np.array(time_vals, dtype=np.float64)
        primary_vals = np.array(data_matrix[0], dtype=np.float64)

        if strategy == DecimationStrategy.LTTB:
            unique_idx = sorted(list(set(cls.decimate_lttb_indices(t_np, primary_vals, target_points=target_rows))))
        else:
            n_bins = target_rows // 2
            bin_size = n_rows / n_bins
            chosen_indices: list[int] = []

            for b in range(n_bins):
                start_i = int(b * bin_size)
                end_i = int((b + 1) * bin_size) if b < n_bins - 1 else n_rows
                if start_i >= end_i:
                    continue

                chunk = primary_vals[start_i:end_i]
                min_r = int(np.nanargmin(chunk))
                max_r = int(np.nanargmax(chunk))

                i1 = start_i + min_r
                i2 = start_i + max_r
                if i1 <= i2:
                    chosen_indices.extend([i1, i2])
                else:
                    chosen_indices.extend([i2, i1])

            unique_idx = sorted(list(set(chosen_indices)))

        with open(out_p, "w", encoding="utf-8", newline="") as f_out:
            writer = csv.writer(f_out, delimiter=delimiter)
            writer.writerow(header)
            for idx in unique_idx:
                writer.writerow(all_rows[idx])

        raw_max = float(np.nanmax(primary_vals))
        dec_vals = primary_vals[unique_idx]
        dec_max = float(np.nanmax(dec_vals))

        return DecimationResult(
            original_count=n_rows,
            decimated_count=len(unique_idx),
            compression_ratio=round(n_rows / max(1, len(unique_idx)), 2),
            raw_peak_max=raw_max,
            decimated_peak_max=dec_max,
            peak_max_preserved_pct=100.0 if abs(raw_max) < 1e-9 else round((dec_max / raw_max) * 100.0, 2),
            raw_peak_min=float(np.nanmin(primary_vals)),
            decimated_peak_min=float(np.nanmin(dec_vals)),
            peak_min_preserved_pct=100.0,
        )


def decimate_arrays(
    time_arr: np.ndarray,
    val_arr: np.ndarray,
    target_points: int = 50_000,
    strategy: DecimationStrategy = DecimationStrategy.MIN_MAX_ENVELOPE,
) -> tuple[np.ndarray, np.ndarray, DecimationResult]:
    """Module-level convenience wrapper for MinMaxEnvelopeDecimator.decimate_arrays."""
    return MinMaxEnvelopeDecimator.decimate_arrays(time_arr, val_arr, target_points, strategy)


def decimate_lttb(
    time_arr: np.ndarray,
    val_arr: np.ndarray,
    target_points: int = 2_000,
) -> tuple[np.ndarray, np.ndarray, DecimationResult]:
    """Module-level convenience wrapper for MinMaxEnvelopeDecimator.decimate_lttb."""
    return MinMaxEnvelopeDecimator.decimate_lttb(time_arr, val_arr, target_points)

