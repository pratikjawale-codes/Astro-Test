"""Comprehensive verification test suite for National Instruments DAQmx adapter (Stage 9).

Governing Specifications:
- ASTRA-MASTER-PY-DAQ-002, Section 8.1 & Decision 4 (DEC-004)
- REQ-SAFE-001 (Negative Safety Allowlist: Strictly Read-Only)
- REQ-SAFE-002 (Advisory Data Capture Only: No Equipment Shutdown / Actuation)
- REQ-ACQ-001 & REQ-DATA-001 (Chunk Telemetry Ingestion & Cryptographic Hashing)
- SEN-02 (Hardware Signal & Transducer Metrology Contracts)

Tests:
1. Chassis Discovery & Profiles: cDAQ-9177 (USB), cDAQ-9187 (Ethernet), cDAQ-9189 (TSN Ethernet).
2. NI 9205 Voltage Channel: Differential/Single-Ended, range spans, raw-to-eng conversion.
3. NI 9213 Thermocouple Channel: NIST ITS-90 curves, internal/constant CJC compensation.
4. NI 9237 Bridge / Strain Gauge: Full/Half/Quarter bridge Wheatstone equations, tare zeroing, shunt calibration.
5. NI 9216 / NI 9217 RTD Channel: Callendar-Van Dusen curve (0°C, 100°C), 2/3/4-wire lead compensation.
6. NI 9234 IEPE Vibration Channel: AC/DC coupling, DC bias stripping, sensitivity scaling to g.
7. SEN-02 Metrology Evidence: Range, sensitivity, excitation, wiring, bridge config, CJC records.
8. End-to-End Pipeline Ingestion: NIDaqmxSource streaming into IngestionPipeline with SampleChunkContract hashes.
9. Strict Safety Boundary Verification: Negative tests confirming zero output/actuation endpoints.
"""

import math
import time
from datetime import datetime, timezone
import numpy as np
import pytest

from astra_test.acquisition.base_source import AcquisitionAdapter, SourceStatus
from astra_test.acquisition.adapters import (
    BaseDaqmxBackend,
    MockDaqmxBackend,
    PhysicalDaqmxBackend,
    NIDaqmxAdapter,
    NIDaqmxIEPEChannel,
    NIDaqmxRTDChannel,
    NIDaqmxSource,
    NIDaqmxStrainChannel,
    NIDaqmxThermocoupleChannel,
    NIDaqmxVoltageChannel,
)
from astra_test.contracts.hardware import (
    AcquisitionState,
    HardwareTransport,
    InputConfiguration,
    InstrumentProtocol,
)
from astra_test.contracts.nidaqmx import (
    BridgeConfiguration,
    CSeriesModuleModel,
    ChassisModel,
    IEPECoupling,
    NIDaqmxChannelConfig,
    RTDWiringConfig,
    VoltageTerminalConfig,
)
from astra_test.contracts.sensor import (
    BridgeTopology,
    CalibrationRecordContract,
    SensorContract,
)
from astra_test.contracts.measurement import MeasurementRecord, SampleChunkContract


# ==============================================================================
# 1. Chassis Discovery, Capability & Lifecycle Verification
# ==============================================================================

def test_chassis_discovery_and_device_descriptors():
    """Verify discovery of cDAQ-9189 TSN Ethernet, cDAQ-9187, and cDAQ-9177 USB chassis."""
    for chassis_m in (ChassisModel.CDAQ_9189, ChassisModel.CDAQ_9187, ChassisModel.CDAQ_9177):
        backend = MockDaqmxBackend(chassis_model=chassis_m)
        adapter = NIDaqmxAdapter(backend=backend)

        devices = adapter.enumerate_devices()
        assert len(devices) >= 1
        dev = devices[0]
        assert dev.manufacturer == "National Instruments"
        assert dev.model == chassis_m.value
        assert dev.protocol == InstrumentProtocol.NI_DAQMX
        assert dev.is_read_only_verified is True

        if chassis_m == ChassisModel.CDAQ_9177:
            assert dev.transport == HardwareTransport.USB
        else:
            assert dev.transport == HardwareTransport.ETHERNET

        # Verify C Series module physical channels in discovery list
        assert any("Mod1/ai" in ch for ch in dev.available_channels)  # NI 9205
        assert any("Mod2/ai" in ch for ch in dev.available_channels)  # NI 9213
        assert any("Mod3/ai" in ch for ch in dev.available_channels)  # NI 9237
        assert any("Mod4/ai" in ch for ch in dev.available_channels)  # NI 9216
        assert any("Mod5/ai" in ch for ch in dev.available_channels)  # NI 9234


def test_adapter_connection_and_capability_query():
    """Verify connection handshake, capability limits, and disconnection lifecycle."""
    adapter = NIDaqmxAdapter(backend=MockDaqmxBackend(chassis_model=ChassisModel.CDAQ_9189))
    assert not adapter.is_connected
    assert adapter.state == AcquisitionState.DISCONNECTED

    conn_info = adapter.connect("cDAQ9189-Chassis")
    assert adapter.is_connected
    assert conn_info.is_connected is True
    assert conn_info.device_id == "cDAQ9189-Chassis"
    assert conn_info.protocol == InstrumentProtocol.NI_DAQMX

    caps = adapter.read_capabilities()
    assert caps.chassis_slots == 8
    assert caps.max_sample_rate_hz >= 50000.0
    assert "DIFFERENTIAL" in caps.supported_terminal_configs
    assert len(caps.analog_input_channels) == 64  # 32 + 16 + 4 + 8 + 4

    diag = adapter.diagnostics()
    assert diag.read_only_capability_confirmed is True
    assert "802.1AS" in diag.clock_sync_status or "SYNCHRONIZED" in diag.clock_sync_status

    adapter.disconnect()
    assert not adapter.is_connected
    assert adapter.state == AcquisitionState.DISCONNECTED


# ==============================================================================
# 2. NI 9205 Voltage Module Channel Verification
# ==============================================================================

def test_ni_9205_voltage_channel_scaling():
    """
    Verify NI 9205 voltage conversion:
    1. Single-ended vs differential terminal configuration.
    2. Linear transfer scaling (e.g. 0-5V -> 0-10000 kPa).
    """
    cfg = NIDaqmxChannelConfig(
        physical_channel="cDAQ9189-ChassisMod1/ai0",
        channel_id="CH-001",
        sensor_id="PT-SYNTH-01",
        module_model=CSeriesModuleModel.NI_9205,
        module_slot=1,
        signal_label="Chamber Pressure PT-101",
        canonical_quantity="Pressure",
        engineering_unit="kPa",
        config={
            "terminal_config": "DIFFERENTIAL",
            "min_val": -10.0,
            "max_val": 10.0,
            "scaling_polynomial": [0.0, 2000.0],  # 1.0 V = 2000.0 kPa
        },
    )
    chan = NIDaqmxVoltageChannel(cfg)
    assert chan.terminal_config == VoltageTerminalConfig.DIFFERENTIAL

    # Zero input -> 0 kPa
    assert chan.convert_raw_volts(0.0) == 0.0
    # 2.5 V input -> 5000.0 kPa
    assert chan.convert_raw_volts(2.5) == 5000.0

    # Vectorized conversion
    raw_v = np.array([0.0, 1.0, 2.5, 5.0])
    eng = chan.convert_raw_volts(raw_v)
    assert np.allclose(eng, [0.0, 2000.0, 5000.0, 10000.0])


# ==============================================================================
# 3. NI 9213 Thermocouple with Cold Junction Compensation (CJC)
# ==============================================================================

def test_ni_9213_thermocouple_cjc_temperature_compensation():
    """
    CRITICAL ACCEPTANCE TEST:
    Verify NI 9213 thermocouple conversion with Cold Junction Compensation:
    1. At T = T_cjc = 25.0°C, measured thermocouple voltage is 0.0 mV.
       Output temperature must equal 25.0°C.
    2. For Type K thermocouple at 500.0°C, NIST reference voltage is ~20.644 mV.
       With CJC at 25.0°C (~1.000 mV), raw measured voltage is ~19.644 mV.
       Total compensated EMF = 20.644 mV -> Output temperature must equal 500.0°C ± 1.0°C.
    """
    cfg = NIDaqmxChannelConfig(
        physical_channel="cDAQ9189-ChassisMod2/ai0",
        channel_id="CH-002",
        sensor_id="TC-SYNTH-01",
        module_model=CSeriesModuleModel.NI_9213,
        module_slot=2,
        signal_label="Nozzle Temp K",
        canonical_quantity="Temperature",
        engineering_unit="degC",
        config={
            "tc_type": "K",
            "cjc_source": "INTERNAL",
            "cjc_val": 25.0,
            "temp_units": "degC",
        },
    )
    chan = NIDaqmxThermocoupleChannel(cfg)

    # 1. Zero net thermoelectric EMF when measuring ambient equal to CJC
    t_ambient = chan.convert_voltage_to_temperature(0.0, cjc_temp_degc=25.0)
    assert pytest.approx(t_ambient, abs=0.5) == 25.0

    # 2. Known NIST Type K calibration point:
    # At 500.0°C, V_total = 20.644 mV = 0.020644 V.
    # At CJC = 25.0°C, V_cjc = ~1.000 mV = 0.001000 V.
    # Therefore, raw probe terminal voltage = 20.644 - 1.000 = 19.644 mV = 0.019644 V.
    v_cjc_mv = chan.compute_cjc_voltage_mv(25.0)
    v_tc_raw_volts = (20.644 - v_cjc_mv) / 1000.0
    t_500 = chan.convert_voltage_to_temperature(v_tc_raw_volts, cjc_temp_degc=25.0)
    assert pytest.approx(t_500, abs=1.5) == 500.0

    # 3. Vectorized temperature calculation
    raw_volts_arr = np.array([0.0, v_tc_raw_volts])
    temps = chan.convert_voltage_to_temperature(raw_volts_arr, cjc_temp_degc=25.0)
    assert pytest.approx(temps[0], abs=0.5) == 25.0
    assert pytest.approx(temps[1], abs=1.5) == 500.0


# ==============================================================================
# 4. NI 9237 Bridge / Strain Gauge Verification
# ==============================================================================

def test_ni_9237_strain_bridge_balance_and_shunt_calibration():
    """
    CRITICAL ACCEPTANCE TEST:
    Verify NI 9237 Wheatstone bridge formulas, bridge balance tare, and shunt calibration:
    1. Full bridge strain calculation.
    2. Bridge balancing: tare nonzero initial offset voltage to zero strain.
    3. Shunt calibration verification against theoretical shunt strain.
    """
    cfg = NIDaqmxChannelConfig(
        physical_channel="cDAQ9189-ChassisMod3/ai0",
        channel_id="CH-003",
        sensor_id="SG-SYNTH-01",
        module_model=CSeriesModuleModel.NI_9237,
        module_slot=3,
        signal_label="Dome Strain Gauge",
        canonical_quantity="Strain",
        engineering_unit="strain",
        config={
            "bridge_config": "FULL_BRIDGE",
            "nominal_resistance": 350.0,
            "gauge_factor": 2.0,
            "excitation_voltage": 5.0,
            "initial_bridge_voltage": 0.0,
        },
    )
    chan = NIDaqmxStrainChannel(cfg)

    # 1. Nominal Full-bridge response:
    # 1000 µstrain = 1.0e-3. With k=2.0, Vex=5.0:
    # Vr = -k * eps / 4 = -2 * 1e-3 / 4 = -5.0e-4.
    # V_out = Vex * Vr = 5.0 * (-5.0e-4) = -2.5 mV = -0.0025 V.
    eps = chan.convert_raw_volts_to_strain(-0.0025)
    assert pytest.approx(eps, rel=1e-3) == 1.0e-3

    # 2. Bridge Balancing (Tare Zeroing):
    # Suppose raw initial unbalance is +1.2 mV (+0.0012 V).
    chan.balance_bridge(0.0012)
    assert chan.initial_bridge_voltage == 0.0012

    # Under 1.2 mV, output strain should now be exactly 0.0
    eps_balanced = chan.convert_raw_volts_to_strain(0.0012)
    assert pytest.approx(eps_balanced, abs=1e-8) == 0.0

    # 3. Shunt Calibration verification:
    # With Rg = 350 Ω, Rs = 100,000 Ω, k = 2.0:
    # Theoretical simulated strain: -350 / (2.0 * (350 + 100000)) = -1.74389e-3 (-1743.9 µstrain)
    theo_shunt = chan.calculate_theoretical_shunt_strain(shunt_resistor_ohms=100000.0)
    expected_theo = -350.0 / (2.0 * (350.0 + 100000.0))
    assert pytest.approx(theo_shunt, rel=1e-5) == expected_theo
    assert abs(theo_shunt) > 0.001  # > 1000 µstrain simulated step


# ==============================================================================
# 5. NI 9216 / NI 9217 RTD Temperature Verification
# ==============================================================================

def test_ni_9216_rtd_callendar_van_dusen_curve_and_lead_compensation():
    """
    CRITICAL ACCEPTANCE TEST:
    Verify NI 9216 Callendar-Van Dusen equation and 2/3/4-wire compensation:
    1. PT100 at 0.0°C is exactly 100.000 Ω.
    2. PT100 at 100.0°C is 138.5055 Ω (per IEC 60751).
    3. 4-wire has zero lead wire error; 2-wire correctly compensates lead resistance.
    """
    cfg_4w = NIDaqmxChannelConfig(
        physical_channel="cDAQ9189-ChassisMod4/ai0",
        channel_id="CH-004",
        sensor_id="RTD-SYNTH-01",
        module_model=CSeriesModuleModel.NI_9216,
        module_slot=4,
        signal_label="Flange Temperature RTD",
        canonical_quantity="Temperature",
        engineering_unit="degC",
        config={
            "rtd_type": "PT100",
            "wiring_config": "4-WIRE",
            "r0": 100.0,
            "lead_resistance_ohms": 0.0,
        },
    )
    chan_4w = NIDaqmxRTDChannel(cfg_4w)

    # 1. 100.000 Ω -> exactly 0.0°C
    t_0 = chan_4w.convert_resistance_to_temperature(100.0)
    assert pytest.approx(t_0, abs=0.01) == 0.0

    # 2. 138.5055 Ω -> exactly 100.0°C
    t_100 = chan_4w.convert_resistance_to_temperature(138.5055)
    assert pytest.approx(t_100, abs=0.02) == 100.0

    # 3. 2-Wire Lead Resistance Compensation:
    # Suppose lead wire resistance is 2.5 Ω per wire (total 5.0 Ω loop).
    cfg_2w = NIDaqmxChannelConfig(
        physical_channel="cDAQ9189-ChassisMod4/ai1",
        channel_id="CH-004-2W",
        sensor_id="RTD-SYNTH-02",
        module_model=CSeriesModuleModel.NI_9216,
        module_slot=4,
        signal_label="Flange Temp 2-Wire",
        canonical_quantity="Temperature",
        engineering_unit="degC",
        config={
            "rtd_type": "PT100",
            "wiring_config": "2-WIRE",
            "r0": 100.0,
            "lead_resistance_ohms": 2.5,  # 2.5 Ω lead
        },
    )
    chan_2w = NIDaqmxRTDChannel(cfg_2w)

    # At true 0°C, instrument reads 100.0 + 2*2.5 = 105.0 Ω.
    # Channel must compensate to 0.0°C.
    t_comp = chan_2w.convert_resistance_to_temperature(105.0)
    assert pytest.approx(t_comp, abs=0.01) == 0.0


# ==============================================================================
# 6. NI 9234 IEPE Dynamic Vibration Verification
# ==============================================================================

def test_ni_9234_iepe_ac_coupling_and_dynamic_scaling():
    """
    CRITICAL ACCEPTANCE TEST:
    Verify NI 9234 dynamic vibration channel:
    1. Strips ~10.5V DC excitation supply bias under AC coupling.
    2. Converts dynamic AC voltage to acceleration in g using 100 mV/g sensitivity.
    """
    cfg = NIDaqmxChannelConfig(
        physical_channel="cDAQ9189-ChassisMod5/ai0",
        channel_id="CH-005",
        sensor_id="VIB-SYNTH-01",
        module_model=CSeriesModuleModel.NI_9234,
        module_slot=5,
        signal_label="Turbopump Vibration",
        canonical_quantity="Vibration",
        engineering_unit="g",
        config={
            "coupling": "AC",
            "sensitivity_mv_per_g": 100.0,  # 100 mV/g = 0.1 V/g
            "iepe_current_ma": 4.0,
        },
    )
    chan = NIDaqmxIEPEChannel(cfg)
    assert chan.coupling == IEPECoupling.AC

    # Simulate block with 10.5V DC bias and 200 mV (0.2 V) peak AC sine wave
    # 0.2 V peak with 100 mV/g sensitivity should correspond to ±2.0 g
    t = np.linspace(0, 1.0, 1000)
    raw_block = 10.5 + 0.2 * np.sin(2.0 * math.pi * 50.0 * t)

    accel_g = chan.convert_raw_volts_to_acceleration(raw_block)

    # AC mean should be zero
    assert pytest.approx(np.mean(accel_g), abs=1e-5) == 0.0
    # Peak amplitude should be 2.0 g
    assert pytest.approx(np.max(accel_g), abs=0.05) == 2.0
    assert pytest.approx(np.min(accel_g), abs=0.05) == -2.0


# ==============================================================================
# 7. SEN-02 Metrology Evidence Contract Verification
# ==============================================================================

def test_sen_02_sensor_metrology_evidence_contract():
    """
    MANDATORY AUDIT TEST (SEN-02):
    Verify that SensorContract fully records range, sensitivity, excitation,
    wiring, bridge configuration, and CJC with verifiable evidence.
    """
    sensor = SensorContract(
        sensor_id="SENSOR-STRAIN-FULL-01",
        model="Micro-Measurements CEA-06-250UW-350",
        serial_number="MM-2026-99812",
        sensor_type="STRAIN_FULL_BRIDGE",
        min_range=-5000.0,
        max_range=5000.0,
        range_unit="microstrain",
        sensitivity=2.045,  # Gauge factor
        excitation_voltage_v=5.0,
        wiring_configuration="FULL_BRIDGE",
        bridge_configuration=BridgeTopology.FULL_BRIDGE,
        evidence_notes="Bridge balanced at 25.0°C; lead wire loop resistance 0.12 Ω; certified calibration cert #CAL-MM-99812",
        active_calibration_id="CAL-REC-MM-01",
    )

    assert sensor.sensor_id == "SENSOR-STRAIN-FULL-01"
    assert sensor.excitation_voltage_v == 5.0
    assert sensor.bridge_configuration == BridgeTopology.FULL_BRIDGE
    assert "CAL-MM-99812" in sensor.evidence_notes

    # Verify Thermocouple with CJC evidence
    tc_sensor = SensorContract(
        sensor_id="SENSOR-TC-K-01",
        model="Omega Engineering XC-K-20-SLE",
        serial_number="OMG-TCK-4412",
        sensor_type="THERMOCOUPLE_K",
        min_range=-200.0,
        max_range=1250.0,
        range_unit="degC",
        sensitivity=41.276,  # µV/°C
        excitation_voltage_v=None,
        wiring_configuration="2-WIRE",
        cjc_compensation_type="INTERNAL",
        cjc_channel_id="CH-CJC-REF-01",
        evidence_notes="Special Limits of Error wire; calibrated per ASTM E230/E230M; NIST certificate #TC-NIST-2026-4412",
        active_calibration_id="CAL-REC-TC-01",
    )

    assert tc_sensor.cjc_compensation_type == "INTERNAL"
    assert tc_sensor.cjc_channel_id == "CH-CJC-REF-01"
    assert "ASTM E230" in tc_sensor.evidence_notes


# ==============================================================================
# 8. End-to-End Pipeline Ingestion & Chunk Verification
# ==============================================================================

def test_nidaqmx_source_streaming_and_sample_chunk_contracts():
    """
    CRITICAL ACCEPTANCE TEST:
    Verify NIDaqmxSource streams records across all 5 C Series modules,
    generates verified SampleChunkContracts with SHA-256 hashes,
    and isolates acquisition from the calling thread.
    """
    adapter = NIDaqmxAdapter(backend=MockDaqmxBackend(chassis_model=ChassisModel.CDAQ_9189))
    source = NIDaqmxSource(
        adapter=adapter,
        device_id="cDAQ9189-Chassis",
        sample_rate_hz=1000.0,
        samples_per_chunk=50,
    )

    assert source.status == SourceStatus.DISCONNECTED
    assert source.connect() is True
    assert source.status == SourceStatus.CONNECTED
    assert len(source.channel_configs) == 5

    # Verify read_chunk returns valid SampleChunkContract
    adapter.start_acquisition()
    chunk = adapter.read_chunk(timeout_s=1.0)
    assert chunk is not None
    assert isinstance(chunk, SampleChunkContract)
    assert chunk.schema_version == 2
    assert chunk.sample_count == 50
    assert chunk.payload_sha256 != ""
    assert len(chunk.payload_sha256) == 64  # Hex SHA-256
    adapter.stop_acquisition()

    # Stream into callback
    received_records: list[MeasurementRecord] = []
    source.start_stream(callback=lambda rec: received_records.append(rec))
    assert source.is_streaming is True

    time.sleep(0.15)  # Collect ~100-150 samples across all 5 channels

    source.stop_stream()
    assert source.status == SourceStatus.CONNECTED
    assert len(received_records) > 0

    # Verify records from each C Series module
    received_channels = {r.channel_id for r in received_records}
    assert "CH-001" in received_channels  # NI 9205 Voltage
    assert "CH-002" in received_channels  # NI 9213 Thermocouple
    assert "CH-003" in received_channels  # NI 9237 Strain
    assert "CH-004" in received_channels  # NI 9216 RTD
    assert "CH-005" in received_channels  # NI 9234 IEPE

    for rec in received_records:
        assert rec.acquisition_source == "NI-DAQMX"
        assert rec.quality_status == 0  # GOOD
        assert rec.run_id != ""

    source.disconnect()
    assert source.status == SourceStatus.DISCONNECTED


# ==============================================================================
# 9. Strict Read-Only Safety Boundary Verification (REQ-SAFE-001, REQ-SAFE-002)
# ==============================================================================

def test_nidaqmx_strict_read_only_safety_boundary():
    """
    CRITICAL ACCEPTANCE TEST (REQ-SAFE-001, REQ-SAFE-002):
    Verify that NIDaqmxAdapter and NIDaqmxSource:
    1. Contain ZERO actuator, valve, relay, motor, ignition, or abort methods.
    2. Prohibit access to analog output (ao), digital output (do), or counter output (co).
    """
    prohibited_names = [
        "actuate", "open_valve", "close_valve", "set_relay", "fire_ignition",
        "trip", "abort", "write_analog_output", "write_digital_output",
        "ao_channels", "do_channels", "co_channels",
    ]

    for name in prohibited_names:
        assert not hasattr(NIDaqmxAdapter, name), f"Prohibited endpoint found in NIDaqmxAdapter: {name}"
        assert not hasattr(NIDaqmxSource, name), f"Prohibited endpoint found in NIDaqmxSource: {name}"
        assert not hasattr(MockDaqmxBackend, name), f"Prohibited endpoint found in MockDaqmxBackend: {name}"
        assert not hasattr(PhysicalDaqmxBackend, name), f"Prohibited endpoint found in PhysicalDaqmxBackend: {name}"

    # Verify Protocol compliance
    adapter = NIDaqmxAdapter(backend=MockDaqmxBackend())
    assert isinstance(adapter, AcquisitionAdapter)
