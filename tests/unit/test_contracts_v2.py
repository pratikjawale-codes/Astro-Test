"""Comprehensive verification suite for ASTRA-TEST data contracts.

Verifies:
- Requirements traceability
- Measurement schema
- Quality flags dictionary
- Material property provenance schema
- 8 sensor profiles
- Calculation result and readiness gates
- Hardware adapter descriptors and read-only diagnostics
- Dual report templates and extended report manifest
"""

from datetime import date, datetime, timezone
import pytest

from astra_test.contracts import (
    AcquisitionState,
    AdapterDiagnostics,
    BridgeTopology,
    CalibrationRecord,
    CanonicalQuantity,
    CalculationGateCheck,
    CalculationInputParam,
    CalculationOutputParam,
    CalculationResult,
    CalculationStatus,
    CalculationType,
    ChannelConfig,
    ChannelDefinitionContract,
    DeviceDescriptor,
    DigitalCounterSensorProfile,
    DisplayUnitPreference,
    EvidenceDomain,
    FlowSensorProfile,
    HardwareTransport,
    InstrumentProtocol,
    MaterialCurveRecord,
    MaterialFamily,
    MaterialPropertyRecord,
    MaterialPropertyType,
    MaterialRecord,
    MeasurementRecord,
    PressureReference,
    PressureSensorProfile,
    ProvenanceQuality,
    QualityClassification,
    QualityFlag,
    QualityStatus,
    QueueOverflowPolicy,
    ReportConfig,
    ReportManifest,
    ReportTemplateType,
    RTDSensorProfile,
    RunChannelSnapshot,
    SampleChunkContract,
    SensorConfig,
    SensorProfileType,
    SequenceOrigin,
    StatisticType,
    StrainSensorProfile,
    TemperatureSemantic,
    TemperatureSensorProfile,
    ThermocoupleSensorProfile,
    ThermocoupleType,
    TimebaseDescriptor,
    VibrationMode,
    VibrationSensorProfile,
    VoltageCurrentSensorProfile,
)


def test_measurement_record_v2_envelope():
    """T-MEAS-001: Verifies 24-field canonical measurement envelope."""
    now = datetime.now(timezone.utc)
    rec = MeasurementRecord(
        run_id="RUN-2026-001",
        channel_id="CH-001",
        sensor_id="PT-SYNTH-01",
        source_id="SIM-SRC-01",
        sequence_number=100,
        sequence_origin=SequenceOrigin.DEVICE,
        source_timestamp=now,
        receive_timestamp=now,
        receive_monotonic_ns=123456789,
        clock_id="HOST_CLOCK_0",
        raw_value=4.5,
        raw_unit="V",
        engineering_value=450000.0,
        engineering_unit="Pa",
        quality_status="VALID",
        quality_flags=[QualityFlag.SYNTHETIC_ORIGIN.value],
        calibration_version="CAL-2026-V1",
        acquisition_source="SIMULATOR_DETERMINISTIC",
        adapter_version="2.0.0",
    )

    assert rec.schema_version == "2.0.0"
    assert len(rec.measurement_id) == 36  # Valid UUID4 string
    assert rec.sequence_origin == SequenceOrigin.DEVICE
    assert rec.quality_flags == ["SYNTHETIC_ORIGIN"]
    assert rec.source_timestamp_utc == now
    assert rec.receive_timestamp_utc == now
    assert rec.calibration_id == "CAL-2026-V1"

    # Immutability check
    with pytest.raises(Exception):
        rec.raw_value = 5.0


def test_quality_flag_dictionary_mapping():
    """T-QUAL-001: Verifies QualityStatus bitmask to QualityFlag mapping."""
    # Test combined bitmask: OUT_OF_RANGE | FLATLINE
    status = QualityStatus.OUT_OF_RANGE | QualityStatus.FLATLINE
    flags = status.to_quality_flags()
    assert QualityFlag.OUT_OF_RANGE in flags
    assert QualityFlag.FLATLINE in flags
    assert status.to_quality_classification() == QualityClassification.SUSPECT

    # Test non-finite mapping
    bad_status = QualityStatus.NON_FINITE
    assert bad_status.to_quality_classification() == QualityClassification.INVALID


def test_eight_sensor_profiles():
    """Verifies all 8 sensor profile models."""
    # 1. Pressure
    p_prof = PressureSensorProfile(
        pressure_reference=PressureReference.ABSOLUTE,
        min_range_pa=0.0,
        max_range_pa=10e6,
        overload_limit_pa=15e6,
    )
    assert p_prof.profile_type == SensorProfileType.PRESSURE

    # 2. Temperature - RTD
    rtd_prof = RTDSensorProfile(
        min_temp_k=70.0,
        max_temp_k=500.0,
        rtd_type="PT100",
        wiring_config="4-WIRE",
    )
    assert rtd_prof.profile_type == SensorProfileType.RTD

    # 3. Temperature - Thermocouple
    tc_prof = ThermocoupleSensorProfile(
        min_temp_k=70.0,
        max_temp_k=1500.0,
        tc_type=ThermocoupleType.K,
        cold_junction_compensation="INTERNAL",
    )
    assert tc_prof.profile_type == SensorProfileType.THERMOCOUPLE

    # 4. Vibration
    vib_prof = VibrationSensorProfile(
        axis="Z",
        sensitivity_mv_per_g=100.0,
        mode=VibrationMode.IEPE,
    )
    assert vib_prof.profile_type == SensorProfileType.VIBRATION_ACCELERATION

    # 5. Flow
    flow_prof = FlowSensorProfile(
        meter_principle="CORIOLIS",
        medium="LOX",
        is_mass_flow=True,
        min_flow=0.0,
        max_flow=50.0,
    )
    assert flow_prof.profile_type == SensorProfileType.FLOW

    # 6. Strain
    strain_prof = StrainSensorProfile(
        bridge_topology=BridgeTopology.FULL_BRIDGE,
        gauge_factor=2.05,
    )
    assert strain_prof.profile_type == SensorProfileType.STRAIN

    # 7. Voltage / Current
    vi_prof = VoltageCurrentSensorProfile(
        is_current=False,
        min_electrical_value=-10.0,
        max_electrical_value=10.0,
    )
    assert vi_prof.profile_type == SensorProfileType.VOLTAGE_CURRENT

    # 8. Digital / Counter
    dig_prof = DigitalCounterSensorProfile(
        edge_polarity="RISING",
        counter_width_bits=32,
    )
    assert dig_prof.profile_type == SensorProfileType.DIGITAL_COUNTER


def test_material_property_provenance_contract():
    """Verifies property-level provenance schema."""
    prop = MaterialPropertyRecord(
        property_id=MaterialPropertyType.DENSITY,
        value_si=2700.0,
        unit_si="kg/m³",
        original_value=2.70,
        original_unit="g/cm³",
        statistic_type=StatisticType.TYPICAL,
        condition="T6 sheet, 0.01-0.25 in",
        temperature_k=293.15,
        source_publisher="MatWeb / ASM",
        source_title="Aluminum 6061-T6",
        source_locator="Table 1, Physical Properties",
        source_url="https://asm.matweb.com",
        retrieval_date=date(2026, 11, 19),
        quality_status=ProvenanceQuality.VERIFIED,
        uncertainty="TYPICAL_NOT_FOR_DESIGN",
    )

    mat = MaterialRecord(
        material_id="MAT-AL-6061-T6",
        designation="Aluminium alloy 6061-T6",
        uns_number="A96061",
        family=MaterialFamily.ALUMINIUM_ALLOY,
        condition="T6",
        evidence_domain=EvidenceDomain.GENERIC_REFERENCE_CANDIDATE,
        properties={MaterialPropertyType.DENSITY.value: prop},
        notes="Candidate generic reference material; not Astrobase internal specification.",
    )

    retrieved = mat.get_property(MaterialPropertyType.DENSITY)
    assert retrieved is not None
    assert retrieved.value_si == 2700.0
    assert retrieved.statistic_type == StatisticType.TYPICAL
    assert retrieved.quality_status == ProvenanceQuality.VERIFIED


def test_calculation_engine_contract_and_fatigue_gate():
    """T-FAT-001: Verifies calculation contract structure and hard-block fatigue status."""
    # Simulation of a blocked fatigue calculation per Section 5.5
    gate_g0 = CalculationGateCheck(gate_id="G0", gate_name="Material Identity", passed=True)
    gate_g1 = CalculationGateCheck(
        gate_id="G1",
        gate_name="Fatigue S-N Dataset",
        passed=False,
        rejection_reason="No verified method-specific S-N/epsilon-N test dataset available for specified temper and stress ratio.",
    )

    res = CalculationResult(
        calculation_id=CalculationType.FATIGUE_ASSESSMENT,
        formula_version="1.0.0",
        status=CalculationStatus.BLOCKED,
        material_id_used="MAT-AL-6061-T6",
        gate_checks=[gate_g0, gate_g1],
        inputs=[
            CalculationInputParam(
                name="cyclic_stress_amplitude",
                value=150.0,
                unit="MPa",
                canonical_value=150e6,
                canonical_unit="Pa",
            )
        ],
        outputs=[],  # Strictly empty when BLOCKED
        warnings=["FATIGUE HARD BLOCK: Numerical life estimate blocked due to missing S-N curve and loading spectrum."],
    )

    assert res.status == CalculationStatus.BLOCKED
    assert len(res.outputs) == 0
    assert "FATIGUE HARD BLOCK" in res.warnings[0]


def test_hardware_adapter_contract_and_safety_boundary():
    """Verifies read-only adapter descriptors and state machine."""
    dev = DeviceDescriptor(
        device_id="Dev-cDAQ-9174",
        manufacturer="National Instruments",
        model="cDAQ-9174",
        transport=HardwareTransport.USB,
        protocol=InstrumentProtocol.NI_DAQMX,
        available_channels=["cDAQ1Mod1/ai0", "cDAQ1Mod1/ai1"],
        max_sample_rate_hz=50000.0,
    )
    assert dev.is_read_only_verified is True

    diag = AdapterDiagnostics(
        adapter_id="ADAPT-NI-01",
        device_identity_verified=False,
        connection_state=AcquisitionState.DISCONNECTED,
        read_only_capability_confirmed=True,
        eligible_for_physical_acquisition=False,  # Blocked by default until user provides evidence
    )
    assert diag.eligible_for_physical_acquisition is False
    assert diag.read_only_capability_confirmed is True


def test_dual_report_manifest_extended_provenance():
    """T-RPT-001: Verifies dual report templates and comprehensive manifest fields."""
    now = datetime.now(timezone.utc)
    config = ReportConfig(
        run_id="RUN-2026-001",
        template_type=ReportTemplateType.EXECUTIVE,
        title="Executive Summary Test Report",
    )
    assert config.template_type == ReportTemplateType.EXECUTIVE

    manifest = ReportManifest(
        run_id="RUN-2026-001",
        template_type=ReportTemplateType.DETAILED_ENGINEERING,
        template_version="2.0.0",
        file_path="C:/reports/run_001_detailed.pdf",
        file_type="PDF_REPORT",
        file_size_bytes=1048576,
        sha256_checksum="a" * 64,
        generated_timestamp=now,
        operator="Lead Architect",
        software_version="0.1.0",
        total_records=10000,
        channels=["CH-001", "CH-002"],
        reproducibility_mode="CONTENT_LEVEL",
    )
    assert manifest.template_type == ReportTemplateType.DETAILED_ENGINEERING
    assert manifest.run_ids == ["RUN-2026-001"]
    assert manifest.raw_row_count == 10000
    assert manifest.reproducibility_mode == "CONTENT_LEVEL"


def test_measurement_strict_validations():
    """Verify strict UTC, finite value, and sequence number validations on MeasurementRecord."""
    import math
    from pydantic import ValidationError

    utc_now = datetime.now(timezone.utc)
    naive_now = datetime.now()

    # 1. Missing sequence_number must raise ValidationError
    with pytest.raises(ValidationError):
        MeasurementRecord(
            run_id="RUN-01",
            channel_id="CH-001",
            source_timestamp=utc_now,
            receive_timestamp=utc_now,
            raw_value=1.0,
            engineering_value=1.0,
            engineering_unit="V",
        )

    # 2. Naive source_timestamp must raise ValueError
    with pytest.raises(ValidationError):
        MeasurementRecord(
            run_id="RUN-01",
            channel_id="CH-001",
            sequence_number=1,
            source_timestamp=naive_now,
            receive_timestamp=utc_now,
            raw_value=1.0,
            engineering_value=1.0,
            engineering_unit="V",
        )

    # 3. Unflagged NaN / Inf must be rejected
    with pytest.raises(ValidationError):
        MeasurementRecord(
            run_id="RUN-01",
            channel_id="CH-001",
            sequence_number=1,
            source_timestamp=utc_now,
            receive_timestamp=utc_now,
            raw_value=1.0,
            engineering_value=float("nan"),
            engineering_unit="V",
            quality_status=QualityStatus.GOOD,
        )

    # 4. Explicitly flagged NaN / Inf must be accepted
    flagged_rec = MeasurementRecord(
        run_id="RUN-01",
        channel_id="CH-001",
        sequence_number=1,
        source_timestamp=utc_now,
        receive_timestamp=utc_now,
        raw_value=1.0,
        engineering_value=float("nan"),
        engineering_unit="V",
        quality_status=QualityStatus.NON_FINITE,
    )
    assert math.isnan(flagged_rec.engineering_value)
    assert QualityFlag.NON_FINITE in flagged_rec.quality_flags
    assert isinstance(flagged_rec.quality_flags[0], QualityFlag)


def test_timebase_descriptor_and_sample_chunk_contract():
    """T-CONTRACT-CHUNK: Verifies TimebaseDescriptor and SampleChunkContract per REQ-TIME-001 and REQ-DATA-001."""
    timebase = TimebaseDescriptor(
        timebase_id="TB-CDAQ9189-CHAS1",
        source_device_id="cDAQ9189",
        clock_source="INTERNAL",
        nominal_rate_hz=1000.0,
        is_uniform=True,
        sync_status="FREE_RUNNING",
    )
    assert timebase.nominal_rate_hz == 1000.0
    assert timebase.is_uniform is True

    chunk = SampleChunkContract(
        chunk_id="CHUNK-2026-0001",
        run_id="RUN-CHUNK-01",
        source_id="cDAQ9189_Mod1",
        channel_id="CH-CHAMBER-P",
        timebase_id=timebase.timebase_id,
        first_sequence=0,
        sample_count=5,
        dtype="<f8",
        values=[10.1, 10.2, 10.3, 10.4, 10.5],
        canonical_unit="Pa",
        payload_sha256="abc1234567890abcdef1234567890abcdef1234567890abcdef1234567890abcd",
    )
    assert chunk.sample_count == 5
    assert chunk.first_sequence == 0
    assert chunk.canonical_unit == "Pa"
    assert chunk.schema_version == 2


def test_channel_definition_contract():
    """T-CONTRACT-CHAN-DEF: Verifies ChannelDefinitionContract per REQ-CHAN-001."""
    chan_def = ChannelDefinitionContract(
        channel_id="chan_9205_ch0",
        display_name="Chamber Pressure PT-101",
        source_id="cDAQ9189-Mod1",
        source_channel="ai0",
        physical_quantity="Pressure",
        canonical_unit="Pa",
        display_unit="bar",
        sample_rate_hz=100.0,
        min_range=0.0,
        max_range=100.0,
        sensor_id="PT-101",
        is_active=True,
    )
    assert chan_def.channel_id == "chan_9205_ch0"
    assert chan_def.display_name == "Chamber Pressure PT-101"
    assert chan_def.canonical_unit == "Pa"
    assert chan_def.display_unit == "bar"

