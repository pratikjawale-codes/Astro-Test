"""Channel configuration data contract and default synthetic fixtures."""

from pydantic import BaseModel, ConfigDict, Field

from astro_test.contracts.sensor import SensorConfig
from astro_test.contracts.unit import CanonicalQuantity


class ChannelConfig(BaseModel):
    """
    Configuration and metrology metadata for a single telemetry channel.
    Maintains backward compatibility with standard 4-channel test fixtures.
    """
    model_config = ConfigDict(frozen=True)

    # Core Identifiers
    channel_id: str = Field(..., description="Unique logical channel identifier, e.g. 'CH-001'")
    label: str = Field(..., description="Descriptive channel name")
    quantity: str = Field(..., description="Physical quantity label (e.g. 'Pressure', 'Temperature')")
    canonical_quantity: CanonicalQuantity | None = Field(
        default=None,
        description="Enumerated SI canonical quantity dimension"
    )

    # Units & Scaling
    raw_unit: str = Field(default="V", description="Raw digitized signal unit")
    engineering_unit: str = Field(..., description="Configured engineering unit expression")
    canonical_unit: str | None = Field(default=None, description="Canonical SI storage unit")
    display_unit: str | None = Field(default=None, description="Preferred user display presentation unit")

    # Dynamic & Metrology Settings
    expected_rate_hz: float = Field(..., gt=0.0, description="Nominal sampling rate in Hertz")
    min_range: float = Field(..., description="Lower plausible physical limit")
    max_range: float = Field(..., description="Upper plausible physical limit")

    # Transducer & Adapter Binding
    sensor_id: str = Field(..., description="Associated sensor identifier")
    device_id: str = Field(default="DEV-SIM-01", description="Physical or synthetic DAQ device identifier")
    physical_channel_name: str = Field(default="ai0", description="Hardware terminal identifier (e.g. 'ai0', 'cDAQ1Mod1/ai0')")
    source_adapter: str = Field(default="SIMULATOR_DETERMINISTIC", description="Acquisition adapter name")
    calibration_version: str = Field(default="CAL-SYNTH-V1.0", description="Calibration curve tag")
    enabled: bool = Field(default=True, description="Acquisition enable flag")
    is_synthetic: bool = Field(default=True, description="Strictly True for prototype")


class RunChannelSnapshot(BaseModel):
    """
    Immutable snapshot of channel and sensor configuration frozen at run start time.
    Ensures sensor reassignments do not mutate historical run mappings.
    """
    model_config = ConfigDict(frozen=True)

    run_id: str = Field(..., description="Associated run ID")
    channel_id: str = Field(..., description="Logical channel ID")
    channel_snapshot: ChannelConfig = Field(..., description="Frozen channel configuration")
    sensor_snapshot: SensorConfig | None = Field(default=None, description="Frozen sensor configuration")
    sample_rate_hz: float = Field(..., description="Nominal sample rate at run start")
    canonical_unit: str = Field(..., description="Frozen canonical SI unit")
    display_unit: str = Field(..., description="Frozen user display unit")
    timestamp_basis: str = Field(default="UTC", description="Clock synchronization basis")


class ChannelDefinitionContract(BaseModel):
    """
    Channel definition contract per REQ-CHAN-001 and DATA_CONTRACTS.md Section 5.1.
    Decouples immutable channel IDs from operator-editable display names.
    """
    model_config = ConfigDict(frozen=True)

    channel_id: str = Field(..., description="Immutable channel ID (e.g. 'chan_9205_ch0')")
    display_name: str = Field(..., description="Operator-editable display name (e.g. 'Chamber Pressure PT-101')")
    source_id: str = Field(..., description="Adapter ID (e.g. 'cDAQ9189-Mod1')")
    source_channel: str = Field(..., description="Hardware channel designator (e.g. 'ai0')")
    physical_quantity: str = Field(..., description="Pressure, Temperature, Strain, Vibration, Voltage")
    canonical_unit: str = Field(..., description="Standard SI unit ('Pa', 'K', 'm/s2', 'V')")
    display_unit: str = Field(..., description="User preference unit ('bar', 'degC', 'psi')")
    sample_rate_hz: float = Field(..., gt=0.0, description="Nominal sampling rate in Hz")
    min_range: float = Field(..., description="Minimum operating range in display units")
    max_range: float = Field(..., description="Maximum operating range in display units")
    sensor_id: str | None = Field(default=None, description="Mapped sensor ID in sensor registry")
    is_active: bool = Field(default=True, description="Channel enabled state")


def get_default_synthetic_channels() -> dict[str, ChannelConfig]:
    """
    Returns the four illustrative synthetic channels.
    Explicitly labeled SYNTHETIC — for simulation and testing.
    """
    return {
        "CH-001": ChannelConfig(
            channel_id="CH-001",
            label="Chamber Pressure (Synthetic)",
            quantity="Pressure",
            canonical_quantity=CanonicalQuantity.PRESSURE,
            raw_unit="V",
            engineering_unit="kPa",
            canonical_unit="Pa",
            display_unit="kPa",
            expected_rate_hz=100.0,
            min_range=0.0,
            max_range=10000.0,
            sensor_id="PT-SYNTH-01",
            source_adapter="SIMULATOR_DETERMINISTIC",
            calibration_version="CAL-SYNTH-V1.0",
            enabled=True,
            is_synthetic=True,
        ),
        "CH-002": ChannelConfig(
            channel_id="CH-002",
            label="Feedline Temperature (Synthetic)",
            quantity="Temperature",
            canonical_quantity=CanonicalQuantity.TEMPERATURE,
            raw_unit="V",
            engineering_unit="°C",
            canonical_unit="K",
            display_unit="°C",
            expected_rate_hz=10.0,
            min_range=-200.0,
            max_range=300.0,
            sensor_id="TC-SYNTH-02",
            source_adapter="SIMULATOR_DETERMINISTIC",
            calibration_version="CAL-SYNTH-V1.0",
            enabled=True,
            is_synthetic=True,
        ),
        "CH-003": ChannelConfig(
            channel_id="CH-003",
            label="Turbopump Vibration (Synthetic)",
            quantity="Vibration",
            canonical_quantity=CanonicalQuantity.ACCELERATION,
            raw_unit="V",
            engineering_unit="m/s²",
            canonical_unit="m/s²",
            display_unit="m/s²",
            expected_rate_hz=500.0,
            min_range=-500.0,
            max_range=500.0,
            sensor_id="ACC-SYNTH-03",
            source_adapter="SIMULATOR_DETERMINISTIC",
            calibration_version="CAL-SYNTH-V1.0",
            enabled=True,
            is_synthetic=True,
        ),
        "CH-004": ChannelConfig(
            channel_id="CH-004",
            label="Propellant Flow Rate (Synthetic)",
            quantity="Flow",
            canonical_quantity=CanonicalQuantity.VOLUMETRIC_FLOW,
            raw_unit="V",
            engineering_unit="L/min",
            canonical_unit="m³/s",
            display_unit="L/min",
            expected_rate_hz=50.0,
            min_range=0.0,
            max_range=500.0,
            sensor_id="FM-SYNTH-04",
            source_adapter="SIMULATOR_DETERMINISTIC",
            calibration_version="CAL-SYNTH-V1.0",
            enabled=True,
            is_synthetic=True,
        ),
    }
