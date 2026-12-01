"""Hardware adapter contracts, acquisition state machine, and safety boundaries for ASTRO-TEST.

Defines:
- Read-only DAQ adapter contracts
- Formal acquisition lifecycle state machine
- Transport and protocol abstractions
- Queue overflow and backpressure policies
- Adapter diagnostics and health monitoring
"""

from enum import Enum
from typing import Any
from pydantic import BaseModel, ConfigDict, Field


class AcquisitionState(str, Enum):
    """Formal acquisition lifecycle state machine."""
    DISCONNECTED = "DISCONNECTED"
    DISCOVERED = "DISCOVERED"
    CONFIG_VALIDATED = "CONFIG_VALIDATED"
    ARMED = "ARMED"
    ACQUIRING = "ACQUIRING"
    STOPPING = "STOPPING"
    CLOSED = "CLOSED"
    ERROR = "ERROR"


class QueueOverflowPolicy(str, Enum):
    """Queue overflow and backpressure policies."""
    BLOCK = "BLOCK"
    BLOCK_IF_SOURCE_SAFE = "BLOCK_IF_SOURCE_SAFE"
    RAISE = "RAISE"
    DROP_NEWEST = "DROP_NEWEST"
    DROP_OLDEST = "DROP_OLDEST"
    SPILL_TO_DISK = "SPILL_TO_DISK"
    STOP_CAPTURE = "STOP_CAPTURE"


class HardwareTransport(str, Enum):
    """Hardware physical connection transport."""
    SIMULATOR = "SIMULATOR"
    USB = "USB"
    ETHERNET = "ETHERNET"
    SERIAL_RS232 = "SERIAL_RS232"
    SERIAL_RS485 = "SERIAL_RS485"
    GPIB = "GPIB"
    PXI = "PXI"
    PCIE = "PCIE"


class InstrumentProtocol(str, Enum):
    """Command/communication protocol."""
    SIMULATED = "SIMULATED"
    NI_DAQMX = "NI_DAQMX"
    MODBUS_TCP = "MODBUS_TCP"
    MODBUS_RTU = "MODBUS_RTU"
    SCPI_VISA = "SCPI_VISA"


class DeviceDescriptor(BaseModel):
    """Discovered or configured DAQ device descriptor."""
    model_config = ConfigDict(frozen=True)

    device_id: str = Field(..., description="Unique hardware identifier (e.g. 'Dev1', 'cDAQ9188')")
    manufacturer: str = Field(..., description="Manufacturer (e.g. 'National Instruments', 'Keysight')")
    model: str = Field(..., description="Model name (e.g. 'USB-6002', 'cDAQ-9174', 'DAQ970A')")
    serial_number: str | None = Field(default=None, description="Hardware serial number if discoverable")
    firmware_version: str | None = Field(default=None, description="Reported device firmware version")
    driver_version: str | None = Field(default=None, description="Underlying vendor driver version (e.g. NI-DAQmx 2026 Q4)")
    transport: HardwareTransport = Field(..., description="Physical transport")
    protocol: InstrumentProtocol = Field(..., description="Application/driver protocol")
    available_channels: list[str] = Field(default_factory=list, description="List of physical terminals (e.g. ['ai0', 'ai1'])")
    max_sample_rate_hz: float = Field(default=1000.0, description="Maximum published aggregate sampling rate")
    is_read_only_verified: bool = Field(default=True, description="Strictly True. Hardware control paths are prohibited.")


class AdapterDiagnostics(BaseModel):
    """
    Adapter operational diagnostics and health monitoring data.
    """
    model_config = ConfigDict(frozen=True)

    adapter_id: str = Field(..., description="Adapter instance identifier")
    device_identity_verified: bool = Field(default=False, description="True if physical device matches profile")
    connection_state: AcquisitionState = Field(default=AcquisitionState.DISCONNECTED, description="Current lifecycle state")
    read_only_capability_confirmed: bool = Field(
        default=True,
        description="Confirms that no actuator, relay, or control endpoints are surfaced"
    )
    driver_version: str | None = Field(default=None, description="Vendor driver/API version string")
    firmware_version: str | None = Field(default=None, description="Transducer/chassis firmware string")
    buffer_overrun_count: int | None = Field(default=None, description="Hardware or driver reported dropped blocks")
    clock_sync_status: str = Field(default="UNKNOWN", description="Device clock sync state")
    eligible_for_physical_acquisition: bool = Field(
        default=False,
        description="Gate flag: strictly False until all owner hardware evidence criteria are satisfied"
    )


class ConnectionInfo(BaseModel):
    """Connection information returned upon device connection."""
    model_config = ConfigDict(frozen=True)

    device_id: str = Field(..., description="Connected device identifier")
    is_connected: bool = Field(default=True, description="Connection state")
    connection_timestamp_utc: str = Field(..., description="Connection timestamp in ISO-8601")
    transport: HardwareTransport = Field(..., description="Physical transport used")
    protocol: InstrumentProtocol = Field(..., description="Driver protocol")
    session_details: dict[str, Any] = Field(default_factory=dict, description="Session configuration metadata")


class DeviceCapabilities(BaseModel):
    """Hardware device capabilities and terminal profile."""
    model_config = ConfigDict(frozen=True)

    device_id: str = Field(..., description="Device identifier")
    model: str = Field(..., description="Hardware model name")
    max_sample_rate_hz: float = Field(..., description="Maximum supported aggregate sample rate")
    min_sample_rate_hz: float = Field(default=1.0, description="Minimum supported sample rate")
    analog_input_channels: list[str] = Field(default_factory=list, description="Available analog input channels")
    supported_voltage_ranges: list[tuple[float, float]] = Field(
        default_factory=lambda: [(-10.0, 10.0), (-5.0, 5.0), (-1.0, 1.0), (-0.2, 0.2)],
        description="Supported input voltage spans (min_v, max_v)"
    )
    supported_terminal_configs: list[str] = Field(
        default_factory=lambda: ["DIFFERENTIAL", "RSE", "NRSE"],
        description="Supported terminal grounding topologies"
    )
    is_simulated: bool = Field(default=False, description="True if simulated mock device")
    chassis_slots: int = Field(default=1, description="Number of module slots for modular chassis")


class InputConfiguration(BaseModel):
    """Read-only hardware input acquisition configuration."""
    model_config = ConfigDict(frozen=True)

    sample_rate_hz: float = Field(default=1000.0, gt=0.0, description="Sampling rate per channel in Hz")
    samples_per_channel: int = Field(default=100, gt=0, description="Chunk block read size")
    channels: list[dict[str, Any]] = Field(default_factory=list, description="List of channel configuration dictionaries")
    clock_source: str = Field(default="OnboardClock", description="Sampling clock source")
    reference_clock_source: str | None = Field(
        default=None,
        description="Optional hardware Reference Clock terminal (e.g. '/cDAQ1/PFI0', 'PXI_Clk10')",
    )
    reference_clock_rate_hz: float | None = Field(
        default=None,
        description="Optional hardware Reference Clock frequency in Hz (e.g. 10e6)",
    )
    enable_hardware_timestamps: bool = Field(
        default=True,
        description="Enable NI-DAQmx first_samp_timestamp_val hardware timescale when supported",
    )
    continuous: bool = Field(default=True, description="True for continuous streaming, False for finite")


class AppliedConfiguration(BaseModel):
    """Configuration confirmed and applied to the DAQ task."""
    model_config = ConfigDict(frozen=True)

    is_applied: bool = Field(default=True, description="True if hardware successfully configured")
    applied_sample_rate_hz: float = Field(..., description="Actual rate configured by hardware timing engine")
    active_channels: list[str] = Field(default_factory=list, description="List of physical channel names activated")
    buffer_size_samples: int = Field(default=10000, description="Hardware driver buffer allocation")
    clock_source: str = Field(default="OnboardClock", description="Active clock source")
