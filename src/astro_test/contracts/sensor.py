"""Sensor profiles, metrology contracts and calibration definitions for ASTRO-TEST.

Defines:
- SensorProfileType across the 8 sensor families
- Specific sensor parameter schemas (Pressure, RTD, TC, Vibration, Flow, Strain, V/I, Digital)
- Traceable calibration records with polynomials and uncertainty
- Master SensorConfig entity
"""

from datetime import date
from enum import Enum
from typing import Any
from pydantic import BaseModel, ConfigDict, Field

from astro_test.contracts.unit import CanonicalQuantity, PressureReference


class SensorProfileType(str, Enum):
    """The eight sensor profile families."""
    PRESSURE = "PRESSURE"
    TEMPERATURE = "TEMPERATURE"
    RTD = "RTD"
    THERMOCOUPLE = "THERMOCOUPLE"
    VIBRATION_ACCELERATION = "VIBRATION_ACCELERATION"
    FLOW = "FLOW"
    STRAIN = "STRAIN"
    VOLTAGE_CURRENT = "VOLTAGE_CURRENT"
    DIGITAL_COUNTER = "DIGITAL_COUNTER"


class BridgeTopology(str, Enum):
    """Bridge configurations for strain gauge transducers."""
    QUARTER_BRIDGE = "QUARTER_BRIDGE"
    HALF_BRIDGE = "HALF_BRIDGE"
    FULL_BRIDGE = "FULL_BRIDGE"


class VibrationMode(str, Enum):
    """Transducer electrical modes for accelerometers/vibration."""
    IEPE = "IEPE"
    CHARGE = "CHARGE"
    VOLTAGE = "VOLTAGE"


class ThermocoupleType(str, Enum):
    """Standard thermocouple calibrations per ASTM/IEC."""
    K = "K"
    J = "J"
    T = "T"
    E = "E"
    N = "N"
    S = "S"
    R = "R"
    B = "B"


class CalibrationRecord(BaseModel):
    """
    Traceable sensor calibration record.
    """
    model_config = ConfigDict(frozen=True)

    calibration_id: str = Field(..., description="Unique calibration record identity")
    sensor_id: str = Field(..., description="Associated sensor identifier")
    certificate_reference: str = Field(..., description="Calibration certificate or lab reference number")
    calibration_date: date = Field(..., description="Date calibration was executed")
    valid_until: date | None = Field(default=None, description="Expiration date of calibration")
    polynomial_coefficients: list[float] = Field(
        default_factory=lambda: [0.0, 1.0],
        description="Transfer polynomial: y = c0 + c1*x + c2*x^2 + ..."
    )
    range_min: float = Field(..., description="Lower limit of valid calibration span")
    range_max: float = Field(..., description="Upper limit of valid calibration span")
    reference_standard: str = Field(default="NIST-TRACEABLE", description="Primary calibration standard")
    uncertainty_estimate: str | None = Field(default=None, description="Stated calibration uncertainty budget")
    source_hash: str | None = Field(default=None, description="Hash of calibration datasheet/certificate")
    operator: str = Field(default="Metrology Engineer", description="Technician or authority")


# ==============================================================================
# Sensor Specific Profiles
# ==============================================================================

class PressureSensorProfile(BaseModel):
    """Pressure transducer profile."""
    model_config = ConfigDict(frozen=True)

    profile_type: SensorProfileType = SensorProfileType.PRESSURE
    pressure_reference: PressureReference = Field(..., description="ABSOLUTE, GAUGE, or DIFFERENTIAL")
    min_range_pa: float = Field(..., description="Minimum operating pressure in Pa")
    max_range_pa: float = Field(..., description="Maximum operating pressure in Pa")
    overload_limit_pa: float | None = Field(default=None, description="Proof or burst pressure rating")
    output_signal: str = Field(default="0-5V", description="Electrical output format (e.g. '0-5V', '4-20mA', 'mV/V')")
    excitation_volts: float | None = Field(default=10.0, description="Excitation voltage if active")
    bandwidth_hz: float | None = Field(default=1000.0, description="Frequency response limit")


class TemperatureSensorProfile(BaseModel):
    """Generic temperature sensor base profile."""
    model_config = ConfigDict(frozen=True)

    profile_type: SensorProfileType = SensorProfileType.TEMPERATURE
    min_temp_k: float = Field(..., description="Minimum operating temperature in Kelvin")
    max_temp_k: float = Field(..., description="Maximum operating temperature in Kelvin")
    response_time_ms: float | None = Field(default=None, description="Thermal time constant tau_63.2%")


class RTDSensorProfile(TemperatureSensorProfile):
    """Resistance Temperature Detector profile (PT100/PT1000)."""
    profile_type: SensorProfileType = SensorProfileType.RTD
    rtd_type: str = Field(default="PT100", description="PT100, PT1000, etc.")
    wiring_config: str = Field(default="4-WIRE", description="2-WIRE, 3-WIRE, or 4-WIRE")
    excitation_current_ma: float = Field(default=1.0, description="Sense current in mA")
    alpha: float = Field(default=0.00385, description="Temperature coefficient of resistance (DIN IEC 60751)")


class ThermocoupleSensorProfile(TemperatureSensorProfile):
    """Thermocouple profile."""
    profile_type: SensorProfileType = SensorProfileType.THERMOCOUPLE
    tc_type: ThermocoupleType = Field(default=ThermocoupleType.K, description="Thermocouple calibration type")
    cold_junction_compensation: str = Field(default="INTERNAL", description="INTERNAL, EXTERNAL, or ICE_POINT")
    cjc_channel_id: str | None = Field(default=None, description="Associated CJC sensor channel if external")
    extension_wire_type: str = Field(default="KX", description="Extension or compensating wire type")


class VibrationSensorProfile(BaseModel):
    """Accelerometer and dynamic vibration profile."""
    model_config = ConfigDict(frozen=True)

    profile_type: SensorProfileType = SensorProfileType.VIBRATION_ACCELERATION
    axis: str = Field(default="Z", description="Measurement axis: 'X', 'Y', 'Z', or 'TRI-AXIAL'")
    sensitivity_mv_per_g: float = Field(..., description="Nominal sensitivity (e.g. 100 mV/g)")
    mode: VibrationMode = Field(default=VibrationMode.IEPE, description="IEPE, CHARGE, or VOLTAGE")
    iepe_current_ma: float | None = Field(default=4.0, description="Constant-current supply in mA")
    bandwidth_hz: float = Field(default=10000.0, description="Usable upper frequency limit")
    mounting: str = Field(default="STUD", description="STUD, ADHESIVE, or MAGNETIC")


class FlowSensorProfile(BaseModel):
    """Flow transducer profile."""
    model_config = ConfigDict(frozen=True)

    profile_type: SensorProfileType = SensorProfileType.FLOW
    meter_principle: str = Field(..., description="TURBINE, CORIOLIS, DIFFERENTIAL_PRESSURE, ULTRASONIC, VORTEX")
    medium: str = Field(..., description="Fluid medium (e.g. 'LOX', 'CH4', 'Water', 'GN2')")
    is_mass_flow: bool = Field(default=False, description="True if measuring mass flow (kg/s), False for volume (m³/s)")
    min_flow: float = Field(..., description="Minimum measurable flow rate in canonical SI")
    max_flow: float = Field(..., description="Maximum measurable flow rate in canonical SI")


class StrainSensorProfile(BaseModel):
    """Strain gauge and bridge profile."""
    model_config = ConfigDict(frozen=True)

    profile_type: SensorProfileType = SensorProfileType.STRAIN
    bridge_topology: BridgeTopology = Field(default=BridgeTopology.FULL_BRIDGE, description="Quarter, half, or full bridge")
    gauge_factor: float = Field(default=2.0, description="Nominal gauge factor k")
    nominal_resistance_ohms: float = Field(default=350.0, description="Nominal bridge resistance (e.g. 120 or 350 ohm)")
    excitation_volts: float = Field(default=5.0, description="Bridge excitation voltage")
    lead_compensation: bool = Field(default=True, description="Lead wire resistance compensation active")


class VoltageCurrentSensorProfile(BaseModel):
    """Direct voltage or current input profile."""
    model_config = ConfigDict(frozen=True)

    profile_type: SensorProfileType = SensorProfileType.VOLTAGE_CURRENT
    is_current: bool = Field(default=False, description="True for Current (A), False for Voltage (V)")
    min_electrical_value: float = Field(..., description="Minimum input limit in V or A")
    max_electrical_value: float = Field(..., description="Maximum input limit in V or A")
    isolation_rating_volts: float | None = Field(default=None, description="Channel-to-earth isolation rating")
    input_impedance_ohms: float = Field(default=1e6, description="Input impedance in Ohms")


class DigitalCounterSensorProfile(BaseModel):
    """Digital logic and frequency counter profile."""
    model_config = ConfigDict(frozen=True)

    profile_type: SensorProfileType = SensorProfileType.DIGITAL_COUNTER
    logic_high_threshold_v: float = Field(default=2.4, description="TTL/CMOS high threshold")
    logic_low_threshold_v: float = Field(default=0.8, description="TTL/CMOS low threshold")
    edge_polarity: str = Field(default="RISING", description="RISING, FALLING, or BOTH")
    debounce_filter_us: float = Field(default=10.0, description="Hardware/software debounce filter in microseconds")
    counter_width_bits: int = Field(default=32, description="Counter register width (16, 32, or 64 bits)")


# ==============================================================================
# Master Sensor Entity
# ==============================================================================

class SensorConfig(BaseModel):
    """
    Comprehensive physical/synthetic sensor descriptor.
    """
    model_config = ConfigDict(frozen=True)

    sensor_id: str = Field(..., description="Unique immutable sensor identifier")
    manufacturer: str = Field(default="UNKNOWN", description="Transducer manufacturer")
    model: str = Field(default="UNKNOWN", description="Manufacturer model designation")
    serial_number: str | None = Field(default=None, description="Transducer serial number")
    profile_type: SensorProfileType = Field(..., description="One of the 8 approved sensor profiles")
    canonical_quantity: CanonicalQuantity = Field(..., description="Canonical SI engineering quantity")
    profile_details: Any = Field(default=None, description="Specific profile model (e.g. PressureSensorProfile)")
    calibration: CalibrationRecord | None = Field(default=None, description="Active calibration certificate")
    is_synthetic: bool = Field(default=True, description="True if synthetic fixture")


class CalibrationRecordContract(BaseModel):
    """
    Formal Calibration Record Contract per SEN-02, SEN-03, and DATA_CONTRACTS.md Section 5.2.
    """
    model_config = ConfigDict(frozen=True)

    calibration_id: str = Field(..., description="Unique calibration record UUID")
    sensor_id: str = Field(..., description="Target sensor UUID")
    certificate_id: str = Field(..., description="Official laboratory calibration certificate number")
    issue_date_utc: str = Field(..., description="Calibration date (ISO-8601)")
    expiry_date_utc: str = Field(..., description="Calibration expiration date (ISO-8601)")
    polynomial_coefficients: list[float] = Field(..., description="Calibration polynomial [a0, a1, a2, ...] (y = sum a_i * x^i)")
    expanded_uncertainty: float = Field(..., ge=0.0, description="Expanded uncertainty U_95 in physical units")
    coverage_factor_k: float = Field(default=2.0, description="Coverage factor (default k=2 for 95% confidence)")
    laboratory_name: str = Field(..., description="Calibrating entity / laboratory")
    certificate_sha256: str = Field(..., description="SHA-256 hash of scanned certificate file or raw payload")


class SensorContract(BaseModel):
    """
    Physical / Synthetic Sensor Contract per SEN-01, SEN-02, and DATA_CONTRACTS.md Section 5.2.
    """
    model_config = ConfigDict(frozen=True)

    sensor_id: str = Field(..., description="Unique sensor UUID")
    model: str = Field(..., description="Manufacturer model designation (e.g. 'Kulite XT-190')")
    serial_number: str = Field(..., description="Physical serial number stamped on unit")
    sensor_type: str = Field(..., description="PIEZORESISTIVE, THERMOCOUPLE_K, STRAIN_FULL_BRIDGE, IEPE, RTD_PT100")
    min_range: float = Field(..., description="Minimum rated physical range")
    max_range: float = Field(..., description="Maximum rated physical range")
    range_unit: str = Field(..., description="Engineering unit of range")
    sensitivity: float = Field(..., description="Nominal sensitivity (e.g. mV/V/bar or mV/g)")
    excitation_voltage_v: float | None = Field(default=None, description="Required excitation voltage (V)")
    wiring_configuration: str = Field(default="2-WIRE", description="2-WIRE, 3-WIRE, 4-WIRE, QUARTER_BRIDGE, HALF_BRIDGE, FULL_BRIDGE")
    bridge_configuration: BridgeTopology | None = Field(default=None, description="Wheatstone bridge topology for strain gauges (SEN-02)")
    cjc_compensation_type: str | None = Field(default=None, description="INTERNAL, CONSTANT, or EXTERNAL CJC for thermocouples (SEN-02)")
    cjc_channel_id: str | None = Field(default=None, description="Channel ID of CJC reference sensor if external (SEN-02)")
    evidence_notes: str | None = Field(default=None, description="Traceable metrology evidence, wiring notes, or lab cert reference (SEN-02)")
    active_calibration_id: str | None = Field(default=None, description="Current valid calibration reference")

