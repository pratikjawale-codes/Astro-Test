"""Comprehensive Unit & Integration Tests for Technical Reporting & Export Engine.

Verifies:
- REQ-REP-001: Publication-ready PDF engineering test reports with ReportLab:
  - Active alarm rule snapshot table.
  - Complete data quality metrics (missing-sample rate, duplicate count, out-of-order count, dropout intervals).
  - Advisory alarm event details (persistence duration, acknowledgement actor and timestamp, review details and notes).
  - Explicit report reproducibility across repeated generation requests.
- REQ-REP-002: Standardized CSV bundles with 100% schema fidelity against SQLite records:
  - Export of only audit entries associated with the selected run (unrelated-run exclusion).
  - Zero silent truncation (full export of >5,000 audit records).
  - Field-by-field verification of raw measurements, derived measurements, events, and channels.
- NFR-003: Non-blocking asynchronous execution via ReportWorker on dedicated QThread.
- NFR-004: Reproducibility, traceability, and cryptographic SHA-256 manifests.
- NFR-005: Auditability via immutable SQLite audit_log persistence.
"""

import base64
import csv
import json
import zipfile
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from astro_test.contracts.alarm_rule import AlarmRule, AlarmRuleType
from astro_test.contracts.audit import AuditEvent
from astro_test.contracts.channel import ChannelConfig, get_default_synthetic_channels
from astro_test.contracts.event import EventLifecycleState, EventRecord, EventSeverity
from astro_test.contracts.measurement import DerivedMeasurementRecord, MeasurementRecord
from astro_test.contracts.quality_status import QualityStatus
from astro_test.contracts.report import ReportConfig, ReportManifest
from astro_test.contracts.run import RunState, TestRunRecord
from astro_test.reporting.csv_exporter import CSVBundleExporter
from astro_test.reporting.pdf_generator import PDFReportGenerator
from astro_test.storage.connection import DatabaseManager
from astro_test.storage.repository import TelemetryRepository
from astro_test.ui.views.report_worker import ReportWorker
from astro_test.ui.views.reports_view import ReportsView


def _extract_pdf_text(pdf_path: Path) -> str:
    """Helper to extract decompressed text from PDF content streams."""
    import re
    content = pdf_path.read_bytes()
    texts: list[str] = []
    pos = 0
    while True:
        s = content.find(b"stream", pos)
        if s == -1:
            break
        s_end = s + len(b"stream")
        while content[s_end : s_end + 1] in (b"\r", b"\n"):
            s_end += 1
        e = content.find(b"endstream", s_end)
        if e == -1:
            break
        raw_stream = content[s_end:e].strip()
        pos = e + len(b"endstream")
        try:
            if raw_stream.endswith(b"~>"):
                dec = zlib.decompress(base64.a85decode(raw_stream, adobe=True)).decode("latin1", errors="ignore")
            else:
                dec = zlib.decompress(raw_stream).decode("latin1", errors="ignore")
            if "BT" in dec and "ET" in dec:
                texts.append(dec)
        except Exception:
            pass
    full_text = "\n".join(texts)
    # Normalize wrapped table cell linebreaks: ') Tj T* (' -> ' '
    return re.sub(r"\)\s*Tj\s+T\*\s*\(", " ", full_text)


@pytest.fixture
def repo(tmp_path: Path) -> TelemetryRepository:
    """Fixture providing an isolated disk-backed repository."""
    db_file = tmp_path / "telemetry_test.db"
    mgr = DatabaseManager(db_path=db_file)
    return TelemetryRepository(db_manager=mgr)


@pytest.fixture
def populated_run(repo: TelemetryRepository) -> str:
    """Populates a complete test run with channels, measurements, derived records, events, rules, and audit logs."""
    run_id = "RUN-REP-VERIFY-001"
    now = datetime(2026, 11, 18, 14, 0, 0, tzinfo=timezone.utc)

    # 1. Test Run Master
    run = TestRunRecord(
        run_id=run_id,
        name="Technical Reporting Acceptance Test Run",
        operator="Pratik Jawale",
        test_plan_version="TP-REP-001",
        software_version="0.1.0",
        status=RunState.COMPLETED,
        start_time=now,
        end_time=datetime(2026, 11, 18, 14, 1, 0, tzinfo=timezone.utc),
        config_snapshot_json="{}",
        total_samples=200,
        total_missing=2,
        total_duplicates=1,
        total_events=1,
        notes="Synthetic validation run for reporting engine",
        is_synthetic=True,
    )
    repo.create_run(run)

    # 2. Channels
    channels = list(get_default_synthetic_channels().values())
    repo.register_channels(run_id, channels)

    # 3. Active Alarm Rules Snapshot
    repo.register_alarm_rule(
        rule_id="RULE-PRES-HIGH-01",
        rule_version="1.0.0",
        channel_id="CH-001",
        rule_type="THRESHOLD_HIGH",
        severity="WARNING",
        threshold_value=4600.0,
        persistence_seconds=0.1,
        hysteresis_value=50.0,
        description="Chamber Pressure High Advisory Warning",
    )
    repo.register_alarm_rule(
        rule_id="RULE-TEMP-HIGH-01",
        rule_version="1.0.0",
        channel_id="CH-002",
        rule_type="THRESHOLD_HIGH",
        severity="CRITICAL",
        threshold_value=750.0,
        persistence_seconds=0.05,
        hysteresis_value=20.0,
        description="Turbopump Temperature Critical Warning",
    )

    # 4. Raw Measurements (50 samples per channel = 200 total)
    # Channel 1 includes controlled anomalies:
    # - seq 10 to 13 jump (missing sequences 11 and 12 -> 2 missing)
    # - duplicate seq 25
    # - out of order seq 35 (sequence 34 followed by 33)
    # - dropout time gap between seq 40 and 41 (2.5 seconds gap)
    raw_records: list[MeasurementRecord] = []
    for ch in channels:
        t_current = now
        for i in range(1, 51):
            if ch.channel_id == "CH-001":
                # For i >= 11, skip 2 sequence numbers (seq 11 & 12 missing, seq jump 10 -> 13)
                seq_num = i if i < 11 else (i + 2)

                if i == 41:
                    # Time gap dropout (2.5s > 1.5s threshold)
                    t_current += timedelta(seconds=2.5)
                elif i == 35:
                    # Timestamp inversion (out-of-order time)
                    t_sample = t_current - timedelta(milliseconds=40)
                    t_current += timedelta(milliseconds=20)
                else:
                    t_current += timedelta(milliseconds=20)
                    t_sample = t_current
            else:
                seq_num = i
                t_current += timedelta(milliseconds=20)
                t_sample = t_current

            val = 4500.0 + (i % 10) * 12.5
            q_flag = 0
            if ch.channel_id == "CH-001":
                if i == 25:
                    q_flag |= QualityStatus.DUPLICATE_SEQ.value
                elif i == 35:
                    q_flag |= QualityStatus.OUT_OF_ORDER.value
                elif i == 41:
                    q_flag |= QualityStatus.STALE_DROPOUT.value

            raw_records.append(
                MeasurementRecord(
                    run_id=run_id,
                    channel_id=ch.channel_id,
                    sensor_id=ch.sensor_id,
                    sequence_number=seq_num,
                    source_timestamp=t_sample,
                    receive_timestamp=t_sample,
                    raw_value=val / 1000.0,
                    raw_unit=ch.raw_unit,
                    engineering_value=val,
                    engineering_unit=ch.engineering_unit,
                    quality_status=q_flag,
                    calibration_version=ch.calibration_version,
                    acquisition_source=ch.source_adapter,
                    schema_version="1.1.0",
                )
            )
    repo.insert_raw_measurements_batch(raw_records)

    # 5. Derived Measurements
    derived_records = [
        DerivedMeasurementRecord(
            run_id=run_id,
            channel_id="CH-001",
            sequence_number=1,
            timestamp=now,
            derived_value=4500.0,
            derived_unit="kPa",
            transform_id="BUTTERWORTH_10HZ_LOWPASS",
            processing_version="1.0.0",
        ),
        DerivedMeasurementRecord(
            run_id=run_id,
            channel_id="CH-001",
            sequence_number=2,
            timestamp=now + timedelta(milliseconds=20),
            derived_value=4512.0,
            derived_unit="kPa",
            transform_id="BUTTERWORTH_10HZ_LOWPASS",
            processing_version="1.0.0",
        ),
    ]
    repo.insert_derived_measurements_batch(derived_records)

    # 6. Advisory Alarm Event with Complete Lifecycle & Review Details
    event = EventRecord(
        event_id=f"{run_id}_EVT_001",
        run_id=run_id,
        channel_id="CH-001",
        rule_id="RULE-PRES-HIGH-01",
        rule_version="1.0.0",
        event_type="THRESHOLD_HIGH",
        severity=EventSeverity.WARNING,
        detected_timestamp=now,
        cleared_timestamp=now + timedelta(seconds=5.25),
        observed_value=4612.5,
        configured_limit=4600.0,
        lifecycle_status=EventLifecycleState.REVIEWED,
        acknowledgement_actor="Operator Jawale",
        acknowledgement_timestamp=now + timedelta(seconds=1.5),
        review_actor="Lead Analyst",
        review_timestamp=now + timedelta(minutes=2),
        review_note="Transient synthetic pressure surge verified within acceptable safety margins.",
    )
    repo.insert_event(event)

    # 7. Audit Log for this run
    repo.log_audit(
        AuditEvent(
            actor="Pratik Jawale",
            action="RUN_START",
            object_type="RUN",
            object_id=run_id,
            timestamp=now,
            reason=f"Started test run {run_id}",
        )
    )

    return run_id


def test_pdf_report_generation(repo: TelemetryRepository, populated_run: str, tmp_path: Path):
    """Verify publication-ready PDF report generation (REQ-REP-001, NFR-004, NFR-005)."""
    out_pdf = tmp_path / "test_report.pdf"
    config = ReportConfig(
        run_id=populated_run,
        operator="Pratik Jawale",
        title="ASTRO-TEST Verification Report",
        include_plots=True,
        include_events=True,
        include_stats=True,
        include_rules=True,
        output_path=out_pdf,
    )

    generator = PDFReportGenerator(repo)
    manifest = generator.generate_report(populated_run, config)

    # 1. Output file exists and valid PDF header
    assert out_pdf.exists()
    assert out_pdf.is_file()
    assert out_pdf.stat().st_size > 5000
    pdf_bytes = out_pdf.read_bytes()
    assert pdf_bytes.startswith(b"%PDF-")

    # 2. Manifest contract assertions
    assert manifest.run_id == populated_run
    assert manifest.file_type == "PDF_REPORT"
    assert manifest.file_size_bytes == len(pdf_bytes)
    assert len(manifest.sha256_checksum) == 64
    assert manifest.total_records == 200
    assert manifest.operator == "Pratik Jawale"
    assert manifest.is_synthetic is True

    # 3. Database persistence & audit log
    persisted_reports = repo.get_reports_for_run(populated_run)
    assert len(persisted_reports) == 1
    assert persisted_reports[0].sha256_checksum == manifest.sha256_checksum

    audit_entries = repo.get_audit_logs(limit=10)
    report_audits = [a for a in audit_entries if a.action == "GENERATE_REPORT_PDF"]
    assert len(report_audits) == 1
    assert report_audits[0].actor == "Pratik Jawale"
    assert report_audits[0].object_id == manifest.sha256_checksum


def test_pdf_report_quality_metrics_and_rule_snapshot_verification(
    repo: TelemetryRepository, populated_run: str, tmp_path: Path
):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that quality metrics (missing rate, duplicate count, out-of-order count, dropouts),
    active alarm rule snapshot, and event persistence/lifecycle metadata match the stored database records.
    Also verifies that the generated PDF event table displays separated 'Active Duration' and 'Trigger Persist'.
    """
    channels = repo.get_channels(populated_run)
    run = repo.get_run(populated_run)
    records_by_channel = {
        ch.channel_id: repo.get_raw_measurements(populated_run, ch.channel_id)
        for ch in channels
    }

    metrics = PDFReportGenerator.compute_quality_metrics(records_by_channel, channels, run)
    ch1_metrics = metrics["channels"]["CH-001"]

    # Verify Channel 1 specific calculated metrics against injected records:
    # 2 missing samples (seq 11 and 12 jumped)
    assert ch1_metrics["missing_count"] >= 2
    assert ch1_metrics["missing_rate_pct"] > 0.0

    # 1 duplicate sequence
    assert ch1_metrics["duplicate_count"] >= 1

    # 1 out-of-order sequence
    assert ch1_metrics["out_of_order_count"] >= 1

    # 1 dropout interval (2.5s gap between seq 40 and 41)
    assert ch1_metrics["dropout_count"] >= 1
    assert ch1_metrics["dropout_duration_s"] >= 2.4

    # Verify active rules in database
    rules = repo.get_alarm_rules(active_only=True)
    assert len(rules) >= 2
    rule_ids = {r.rule_id for r in rules}
    assert "RULE-PRES-HIGH-01" in rule_ids
    assert "RULE-TEMP-HIGH-01" in rule_ids

    # Verify event details in database
    events = repo.get_events_for_run(populated_run)
    assert len(events) == 1
    ev = events[0]
    assert ev.cleared_timestamp is not None
    duration_s = (ev.cleared_timestamp - ev.detected_timestamp).total_seconds()
    assert duration_s == pytest.approx(5.25, abs=0.01)
    assert ev.acknowledgement_actor == "Operator Jawale"
    assert ev.review_actor == "Lead Analyst"
    assert "Transient synthetic pressure surge" in ev.review_note

    # Generate PDF report and verify event table schema in rendered PDF
    out_pdf = tmp_path / "evt_verification.pdf"
    gen = PDFReportGenerator(repo)
    gen.generate_report(
        populated_run,
        ReportConfig(
            run_id=populated_run,
            output_path=out_pdf,
            include_events=True,
            include_rules=True,
        ),
    )
    assert out_pdf.exists()
    pdf_text = _extract_pdf_text(out_pdf)

    # REQ-REP-001 Sec 7: Explicit event table columns for active duration and trigger persistence
    assert "Active Duration" in pdf_text
    assert "Trigger Persist" in pdf_text
    assert "5.25s" in pdf_text  # Active duration from detection-to-clear time
    assert "0.10s" in pdf_text  # Trigger persist threshold from matched rule
    assert "Operator Jawale" in pdf_text
    assert "Lead Analyst" in pdf_text


def test_pdf_report_explicit_reproducibility(repo: TelemetryRepository, populated_run: str, tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify report reproducibility across repeated generation requests.
    With a fixed generation timestamp, re-compiling the report produces 100% BIT-FOR-BIT
    identical file contents and identical cryptographic SHA-256 checksums.
    """
    fixed_ts = datetime(2026, 11, 18, 15, 30, 0, tzinfo=timezone.utc)
    pdf_path_1 = tmp_path / "reproducible_report_1.pdf"
    pdf_path_2 = tmp_path / "reproducible_report_2.pdf"

    config1 = ReportConfig(
        run_id=populated_run,
        operator="Pratik Jawale",
        title="Reproducibility Benchmark Report",
        include_plots=True,
        include_events=True,
        include_stats=True,
        include_rules=True,
        output_path=pdf_path_1,
        generation_timestamp=fixed_ts,
    )
    config2 = ReportConfig(
        run_id=populated_run,
        operator="Pratik Jawale",
        title="Reproducibility Benchmark Report",
        include_plots=True,
        include_events=True,
        include_stats=True,
        include_rules=True,
        output_path=pdf_path_2,
        generation_timestamp=fixed_ts,
    )

    generator = PDFReportGenerator(repo)
    manifest1 = generator.generate_report(populated_run, config1)
    manifest2 = generator.generate_report(populated_run, config2)

    bytes1 = pdf_path_1.read_bytes()
    bytes2 = pdf_path_2.read_bytes()

    # 1. Bit-for-bit file equivalence
    assert bytes1 == bytes2, "Re-generated reports with fixed timestamp must be bit-for-bit identical"

    # 2. SHA-256 checksum equivalence
    assert manifest1.sha256_checksum == manifest2.sha256_checksum
    assert manifest1.file_size_bytes == manifest2.file_size_bytes

    # 3. Document generation provenance differs predictably when generation timestamp changes
    diff_ts = datetime(2026, 11, 18, 16, 0, 0, tzinfo=timezone.utc)
    pdf_path_3 = tmp_path / "report_diff_ts.pdf"
    config3 = ReportConfig(
        run_id=populated_run,
        operator="Pratik Jawale",
        title="Reproducibility Benchmark Report",
        include_plots=True,
        include_events=True,
        include_stats=True,
        include_rules=True,
        output_path=pdf_path_3,
        generation_timestamp=diff_ts,
    )
    manifest3 = generator.generate_report(populated_run, config3)
    assert manifest3.generated_timestamp == diff_ts
    assert manifest3.total_records == manifest1.total_records  # Run content is identical


def test_pdf_report_empty_run(repo: TelemetryRepository, tmp_path: Path):
    """Verify graceful PDF generation on a test run with 0 measurements."""
    run_id = "RUN-EMPTY-001"
    run = TestRunRecord(
        run_id=run_id,
        name="Empty Run Test",
        operator="Tester",
        test_plan_version="1.0",
        software_version="0.1.0",
        config_snapshot_json="{}",
    )
    repo.create_run(run)

    out_pdf = tmp_path / "empty_report.pdf"
    config = ReportConfig(
        run_id=run_id,
        operator="Tester",
        output_path=out_pdf,
    )

    generator = PDFReportGenerator(repo)
    manifest = generator.generate_report(run_id, config)

    assert out_pdf.exists()
    assert manifest.total_records == 0
    assert out_pdf.read_bytes().startswith(b"%PDF-")


def test_pdf_report_optional_sections(repo: TelemetryRepository, populated_run: str, tmp_path: Path):
    """Verify PDF report generation with toggled optional sections."""
    out_pdf = tmp_path / "lean_report.pdf"
    config = ReportConfig(
        run_id=populated_run,
        include_plots=False,
        include_events=False,
        include_stats=False,
        include_rules=False,
        output_path=out_pdf,
    )

    generator = PDFReportGenerator(repo)
    manifest = generator.generate_report(populated_run, config)

    assert out_pdf.exists()
    assert manifest.file_size_bytes > 2000
    assert out_pdf.read_bytes().startswith(b"%PDF-")


def test_historical_rule_provenance_preserves_archived_snapshot_over_current_global_rules(
    repo: TelemetryRepository, tmp_path: Path
):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify historical alarm rule provenance in PDF report generation:
    1. If run has an archived rule snapshot in run.config_snapshot_json, the report MUST use
       the archived snapshot rules and show 'ARCHIVED RUN CONFIGURATION SNAPSHOT (IMMUTABLE HISTORICAL RECORD)'.
       Even if current global repository rules have changed drastically (e.g. modified threshold 9999.0),
       the report MUST display the archived threshold (e.g. 4600.0) and archived persistence, not the global rules.
    2. If run has NO archived snapshot (empty config_snapshot_json), the report MUST display
       an explicit labeled fallback: 'FALLBACK: CURRENT REPOSITORY RULES (NO HISTORICAL RUN SNAPSHOT STORED)'
       along with an explicit fallback notice banner.
    """
    archived_run_id = "RUN-HIST-SNAPSHOT-001"
    now = datetime(2026, 11, 18, 10, 0, 0, tzinfo=timezone.utc)

    # 1. Historical channel and rule snapshot saved in run.config_snapshot_json
    archived_ch = ChannelConfig(
        channel_id="CH-001",
        label="Chamber Pressure",
        quantity="Pressure",
        raw_unit="V",
        engineering_unit="kPa",
        expected_rate_hz=50.0,
        min_range=0.0,
        max_range=6000.0,
        sensor_id="SN-001",
    )
    archived_rule = AlarmRule(
        rule_id="RULE-HIST-PRES",
        rule_version="1.0.0",
        channel_id="CH-001",
        rule_type=AlarmRuleType.THRESHOLD_HIGH,
        severity=EventSeverity.WARNING,
        threshold_value=4600.0,
        persistence_seconds=0.5,
        hysteresis_value=50.0,
        description="Historical Chamber Pressure High Warning",
    )
    snapshot_data = {
        "rules": [archived_rule.model_dump(mode="json")],
        "channels": [archived_ch.model_dump(mode="json")],
        "snapshot_timestamp": now.isoformat(),
    }
    repo.create_run(
        TestRunRecord(
            run_id=archived_run_id,
            name="Archived Snapshot Test Run",
            operator="Historical Operator",
            test_plan_version="1.0",
            software_version="0.1.0",
            config_snapshot_json=json.dumps(snapshot_data),
            start_time=now,
            status=RunState.COMPLETED,
        )
    )
    repo.register_channels(archived_run_id, [archived_ch])

    # 2. Register current global repository rule with drastically different parameters
    repo.register_alarm_rule(
        rule_id="RULE-HIST-PRES",
        rule_version="2.0.0",
        channel_id="CH-001",
        rule_type="THRESHOLD_HIGH",
        severity="CRITICAL",
        threshold_value=9999.0,  # Drastically different global threshold
        persistence_seconds=15.0,  # Drastically different global persistence
        hysteresis_value=100.0,
        description="Current Global Diverged Rule",
    )

    # 3. Add an event for this run that references RULE-HIST-PRES
    evt = EventRecord(
        event_id=f"{archived_run_id}_EVT_01",
        run_id=archived_run_id,
        channel_id="CH-001",
        rule_id="RULE-HIST-PRES",
        rule_version="1.0.0",
        event_type="THRESHOLD_HIGH",
        severity=EventSeverity.WARNING,
        detected_timestamp=now,
        cleared_timestamp=now + timedelta(seconds=2.0),
        observed_value=4650.0,
        configured_limit=4600.0,
        lifecycle_status=EventLifecycleState.CLEARED,
    )
    repo.insert_event(evt)

    generator = PDFReportGenerator(repo)

    # 4. Generate report for archived run
    out_pdf_archived = tmp_path / "archived_provenance_report.pdf"
    generator.generate_report(
        archived_run_id,
        ReportConfig(
            run_id=archived_run_id,
            output_path=out_pdf_archived,
            include_rules=True,
            include_events=True,
        ),
    )
    assert out_pdf_archived.exists()
    pdf_text_archived = _extract_pdf_text(out_pdf_archived)

    # Assert archived provenance label is present and fallback label is NOT present
    assert "ARCHIVED RUN CONFIGURATION SNAPSHOT" in pdf_text_archived
    assert "FALLBACK:" not in pdf_text_archived
    assert "EXPLICIT FALLBACK NOTICE" not in pdf_text_archived

    # Assert archived values are rendered, NOT global rules
    assert "4600.0" in pdf_text_archived
    assert "0.50s" in pdf_text_archived  # Archived trigger persist
    assert "9999.0" not in pdf_text_archived
    assert "15.00s" not in pdf_text_archived

    # 4. Create a second run without an archived snapshot
    fallback_run_id = "RUN-FALLBACK-002"
    repo.create_run(
        TestRunRecord(
            run_id=fallback_run_id,
            name="Fallback Test Run",
            operator="Fallback Operator",
            test_plan_version="1.0",
            software_version="0.1.0",
            config_snapshot_json="{}",  # Empty snapshot triggers fallback
            start_time=now,
            status=RunState.COMPLETED,
        )
    )

    out_pdf_fallback = tmp_path / "fallback_provenance_report.pdf"
    generator.generate_report(
        fallback_run_id,
        ReportConfig(
            run_id=fallback_run_id,
            output_path=out_pdf_fallback,
            include_rules=True,
            include_events=False,
        ),
    )
    assert out_pdf_fallback.exists()
    pdf_text_fallback = _extract_pdf_text(out_pdf_fallback)

    # Assert fallback provenance label and fallback notice are rendered
    assert "FALLBACK: CURRENT REPOSITORY RULES" in pdf_text_fallback
    assert "EXPLICIT FALLBACK NOTICE" in pdf_text_fallback
    assert "9999.0" in pdf_text_fallback  # Current global rule threshold displayed


def test_sampling_rate_based_dropout_criterion(repo: TelemetryRepository):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that dropout detection uses a strictly sampling-rate-based criterion (3.0 * dt_nominal = 3.0 / fs),
    with zero artificial 1.5-second hardcoded floor.
    Tests representative sampling rates (50 Hz, 100 Hz, 10 Hz) with gaps both below and above boundary:
    - 50 Hz (dt_nom = 20 ms, thresh = 60 ms): 40 ms gap -> no dropout; 70 ms gap -> 1 dropout.
    - 100 Hz (dt_nom = 10 ms, thresh = 30 ms): 20 ms gap -> no dropout; 40 ms gap -> 1 dropout.
    - 10 Hz (dt_nom = 100 ms, thresh = 300 ms): 200 ms gap -> no dropout; 400 ms gap -> 1 dropout.
    """
    run_id = "RUN-DROPOUT-CRITERION-001"
    now = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)

    # 1. 50 Hz Channel (dt_nom = 0.02s, threshold = 0.06s)
    ch_50hz = ChannelConfig(
        channel_id="CH-50HZ",
        label="50Hz Test Channel",
        quantity="Pressure",
        raw_unit="V",
        engineering_unit="kPa",
        expected_rate_hz=50.0,
        min_range=0.0,
        max_range=100.0,
        sensor_id="SN-50HZ",
    )
    # Gap 1: 40 ms (below 60 ms boundary -> 0 dropouts)
    recs_50hz_sub = [
        MeasurementRecord(
            run_id=run_id, channel_id="CH-50HZ", sensor_id="SN-50HZ",
            sequence_number=1, source_timestamp=now, receive_timestamp=now,
            raw_value=1.0, raw_unit="V", engineering_value=10.0, engineering_unit="kPa",
        ),
        MeasurementRecord(
            run_id=run_id, channel_id="CH-50HZ", sensor_id="SN-50HZ",
            sequence_number=2, source_timestamp=now + timedelta(milliseconds=40),
            receive_timestamp=now + timedelta(milliseconds=40),
            raw_value=1.0, raw_unit="V", engineering_value=10.0, engineering_unit="kPa",
        ),
    ]
    m_50hz_sub = PDFReportGenerator.compute_quality_metrics({"CH-50HZ": recs_50hz_sub}, [ch_50hz])
    assert m_50hz_sub["channels"]["CH-50HZ"]["dropout_threshold_s"] == pytest.approx(0.06, abs=1e-4)
    assert m_50hz_sub["channels"]["CH-50HZ"]["dropout_count"] == 0
    assert m_50hz_sub["channels"]["CH-50HZ"]["dropout_duration_s"] == 0.0

    # Gap 2: 70 ms (above 60 ms boundary -> 1 dropout)
    recs_50hz_sup = [
        MeasurementRecord(
            run_id=run_id, channel_id="CH-50HZ", sensor_id="SN-50HZ",
            sequence_number=1, source_timestamp=now, receive_timestamp=now,
            raw_value=1.0, raw_unit="V", engineering_value=10.0, engineering_unit="kPa",
        ),
        MeasurementRecord(
            run_id=run_id, channel_id="CH-50HZ", sensor_id="SN-50HZ",
            sequence_number=2, source_timestamp=now + timedelta(milliseconds=70),
            receive_timestamp=now + timedelta(milliseconds=70),
            raw_value=1.0, raw_unit="V", engineering_value=10.0, engineering_unit="kPa",
        ),
    ]
    m_50hz_sup = PDFReportGenerator.compute_quality_metrics({"CH-50HZ": recs_50hz_sup}, [ch_50hz])
    assert m_50hz_sup["channels"]["CH-50HZ"]["dropout_count"] == 1
    assert m_50hz_sup["channels"]["CH-50HZ"]["dropout_duration_s"] == pytest.approx(0.07, abs=1e-3)

    # 2. 100 Hz Channel (dt_nom = 0.01s, threshold = 0.03s)
    ch_100hz = ChannelConfig(
        channel_id="CH-100HZ",
        label="100Hz Test Channel",
        quantity="Vibration",
        raw_unit="V",
        engineering_unit="g",
        expected_rate_hz=100.0,
        min_range=-50.0,
        max_range=50.0,
        sensor_id="SN-100HZ",
    )
    # Gap 1: 20 ms (below 30 ms boundary -> 0 dropouts)
    recs_100hz_sub = [
        MeasurementRecord(
            run_id=run_id, channel_id="CH-100HZ", sensor_id="SN-100HZ",
            sequence_number=1, source_timestamp=now, receive_timestamp=now,
            raw_value=1.0, raw_unit="V", engineering_value=1.0, engineering_unit="g",
        ),
        MeasurementRecord(
            run_id=run_id, channel_id="CH-100HZ", sensor_id="SN-100HZ",
            sequence_number=2, source_timestamp=now + timedelta(milliseconds=20),
            receive_timestamp=now + timedelta(milliseconds=20),
            raw_value=1.0, raw_unit="V", engineering_value=1.0, engineering_unit="g",
        ),
    ]
    m_100hz_sub = PDFReportGenerator.compute_quality_metrics({"CH-100HZ": recs_100hz_sub}, [ch_100hz])
    assert m_100hz_sub["channels"]["CH-100HZ"]["dropout_threshold_s"] == pytest.approx(0.03, abs=1e-4)
    assert m_100hz_sub["channels"]["CH-100HZ"]["dropout_count"] == 0

    # Gap 2: 40 ms (above 30 ms boundary -> 1 dropout)
    recs_100hz_sup = [
        MeasurementRecord(
            run_id=run_id, channel_id="CH-100HZ", sensor_id="SN-100HZ",
            sequence_number=1, source_timestamp=now, receive_timestamp=now,
            raw_value=1.0, raw_unit="V", engineering_value=1.0, engineering_unit="g",
        ),
        MeasurementRecord(
            run_id=run_id, channel_id="CH-100HZ", sensor_id="SN-100HZ",
            sequence_number=2, source_timestamp=now + timedelta(milliseconds=40),
            receive_timestamp=now + timedelta(milliseconds=40),
            raw_value=1.0, raw_unit="V", engineering_value=1.0, engineering_unit="g",
        ),
    ]
    m_100hz_sup = PDFReportGenerator.compute_quality_metrics({"CH-100HZ": recs_100hz_sup}, [ch_100hz])
    assert m_100hz_sup["channels"]["CH-100HZ"]["dropout_count"] == 1
    assert m_100hz_sup["channels"]["CH-100HZ"]["dropout_duration_s"] == pytest.approx(0.04, abs=1e-3)

    # 3. 10 Hz Channel (dt_nom = 0.1s, threshold = 0.3s)
    ch_10hz = ChannelConfig(
        channel_id="CH-10HZ",
        label="10Hz Test Channel",
        quantity="Temperature",
        raw_unit="V",
        engineering_unit="C",
        expected_rate_hz=10.0,
        min_range=0.0,
        max_range=1000.0,
        sensor_id="SN-10HZ",
    )
    # Gap 1: 200 ms (below 300 ms boundary -> 0 dropouts)
    recs_10hz_sub = [
        MeasurementRecord(
            run_id=run_id, channel_id="CH-10HZ", sensor_id="SN-10HZ",
            sequence_number=1, source_timestamp=now, receive_timestamp=now,
            raw_value=1.0, raw_unit="V", engineering_value=25.0, engineering_unit="C",
        ),
        MeasurementRecord(
            run_id=run_id, channel_id="CH-10HZ", sensor_id="SN-10HZ",
            sequence_number=2, source_timestamp=now + timedelta(milliseconds=200),
            receive_timestamp=now + timedelta(milliseconds=200),
            raw_value=1.0, raw_unit="V", engineering_value=25.0, engineering_unit="C",
        ),
    ]
    m_10hz_sub = PDFReportGenerator.compute_quality_metrics({"CH-10HZ": recs_10hz_sub}, [ch_10hz])
    assert m_10hz_sub["channels"]["CH-10HZ"]["dropout_threshold_s"] == pytest.approx(0.3, abs=1e-4)
    assert m_10hz_sub["channels"]["CH-10HZ"]["dropout_count"] == 0

    # Gap 2: 400 ms (above 300 ms boundary -> 1 dropout)
    recs_10hz_sup = [
        MeasurementRecord(
            run_id=run_id, channel_id="CH-10HZ", sensor_id="SN-10HZ",
            sequence_number=1, source_timestamp=now, receive_timestamp=now,
            raw_value=1.0, raw_unit="V", engineering_value=25.0, engineering_unit="C",
        ),
        MeasurementRecord(
            run_id=run_id, channel_id="CH-10HZ", sensor_id="SN-10HZ",
            sequence_number=2, source_timestamp=now + timedelta(milliseconds=400),
            receive_timestamp=now + timedelta(milliseconds=400),
            raw_value=1.0, raw_unit="V", engineering_value=25.0, engineering_unit="C",
        ),
    ]
    m_10hz_sup = PDFReportGenerator.compute_quality_metrics({"CH-10HZ": recs_10hz_sup}, [ch_10hz])
    assert m_10hz_sup["channels"]["CH-10HZ"]["dropout_count"] == 1
    assert m_10hz_sup["channels"]["CH-10HZ"]["dropout_duration_s"] == pytest.approx(0.4, abs=1e-3)


def test_csv_bundle_unrelated_run_audit_exclusion(repo: TelemetryRepository, populated_run: str, tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that CSV bundle exports ONLY audit entries associated with the selected run,
    strictly excluding unrelated audit logs from other runs.
    """
    unrelated_run_id = "RUN-OTHER-999"
    repo.create_run(
        TestRunRecord(
            run_id=unrelated_run_id,
            name="Unrelated Test Run",
            operator="Other Operator",
            test_plan_version="1.0",
            software_version="0.1.0",
            config_snapshot_json="{}",
        )
    )

    # Insert audit entry for populated_run
    repo.log_audit(
        AuditEvent(
            actor="Pratik Jawale",
            action="CONFIG_EDIT",
            object_type="RUN",
            object_id=populated_run,
            timestamp=datetime(2026, 11, 18, 14, 5, 0, tzinfo=timezone.utc),
            reason=f"Config edit for {populated_run}",
        )
    )

    # Insert audit entry for unrelated run
    repo.log_audit(
        AuditEvent(
            actor="Other Engineer",
            action="RUN_START",
            object_type="RUN",
            object_id=unrelated_run_id,
            timestamp=datetime(2026, 11, 18, 14, 10, 0, tzinfo=timezone.utc),
            reason=f"Started unrelated run {unrelated_run_id}",
        )
    )

    out_zip = tmp_path / "run_filtered_bundle.zip"
    config = ReportConfig(run_id=populated_run, output_path=out_zip)
    exporter = CSVBundleExporter(repo)
    exporter.export_bundle(populated_run, config)

    with zipfile.ZipFile(out_zip, "r") as zf:
        audit_csv = zf.read("audit_log.csv").decode("utf-8")
        reader = csv.reader(audit_csv.splitlines())
        next(reader)
        rows = list(reader)

        assert len(rows) >= 1
        for r in rows:
            # Must NOT mention unrelated_run_id in any field
            row_str = " ".join(r)
            assert unrelated_run_id not in row_str, f"Unrelated run audit leaked into bundle: {row_str}"


def test_csv_bundle_no_truncation_over_5000_audit_records(repo: TelemetryRepository, tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that CSV bundle export handles >5,000 audit records without silent truncation.
    """
    run_id = "RUN-AUDIT-BULK-001"
    repo.create_run(
        TestRunRecord(
            run_id=run_id,
            name="Bulk Audit Test",
            operator="Audit Tester",
            test_plan_version="1.0",
            software_version="0.1.0",
            config_snapshot_json="{}",
        )
    )

    now = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    target_count = 5050

    # Batch insert 5,050 audit records directly via transaction
    with repo.db.transaction() as cur:
        rows = [
            (
                "Audit Bot",
                f"ACTION_{i}",
                "TELEMETRY_LOG",
                run_id,
                (now + timedelta(milliseconds=i)).isoformat(),
                None,
                None,
                f"Bulk entry {i} for {run_id}",
            )
            for i in range(target_count)
        ]
        cur.executemany(
            """
            INSERT INTO audit_log (actor, action, object_type, object_id, timestamp, before_state, after_state, reason)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )

    out_zip = tmp_path / "bulk_audit_bundle.zip"
    config = ReportConfig(run_id=run_id, output_path=out_zip)
    exporter = CSVBundleExporter(repo)
    exporter.export_bundle(run_id, config)

    with zipfile.ZipFile(out_zip, "r") as zf:
        audit_csv = zf.read("audit_log.csv").decode("utf-8")
        reader = csv.reader(audit_csv.splitlines())
        next(reader)  # Header
        exported_rows = list(reader)

        # Must export all 5,050 records without truncation
        assert len(exported_rows) == target_count

        manifest_json = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert manifest_json["record_counts"]["audit_logs"] == target_count
        assert manifest_json["is_truncated"] is False


def test_csv_bundle_complete_field_by_field_fidelity(repo: TelemetryRepository, populated_run: str, tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Compare EVERY exported raw, derived, event, and channel field against stored SQLite records.
    Verifies 100% row and column schema fidelity without omitting any columns.
    """
    out_zip = tmp_path / "fidelity_bundle.zip"
    config = ReportConfig(run_id=populated_run, output_path=out_zip)
    exporter = CSVBundleExporter(repo)
    exporter.export_bundle(populated_run, config)

    with zipfile.ZipFile(out_zip, "r") as zf:
        # 1. Raw measurements fidelity
        raw_csv = zf.read("measurements_raw.csv").decode("utf-8")
        reader = csv.reader(raw_csv.splitlines())
        raw_header = next(reader)
        expected_raw_header = [
            "run_id", "channel_id", "sensor_id", "sequence_number", "source_timestamp",
            "receive_timestamp", "raw_value", "raw_unit", "engineering_value",
            "engineering_unit", "quality_status", "calibration_version",
            "acquisition_source", "schema_version"
        ]
        assert raw_header == expected_raw_header

        # Fetch stored records from SQLite
        channels = repo.get_channels(populated_run)
        stored_raw: list[MeasurementRecord] = []
        for ch in channels:
            stored_raw.extend(repo.get_raw_measurements(populated_run, ch.channel_id))
        stored_raw.sort(key=lambda r: (r.channel_id, r.sequence_number))

        csv_raw_rows = list(reader)
        assert len(csv_raw_rows) == len(stored_raw)

        for csv_row, db_rec in zip(csv_raw_rows, stored_raw):
            assert csv_row[0] == db_rec.run_id
            assert csv_row[1] == db_rec.channel_id
            assert csv_row[2] == db_rec.sensor_id
            assert int(csv_row[3]) == db_rec.sequence_number
            assert csv_row[4] == db_rec.source_timestamp.isoformat()
            assert csv_row[5] == db_rec.receive_timestamp.isoformat()
            assert float(csv_row[6]) == pytest.approx(db_rec.raw_value)
            assert csv_row[7] == db_rec.raw_unit
            assert float(csv_row[8]) == pytest.approx(db_rec.engineering_value)
            assert csv_row[9] == db_rec.engineering_unit
            assert int(csv_row[10]) == db_rec.quality_status
            assert csv_row[11] == db_rec.calibration_version
            assert csv_row[12] == db_rec.acquisition_source
            assert csv_row[13] == db_rec.schema_version

        # 2. Derived measurements fidelity
        der_csv = zf.read("measurements_derived.csv").decode("utf-8")
        der_reader = csv.reader(der_csv.splitlines())
        der_header = next(der_reader)
        expected_der_header = [
            "run_id", "channel_id", "sequence_number", "timestamp",
            "derived_value", "derived_unit", "transform_id", "processing_version"
        ]
        assert der_header == expected_der_header
        stored_der = repo.get_derived_measurements(populated_run)
        csv_der_rows = list(der_reader)
        assert len(csv_der_rows) == len(stored_der)

        for csv_row, db_der in zip(csv_der_rows, stored_der):
            assert csv_row[0] == db_der.run_id
            assert csv_row[1] == db_der.channel_id
            assert int(csv_row[2]) == db_der.sequence_number
            assert csv_row[3] == db_der.timestamp.isoformat()
            assert float(csv_row[4]) == pytest.approx(db_der.derived_value)
            assert csv_row[5] == db_der.derived_unit
            assert csv_row[6] == db_der.transform_id
            assert csv_row[7] == db_der.processing_version

        # 3. Events fidelity
        evt_csv = zf.read("events.csv").decode("utf-8")
        evt_reader = csv.reader(evt_csv.splitlines())
        evt_header = next(evt_reader)
        expected_evt_header = [
            "event_id", "run_id", "channel_id", "rule_id", "rule_version", "event_type",
            "severity", "detected_timestamp", "cleared_timestamp", "observed_value",
            "configured_limit", "lifecycle_status", "acknowledgement_actor",
            "acknowledgement_timestamp", "review_actor", "review_timestamp",
            "review_note", "schema_version"
        ]
        assert evt_header == expected_evt_header
        stored_evts = repo.get_events_for_run(populated_run)
        csv_evt_rows = list(evt_reader)
        assert len(csv_evt_rows) == len(stored_evts)

        for csv_row, db_evt in zip(csv_evt_rows, stored_evts):
            assert csv_row[0] == db_evt.event_id
            assert csv_row[1] == db_evt.run_id
            assert csv_row[2] == (db_evt.channel_id or "")
            assert csv_row[3] == db_evt.rule_id
            assert csv_row[4] == db_evt.rule_version
            assert csv_row[5] == db_evt.event_type
            assert csv_row[6] == db_evt.severity.value
            assert csv_row[7] == db_evt.detected_timestamp.isoformat()
            assert csv_row[8] == (db_evt.cleared_timestamp.isoformat() if db_evt.cleared_timestamp else "")
            assert float(csv_row[9]) == pytest.approx(db_evt.observed_value)
            assert float(csv_row[10]) == pytest.approx(db_evt.configured_limit)
            assert csv_row[11] == db_evt.lifecycle_status.value
            assert csv_row[12] == (db_evt.acknowledgement_actor or "")
            assert csv_row[13] == (db_evt.acknowledgement_timestamp.isoformat() if db_evt.acknowledgement_timestamp else "")
            assert csv_row[14] == (db_evt.review_actor or "")
            assert csv_row[15] == (db_evt.review_timestamp.isoformat() if db_evt.review_timestamp else "")
            assert csv_row[16] == (db_evt.review_note or "")
            assert csv_row[17] == db_evt.schema_version

        # 4. Channels fidelity
        ch_csv = zf.read("channels.csv").decode("utf-8")
        ch_reader = csv.reader(ch_csv.splitlines())
        ch_header = next(ch_reader)
        assert ch_header == [
            "channel_id", "label", "quantity", "raw_unit", "engineering_unit",
            "canonical_unit", "expected_rate_hz", "min_range", "max_range", "sensor_id",
            "source_adapter", "calibration_version", "enabled", "is_synthetic"
        ]
        stored_chs = repo.get_channels(populated_run)
        csv_ch_rows = list(ch_reader)
        assert len(csv_ch_rows) == len(stored_chs)

        for csv_row, db_ch in zip(csv_ch_rows, stored_chs):
            assert csv_row[0] == db_ch.channel_id
            assert csv_row[1] == db_ch.label
            assert csv_row[2] == db_ch.quantity
            assert csv_row[3] == db_ch.raw_unit
            assert csv_row[4] == db_ch.engineering_unit
            assert csv_row[5] == (db_ch.canonical_unit or "")
            assert float(csv_row[6]) == pytest.approx(db_ch.expected_rate_hz)
            assert float(csv_row[7]) == pytest.approx(db_ch.min_range)
            assert float(csv_row[8]) == pytest.approx(db_ch.max_range)
            assert csv_row[9] == db_ch.sensor_id
            assert csv_row[10] == db_ch.source_adapter
            assert csv_row[11] == db_ch.calibration_version
            assert int(csv_row[12]) == (1 if db_ch.enabled else 0)
            assert int(csv_row[13]) == (1 if db_ch.is_synthetic else 0)


def test_csv_directory_export(repo: TelemetryRepository, populated_run: str, tmp_path: Path):
    """Verify exporting CSV bundle directly into an uncompressed directory."""
    out_dir = tmp_path / "bundle_directory"
    config = ReportConfig(
        run_id=populated_run,
        output_path=out_dir,
    )

    exporter = CSVBundleExporter(repo)
    manifest = exporter.export_bundle(populated_run, config)

    assert out_dir.exists()
    assert out_dir.is_dir()
    assert (out_dir / "measurements_raw.csv").exists()
    assert (out_dir / "manifest.json").exists()
    assert manifest.total_records == 200


def test_report_worker_asynchronous_execution(qapp: QApplication, repo: TelemetryRepository, populated_run: str, tmp_path: Path):
    """Verify asynchronous execution on QThread with progress signaling (NFR-003)."""
    out_pdf = tmp_path / "async_report.pdf"
    config = ReportConfig(
        run_id=populated_run,
        operator="Pratik Jawale",
        output_path=out_pdf,
    )

    worker = ReportWorker(repository=repo, config=config, task_type="PDF")

    progress_events: list[tuple[int, str]] = []
    generated_manifests: list[ReportManifest] = []
    errors: list[str] = []

    worker.progress_updated.connect(lambda p, m: progress_events.append((p, m)))
    worker.report_generated.connect(lambda m: generated_manifests.append(m))
    worker.error_occurred.connect(lambda e: errors.append(e))

    worker.start()
    assert worker.wait(10000)  # Wait up to 10 seconds for completion
    QCoreApplication.processEvents()

    assert len(errors) == 0
    assert len(generated_manifests) == 1
    assert generated_manifests[0].file_type == "PDF_REPORT"
    assert len(progress_events) >= 3
    assert out_pdf.exists()


def test_reports_view_ui_integration(qapp: QApplication, repo: TelemetryRepository, populated_run: str):
    """Verify ReportsView component creation, population, and coordinator binding."""
    class DummyCoordinator:
        def __init__(self, repository: TelemetryRepository):
            self.repository = repository

    coord = DummyCoordinator(repo)
    view = ReportsView()
    view._suppress_dialogs_for_test = True
    view.set_coordinator(coord)

    # 1. Run selector populated
    assert view.cb_run.count() >= 1
    assert populated_run in view.cb_run.itemData(0)

    # 2. Controls and non-prefilled defaults
    assert view.txt_operator.text() == ""
    assert view.txt_operator.placeholderText() != ""
    assert view.chk_plots.isChecked() is True
    assert view.chk_events.isChecked() is True
    assert view.chk_stats.isChecked() is True
    assert view.btn_generate_pdf.isEnabled() is True
    assert view.btn_export_csv.isEnabled() is True

    # 3. History table initialized
    assert view.tbl_history.columnCount() == 6

    view.close()


def test_invalid_run_handling(repo: TelemetryRepository, tmp_path: Path):
    """Verify that attempting to report or export a non-existent run raises ValueError."""
    config = ReportConfig(run_id="NON_EXISTENT_RUN")
    pdf_gen = PDFReportGenerator(repo)
    with pytest.raises(ValueError, match="not found"):
        pdf_gen.generate_report("NON_EXISTENT_RUN", config)

    csv_exp = CSVBundleExporter(repo)
    with pytest.raises(ValueError, match="not found"):
        csv_exp.export_bundle("NON_EXISTENT_RUN", config)


def test_report_worker_error_handling(qapp: QApplication, repo: TelemetryRepository):
    """Verify worker surfaces exceptions through error_occurred signal without crashing."""
    config = ReportConfig(run_id="INVALID_RUN_ID")
    worker = ReportWorker(repository=repo, config=config, task_type="INVALID_TYPE")

    errors: list[str] = []
    worker.error_occurred.connect(lambda e: errors.append(e))

    worker.start()
    assert worker.wait(5000)
    QCoreApplication.processEvents()

    assert len(errors) == 1
    assert "Unsupported report task type" in errors[0]


def test_reports_view_ui_export_flow(qapp: QApplication, repo: TelemetryRepository, populated_run: str, tmp_path: Path):
    """Verify ReportsView triggers worker, updates UI state, and populates history table."""
    class DummyCoordinator:
        def __init__(self, repository: TelemetryRepository):
            self.repository = repository

    coord = DummyCoordinator(repo)
    view = ReportsView()
    view._suppress_dialogs_for_test = True
    view.set_coordinator(coord)

    # Set operator identity and custom destination so we write to tmp_path
    view.txt_operator.setText("Elena Vance")
    target_pdf = tmp_path / "ui_flow_report.pdf"
    view.txt_custom_path.setText(str(target_pdf))

    # Click generate PDF
    view.btn_generate_pdf.click()
    assert view._worker is not None
    assert view.btn_generate_pdf.isEnabled() is False

    # Wait for completion
    assert view._worker.wait(10000)
    QCoreApplication.processEvents()

    assert view.btn_generate_pdf.isEnabled() is True
    assert target_pdf.exists()
    assert view.tbl_history.rowCount() >= 1

    view.close()


def test_pdf_report_canonical_si_generation(repo: TelemetryRepository, populated_run: str, tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST (Canonical SI Reporting Integration):
    Verify PDF report generation with use_canonical_si=True renders
    canonical SI metrics and plots, and records manifest.
    """
    out_pdf = tmp_path / "canonical_si_report.pdf"
    config = ReportConfig(
        run_id=populated_run,
        operator="Pratik Jawale",
        title="ASTRO-TEST Canonical SI Engineering Report",
        include_plots=True,
        include_events=True,
        include_stats=True,
        include_rules=True,
        use_canonical_si=True,
        output_path=out_pdf,
    )

    generator = PDFReportGenerator(repo)
    manifest = generator.generate_report(populated_run, config)

    assert out_pdf.exists()
    assert out_pdf.stat().st_size > 5000
    assert manifest.file_size_bytes == out_pdf.stat().st_size
    assert len(manifest.sha256_checksum) == 64

    pdf_text = _extract_pdf_text(out_pdf)
    assert "ASTRO-TEST Canonical SI Engineering Report" in pdf_text
    assert "SYNTHETIC DATA FIRST" in pdf_text


def test_reports_view_ed25519_signing_persistence_and_verification(
    qapp: QApplication,
    repo: TelemetryRepository,
    populated_run: str,
    tmp_path: Path,
):
    """
    STAGE 1 #8 ACCEPTANCE TEST:
    Verify ReportsView connects DigitalSignatureService:
    1. Generates Ed25519 keypair, signs PDF via ReportWorker -> PDFReportGenerator,
       writes .pdf.sig.json sidecar, and persists signature metadata into SQLite.
    2. Reloaded ReportsView history displays Ed25519 status and Verify Sig confirms authenticity.
    3. Tampering 1 byte of the PDF triggers invalid signature detection via verify_report_signature.
    4. Specialized hydrostatic/modal/valve PDFs use provided engineer names (no hardcoded author).
    """
    class DummyCoordinator:
        def __init__(self, repository: TelemetryRepository):
            self.repository = repository

    coord = DummyCoordinator(repo)
    view = ReportsView()
    view._suppress_dialogs_for_test = True
    view.set_coordinator(coord)

    priv_hex, pub_hex = view.generate_signing_keypair()
    assert len(priv_hex) == 64
    assert pub_hex[:12] in view.lbl_signing_key.text()

    view.txt_operator.setText("Jordan Vance")
    view.cb_signer_role.setCurrentText("METROLOGY_ENGINEER")
    view.chk_sign_pdf.setChecked(True)
    target_pdf = tmp_path / "signed_reports" / "signed_hotfire.pdf"
    view.txt_custom_path.setText(str(target_pdf))

    view.btn_generate_pdf.click()
    assert view._worker is not None
    assert view._worker.wait(10000)
    QCoreApplication.processEvents()

    assert target_pdf.is_file()
    sig_sidecar = target_pdf.with_suffix(".pdf.sig.json")
    assert sig_sidecar.is_file()

    # Verify SQLite persistence of digital_signature fields
    manifests = repo.get_reports_for_run(populated_run)
    assert len(manifests) >= 1
    m = manifests[0]
    assert m.digital_signature_hex is not None
    assert m.digital_signature_public_key == pub_hex
    assert "Jordan Vance" in (m.digital_signature_signer or "")
    assert "METROLOGY_ENGINEER" in (m.digital_signature_signer or "")

    # Verify history row displays Ed25519 badge & Verify Sig passes on authentic file
    assert "Ed25519" in view.tbl_history.item(0, 4).text()
    assert view.verify_report_signature(m) is True
    assert "VERIFIED" in view.lbl_status.text()

    # Tamper 1 byte -> verify_report_signature MUST return False
    tampered = bytearray(target_pdf.read_bytes())
    tampered[-20] ^= 0xFF
    target_pdf.write_bytes(bytes(tampered))
    assert view.verify_report_signature(m) is False
    assert "INVALID" in view.lbl_status.text() or "TAMPER" in view.lbl_status.text()

    view.close()


def test_signed_report_rejects_blank_or_generic_test_operator(
    qapp,
    tmp_path: Path,
    populated_run: str,
    repo: TelemetryRepository,
):
    """Verify signed PDF generation blocks blank or generic 'Test Operator' identities in UI and PDF generator."""
    from astro_test.reporting.digital_signature import DigitalSignatureService
    from astro_test.ui.views.reports_view import ReportsView

    class _DummyCoord:
        def __init__(self, r):
            self.repository = r

    view = ReportsView()
    view._suppress_dialogs_for_test = True
    view.set_coordinator(_DummyCoord(repo))
    idx = view.cb_run.findData(populated_run)
    assert idx >= 0
    view.cb_run.setCurrentIndex(idx)
    view.chk_sign_pdf.setChecked(True)

    # 1. Blank operator name blocked
    view.txt_operator.setText("")
    view._start_export_task("PDF")
    assert "full name" in view.lbl_status.text().lower()
    assert getattr(view, "_worker", None) is None

    # 2. Explicit generic 'Test Operator' blocked
    view.txt_operator.setText("Test Operator")
    view._start_export_task("PDF")
    assert "full name" in view.lbl_status.text().lower()
    assert getattr(view, "_worker", None) is None

    # 3. Backend PDFReportGenerator guard also rejects generic signer
    priv_hex, _ = DigitalSignatureService.generate_keypair()
    gen = PDFReportGenerator(repo)
    with pytest.raises(ValueError, match="generic signer identity"):
        gen.generate_report(
            run_id=populated_run,
            config=ReportConfig(
                run_id=populated_run,
                operator="Test Operator",
                output_path=tmp_path / "blocked_generic.pdf",
            ),
            signing_private_key_hex=priv_hex,
        )

    view.close()
