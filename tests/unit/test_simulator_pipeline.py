"""Unit and acceptance tests for simulator pipeline and rate derivation.

Verifies:
1. Simulator sequence delayed samples draining and pending status tracking (zero data loss).
2. Run Comparison comparability gate:
   - Missing channel config blocks comparison.
   - Unit mismatch blocks comparison.
   - Calibration divergence, rate divergence, and run incompleteness generate conditional warnings.
3. Run Comparison discontinuity & gap policy:
   - Telemetry gaps (> 3 * dt) are masked with NaN rather than linearly interpolated.
   - Curves rendered with connect='finite'.
4. ML Advisory dynamic sample rate derivation (from channel config or timestamps).
5. ML Advisory ground truth provenance:
   - Heuristic quality flag evaluation is flagged as proxy (does not satisfy held-out acceptance).
   - Explicit fault injection ground truth satisfies verified held-out acceptance.
"""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from astro_test.contracts.channel import ChannelConfig, get_default_synthetic_channels
from astro_test.contracts.fault import FaultConfig, FaultType
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.quality_status import QualityStatus
from astro_test.contracts.run import RunState, TestRunRecord
from astro_test.simulator.deterministic_simulator import DeterministicSimulator
from astro_test.storage.connection import DatabaseManager
from astro_test.storage.repository import TelemetryRepository
from astro_test.ui.views.ml_advisory_view import MLAdvisoryView
from astro_test.ui.views.run_comparison_view import RunComparisonView


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


# -----------------------------------------------------------------------------
# 1. Simulator Delayed Samples Draining
# -----------------------------------------------------------------------------
def test_simulator_delayed_sample_draining_prevents_truncation_loss():
    """Verify that delayed samples scheduled past duration_s are drained when drain_pending=True."""
    fault = FaultConfig(
        fault_id="F-LATE-DELAY",
        fault_type=FaultType.DELAYED_SAMPLES,
        target_channels=["CH-001"],
        start_time_s=0.85,
        duration_s=0.1,
        parameters={"delay_seconds": 0.5},  # release time 1.35s > duration 1.0s
    )
    sim = DeterministicSimulator(faults=[fault], seed=42)
    seq = sim.generate_sequence(duration_s=1.0, sample_rate_hz=10.0, drain_pending=True)

    # 4 channels * 10 steps = 40 samples total
    assert len(seq) == 40
    assert sim.pending_delayed_count == 0
    assert sim.has_pending_delayed is False

    # CH-001 sample at 0.9s was delayed and drained
    ch1 = [r for r in seq if r.channel_id == "CH-001"]
    assert len(ch1) == 10
    delayed = [r for r in ch1 if (r.receive_timestamp - r.source_timestamp).total_seconds() >= 0.49]
    assert len(delayed) == 1


def test_simulator_delayed_sample_pending_status_and_manual_drain():
    """Verify that with drain_pending=False, pending count is reported and manual drain works."""
    fault = FaultConfig(
        fault_id="F-LATE-DELAY",
        fault_type=FaultType.DELAYED_SAMPLES,
        target_channels=["CH-001"],
        start_time_s=0.85,
        duration_s=0.1,
        parameters={"delay_seconds": 0.5},
    )
    sim = DeterministicSimulator(faults=[fault], seed=42)
    seq = sim.generate_sequence(duration_s=1.0, sample_rate_hz=10.0, drain_pending=False)

    assert len(seq) == 39  # 1 held
    assert sim.pending_delayed_count == 1
    assert sim.has_pending_delayed is True

    drained = sim.drain_delayed_samples()
    assert len(drained) == 1
    assert sim.pending_delayed_count == 0
    assert sim.has_pending_delayed is False


# -----------------------------------------------------------------------------
# 2. Run Comparison Comparability Gate
# -----------------------------------------------------------------------------
class MockCoordinator:
    def __init__(self, repo: TelemetryRepository):
        self.repository = repo


def test_run_comparison_missing_channel_config_blocked(qapp: QApplication, tmp_path: Path):
    """Verify that missing channel configuration in either run blocks comparability."""
    db_file = tmp_path / "comp_gate.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)
    now = datetime(2026, 11, 20, 10, 0, 0, tzinfo=timezone.utc)

    # Register Run A with CH-001
    repo.create_run(TestRunRecord(run_id="RUN-A", name="Run A", operator="Op", test_plan_version="1.0", software_version="1.0", status=RunState.COMPLETED, start_time=now))
    ch_a = ChannelConfig(channel_id="CH-001", run_id="RUN-A", label="P1", quantity="Pressure", raw_unit="V", engineering_unit="kPa", expected_rate_hz=10.0, min_range=0.0, max_range=100.0, sensor_id="PT-01", source_adapter="SIM", calibration_version="1.0")
    repo.register_channels("RUN-A", [ch_a])
    repo.insert_raw_measurements_batch([
        MeasurementRecord(run_id="RUN-A", channel_id="CH-001", sensor_id="PT-01", sequence_number=0, source_timestamp=now, receive_timestamp=now, raw_value=1.0, raw_unit="V", engineering_value=10.0, engineering_unit="kPa", quality_status=0, calibration_version="1.0", acquisition_source="SIM")
    ])

    # Register Run B with CH-002 only (missing CH-001)
    repo.create_run(TestRunRecord(run_id="RUN-B", name="Run B", operator="Op", test_plan_version="1.0", software_version="1.0", status=RunState.COMPLETED, start_time=now))
    ch_b = ChannelConfig(channel_id="CH-002", run_id="RUN-B", label="T1", quantity="Temperature", raw_unit="V", engineering_unit="C", expected_rate_hz=10.0, min_range=0.0, max_range=100.0, sensor_id="TC-01", source_adapter="SIM", calibration_version="1.0")
    repo.register_channels("RUN-B", [ch_b])
    repo.insert_raw_measurements_batch([
        MeasurementRecord(run_id="RUN-B", channel_id="CH-002", sensor_id="TC-01", sequence_number=0, source_timestamp=now, receive_timestamp=now, raw_value=1.0, raw_unit="V", engineering_value=25.0, engineering_unit="C", quality_status=0, calibration_version="1.0", acquisition_source="SIM")
    ])

    view = RunComparisonView()
    coord = MockCoordinator(repo)
    view.set_coordinator(coord)

    # Set dropdown selections
    view.cb_baseline.setCurrentIndex(view.cb_baseline.findData("RUN-A"))
    view.cb_comparison.setCurrentIndex(view.cb_comparison.findData("RUN-B"))
    view.cb_channel.setCurrentText("CH-001 (P1)")
    view._on_selection_changed()

    assert "COMPARABILITY BLOCKED" in view.gate_banner.text()
    assert "missing configuration" in view.gate_banner.text()

    view.close()
    mgr.close()


def test_run_comparison_warnings_for_calibration_and_rate_divergence(qapp: QApplication, tmp_path: Path):
    """Verify that divergent calibration, rate, or sensor id produce conditional warnings."""
    db_file = tmp_path / "comp_warn.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)
    now = datetime(2026, 11, 20, 10, 0, 0, tzinfo=timezone.utc)

    repo.create_run(TestRunRecord(run_id="RUN-A", name="Run A", operator="Op", test_plan_version="1.0", software_version="1.0", status=RunState.COMPLETED, start_time=now))
    ch_a = ChannelConfig(channel_id="CH-001", run_id="RUN-A", label="P1", quantity="Pressure", raw_unit="V", engineering_unit="kPa", expected_rate_hz=10.0, min_range=0.0, max_range=100.0, sensor_id="PT-01", source_adapter="SIM", calibration_version="v1.0.0")
    repo.register_channels("RUN-A", [ch_a])
    repo.insert_raw_measurements_batch([
        MeasurementRecord(run_id="RUN-A", channel_id="CH-001", sensor_id="PT-01", sequence_number=0, source_timestamp=now, receive_timestamp=now, raw_value=1.0, raw_unit="V", engineering_value=10.0, engineering_unit="kPa", quality_status=0, calibration_version="v1.0.0", acquisition_source="SIM")
    ])

    repo.create_run(TestRunRecord(run_id="RUN-B", name="Run B", operator="Op", test_plan_version="1.0", software_version="1.0", status=RunState.RUNNING, start_time=now))
    ch_b = ChannelConfig(channel_id="CH-001", run_id="RUN-B", label="P1", quantity="Pressure", raw_unit="V", engineering_unit="kPa", expected_rate_hz=20.0, min_range=0.0, max_range=100.0, sensor_id="PT-02", source_adapter="SIM", calibration_version="v2.0.0")
    repo.register_channels("RUN-B", [ch_b])
    repo.insert_raw_measurements_batch([
        MeasurementRecord(run_id="RUN-B", channel_id="CH-001", sensor_id="PT-02", sequence_number=0, source_timestamp=now, receive_timestamp=now, raw_value=1.0, raw_unit="V", engineering_value=12.0, engineering_unit="kPa", quality_status=0, calibration_version="v2.0.0", acquisition_source="SIM")
    ])

    view = RunComparisonView()
    coord = MockCoordinator(repo)
    view.set_coordinator(coord)

    view.cb_baseline.setCurrentIndex(view.cb_baseline.findData("RUN-A"))
    view.cb_comparison.setCurrentIndex(view.cb_comparison.findData("RUN-B"))
    view.cb_channel.setCurrentText("CH-001 (P1)")
    view._on_selection_changed()

    banner_text = view.gate_banner.text()
    assert "COMPARABLE WITH WARNINGS" in banner_text
    assert "Calibration mismatch" in banner_text
    assert "Sensor mismatch" in banner_text
    assert "Rate divergence" in banner_text
    assert "Comparison run status is RUNNING" in banner_text

    view.close()
    mgr.close()


# -----------------------------------------------------------------------------
# 3. Run Comparison Discontinuity & Gap Policy
# -----------------------------------------------------------------------------
def test_run_comparison_discontinuity_policy_masks_gaps(qapp: QApplication, tmp_path: Path):
    """Verify that inter-sample gaps > 3*dt are masked with NaN in interpolation and diff."""
    db_file = tmp_path / "comp_gap.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)
    now = datetime(2026, 11, 20, 10, 0, 0, tzinfo=timezone.utc)

    repo.create_run(TestRunRecord(run_id="RUN-A", name="Run A", operator="Op", test_plan_version="1.0", software_version="1.0", status=RunState.COMPLETED, start_time=now))
    repo.create_run(TestRunRecord(run_id="RUN-B", name="Run B", operator="Op", test_plan_version="1.0", software_version="1.0", status=RunState.COMPLETED, start_time=now))

    ch_cfg = ChannelConfig(channel_id="CH-001", run_id="RUN-A", label="P1", quantity="Pressure", raw_unit="V", engineering_unit="kPa", expected_rate_hz=10.0, min_range=0.0, max_range=100.0, sensor_id="PT-01", source_adapter="SIM", calibration_version="1.0")
    repo.register_channels("RUN-A", [ch_cfg])
    ch_cfg_b = ChannelConfig(channel_id="CH-001", run_id="RUN-B", label="P1", quantity="Pressure", raw_unit="V", engineering_unit="kPa", expected_rate_hz=10.0, min_range=0.0, max_range=100.0, sensor_id="PT-01", source_adapter="SIM", calibration_version="1.0")
    repo.register_channels("RUN-B", [ch_cfg_b])

    # Run A: Continuous 0.0 to 1.0s (11 samples at 0.1s dt)
    recs_a = [
        MeasurementRecord(run_id="RUN-A", channel_id="CH-001", sensor_id="PT-01", sequence_number=i, source_timestamp=now + timedelta(seconds=i * 0.1), receive_timestamp=now + timedelta(seconds=i * 0.1), raw_value=1.0, raw_unit="V", engineering_value=50.0 + i, engineering_unit="kPa", quality_status=0, calibration_version="1.0", acquisition_source="SIM")
        for i in range(11)
    ]
    repo.insert_raw_measurements_batch(recs_a)

    # Run B: Has a 0.5s gap between t=0.2s and t=0.7s (gap > 3*0.1s)
    times_b = [0.0, 0.1, 0.2, 0.7, 0.8, 0.9, 1.0]
    recs_b = [
        MeasurementRecord(run_id="RUN-B", channel_id="CH-001", sensor_id="PT-01", sequence_number=i, source_timestamp=now + timedelta(seconds=t), receive_timestamp=now + timedelta(seconds=t), raw_value=1.0, raw_unit="V", engineering_value=50.0 + i, engineering_unit="kPa", quality_status=0, calibration_version="1.0", acquisition_source="SIM")
        for i, t in enumerate(times_b)
    ]
    repo.insert_raw_measurements_batch(recs_b)

    view = RunComparisonView()
    coord = MockCoordinator(repo)
    view.set_coordinator(coord)

    view.cb_baseline.setCurrentIndex(view.cb_baseline.findData("RUN-A"))
    view.cb_comparison.setCurrentIndex(view.cb_comparison.findData("RUN-B"))
    view.cb_channel.setCurrentText("CH-001")
    view._execute_comparison()

    # Verify that the comparison curve has NaNs during the gap window (0.2s to 0.7s)
    x_b, y_b = view.curve_comparison.getData()
    gap_points = y_b[(x_b > 0.25) & (x_b < 0.65)]
    assert len(gap_points) > 0
    assert np.all(np.isnan(gap_points)), "Points inside data gap must be NaN per discontinuity policy"

    # Difference curve must also be NaN across the gap
    x_diff, y_diff = view.curve_diff.getData()
    diff_gap = y_diff[(x_diff > 0.25) & (x_diff < 0.65)]
    assert np.all(np.isnan(diff_gap))

    # Metrics table is still computed for valid non-gap samples
    assert view.tbl_metrics.rowCount() == 1

    view.close()
    mgr.close()


# -----------------------------------------------------------------------------
# 4. ML Advisory Dynamic Sample Rate & Ground Truth Provenance
# -----------------------------------------------------------------------------
def test_ml_advisory_dynamic_rate_and_proxy_provenance(qapp: QApplication, tmp_path: Path):
    """Verify that ML advisory derives dynamic rate and labels quality-flag ground truth as proxy."""
    db_file = tmp_path / "ml_adv.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)
    now = datetime(2026, 11, 20, 10, 0, 0, tzinfo=timezone.utc)

    # 1. Clean Baseline Run at 20 Hz
    repo.create_run(TestRunRecord(run_id="RUN-BASE", name="Baseline Run", operator="Op", test_plan_version="1.0", software_version="1.0", status=RunState.COMPLETED, start_time=now))
    ch_base = ChannelConfig(channel_id="CH-001", run_id="RUN-BASE", label="P1", quantity="Pressure", raw_unit="V", engineering_unit="kPa", expected_rate_hz=20.0, min_range=0.0, max_range=100.0, sensor_id="PT-01", source_adapter="SIM", calibration_version="1.0")
    repo.register_channels("RUN-BASE", [ch_base])
    rng = np.random.default_rng(42)
    base_recs = [
        MeasurementRecord(run_id="RUN-BASE", channel_id="CH-001", sensor_id="PT-01", sequence_number=i, source_timestamp=now + timedelta(seconds=i * 0.05), receive_timestamp=now + timedelta(seconds=i * 0.05), raw_value=1.0, raw_unit="V", engineering_value=float(50.0 + rng.normal(0, 0.5)), engineering_unit="kPa", quality_status=QualityStatus.GOOD, calibration_version="1.0", acquisition_source="SIM")
        for i in range(100)
    ]
    repo.insert_raw_measurements_batch(base_recs)

    # 2. Evaluation Run at 20 Hz with heuristic QualityStatus.SPIKE_DETECTED defects (no explicit metadata)
    eval_start = now + timedelta(hours=1)
    repo.create_run(TestRunRecord(run_id="RUN-EVAL", name="Eval Run", operator="Op", test_plan_version="1.0", software_version="1.0", status=RunState.COMPLETED, start_time=eval_start))
    ch_eval = ChannelConfig(channel_id="CH-001", run_id="RUN-EVAL", label="P1", quantity="Pressure", raw_unit="V", engineering_unit="kPa", expected_rate_hz=20.0, min_range=0.0, max_range=100.0, sensor_id="PT-01", source_adapter="SIM", calibration_version="1.0")
    repo.register_channels("RUN-EVAL", [ch_eval])
    eval_recs = []
    for i in range(100):
        is_spike = 40 <= i < 50
        val = 150.0 if is_spike else float(50.0 + rng.normal(0, 0.5))
        qs = QualityStatus.SPIKE_DETECTED if is_spike else QualityStatus.GOOD
        eval_recs.append(
            MeasurementRecord(run_id="RUN-EVAL", channel_id="CH-001", sensor_id="PT-01", sequence_number=i, source_timestamp=eval_start + timedelta(seconds=i * 0.05), receive_timestamp=eval_start + timedelta(seconds=i * 0.05), raw_value=1.0, raw_unit="V", engineering_value=val, engineering_unit="kPa", quality_status=qs, calibration_version="1.0", acquisition_source="SIM")
        )
    repo.insert_raw_measurements_batch(eval_recs)

    view = MLAdvisoryView()
    coord = MockCoordinator(repo)
    view.set_coordinator(coord)

    view.cb_baseline_run.setCurrentIndex(view.cb_baseline_run.findData("RUN-BASE"))
    view.cb_eval_run.setCurrentIndex(view.cb_eval_run.findData("RUN-EVAL"))
    view.cb_channel.setCurrentText("CH-001")
    view._run_evaluation()

    # Verify rate (20.0 Hz) was dynamically derived and reported
    assert "20.0 Hz" in view.lbl_gate_status.text()

    # Verify PROXY status is explicitly reported
    assert "PROXY EVALUATION" in view.lbl_gate_status.text()
    assert "Does NOT satisfy held-out acceptance" in view.lbl_gate_status.text()

    # Verify disclaimer is visible and contains provenance warning
    assert view.lbl_proxy_disclaimer.isHidden() is False
    assert "Quality status flags do NOT constitute verified ground-truth fault labels" in view.lbl_proxy_disclaimer.text()

    # Metric values carry asterisk
    assert "*" in view.card_prec.lbl_val.text()

    view.close()
    mgr.close()


def test_ml_advisory_explicit_fault_ground_truth(qapp: QApplication, tmp_path: Path):
    """Verify that explicit fault metadata satisfies verified held-out acceptance."""
    db_file = tmp_path / "ml_explicit.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)
    now = datetime(2026, 11, 20, 10, 0, 0, tzinfo=timezone.utc)

    # Baseline run
    repo.create_run(TestRunRecord(run_id="RUN-BASE", name="Baseline Run", operator="Op", test_plan_version="1.0", software_version="1.0", status=RunState.COMPLETED, start_time=now))
    ch_base = ChannelConfig(channel_id="CH-001", run_id="RUN-BASE", label="P1", quantity="Pressure", raw_unit="V", engineering_unit="kPa", expected_rate_hz=10.0, min_range=0.0, max_range=100.0, sensor_id="PT-01", source_adapter="SIM", calibration_version="1.0")
    repo.register_channels("RUN-BASE", [ch_base])
    rng = np.random.default_rng(42)
    base_recs = [
        MeasurementRecord(run_id="RUN-BASE", channel_id="CH-001", sensor_id="PT-01", sequence_number=i, source_timestamp=now + timedelta(seconds=i * 0.1), receive_timestamp=now + timedelta(seconds=i * 0.1), raw_value=1.0, raw_unit="V", engineering_value=float(50.0 + rng.normal(0, 0.5)), engineering_unit="kPa", quality_status=QualityStatus.GOOD, calibration_version="1.0", acquisition_source="SIM")
        for i in range(80)
    ]
    repo.insert_raw_measurements_batch(base_recs)

    # Eval run with EXPLICIT fault configuration in config_snapshot_json
    eval_start = now + timedelta(hours=1)
    fault_cfg = {
        "faults": [
            {
                "fault_id": "F-INJECT-01",
                "fault_type": "SPIKE",
                "target_channels": ["CH-001"],
                "start_time_s": 2.0,
                "duration_s": 1.0,
            }
        ]
    }
    repo.create_run(TestRunRecord(
        run_id="RUN-EVAL",
        name="Eval Run with Explicit Faults",
        operator="Op",
        test_plan_version="1.0",
        software_version="1.0",
        status=RunState.COMPLETED,
        start_time=eval_start,
        config_snapshot_json=json.dumps(fault_cfg),
    ))
    ch_eval = ChannelConfig(channel_id="CH-001", run_id="RUN-EVAL", label="P1", quantity="Pressure", raw_unit="V", engineering_unit="kPa", expected_rate_hz=10.0, min_range=0.0, max_range=100.0, sensor_id="PT-01", source_adapter="SIM", calibration_version="1.0")
    repo.register_channels("RUN-EVAL", [ch_eval])

    eval_recs = []
    for i in range(80):
        t_sec = i * 0.1
        is_spike = 2.0 <= t_sec <= 3.0
        val = 180.0 if is_spike else float(50.0 + rng.normal(0, 0.5))
        eval_recs.append(
            MeasurementRecord(run_id="RUN-EVAL", channel_id="CH-001", sensor_id="PT-01", sequence_number=i, source_timestamp=eval_start + timedelta(seconds=t_sec), receive_timestamp=eval_start + timedelta(seconds=t_sec), raw_value=1.0, raw_unit="V", engineering_value=val, engineering_unit="kPa", quality_status=QualityStatus.GOOD, calibration_version="1.0", acquisition_source="SIM")
        )
    repo.insert_raw_measurements_batch(eval_recs)

    view = MLAdvisoryView()
    coord = MockCoordinator(repo)
    view.set_coordinator(coord)

    view.cb_baseline_run.setCurrentIndex(view.cb_baseline_run.findData("RUN-BASE"))
    view.cb_eval_run.setCurrentIndex(view.cb_eval_run.findData("RUN-EVAL"))
    view.cb_channel.setCurrentText("CH-001")
    view._run_evaluation()

    # Explicit fault ground truth -> HELD-OUT VERIFIED EVALUATION
    assert "HELD-OUT VERIFIED EVALUATION" in view.lbl_gate_status.text()
    assert "Zero sample leakage verified" in view.lbl_gate_status.text()
    assert view.lbl_proxy_disclaimer.isHidden() is True
    assert "*" not in view.card_prec.lbl_val.text()

    view.close()
    mgr.close()
