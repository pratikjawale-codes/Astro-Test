"""Automated acceptance test suite for Stage 10: Timing & Sensor Maturity.

Governing Specifications:
- Master Specification v2.0, Section 8.3 & Section 9
- SEN-04: Visible Flagging of Expired/Missing Calibrations & Calculation Gating
- SEN-06: TEDS Support & Raw Payload Preservation (IEEE 1451.4-2004)
- REQ-TIME-001: Multi-Clock Preservation & Independent Timebases (IEEE 802.1AS TSN)
- REQ-SAFE-001 & REQ-SAFE-002: Read-Only Invariant & Advisory Data Capture
"""

import hashlib
import struct
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest

from astra_test.contracts.sensor import BridgeTopology, CalibrationRecordContract, SensorContract
from astra_test.services.calibration_service import (
    CalibrationAuditResult,
    CalibrationService,
    CalibrationStatusEnum,
    SensorCalibrationAuditReport,
)
from astra_test.acquisition.adapters.teds import TEDSPayload, TEDSParser
from astra_test.acquisition.adapters.tsn_sync import (
    MeasuredTimingReport,
    TSNSyncReport,
    TSNSyncState,
    TSNSynchronizer,
)
from astra_test.acquisition.adapters.nidaqmx_adapter import NIDaqmxAdapter
from astra_test.storage.repository import TelemetryRepository


# ==============================================================================
# SEN-04: Calibration Audit & Calculation Gating Tests
# ==============================================================================

class TestCalibrationServiceSEN04:
    """Verifies calibration audit policies and calculation gating under SEN-04."""

    @pytest.fixture
    def sample_valid_cert(self) -> CalibrationRecordContract:
        now = datetime.now(timezone.utc)
        return CalibrationRecordContract(
            calibration_id="CAL-REC-PT01",
            sensor_id="SENSOR-PT01",
            certificate_id="NIST-TRACEABLE-2026-8812",
            issue_date_utc=(now - timedelta(days=30)).isoformat(),
            expiry_date_utc=(now + timedelta(days=335)).isoformat(),
            polynomial_coefficients=[0.05, 100.2, -0.01],
            expanded_uncertainty=0.045,
            coverage_factor_k=2.0,
            laboratory_name="National Metrology Standards Lab",
            certificate_sha256=hashlib.sha256(b"CERT_BYTES").hexdigest(),
        )

    def test_audit_valid_calibration(self, sample_valid_cert: CalibrationRecordContract):
        svc = CalibrationService()
        svc.register_calibration(sample_valid_cert)

        audit = svc.audit_sensor("SENSOR-PT01")
        assert audit.status == CalibrationStatusEnum.VALID
        assert audit.is_valid is True
        assert audit.certificate_id == "NIST-TRACEABLE-2026-8812"
        assert audit.days_until_expiry is not None
        assert audit.days_until_expiry > 300
        assert audit.expanded_uncertainty == 0.045
        assert audit.coverage_factor_k == 2.0
        assert audit.polynomial_degree == 2
        assert "valid for" in audit.flag_reason.lower()

    def test_audit_expired_calibration(self):
        now = datetime.now(timezone.utc)
        expired_cert = CalibrationRecordContract(
            calibration_id="CAL-REC-TC01",
            sensor_id="SENSOR-TC01",
            certificate_id="LAB-CERT-EXPIRED-2025",
            issue_date_utc=(now - timedelta(days=400)).isoformat(),
            expiry_date_utc=(now - timedelta(days=35)).isoformat(),
            polynomial_coefficients=[0.0, 41.276],
            expanded_uncertainty=0.15,
            coverage_factor_k=2.0,
            laboratory_name="Thermal Metrology Lab",
            certificate_sha256=hashlib.sha256(b"EXPIRED").hexdigest(),
        )
        svc = CalibrationService()
        svc.register_calibration(expired_cert)

        audit = svc.audit_sensor("SENSOR-TC01")
        assert audit.status == CalibrationStatusEnum.EXPIRED
        assert audit.is_valid is False
        assert audit.days_until_expiry is not None
        assert audit.days_until_expiry < 0
        assert "expired" in audit.flag_reason.lower()

    def test_audit_missing_calibration(self):
        svc = CalibrationService()
        audit = svc.audit_sensor("SENSOR-UNKNOWN-999")
        assert audit.status == CalibrationStatusEnum.MISSING
        assert audit.is_valid is False
        assert audit.certificate_id is None
        assert "no registered laboratory calibration" in audit.flag_reason.lower()

    def test_audit_not_yet_valid_calibration(self):
        now = datetime.now(timezone.utc)
        future_cert = CalibrationRecordContract(
            calibration_id="CAL-REC-SG01",
            sensor_id="SENSOR-SG01",
            certificate_id="FUTURE-CERT-2027",
            issue_date_utc=(now + timedelta(days=10)).isoformat(),
            expiry_date_utc=(now + timedelta(days=375)).isoformat(),
            polynomial_coefficients=[0.0, 2.0],
            expanded_uncertainty=0.01,
            coverage_factor_k=2.0,
            laboratory_name="Strain Lab",
            certificate_sha256=hashlib.sha256(b"FUTURE").hexdigest(),
        )
        svc = CalibrationService()
        svc.register_calibration(future_cert)

        audit = svc.audit_sensor("SENSOR-SG01")
        assert audit.status == CalibrationStatusEnum.NOT_YET_VALID
        assert audit.is_valid is False
        assert "not yet effective" in audit.flag_reason.lower()

    def test_audit_incomplete_record(self):
        now = datetime.now(timezone.utc)
        incomplete_cert = CalibrationRecordContract(
            calibration_id="CAL-INCOMPLETE",
            sensor_id="SENSOR-INC",
            certificate_id="INCOMPLETE-001",
            issue_date_utc=(now - timedelta(days=5)).isoformat(),
            expiry_date_utc=(now + timedelta(days=360)).isoformat(),
            polynomial_coefficients=[],  # Empty polynomial
            expanded_uncertainty=0.05,
            coverage_factor_k=2.0,
            laboratory_name="Lab",
            certificate_sha256="0" * 64,
        )
        svc = CalibrationService()
        svc.register_calibration(incomplete_cert)

        audit = svc.audit_sensor("SENSOR-INC")
        assert audit.status == CalibrationStatusEnum.INCOMPLETE
        assert audit.is_valid is False
        assert "coefficients list is empty" in audit.flag_reason.lower()

    def test_gate_calculation_enforcement(self, sample_valid_cert: CalibrationRecordContract):
        svc = CalibrationService()
        svc.register_calibration(sample_valid_cert)

        # 1. Calculation with valid certificate succeeds
        approved, reason = svc.gate_calculation("SENSOR-PT01", "ChamberPressureStressAnalysis")
        assert approved is True
        assert "Calibration approved" in reason
        assert sample_valid_cert.certificate_id in reason

        # 2. Calculation with missing certificate is blocked
        blocked_missing, missing_reason = svc.gate_calculation("SENSOR-UNREGISTERED", "ThrustIntegration")
        assert blocked_missing is False
        assert "CALCULATION BLOCKED [SEN-04]" in missing_reason
        assert "MISSING" in missing_reason

        # 3. Calculation with expired certificate is blocked
        now = datetime.now(timezone.utc)
        expired_cert = CalibrationRecordContract(
            calibration_id="CAL-OLD",
            sensor_id="SENSOR-OLD-PT",
            certificate_id="EXP-1999",
            issue_date_utc="1999-01-01T00:00:00Z",
            expiry_date_utc="2000-01-01T00:00:00Z",
            polynomial_coefficients=[0.0, 1.0],
            expanded_uncertainty=0.01,
            coverage_factor_k=2.0,
            laboratory_name="Ancient Lab",
            certificate_sha256="1" * 64,
        )
        svc.register_calibration(expired_cert)
        blocked_exp, exp_reason = svc.gate_calculation("SENSOR-OLD-PT", "HighPrecisionDSP")
        assert blocked_exp is False
        assert "CALCULATION BLOCKED [SEN-04]" in exp_reason
        assert "EXPIRED" in exp_reason

    def test_gate_channel_telemetry(self, sample_valid_cert: CalibrationRecordContract):
        svc = CalibrationService()
        svc.register_calibration(sample_valid_cert)

        # Mapped to valid sensor
        valid, _ = svc.gate_channel_telemetry("PT_CH01", "SENSOR-PT01")
        assert valid is True

        # Unmapped channel (sensor_id=None)
        no_sensor, err_msg = svc.gate_channel_telemetry("PT_CH02", None)
        assert no_sensor is False
        assert "no associated sensor_id mapped" in err_msg

    def test_persistence_integration(self, sample_valid_cert: CalibrationRecordContract):
        with tempfile.TemporaryDirectory() as tmp_dir:
            db_path = Path(tmp_dir) / "test_cal.sqlite3"
            repo = TelemetryRepository(db_path=db_path)

            svc = CalibrationService(repository=repo)
            svc.register_calibration(sample_valid_cert)

            # Create fresh service instance pointing to same repo
            svc2 = CalibrationService(repository=repo)
            audit = svc2.audit_sensor(sample_valid_cert.sensor_id)
            assert audit.status == CalibrationStatusEnum.VALID
            assert audit.certificate_id == sample_valid_cert.certificate_id

            # Cleanly close SQLite handle for Windows tempdir cleanup
            repo.db.connection.close()

    def test_calculation_engine_gating_sen04(self, sample_valid_cert: CalibrationRecordContract):
        from astra_test.materials.calculation_engine import EngineeringCalculationEngine
        from astra_test.materials.seed_catalogue import get_material_record
        from astra_test.contracts.calculation import CalculationType, CalculationStatus

        svc = CalibrationService()
        svc.register_calibration(sample_valid_cert)

        mat = get_material_record("AL-6061-T6")
        assert mat is not None

        # 1. Calculation with valid sensor calibration succeeds
        res_valid = EngineeringCalculationEngine.execute(
            calc_type=CalculationType.THIN_WALL_PRESSURE_VESSEL_STRESS,
            material=mat,
            inputs={"internal_pressure": 2.0e6, "radius": 0.5, "wall_thickness": 0.005},
            sensor_id="SENSOR-PT01",
            calibration_service=svc,
        )
        assert res_valid.status in (CalculationStatus.CALCULATED, CalculationStatus.CALCULATED_WITH_ASSUMPTIONS)
        g7 = next((g for g in res_valid.gate_checks if g.gate_id == "G7"), None)
        assert g7 is not None
        assert g7.passed is True

        # 2. Calculation with missing sensor calibration is BLOCKED under SEN-04
        res_blocked = EngineeringCalculationEngine.execute(
            calc_type=CalculationType.THIN_WALL_PRESSURE_VESSEL_STRESS,
            material=mat,
            inputs={"internal_pressure": 2.0e6, "radius": 0.5, "wall_thickness": 0.005},
            sensor_id="SENSOR-UNREGISTERED",
            calibration_service=svc,
        )
        assert res_blocked.status == CalculationStatus.BLOCKED
        g7_fail = next((g for g in res_blocked.gate_checks if g.gate_id == "G7"), None)
        assert g7_fail is not None
        assert g7_fail.passed is False
        assert "CALCULATION BLOCKED [SEN-04]" in g7_fail.rejection_reason

    def test_sensor_registry_view_ui_integration(self, qtbot):
        from astra_test.ui.views.sensor_registry_view import SensorRegistryView
        from astra_test.storage.connection import DatabaseManager
        from astra_test.storage.repository import TelemetryRepository

        db_mgr = DatabaseManager(":memory:")
        repo = TelemetryRepository(db_mgr)
        view = SensorRegistryView(repository=repo)
        qtbot.addWidget(view)

        # Verify table rows populated with audited metrology status
        assert view.table.rowCount() >= 4
        status_item = view.table.item(0, 8)
        assert status_item is not None
        assert "SYNTHETIC" in status_item.text() or "VALID" in status_item.text()

    def test_sensor_calibration_audit_report_generation(self, sample_valid_cert: CalibrationRecordContract):
        svc = CalibrationService()
        svc.register_calibration(sample_valid_cert)

        # Register an expired cert as well
        expired_cert = CalibrationRecordContract(
            calibration_id="CAL-REC-TC-EXP",
            sensor_id="SENSOR-TC-EXP",
            certificate_id="EXP-2024",
            issue_date_utc="2024-01-01T00:00:00Z",
            expiry_date_utc="2025-01-01T00:00:00Z",
            polynomial_coefficients=[0.0, 41.276],
            expanded_uncertainty=0.1,
            coverage_factor_k=2.0,
            laboratory_name="Thermal Lab",
            certificate_sha256="0" * 64,
        )
        svc.register_calibration(expired_cert)

        rep = svc.generate_sensor_calibration_audit()
        assert isinstance(rep, SensorCalibrationAuditReport)
        assert rep.total_sensors_audited == 2
        assert rep.valid_sensors_count == 1
        assert rep.expired_sensors_count == 1
        assert rep.all_calibrations_nominal is False
        assert rep.calculation_gating_enforced is True
        assert "ATTENTION_REQUIRED" in rep.audit_summary

        d = svc.export_calibration_audit_dict()
        assert isinstance(d, dict)
        assert d["total_sensors_audited"] == 2


# ==============================================================================
# SEN-06: IEEE 1451.4 TEDS Parser & Raw Byte Preservation Tests
# ==============================================================================

class TestTEDSParserSEN06:
    """Verifies IEEE 1451.4 Basic TEDS, Templates, and raw byte preservation under SEN-06."""

    def test_basic_teds_encoding_and_decoding(self):
        mfg_id = 0x0017     # 23
        model_num = 352     # 352
        v_letter = "B"
        v_num = 2
        serial_num = 104928

        # Encode compliant 64-bit Basic TEDS
        payload_bytes = TEDSParser.encode_basic_teds(
            manufacturer_id=mfg_id,
            model_number=model_num,
            version_letter=v_letter,
            version_number=v_num,
            serial_number=serial_num,
        )
        assert len(payload_bytes) == 8

        # Decode Basic TEDS
        parsed = TEDSParser.parse_basic_teds(payload_bytes)
        assert parsed["manufacturer_id"] == mfg_id
        assert parsed["model_number"] == model_num
        assert parsed["version_letter"] == v_letter
        assert parsed["version_number"] == v_num
        assert parsed["serial_number"] == serial_num
        assert parsed["checksum_valid"] is True

    def test_corrupted_basic_teds_checksum(self):
        payload_bytes = bytearray(TEDSParser.encode_basic_teds(10, 20, "A", 1, 100))
        # Corrupt the lowest byte containing checksum bits
        payload_bytes[-1] ^= 0x03

        parsed = TEDSParser.parse_basic_teds(bytes(payload_bytes))
        assert parsed["checksum_valid"] is False

    def test_template_25_accelerometer_parsing(self):
        basic_bytes = TEDSParser.encode_basic_teds(23, 352, "B", 2, 998811)
        temp25_bytes = TEDSParser.encode_template_25(sensitivity=102.5, min_range=-50.0, max_range=50.0)
        full_teds = basic_bytes + temp25_bytes

        payload = TEDSParser.parse(full_teds)
        assert payload.template_id == 25
        assert "Template 25" in payload.template_name
        assert payload.properties["unit"] == "g"
        assert pytest.approx(payload.properties["sensitivity"], rel=1e-4) == 102.5
        assert pytest.approx(payload.properties["min_range"], rel=1e-4) == -50.0
        assert pytest.approx(payload.properties["max_range"], rel=1e-4) == 50.0

        # Convert to SensorContract (SEN-01, SEN-02)
        sensor_c = payload.to_sensor_contract()
        assert sensor_c.sensor_type == "IEPE"
        assert sensor_c.range_unit == "g"
        assert sensor_c.sensitivity == pytest.approx(102.5, rel=1e-4)
        assert sensor_c.min_range == pytest.approx(-50.0, rel=1e-4)
        assert sensor_c.max_range == pytest.approx(50.0, rel=1e-4)

    def test_template_27_rtd_parsing(self):
        basic_bytes = TEDSParser.encode_basic_teds(15, 100, "A", 1, 44221)
        temp27_bytes = TEDSParser.encode_template_27(r0=100.0, alpha=0.00385)
        full_teds = basic_bytes + temp27_bytes

        payload = TEDSParser.parse(full_teds)
        assert payload.template_id == 27
        assert "Template 27" in payload.template_name
        assert payload.properties["r0"] == 100.0
        assert pytest.approx(payload.properties["alpha"], rel=1e-4) == 0.00385
        assert payload.properties["wiring_config"] == "4-WIRE"

        sensor_c = payload.to_sensor_contract()
        assert sensor_c.sensor_type == "RTD_PT100"
        assert sensor_c.range_unit == "degC"
        assert sensor_c.wiring_configuration == "4-WIRE"

    def test_template_28_thermocouple_parsing(self):
        basic_bytes = TEDSParser.encode_basic_teds(12, 280, "A", 1, 1204)
        temp28_bytes = TEDSParser.encode_template_28(tc_type="K")
        full_teds = basic_bytes + temp28_bytes

        payload = TEDSParser.parse(full_teds)
        assert payload.template_id == 28
        assert payload.properties["tc_type"] == "K"
        assert payload.properties["cjc_required"] is True

        sensor_c = payload.to_sensor_contract()
        assert sensor_c.sensor_type == "THERMOCOUPLE_K"
        assert sensor_c.cjc_compensation_type == "INTERNAL"

    def test_template_33_strain_gauge_parsing(self):
        basic_bytes = TEDSParser.encode_basic_teds(40, 710, "C", 2, 33118)
        temp33_bytes = TEDSParser.encode_template_33(nominal_resistance=350.0, gauge_factor=2.05)
        full_teds = basic_bytes + temp33_bytes

        payload = TEDSParser.parse(full_teds)
        assert payload.template_id == 33
        assert payload.properties["nominal_resistance"] == 350.0
        assert pytest.approx(payload.properties["gauge_factor"], rel=1e-4) == 2.05

        sensor_c = payload.to_sensor_contract()
        assert sensor_c.sensor_type == "STRAIN_FULL_BRIDGE"
        assert sensor_c.bridge_configuration == BridgeTopology.FULL_BRIDGE
        assert sensor_c.range_unit == "microstrain"

    def test_template_35_pressure_parsing(self):
        basic_bytes = TEDSParser.encode_basic_teds(50, 9205, "A", 1, 8812)
        temp35_bytes = TEDSParser.encode_template_35(min_range=0.0, max_range=2000.0)
        full_teds = basic_bytes + temp35_bytes

        payload = TEDSParser.parse(full_teds)
        assert payload.template_id == 35
        assert payload.properties["min_range"] == 0.0
        assert payload.properties["max_range"] == 2000.0

        sensor_c = payload.to_sensor_contract()
        assert sensor_c.sensor_type == "PIEZORESISTIVE"
        assert sensor_c.range_unit == "kPa"
        assert sensor_c.min_range == 0.0
        assert sensor_c.max_range == 2000.0

    def test_raw_payload_preservation_and_sha256(self):
        """Verifies SEN-06 invariant: 100% byte preservation & cryptographic digest."""
        basic_bytes = TEDSParser.encode_basic_teds(23, 352, "B", 2, 104928)
        temp_bytes = TEDSParser.encode_template_25(100.0, -50.0, 50.0)
        raw_stream = basic_bytes + temp_bytes

        payload = TEDSParser.parse(raw_stream)
        assert payload.raw_bytes == raw_stream
        assert payload.raw_payload_hex == raw_stream.hex()
        assert payload.payload_sha256 == hashlib.sha256(raw_stream).hexdigest()
        assert payload.parser_version == "IEEE-1451.4-2004"

    def test_teds_file_roundtrip_dump_and_load(self, tmp_path):
        basic_bytes = TEDSParser.encode_basic_teds(23, 352, "B", 2, 104928)
        temp_bytes = TEDSParser.encode_template_25(100.0, -50.0, 50.0)
        raw_stream = basic_bytes + temp_bytes

        payload = TEDSParser.parse(raw_stream)
        teds_file = tmp_path / "sensor_accel.ted"

        # Dump to virtual file
        saved_path = payload.dump_to_file(teds_file)
        assert saved_path.exists()
        assert saved_path.stat().st_size == len(raw_stream)

        # Load back from virtual file
        loaded_payload = TEDSParser.load_from_file(saved_path)
        assert loaded_payload.raw_bytes == raw_stream
        assert loaded_payload.payload_sha256 == payload.payload_sha256
        assert loaded_payload.template_id == 25
        assert loaded_payload.checksum_valid is True

    def test_teds_load_invalid_file(self, tmp_path):
        non_existent = tmp_path / "missing.ted"
        with pytest.raises(FileNotFoundError):
            TEDSParser.load_from_file(non_existent)

        too_short = tmp_path / "corrupt.ted"
        too_short.write_bytes(b"\x01\x02\x03")
        with pytest.raises(ValueError, match="smaller than 8-byte"):
            TEDSParser.load_from_file(too_short)


# ==============================================================================
# REQ-TIME-001 & IEEE 802.1AS TSN Synchronization Tests
# ==============================================================================

class TestTSNSynchronizationREQTIME001:
    """Verifies IEEE 802.1AS TSN synchronization engine and timebase integrity."""

    def test_ptp_delay_request_response_calculation(self):
        sync = TSNSynchronizer(chassis_id="cDAQ9189-Chassis-A")

        # Synthetic PTP 4-timestamp exchange (in nanoseconds)
        # Propagation delay = 100 ns, Master-to-Slave Offset = 20 ns
        t1 = 1_000_000_000  # Master TX
        t2 = 1_000_000_120  # Slave RX  (t1 + delay + offset = t1 + 100 + 20)
        t3 = 2_000_000_000  # Slave TX
        t4 = 2_000_000_080  # Master RX (t3 + delay - offset = t3 + 100 - 20)

        offset, mean_delay = sync.calculate_ptp_offset_and_delay(t1, t2, t3, t4)
        assert pytest.approx(offset, abs=1e-3) == 20.0
        assert pytest.approx(mean_delay, abs=1e-3) == 100.0
        assert sync.state == TSNSyncState.LOCKED

        report = sync.get_sync_report()
        assert report.chassis_id == "cDAQ9189-Chassis-A"
        assert report.sync_state == TSNSyncState.LOCKED
        assert report.is_synchronized is True
        assert pytest.approx(report.offset_from_master_ns, abs=1e-3) == 20.0
        assert pytest.approx(report.mean_path_delay_ns, abs=1e-3) == 100.0
        assert report.timebase.is_synchronized is True
        assert report.timebase.domain == "IEEE-802.1AS-PTP"

    def test_clock_skew_drift_and_fault_transition(self):
        sync = TSNSynchronizer()

        # Inject drift exceeding 1000 ns threshold -> HOLDOVER
        sync.inject_clock_skew(skew_ppm=15.0, additional_offset_ns=1500.0)
        assert sync.state == TSNSyncState.HOLDOVER
        rep_holdover = sync.get_sync_report()
        assert rep_holdover.sync_state == TSNSyncState.HOLDOVER
        assert rep_holdover.is_synchronized is False
        assert rep_holdover.timebase.is_synchronized is False

        # Inject extreme network perturbation (> 10,000 ns) -> FAULT
        sync.inject_clock_skew(skew_ppm=80.0, additional_offset_ns=15000.0)
        assert sync.state == TSNSyncState.FAULT
        assert sync.get_sync_report().sync_state == TSNSyncState.FAULT

        # Restore lock
        sync.restore_lock()
        assert sync.state == TSNSyncState.LOCKED
        assert sync.get_sync_report().is_synchronized is True

    def test_nidaqmx_adapter_tsn_and_teds_integration(self):
        """Verifies integration of TEDS parser and TSN synchronization inside NIDaqmxAdapter."""
        adapter = NIDaqmxAdapter()
        conn = adapter.connect("cDAQ9189-LiveTest")
        assert conn.is_connected is True

        # 1. Check TSN Sync Report via adapter
        tsn_report = adapter.get_tsn_sync_report()
        assert isinstance(tsn_report, TSNSyncReport)
        assert tsn_report.sync_state == TSNSyncState.LOCKED
        assert tsn_report.chassis_id == "cDAQ9189-LiveTest"

        # 2. Check AdapterDiagnostics reflects TSN sync state
        diag = adapter.diagnostics()
        assert "LOCKED" in diag.clock_sync_status
        assert diag.read_only_capability_confirmed is True

        # 3. Check TEDS query on IEPE dynamic vibration channel
        teds_iepe = adapter.read_teds_payload("cDAQ9189-LiveTestMod5/ai0")
        assert teds_iepe.template_id == 25
        assert teds_iepe.checksum_valid is True
        assert teds_iepe.properties["unit"] == "g"
        sensor_iepe = teds_iepe.to_sensor_contract()
        assert sensor_iepe.sensor_type == "IEPE"

        # 4. Check TEDS query on Strain Gauge channel
        teds_strain = adapter.read_teds_payload("cDAQ9189-LiveTestMod3/ai0")
        assert teds_strain.template_id == 33
        assert teds_strain.checksum_valid is True
        sensor_strain = teds_strain.to_sensor_contract()
        assert sensor_strain.sensor_type == "STRAIN_FULL_BRIDGE"

        adapter.disconnect()
        assert adapter.state.value == "DISCONNECTED"

    def test_generate_measured_timing_report_exit_gate(self):
        sync = TSNSynchronizer(chassis_id="cDAQ9189-Chassis-Alpha")
        rep = sync.generate_measured_timing_report()

        assert isinstance(rep, MeasuredTimingReport)
        assert rep.chassis_id == "cDAQ9189-Chassis-Alpha"
        assert rep.synchronization_standard == "IEEE 802.1AS-2020"
        assert rep.sync_state == TSNSyncState.LOCKED
        assert rep.compliance_status == "COMPLIANT"
        assert rep.is_synchronized is True
        assert rep.measured_offset_ns == pytest.approx(24.5, abs=1e-1)
        assert rep.mean_path_delay_ns == pytest.approx(180.0, abs=1e-1)
        assert rep.clock_skew_ppm == pytest.approx(0.8, abs=1e-1)
        assert "no generic claim" in rep.timing_summary

        d = sync.export_measured_timing_report_dict()
        assert isinstance(d, dict)
        assert d["compliance_status"] == "COMPLIANT"

        # Invalidate sync and check NON_COMPLIANT status
        sync.inject_clock_skew(skew_ppm=60.0, additional_offset_ns=1500.0)
        rep_non_comp = sync.generate_measured_timing_report()
        assert rep_non_comp.compliance_status == "NON_COMPLIANT"
        assert rep_non_comp.is_synchronized is False

    def test_telemetry_coordinator_measured_timing_and_audit(self):
        from astra_test.ui.telemetry_coordinator import TelemetryCoordinator

        coord = TelemetryCoordinator(db_path=":memory:")

        # Audit report should be immediately available
        audit_rep = coord.get_sensor_calibration_audit_report()
        assert isinstance(audit_rep, SensorCalibrationAuditReport)

        # When source has adapter with timing report
        adapter = NIDaqmxAdapter()
        adapter.connect("cDAQ9189-TestCoord")

        class MockSource:
            def __init__(self, adp):
                self.adapter = adp

        coord.source = MockSource(adapter)
        timing_rep = coord.get_measured_timing_report()
        assert isinstance(timing_rep, MeasuredTimingReport)
        assert timing_rep.compliance_status == "COMPLIANT"
        adapter.disconnect()
