"""Background Analysis Worker for Stage 7 Signal Analytics."""

import logging
from typing import Sequence
from PySide6.QtCore import QThread, Signal

from astra_test.analytics.signal_analyzer import SignalAnalyzer
from astra_test.contracts.analysis import RunAnalysisSummary
from astra_test.contracts.measurement import MeasurementRecord

logger = logging.getLogger("astra_test.ui.analysis_worker")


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

    def run(self) -> None:
        """Executes repository queries and mathematical signal analysis off the GUI thread."""
        try:
            self.started_analysis.emit(self.run_id)
            self.progress.emit(f"Querying channels and measurements for run {self.run_id}...", 5)

            # 1. Resolve channel IDs off the GUI thread
            if self.channel_ids is not None:
                resolved_channel_ids = self.channel_ids
            else:
                channels = self.repository.get_channels(self.run_id)
                if channels:
                    resolved_channel_ids = [c.channel_id for c in channels]
                else:
                    resolved_channel_ids = ["CH-001", "CH-002", "CH-003", "CH-004"]

            records_by_channel: dict[str, list[MeasurementRecord]] = {}
            total_channels = len(resolved_channel_ids)
            is_truncated = False

            for idx, cid in enumerate(resolved_channel_ids):
                pct = 10 + int((idx / max(1, total_channels)) * 50)
                self.progress.emit(f"Loading raw records for channel {cid}...", pct)

                recs = self.repository.get_raw_measurements(
                    run_id=self.run_id,
                    channel_id=cid,
                    limit=self.sample_limit,
                )
                if recs:
                    records_by_channel[cid] = recs
                    if self.sample_limit is not None and len(recs) >= self.sample_limit:
                        is_truncated = True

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
