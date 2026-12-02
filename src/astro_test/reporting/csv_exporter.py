"""Standardized Telemetry CSV Bundle Exporter (Stage 8).

Implements REQ-REP-002, NFR-004 (Reproducibility & Traceability), and NFR-005 (Auditability).
Exports 100% schema-faithful CSV telemetry datasets and zip archive bundles with cryptographic manifests.
"""

import csv
import hashlib
import json
import logging
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from astro_test.analytics.signal_analyzer import SignalAnalyzer
from astro_test.contracts.analysis import RunAnalysisSummary
from astro_test.contracts.audit import AuditEvent
from astro_test.contracts.channel import ChannelConfig
from astro_test.contracts.event import EventRecord
from astro_test.contracts.measurement import DerivedMeasurementRecord, MeasurementRecord
from astro_test.contracts.ml import MLEvaluationMetrics
from astro_test.contracts.report import ReportConfig, ReportManifest
from astro_test.contracts.run import TestRunRecord
from astro_test.storage.repository import TelemetryRepository

logger = logging.getLogger("astro_test.reporting.csv")


class CSVBundleExporter:
    """
    Exports comprehensive, audit-ready CSV telemetry bundles.
    Guarantees 100% row and column fidelity with SQLite persistence.
    """

    def __init__(self, repository: TelemetryRepository) -> None:
        self.repository = repository

    def export_bundle(self, run_id: str, config: ReportConfig) -> ReportManifest:
        """
        Exports all telemetry, metadata, events, derived signals, and statistics
        for run_id into a standardized CSV bundle (zip archive or directory).
        """
        run = self.repository.get_run(run_id)
        if not run:
            raise ValueError(f"Run ID '{run_id}' not found in local database.")

        channels = self.repository.get_channels(run_id)
        events = self.repository.get_events_for_run(run_id)
        derived_measurements = self.repository.get_derived_measurements(run_id)
        audit_logs = self.repository.get_audit_logs_for_run(run_id, limit=None)
        ml_evaluations = self.repository.get_ml_evaluations(run_id)

        # Retrieve raw records per channel
        records_by_channel: dict[str, list[MeasurementRecord]] = {}
        for ch in channels:
            records_by_channel[ch.channel_id] = self.repository.get_raw_measurements(run_id, ch.channel_id)

        all_raw_records: list[MeasurementRecord] = []
        for ch_recs in records_by_channel.values():
            all_raw_records.extend(ch_recs)

        # Sort all raw records deterministically by channel_id and sequence_number
        all_raw_records.sort(key=lambda r: (r.channel_id, r.sequence_number))
        total_records = len(all_raw_records)

        # Retrieve or calculate analysis statistics
        summary = self.repository.get_analysis_summary(run_id)
        if not summary and total_records > 0:
            try:
                summary = SignalAnalyzer.analyze_run(records_by_channel, run_id)
            except Exception as e:
                logger.warning("Could not compute analysis summary for CSV bundle: %s", e)
                summary = None

        gen_timestamp = datetime.now(timezone.utc)
        ts_slug = gen_timestamp.strftime("%Y%m%d_%H%M%S")

        # Resolve destination path
        if config.output_path:
            out_target = Path(config.output_path)
        else:
            export_dir = Path("exports") / run_id
            export_dir.mkdir(parents=True, exist_ok=True)
            out_target = export_dir / f"ASTRO_Bundle_{run_id}_{ts_slug}.zip"

        out_target.parent.mkdir(parents=True, exist_ok=True)

        with tempfile.TemporaryDirectory() as tmp_dir:
            temp_path = Path(tmp_dir)

            # 1. run_provenance.csv
            self._write_run_provenance_csv(temp_path / "run_provenance.csv", run, config, gen_timestamp)

            # 2. channels.csv
            self._write_channels_csv(temp_path / "channels.csv", channels)

            # 3. measurements_raw.csv (100% schema fidelity)
            self._write_raw_measurements_csv(temp_path / "measurements_raw.csv", all_raw_records)

            # 4. measurements_derived.csv (100% schema fidelity)
            self._write_derived_measurements_csv(temp_path / "measurements_derived.csv", derived_measurements)

            # 5. events.csv (100% schema fidelity)
            self._write_events_csv(temp_path / "events.csv", events)

            # 6. signal_statistics.csv
            self._write_statistics_csv(temp_path / "signal_statistics.csv", summary)

            # 7. audit_log.csv
            self._write_audit_log_csv(temp_path / "audit_log.csv", audit_logs)

            # 8. ml_evaluations.csv (if any evaluations exist)
            if ml_evaluations:
                self._write_ml_evaluations_csv(temp_path / "ml_evaluations.csv", ml_evaluations)

            # 9. manifest.json
            self._write_manifest_json(
                manifest_path=temp_path / "manifest.json",
                bundle_files=list(temp_path.glob("*.csv")),
                run=run,
                config=config,
                gen_timestamp=gen_timestamp,
                total_records=total_records,
                derived_count=len(derived_measurements),
                event_count=len(events),
                audit_count=len(audit_logs),
                ml_eval_count=len(ml_evaluations),
            )

            # Package to target (ZIP archive or folder copy)
            if out_target.suffix.lower() == ".zip":
                with zipfile.ZipFile(out_target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                    for f in sorted(temp_path.iterdir()):
                        if f.is_file():
                            zf.write(f, arcname=f.name)
            else:
                out_target.mkdir(parents=True, exist_ok=True)
                for f in temp_path.iterdir():
                    if f.is_file():
                        (out_target / f.name).write_bytes(f.read_bytes())

        # Checksum and byte size of final artifact
        if out_target.is_file():
            bundle_bytes = out_target.read_bytes()
            sha256_hash = hashlib.sha256(bundle_bytes).hexdigest()
            file_size = len(bundle_bytes)
        else:
            # Directory export: manifest checksum
            manifest_file = out_target / "manifest.json"
            bundle_bytes = manifest_file.read_bytes() if manifest_file.exists() else b""
            sha256_hash = hashlib.sha256(bundle_bytes).hexdigest()
            file_size = sum(f.stat().st_size for f in out_target.glob("*") if f.is_file())

        # Extract source hashes from run if available
        source_hashes = list(getattr(run, "source_file_hashes", []) or [])
        source_path_val = getattr(run, "source_file_path", None)
        archived_path_val = getattr(run, "archived_source_path", None)
        if (not source_hashes or not source_path_val or not archived_path_val) and run.config_snapshot_json:
            try:
                snap = json.loads(run.config_snapshot_json)
                if isinstance(snap, dict):
                    if not source_hashes:
                        source_hashes = snap.get("source_file_hashes", []) or []
                    if not source_path_val:
                        source_path_val = snap.get("source_file_path")
                    if not archived_path_val:
                        archived_path_val = snap.get("archived_source_path")
            except Exception:
                pass

        manifest = ReportManifest(
            run_id=run_id,
            file_path=str(out_target.resolve()),
            file_type="CSV_BUNDLE",
            file_size_bytes=file_size,
            sha256_checksum=sha256_hash,
            generated_timestamp=gen_timestamp,
            operator=config.operator,
            software_version=run.software_version or "0.1.0",
            total_records=total_records,
            is_synthetic=run.is_synthetic,
            source_file_hashes=source_hashes,
            source_file_path=source_path_val,
            archived_source_path=archived_path_val,
            original_source_path=source_path_val,
        )

        # Immutable Audit Log
        audit_event = AuditEvent(
            actor=config.operator,
            action="EXPORT_CSV_BUNDLE",
            object_type="CSV_BUNDLE",
            object_id=sha256_hash,
            timestamp=gen_timestamp,
            reason=f"Exported CSV telemetry bundle for run '{run_id}' ({file_size} bytes)",
        )
        self.repository.log_audit(audit_event)

        # Persist report manifest in SQLite
        self.repository.save_report_manifest(manifest)
        logger.info("CSV telemetry bundle exported: %s (SHA-256: %s)", out_target, sha256_hash[:12])

        return manifest

    def _write_run_provenance_csv(
        self,
        path: Path,
        run: TestRunRecord,
        config: ReportConfig,
        gen_timestamp: datetime,
    ) -> None:
        if run.is_synthetic:
            disclaimer = "SYNTHETIC — NOT ASTROBASE DATA • MONITORING ONLY • NO ACTUATION"
        else:
            disclaimer = "IMPORTED TELEMETRY DATA • PRESERVED PROVENANCE • MONITORING ONLY • NO ACTUATION AUTHORITY"

        source_hashes = list(getattr(run, "source_file_hashes", []) or [])
        source_path_val = getattr(run, "source_file_path", None)
        archived_path_val = getattr(run, "archived_source_path", None)
        if (not source_hashes or not source_path_val or not archived_path_val) and run.config_snapshot_json:
            try:
                snap = json.loads(run.config_snapshot_json)
                if isinstance(snap, dict):
                    if not source_hashes:
                        source_hashes = snap.get("source_file_hashes", []) or []
                    if not source_path_val:
                        source_path_val = snap.get("source_file_path")
                    if not archived_path_val:
                        archived_path_val = snap.get("archived_source_path")
            except Exception:
                pass
        src_hashes_str = ";".join(source_hashes) if source_hashes else ""

        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow([
                "run_id",
                "name",
                "operator",
                "test_plan_version",
                "software_version",
                "status",
                "start_time",
                "end_time",
                "total_samples",
                "total_missing",
                "total_duplicates",
                "total_events",
                "notes",
                "is_synthetic",
                "source_file_hashes",
                "source_file_path",
                "archived_source_path",
                "exported_timestamp",
                "disclaimer",
            ])
            writer.writerow([
                run.run_id,
                run.name,
                config.operator or run.operator,
                run.test_plan_version,
                run.software_version or "0.1.0",
                run.status.value,
                run.start_time.isoformat() if run.start_time else "",
                run.end_time.isoformat() if run.end_time else "",
                run.total_samples,
                run.total_missing,
                run.total_duplicates,
                run.total_events,
                run.notes or "",
                1 if run.is_synthetic else 0,
                src_hashes_str,
                source_path_val or "",
                archived_path_val or "",
                gen_timestamp.isoformat(),
                disclaimer,
            ])

    def _write_channels_csv(self, path: Path, channels: list[ChannelConfig]) -> None:
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow([
                "channel_id",
                "label",
                "quantity",
                "raw_unit",
                "engineering_unit",
                "canonical_unit",
                "expected_rate_hz",
                "min_range",
                "max_range",
                "sensor_id",
                "source_adapter",
                "calibration_version",
                "enabled",
                "is_synthetic",
            ])
            for ch in channels:
                writer.writerow([
                    ch.channel_id,
                    ch.label,
                    ch.quantity,
                    ch.raw_unit,
                    ch.engineering_unit,
                    ch.canonical_unit or "",
                    ch.expected_rate_hz,
                    ch.min_range,
                    ch.max_range,
                    ch.sensor_id,
                    ch.source_adapter,
                    ch.calibration_version,
                    1 if ch.enabled else 0,
                    1 if ch.is_synthetic else 0,
                ])

    def _write_raw_measurements_csv(self, path: Path, records: list[MeasurementRecord]) -> None:
        """Writes raw measurements matching 100% of SQLite measurements_raw columns."""
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow([
                "run_id",
                "channel_id",
                "sensor_id",
                "sequence_number",
                "source_timestamp",
                "receive_timestamp",
                "raw_value",
                "raw_unit",
                "engineering_value",
                "engineering_unit",
                "quality_status",
                "calibration_version",
                "acquisition_source",
                "schema_version",
            ])
            for r in records:
                writer.writerow([
                    r.run_id,
                    r.channel_id,
                    r.sensor_id,
                    r.sequence_number,
                    r.source_timestamp.isoformat(),
                    r.receive_timestamp.isoformat(),
                    r.raw_value,
                    r.raw_unit,
                    r.engineering_value,
                    r.engineering_unit,
                    r.quality_status,
                    r.calibration_version,
                    r.acquisition_source,
                    r.schema_version,
                ])

    def _write_derived_measurements_csv(self, path: Path, records: list[DerivedMeasurementRecord]) -> None:
        """Writes derived measurements matching 100% of SQLite measurements_derived columns."""
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow([
                "run_id",
                "channel_id",
                "sequence_number",
                "timestamp",
                "derived_value",
                "derived_unit",
                "transform_id",
                "processing_version",
            ])
            for r in records:
                writer.writerow([
                    r.run_id,
                    r.channel_id,
                    r.sequence_number,
                    r.timestamp.isoformat(),
                    r.derived_value,
                    r.derived_unit,
                    r.transform_id,
                    r.processing_version,
                ])

    def _write_events_csv(self, path: Path, events: list[EventRecord]) -> None:
        """Writes advisory events matching 100% of SQLite events columns."""
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow([
                "event_id",
                "run_id",
                "channel_id",
                "rule_id",
                "rule_version",
                "event_type",
                "severity",
                "detected_timestamp",
                "cleared_timestamp",
                "observed_value",
                "configured_limit",
                "lifecycle_status",
                "acknowledgement_actor",
                "acknowledgement_timestamp",
                "review_actor",
                "review_timestamp",
                "review_note",
                "schema_version",
            ])
            for ev in events:
                writer.writerow([
                    ev.event_id,
                    ev.run_id,
                    ev.channel_id or "",
                    ev.rule_id,
                    ev.rule_version,
                    ev.event_type,
                    ev.severity.value,
                    ev.detected_timestamp.isoformat(),
                    ev.cleared_timestamp.isoformat() if ev.cleared_timestamp else "",
                    ev.observed_value,
                    ev.configured_limit,
                    ev.lifecycle_status.value,
                    ev.acknowledgement_actor or "",
                    ev.acknowledgement_timestamp.isoformat() if ev.acknowledgement_timestamp else "",
                    ev.review_actor or "",
                    ev.review_timestamp.isoformat() if ev.review_timestamp else "",
                    ev.review_note or "",
                    ev.schema_version,
                ])

    def _write_statistics_csv(self, path: Path, summary: RunAnalysisSummary | None) -> None:
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow([
                "channel_id",
                "sensor_id",
                "sample_count",
                "sampling_rate_hz",
                "mean",
                "variance",
                "std_dev",
                "rms",
                "min_value",
                "max_value",
                "peak_to_peak",
                "slope",
                "median",
                "mad",
                "engineering_unit",
                "duration_seconds",
            ])
            if summary and summary.channel_stats:
                for ch_id, st in summary.channel_stats.items():
                    writer.writerow([
                        ch_id,
                        st.sensor_id,
                        st.sample_count,
                        st.sampling_rate_hz if st.sampling_rate_hz is not None else "",
                        st.mean,
                        st.variance,
                        st.std_dev,
                        st.rms,
                        st.min_value,
                        st.max_value,
                        st.peak_to_peak,
                        st.slope,
                        st.median,
                        st.mad,
                        st.engineering_unit,
                        st.duration_seconds,
                    ])

    def _write_audit_log_csv(self, path: Path, logs: list[AuditEvent]) -> None:
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow([
                "audit_id",
                "actor",
                "action",
                "object_type",
                "object_id",
                "timestamp",
                "reason",
            ])
            for log in logs:
                writer.writerow([
                    log.audit_id or "",
                    log.actor,
                    log.action,
                    log.object_type,
                    log.object_id,
                    log.timestamp.isoformat(),
                    log.reason or "",
                ])

    def _write_ml_evaluations_csv(self, path: Path, evaluations: list[MLEvaluationMetrics]) -> None:
        """Writes exploratory ML evaluation records matching 100% of SQLite ml_evaluations columns and provenance."""
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow([
                "model_name",
                "model_type",
                "model_version",
                "baseline_run_id",
                "evaluation_run_id",
                "channel_id",
                "baseline_source",
                "baseline_samples_used",
                "baseline_filtered_count",
                "is_held_out",
                "is_proxy_evaluation",
                "satisfies_held_out_acceptance",
                "ground_truth_provenance",
                "evaluated_timestamp",
                "total_samples",
                "ground_truth_count",
                "predicted_count",
                "true_positives",
                "false_positives",
                "false_negatives",
                "true_negatives",
                "precision",
                "recall",
                "f1_score",
                "false_alarm_rate_per_1000",
                "false_alarm_rate_per_hour",
                "detection_delay_seconds",
                "fault_events_total",
                "fault_events_detected",
                "fault_events_missed",
                "features_used",
                "hyperparameters",
                "disclaimer",
                "schema_version",
            ])
            for m in evaluations:
                writer.writerow([
                    m.model_name,
                    m.model_type.value,
                    m.model_version,
                    m.baseline_run_id or "",
                    m.evaluation_run_id,
                    m.channel_id,
                    m.baseline_source,
                    m.baseline_samples_used,
                    m.baseline_filtered_count,
                    m.is_held_out,
                    m.is_proxy_evaluation,
                    m.satisfies_held_out_acceptance,
                    m.ground_truth_provenance,
                    m.evaluated_timestamp.isoformat(),
                    m.total_samples,
                    m.ground_truth_count,
                    m.predicted_count,
                    m.true_positives,
                    m.false_positives,
                    m.false_negatives,
                    m.true_negatives,
                    m.precision,
                    m.recall,
                    m.f1_score,
                    m.false_alarm_rate_per_1000,
                    m.false_alarm_rate_per_hour,
                    m.detection_delay_seconds if m.detection_delay_seconds is not None else "",
                    m.fault_events_total,
                    m.fault_events_detected,
                    m.fault_events_missed,
                    json.dumps(m.features_used),
                    json.dumps(m.hyperparameters),
                    m.disclaimer,
                    m.schema_version,
                ])

    def _write_manifest_json(
        self,
        manifest_path: Path,
        bundle_files: list[Path],
        run: TestRunRecord,
        config: ReportConfig,
        gen_timestamp: datetime,
        total_records: int,
        derived_count: int,
        event_count: int,
        audit_count: int = 0,
        ml_eval_count: int = 0,
    ) -> None:
        file_entries: dict[str, dict[str, Any]] = {}
        for f in bundle_files:
            b = f.read_bytes()
            file_entries[f.name] = {
                "size_bytes": len(b),
                "sha256": hashlib.sha256(b).hexdigest(),
            }

        counts = {
            "measurements_raw": total_records,
            "measurements_derived": derived_count,
            "events": event_count,
            "audit_logs": audit_count,
        }
        if ml_eval_count > 0:
            counts["ml_evaluations"] = ml_eval_count

        if run.is_synthetic:
            safety_notice = "SYNTHETIC — NOT ASTROBASE DATA • MONITORING ONLY • NO ACTUATION AUTHORITY"
        else:
            safety_notice = "IMPORTED TELEMETRY DATA • PRESERVED PROVENANCE • MONITORING ONLY • NO ACTUATION AUTHORITY"

        source_hashes = list(getattr(run, "source_file_hashes", []) or [])
        source_path_val = getattr(run, "source_file_path", None)
        archived_path_val = getattr(run, "archived_source_path", None)
        if (not source_hashes or not source_path_val or not archived_path_val) and run.config_snapshot_json:
            try:
                snap = json.loads(run.config_snapshot_json)
                if isinstance(snap, dict):
                    if not source_hashes:
                        source_hashes = snap.get("source_file_hashes", []) or []
                    if not source_path_val:
                        source_path_val = snap.get("source_file_path")
                    if not archived_path_val:
                        archived_path_val = snap.get("archived_source_path")
            except Exception:
                pass

        manifest_data = {
            "run_id": run.run_id,
            "run_name": run.name,
            "operator": config.operator or run.operator,
            "export_timestamp": gen_timestamp.isoformat(),
            "software_version": run.software_version or "0.1.0",
            "is_synthetic": run.is_synthetic,
            "is_truncated": False,
            "safety_notice": safety_notice,
            "source_file_hashes": source_hashes,
            "source_file_path": source_path_val,
            "archived_source_path": archived_path_val,
            "record_counts": counts,
            "bundle_files": file_entries,
        }
        manifest_path.write_text(json.dumps(manifest_data, indent=2), encoding="utf-8")
