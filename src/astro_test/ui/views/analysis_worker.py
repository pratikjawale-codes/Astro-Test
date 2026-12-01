"""Background Analysis Worker for Stage 7 Signal Analytics."""

import json
import logging
from pathlib import Path
from typing import Callable, Optional
from PySide6.QtCore import QThread, Signal

from astro_test.analytics.signal_analyzer import SignalAnalyzer
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.storage.direct_stream_sink import DirectStreamSink

logger = logging.getLogger("astro_test.ui.analysis_worker")


def _resolve_stream_file_path(
    repository,
    run_id: str,
    stream_dirs: Optional[list[Path]] = None,
) -> tuple[Optional[Path], list[str], Optional[object]]:
    """Finds any DirectStreamSink container file (.mf4/.parquet/.bin) associated with a run."""
    stream_path: Optional[Path] = None
    stream_channels: list[str] = []
    fallback_start = None

    try:
        run_rec = repository.get_run(run_id)
    except Exception:
        run_rec = None

    if run_rec is not None:
        fallback_start = getattr(run_rec, "start_time", None)
        snap_str = getattr(run_rec, "config_snapshot_json", None)
        if snap_str:
            try:
                snap = json.loads(snap_str)
                if isinstance(snap, dict):
                    raw_stream = snap.get("stream_file_path")
                    if raw_stream and Path(raw_stream).exists():
                        stream_path = Path(raw_stream)
                    raw_chs = snap.get("stream_channels")
                    if isinstance(raw_chs, list):
                        stream_channels = [str(c) for c in raw_chs]
            except (json.JSONDecodeError, TypeError, ValueError):
                pass

    if stream_path is None:
        search_dirs = list(stream_dirs or [])
        default_dir = Path("data/streams")
        if default_dir not in search_dirs:
            search_dirs.append(default_dir)
        for d in search_dirs:
            for ext in (".mf4", ".parquet", ".bin"):
                cand = Path(d) / f"{run_id}_stream{ext}"
                if cand.exists():
                    stream_path = cand
                    break
            if stream_path is not None:
                break

    return stream_path, stream_channels, fallback_start


def load_run_records_by_channel(
    repository,
    run_id: str,
    channel_ids: Optional[list[str]] = None,
    fallback_channel_ids: Optional[list[str]] = None,
    sample_limit: Optional[int] = None,
    stream_dirs: Optional[list[Path]] = None,
    progress_cb: Optional[Callable[[str, int, int], None]] = None,
) -> tuple[dict[str, list[MeasurementRecord]], bool]:
    """
    Loads per-channel MeasurementRecords for analysis, automatically preferring
    full-resolution DirectStreamSink (.mf4/.parquet/.bin) data over decimated SQLite rows.
    """
    channels = repository.get_channels(run_id)
    channel_map = {c.channel_id: c for c in channels} if channels else {}
    stream_path, stream_channels, fallback_start = _resolve_stream_file_path(
        repository=repository,
        run_id=run_id,
        stream_dirs=stream_dirs,
    )

    if channel_ids is not None:
        resolved_channel_ids = list(channel_ids)
    elif channels:
        resolved_channel_ids = [c.channel_id for c in channels]
    elif stream_channels:
        resolved_channel_ids = stream_channels
    elif fallback_channel_ids:
        resolved_channel_ids = list(fallback_channel_ids)
    else:
        resolved_channel_ids = ["CH-001", "CH-002", "CH-003", "CH-004"]

    records_by_channel: dict[str, list[MeasurementRecord]] = {}
    is_truncated = False
    total_channels = len(resolved_channel_ids)

    for idx, cid in enumerate(resolved_channel_ids):
        if progress_cb is not None:
            progress_cb(cid, idx, total_channels)

        db_recs = repository.get_raw_measurements(
            run_id=run_id,
            channel_id=cid,
            limit=sample_limit,
        )

        recs = db_recs
        if stream_path is not None:
            stream_recs = DirectStreamSink.load_channel_records(
                stream_path=stream_path,
                run_id=run_id,
                channel_id=cid,
                channel_config=channel_map.get(cid),
                limit=sample_limit,
                fallback_start_time=fallback_start,
            )
            if len(stream_recs) > len(db_recs):
                recs = stream_recs

        if recs:
            records_by_channel[cid] = recs
            if sample_limit is not None and len(recs) >= sample_limit:
                is_truncated = True

    return records_by_channel, is_truncated


class AnalysisWorker(QThread):
    """
    Executes heavy telemetry retrieval, mathematical statistics, FFT, Welch PSD,
    and cross-channel correlation on a dedicated background thread.
    Prevents UI thread freezing during analysis of large datasets (REQ-009).
    """

    started_analysis = Signal(str)  # run_id
    progress = Signal(str, int)  # status_message, percent
    finished_analysis = Signal(object, object, bool)  # (RunAnalysisSummary, records_by_channel, is_truncated)
    failed_analysis = Signal(str)  # error_message

    def __init__(
        self,
        repository,
        run_id: str,
        channel_ids: list[str] | None = None,
        nperseg: int = 256,
        window: str = "hann",
        overlap_ratio: float = 0.5,
        fft_window: str = "boxcar",
        filter_invalid: bool = True,
        sample_limit: int | None = None,
        use_canonical_si: bool = False,
        stream_dirs: list[Path] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.repository = repository
        self.run_id = run_id
        self.channel_ids = channel_ids
        self.nperseg = nperseg
        self.window = window
        self.overlap_ratio = overlap_ratio
        self.fft_window = fft_window
        self.filter_invalid = filter_invalid
        self.sample_limit = sample_limit
        self.use_canonical_si = use_canonical_si
        self.stream_dirs = stream_dirs

    def run(self) -> None:
        """Executes repository queries and mathematical signal analysis off the GUI thread."""
        try:
            self.started_analysis.emit(self.run_id)
            self.progress.emit(f"Querying channels and measurements for run {self.run_id}...", 5)

            def _emit_channel_progress(cid: str, idx: int, total_channels: int) -> None:
                pct = 10 + int((idx / max(1, total_channels)) * 50)
                self.progress.emit(f"Loading raw records for channel {cid}...", pct)

            records_by_channel, is_truncated = load_run_records_by_channel(
                repository=self.repository,
                run_id=self.run_id,
                channel_ids=self.channel_ids,
                sample_limit=self.sample_limit,
                stream_dirs=self.stream_dirs,
                progress_cb=_emit_channel_progress,
            )

            if not records_by_channel:
                self.failed_analysis.emit(f"No measurement records found in database for run '{self.run_id}'.")
                return

            self.progress.emit("Computing signal statistics, FFT, and Welch PSD...", 65)

            summary = SignalAnalyzer.analyze_run(
                records_by_channel=records_by_channel,
                run_id=self.run_id,
                nperseg=self.nperseg,
                window=self.window,
                overlap_ratio=self.overlap_ratio,
                fft_window=self.fft_window,
                filter_invalid=self.filter_invalid,
                is_truncated=is_truncated,
                use_canonical_si=self.use_canonical_si,
            )

            self.progress.emit("Persisting analysis results to database...", 85)
            try:
                self.repository.save_analysis_summary(summary)
            except Exception as exc:
                logger.warning("Could not persist analysis summary to DB: %s", exc)

            self.progress.emit("Analysis complete!", 100)
            self.finished_analysis.emit(summary, records_by_channel, is_truncated)

        except Exception as exc:
            logger.error("AnalysisWorker failed on run %s: %s", self.run_id, exc, exc_info=True)
            self.failed_analysis.emit(str(exc))
