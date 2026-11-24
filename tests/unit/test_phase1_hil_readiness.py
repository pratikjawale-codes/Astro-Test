"""Master Cross-Check Verification Test Suite for Phase 1: Physical HIL & Sensor Bench Integration.

Governing Standards & Rules:
- Rule 1: No Hallucination (Strict physical vs simulated separation, zero fake calibrations)
- Rule 2: Complete Coverage across all 8 sub-systems of Phase 1
- Rule 3: Cross-Check Verification
- Governing Standards: REQ-SAFE-001, IEEE 802.1AS, IEEE 1451.4, IEC 60751, NIST Monograph 175
"""

import math
import struct
import numpy as np
import pytest

from astro_test.acquisition.adapters import (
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
from astro_test.acquisition.adapters.teds import TEDSParser
from astro_test.acquisition.adapters.tsn_sync import TSNSynchronizer, TSNSyncState
from astro_test.analytics.turbine_flow_engine import TurbineFlowEngine
from astro_test.contracts.hardware import AcquisitionState, HardwareTransport, InstrumentProtocol
from astro_test.contracts.nidaqmx import (
    BridgeConfiguration,
    CSeriesModuleModel,
    ChassisModel,
    IEPECoupling,
    NIDaqmxChannelConfig,
    RTDWiringConfig,
    VoltageTerminalConfig,
)
from astro_test.contracts.turbine_flow import FlowmeterCalibrationPoint, TurbineFlowmeterConfig
from astro_test.contracts.quality_status import QualityStatus


# ==============================================================================
# 1.1 Physical NI CompactDAQ Chassis Commissioning & Driver Audit
# ==============================================================================

def test_p1_1_hardware_driver_audit_and_mock_fallback_separation():
    """
    Rule 1 Mandate: Zero Hallucination.
    Verify that PhysicalDaqmxBackend honestly reports driver availability,
    and MockDaqmxBackend is explicitly flagged as HIL simulation (eligible_for_physical_acquisition=False).
    """
    phys = PhysicalDaqmxBackend()
    # On this host machine without nicaiu.dll, phys.is_driver_available() must be False
    assert phys.is_driver_available() is False
    assert len(phys.enumerate_devices()) == 0

    phys_diag = phys.get_diagnostics()
    assert phys_diag.device_identity_verified is False
    assert phys_diag.eligible_for_physical_acquisition is False
    assert phys_diag.connection_state == AcquisitionState.DISCONNECTED

    # Mock backend must be high-fidelity simulation but flagged as NOT physical hardware
    mock = MockDaqmxBackend(chassis_model=ChassisModel.CDAQ_9189)
    assert mock.is_driver_available() is True
    devices = mock.enumerate_devices()
    assert len(devices) == 1
    assert devices[0].protocol == InstrumentProtocol.NI_DAQMX
    assert devices[0].is_read_only_verified is True

    mock_diag = mock.get_diagnostics()
    assert mock_diag.eligible_for_physical_acquisition is False
    assert mock_diag.device_identity_verified is False
    assert "Simulated HIL" in mock_diag.adapter_id or "Emulated HIL" in mock_diag.driver_version


def test_p1_1_tsn_ethernet_synchronization_audit():
    """Verify IEEE 802.1AS TSN synchronization diagnostics for cDAQ-9189."""
    tsn = TSNSynchronizer(chassis_id="cDAQ9189-Chassis")
    report = tsn.get_sync_report()
    assert report.is_synchronized is True
    assert report.sync_state == TSNSyncState.LOCKED
    assert report.offset_from_master_ns < 1000.0  # < 1 µs tolerance
    assert report.clock_skew_ppm < 50.0          # < 50 ppm tolerance

    timing_rep = tsn.generate_measured_timing_report()
    assert timing_rep.compliance_status == "COMPLIANT"
    assert timing_rep.measured_offset_ns < 1000.0


# ==============================================================================
# 1.2 Voltage & Static Pressure Transducers (NI 9205 Module)
# ==============================================================================

def test_p1_2_ni_9205_differential_voltage_and_noise_floor():
    """Verify NI 9205 Differential scaling, noise floor RMS calculation, and 4-20mA shunt."""
    cfg = NIDaqmxChannelConfig(
        physical_channel="cDAQ9189-ChassisMod1/ai0",
        channel_id="CH-PT-101",
        sensor_id="PT-KELLER-01",
        module_model=CSeriesModuleModel.NI_9205,
        module_slot=1,
        signal_label="Chamber Pressure",
        canonical_quantity="Pressure",
        engineering_unit="kPa",
        config={
            "terminal_config": "DIFFERENTIAL",
            "min_val": 0.0,
            "max_val": 5.0,
            "scaling_polynomial": [0.0, 2000.0],  # 0-5V -> 0-10,000 kPa
        },
    )
    chan = NIDaqmxVoltageChannel(cfg)
    assert chan.terminal_config == VoltageTerminalConfig.DIFFERENTIAL

    # 2.5V -> 5,000 kPa
    assert chan.convert_raw_volts(2.5) == 5000.0

    # Noise floor RMS test with shorted inputs
    shorted_noise = np.random.normal(loc=0.00005, scale=0.00035, size=2000)
    rms_noise = chan.calculate_noise_floor_rms(shorted_noise)
    assert rms_noise <= 0.0012  # Spec requirement: <= 1.2 mV RMS

    # 4-20mA current loop over 250.0 Ohm precision shunt
    assert pytest.approx(chan.convert_4_20ma_shunt_to_current(1.0, 250.0), abs=1e-3) == 4.0
    assert pytest.approx(chan.convert_4_20ma_shunt_to_current(3.0, 250.0), abs=1e-3) == 12.0
    assert pytest.approx(chan.convert_4_20ma_shunt_to_current(5.0, 250.0), abs=1e-3) == 20.0


# ==============================================================================
# 1.3 Temperature & Cryogenics (NI 9213 Thermocouple Module)
# ==============================================================================

def test_p1_3_ni_9213_type_k_and_type_t_cryogenic_with_burnout():
    """Verify Type K and Type T NIST ITS-90, CJC compensation, and open burnout detection."""
    # Type K Channel
    cfg_k = NIDaqmxChannelConfig(
        physical_channel="cDAQ9189-ChassisMod2/ai0",
        channel_id="CH-TC-K",
        sensor_id="TC-01",
        module_model=CSeriesModuleModel.NI_9213,
        module_slot=2,
        signal_label="Chamber Temp",
        canonical_quantity="Temperature",
        engineering_unit="degC",
        config={"tc_type": "K", "cjc_source": "INTERNAL", "cjc_val": 25.0},
    )
    chan_k = NIDaqmxThermocoupleChannel(cfg_k)

    # Ambient test (0 mV raw with CJC=25°C -> 25°C)
    t_amb = chan_k.convert_voltage_to_temperature(0.0, cjc_temp_degc=25.0)
    assert pytest.approx(t_amb, abs=0.5) == 25.0

    # 500°C NIST point
    v_cjc_k = chan_k.compute_cjc_voltage_mv(25.0)
    v_500 = (20.644 - v_cjc_k) / 1000.0
    t_500 = chan_k.convert_voltage_to_temperature(v_500, cjc_temp_degc=25.0)
    assert pytest.approx(t_500, abs=1.5) == 500.0

    # Open-Circuit Burnout Test on Type K
    assert chan_k.is_burnout(1.5) is True      # Rail saturation
    assert chan_k.is_burnout(0.10) is True     # Above physical max
    assert chan_k.is_burnout(-0.02) is True    # Below physical min
    assert chan_k.is_burnout(0.015) is False   # Normal operating point (~370°C)
    assert math.isnan(chan_k.convert_voltage_to_temperature(1.5, cjc_temp_degc=25.0))

    # Type T Cryogenic Channel (LOX feedline monitoring)
    cfg_t = NIDaqmxChannelConfig(
        physical_channel="cDAQ9189-ChassisMod2/ai1",
        channel_id="CH-TC-T",
        sensor_id="TC-02",
        module_model=CSeriesModuleModel.NI_9213,
        module_slot=2,
        signal_label="Cryo LOX Temp",
        canonical_quantity="Temperature",
        engineering_unit="degC",
        config={"tc_type": "T", "cjc_source": "INTERNAL", "cjc_val": 25.0},
    )
    chan_t = NIDaqmxThermocoupleChannel(cfg_t)
    v_cjc_t = chan_t.compute_cjc_voltage_mv(25.0)

    # At -196.0°C (LN2), total EMF is ~ -5.539 mV
    v_ln2 = (-5.539 - v_cjc_t) / 1000.0
    t_ln2 = chan_t.convert_voltage_to_temperature(v_ln2, cjc_temp_degc=25.0)
    assert pytest.approx(t_ln2, abs=2.0) == -196.0


# ==============================================================================
# 1.4 Cryogenic RTD Metrology (NI 9216 / NI 9217 Modules)
# ==============================================================================

def test_p1_4_ni_9216_rtd_callendar_van_dusen_cryogenic_ln2_and_lead_comp():
    """Verify IEC 60751 Callendar-Van Dusen curve down to LN2 (77.36 K) and lead compensation."""
    cfg = NIDaqmxChannelConfig(
        physical_channel="cDAQ9189-ChassisMod4/ai0",
        channel_id="CH-RTD-01",
        sensor_id="RTD-01",
        module_model=CSeriesModuleModel.NI_9216,
        module_slot=4,
        signal_label="LOX Sump RTD",
        canonical_quantity="Temperature",
        engineering_unit="degC",
        config={"rtd_type": "PT100", "wiring_config": "4-WIRE", "r0": 100.0},
    )
    chan = NIDaqmxRTDChannel(cfg)

    # 1. Ice bath (0.0°C) -> exactly 100.000 Ω
    assert pytest.approx(chan.convert_resistance_to_temperature(100.0), abs=0.01) == 0.0

    # 2. Boiling water (100.0°C) -> 138.5055 Ω
    assert pytest.approx(chan.convert_resistance_to_temperature(138.5055), abs=0.02) == 100.0

    # 3. Liquid Nitrogen (LN2, 77.36 K = -195.79°C) -> 20.337 Ω
    t_ln2 = chan.convert_resistance_to_temperature(20.337)
    assert pytest.approx(t_ln2, abs=0.05) == -195.79

    # 4. Open and Short detection
    assert chan.is_open_or_short(2.0) is True     # Short circuit
    assert chan.is_open_or_short(800.0) is True   # Open lead
    assert chan.is_open_or_short(100.0) is False  # Normal
    assert math.isnan(chan.convert_resistance_to_temperature(800.0))

    # 5. 2-wire vs 4-wire lead resistance compensation
    cfg_2w = NIDaqmxChannelConfig(
        physical_channel="cDAQ9189-ChassisMod4/ai1",
        channel_id="CH-RTD-2W",
        sensor_id="RTD-02",
        module_model=CSeriesModuleModel.NI_9216,
        module_slot=4,
        signal_label="2-Wire RTD",
        canonical_quantity="Temperature",
        engineering_unit="degC",
        config={"rtd_type": "PT100", "wiring_config": "2-WIRE", "r0": 100.0, "lead_resistance_ohms": 3.0},
    )
    chan_2w = NIDaqmxRTDChannel(cfg_2w)
    # Measured loop resistance at 0°C is 100.0 + 2*3.0 = 106.0 Ω
    assert pytest.approx(chan_2w.convert_resistance_to_temperature(106.0), abs=0.01) == 0.0


# ==============================================================================
# 1.5 Thrust & Structural Strain Gauges (NI 9237 Bridge Module)
# ==============================================================================

def test_p1_5_ni_9237_bridge_balancing_and_shunt_calibration():
    """Verify NI 9237 bridge tare zeroing and theoretical shunt calibration response."""
    cfg = NIDaqmxChannelConfig(
        physical_channel="cDAQ9189-ChassisMod3/ai0",
        channel_id="CH-SG-01",
        sensor_id="SG-01",
        module_model=CSeriesModuleModel.NI_9237,
        module_slot=3,
        signal_label="Thrust Load Cell",
        canonical_quantity="Strain",
        engineering_unit="strain",
        config={
            "bridge_config": "FULL_BRIDGE",
            "nominal_resistance": 350.0,
            "gauge_factor": 2.0,
            "excitation_voltage": 5.0,
        },
    )
    chan = NIDaqmxStrainChannel(cfg)

    # Tare zeroing of 3.5 mV initial offset
    chan.balance_bridge(0.0035)
    assert pytest.approx(chan.convert_raw_volts_to_strain(0.0035), abs=1e-8) == 0.0

    # Shunt calibration resistor verification (100 kΩ across 350 Ω gauge)
    theo = chan.calculate_theoretical_shunt_strain(100000.0)
    expected = -350.0 / (2.0 * (350.0 + 100000.0))
    assert pytest.approx(theo, rel=1e-5) == expected
    assert abs(theo) > 1500e-6  # > 1500 µε


# ==============================================================================
# 1.6 Dynamic Combustion Instability & Vibration (NI 9234 IEPE Module)
# ==============================================================================

def test_p1_6_ni_9234_iepe_ac_coupling_and_bias_stripping():
    """Verify NI 9234 AC coupling, 10.5V DC excitation stripping, and sensitivity scaling."""
    cfg = NIDaqmxChannelConfig(
        physical_channel="cDAQ9189-ChassisMod5/ai0",
        channel_id="CH-VIB-01",
        sensor_id="ACCEL-01",
        module_model=CSeriesModuleModel.NI_9234,
        module_slot=5,
        signal_label="Turbopump Vibration",
        canonical_quantity="Vibration",
        engineering_unit="g",
        config={"coupling": "AC", "sensitivity_mv_per_g": 100.0},
    )
    chan = NIDaqmxIEPEChannel(cfg)
    assert chan.coupling == IEPECoupling.AC

    # Generate 1000 samples of 10.5V DC bias + 0.3V peak 60 Hz sine (corresponds to ±3.0 g)
    t = np.linspace(0, 1.0, 1000)
    raw = 10.5 + 0.3 * np.sin(2.0 * np.pi * 60.0 * t)
    accel = chan.convert_raw_volts_to_acceleration(raw)

    assert pytest.approx(np.mean(accel), abs=1e-5) == 0.0
    assert pytest.approx(np.max(accel), abs=0.05) == 3.0
    assert pytest.approx(np.min(accel), abs=0.05) == -3.0


# ==============================================================================
# 1.7 Turbine Flowmeters & Volumetric Frequency Pickoffs
# ==============================================================================

def test_p1_7_turbine_flowmeter_k_factor_and_mass_flow():
    """Verify turbine flowmeter multi-point K-factor interpolation and mass flow rate."""
    fm_cfg = TurbineFlowmeterConfig(
        meter_id="FM-RP1-MAIN",
        fluid_name="RP-1",
        nominal_k_factor=200.0,
        calibration_points=[
            FlowmeterCalibrationPoint(frequency_hz=100.0, k_factor_pulses_per_liter=198.0),
            FlowmeterCalibrationPoint(frequency_hz=500.0, k_factor_pulses_per_liter=200.0),
            FlowmeterCalibrationPoint(frequency_hz=1000.0, k_factor_pulses_per_liter=202.0),
        ],
        reference_density_kg_m3=810.0,
    )
    engine = TurbineFlowEngine(fm_cfg)

    # 500 Hz: K = 200.0 pulses/L -> Q = 500 / 200 = 2.5 L/s -> m_dot = 2.5e-3 * 810 = 2.025 kg/s
    res = engine.calculate_instantaneous_flow(500.0)
    assert pytest.approx(res.volumetric_flow_lps, abs=1e-3) == 2.5
    assert pytest.approx(res.mass_flow_rate_kg_s, abs=1e-3) == 2.025


# ==============================================================================
# 1.8 Smart Transducer Electronic Data Sheets (TEDS - IEEE 1451.4)
# ==============================================================================

def test_p1_8_ieee_1451_4_teds_parsing_and_integrity_hash():
    """Verify binary parsing of IEEE 1451.4 Basic TEDS and Template 25 with SHA-256 preservation."""
    basic_bytes = TEDSParser.encode_basic_teds(
        manufacturer_id=123,
        model_number=456,
        version_letter="B",
        version_number=2,
        serial_number=887766,
    )
    template_25_bytes = bytes([25]) + struct.pack(">fff", 100.0, -100.0, 100.0)
    payload = TEDSParser.parse(basic_bytes + template_25_bytes)

    assert payload.manufacturer_id == 123
    assert payload.model_number == 456
    assert payload.version_letter == "B"
    assert payload.version_number == 2
    assert payload.serial_number == 887766
    assert payload.checksum_valid is True
    assert payload.template_id == 25
    assert payload.properties["sensitivity"] == 100.0
    assert len(payload.payload_sha256) == 64

    # Convert to traceable SensorContract
    sensor = payload.to_sensor_contract("SENSOR-ACCEL-TEDS-01")
    assert sensor.sensor_id == "SENSOR-ACCEL-TEDS-01"
    assert sensor.range_unit == "g"
    assert sensor.sensitivity == 100.0
