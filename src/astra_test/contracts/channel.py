"""Channel configuration data contract and default synthetic fixtures."""

from pydantic import BaseModel, ConfigDict, Field


class ChannelConfig(BaseModel):
    """
    Configuration and metadata for a single telemetry channel.
    """
    model_config = ConfigDict(frozen=True)

    channel_id: str = Field(..., description="Unique channel identifier, e.g. 'CH-001'")
    label: str = Field(..., description="Descriptive channel name")
    quantity: str = Field(..., description="Physical quantity: Pressure, Temperature, Vibration, Flow")
    raw_unit: str = Field(default="V", description="Raw signal unit")
    engineering_unit: str = Field(..., description="Calibrated engineering unit")
    expected_rate_hz: float = Field(..., gt=0.0, description="Nominal sampling rate in Hertz")
    min_range: float = Field(..., description="Lower plausible physical limit")
    max_range: float = Field(..., description="Upper plausible physical limit")
    sensor_id: str = Field(..., description="Associated sensor identifier")
    source_adapter: str = Field(default="SIMULATOR_DETERMINISTIC", description="Acquisition adapter name")
    calibration_version: str = Field(default="CAL-SYNTH-V1.0", description="Calibration curve tag")
    enabled: bool = Field(default=True, description="Acquisition enable flag")
    is_synthetic: bool = Field(default=True, description="Strictly True for prototype")


def get_default_synthetic_channels() -> dict[str, ChannelConfig]:
    """
    Returns the four illustrative synthetic channels from Blueprint Section 05.
    Explicitly labeled SYNTHETIC — NOT ASTROBASE SPECIFICATIONS.
    """
    return {
        "CH-001": ChannelConfig(
            channel_id="CH-001",
            label="Chamber Pressure (Synthetic)",
            quantity="Pressure",
            raw_unit="V",
            engineering_unit="kPa",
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
            raw_unit="V",
            engineering_unit="°C",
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
            raw_unit="V",
            engineering_unit="m/s²",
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
            raw_unit="V",
            engineering_unit="L/min",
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
