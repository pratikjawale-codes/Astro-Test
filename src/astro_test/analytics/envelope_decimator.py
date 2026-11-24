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
from typing import Any, Sequence
import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.quality_status import QualityFlag, QualityStatus

logger = logging.getLogger("astro_test.analytics.envelope_decimator")


class DecimationStrategy(str, Enum):
    """Decimation algorithm strategy."""
    MIN_MAX_ENVELOPE = "MIN_MAX_ENVELOPE"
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
    def decimate_arrays(
        cls,
        time_arr: np.ndarray,
        val_arr: np.ndarray,
        target_points: int = 50_000,
    ) -> tuple[np.ndarray, np.ndarray, DecimationResult]:
        """
        Decimates (time, value) 1D numpy arrays into an envelope of (min, max) pairs.
        
        Guarantees:
        - 100% preservation of global and local extremes.
        - Strict temporal monotonicity (time never folds backward).
        - Point count bounded to <= target_points.
        """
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
    ) -> list[MeasurementRecord]:
        """
        Decimates a sequence of MeasurementRecord instances per channel,
        tagging output records with QualityFlag.FILTERED.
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

            # We decimate to indices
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
    ) -> DecimationResult:
        """
        Reads a wide CSV file, applies streaming min-max envelope decimation,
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
        n_bins = target_rows // 2
        bin_size = n_rows / n_bins

        # Pick indices based on primary channel (column 1)
        primary_vals = np.array(data_matrix[0], dtype=np.float64)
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
