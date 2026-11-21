"""Hardware adapter contracts, acquisition state machine, and safety boundaries for ASTRA-TEST.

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
