"""National Instruments CompactDAQ & C Series Module Contracts (Stage 9).

Governing Specifications:
- ASTRA-MASTER-PY-DAQ-002, Section 8.1 & Decision 4 (DEC-004)
- REQ-SAFE-001 / REQ-SAFE-002 (Strict Read-Only Architecture)
- SEN-02 (Hardware Signal & Transducer Metrology Contracts)

Standardizes:
- Chassis: cDAQ-9177 (USB-C), cDAQ-9187 (Ethernet), cDAQ-9189 (TSN Ethernet)
- C Series I/O Modules:
  - NI 9205: 32-ch SE / 16-ch DIFF Voltage (±10 V, 16-bit, 250 kS/s)
  - NI 9213: 16-ch Thermocouple (Types J, K, T, E, R, S, B, N, CJC)
  - NI 9237: 4-ch Bridge/Strain Gauge (50 kS/s/ch simultaneous, 24-bit)
  - NI 9216 / NI 9217: 8/4-ch RTD Temperature (PT100/PT1000, 24-bit)
  - NI 9234: 4-ch IEPE Vibration / Dynamic Pressure (51.2 kS/s/ch, 24-bit)
"""

from enum import Enum
from typing import Any
from pydantic import BaseModel, ConfigDict, Field


class ChassisModel(str, Enum):
    """Supported National Instruments CompactDAQ chassis targets."""
    CDAQ_9177 = "cDAQ-9177"  # 8-slot USB 2.0 / USB-C Desktop Chassis
    CDAQ_9187 = "cDAQ-9187"  # 8-slot Gigabit Ethernet Chassis
    CDAQ_9189 = "cDAQ-9189"  # 8-slot TSN Gigabit Ethernet Chassis (IEEE 802.1AS)


class CSeriesModuleModel(str, Enum):
    """Supported C Series instrumentation modules."""
    NI_9205 = "NI 9205"  # 32-ch SE / 16-ch DIFF Voltage (±10V, 250 kS/s)
    NI_9213 = "NI 9213"  # 16-ch Thermocouple (75 S/s, CJC)
    NI_9237 = "NI 9237"  # 4-ch Bridge/Strain (50 kS/s/ch, Excitation)
    NI_9216 = "NI 9216"  # 8-ch RTD Temp PT100 (400 S/s)
    NI_9217 = "NI 9217"  # 4-ch RTD Temp PT100 (400 S/s)
    NI_9234 = "NI 9234"  # 4-ch IEPE Vibration / Dynamic Pressure (51.2 kS/s/ch)


class VoltageTerminalConfig(str, Enum):
    """Voltage input terminal grounding modes for NI 9205."""
    DIFFERENTIAL = "DIFFERENTIAL"
    RSE = "RSE"      # Referenced Single-Ended
    NRSE = "NRSE"    # Non-Referenced Single-Ended


class BridgeConfiguration(str, Enum):
    """Wheatstone bridge topologies for NI 9237 strain gauge module."""
    FULL_BRIDGE = "FULL_BRIDGE"
    HALF_BRIDGE = "HALF_BRIDGE"
    QUARTER_BRIDGE_I = "QUARTER_BRIDGE_I"
    QUARTER_BRIDGE_II = "QUARTER_BRIDGE_II"


class RTDWiringConfig(str, Enum):
    """RTD lead wire configuration for NI 9216 / NI 9217."""
    TWO_WIRE = "2-WIRE"
    THREE_WIRE = "3-WIRE"
    FOUR_WIRE = "4-WIRE"


class IEPECoupling(str, Enum):
    """Coupling modes for NI 9234 IEPE dynamic accelerometer/pressure channels."""
    AC = "AC"
    DC = "DC"


# ==============================================================================
# Module Specific Channel Configuration Contracts
# ==============================================================================

class NIDaqmxVoltageConfig(BaseModel):
    """NI 9205 Voltage Channel Configuration."""
    model_config = ConfigDict(frozen=True)

    terminal_config: VoltageTerminalConfig = Field(
        default=VoltageTerminalConfig.DIFFERENTIAL,
        description="Terminal connection mode (DIFFERENTIAL, RSE, NRSE)"
    )
    min_val: float = Field(default=-10.0, description="Minimum expected voltage (-10.0 to +10.0 V)")
    max_val: float = Field(default=10.0, description="Maximum expected voltage (-10.0 to +10.0 V)")
    units: str = Field(default="V", description="Canonical electrical unit")


class NIDaqmxThermocoupleConfig(BaseModel):
    """NI 9213 Thermocouple Channel Configuration with Cold Junction Compensation."""
    model_config = ConfigDict(frozen=True)

    tc_type: str = Field(default="K", description="Thermocouple type (J, K, T, E, R, S, B, N)")
    cjc_source: str = Field(default="INTERNAL", description="INTERNAL or CONSTANT CJC")
    cjc_val: float = Field(default=25.0, description="Constant CJC temperature in °C if CONSTANT")
    temp_units: str = Field(default="degC", description="Engineering temperature unit")


class NIDaqmxStrainConfig(BaseModel):
    """NI 9237 Bridge / Strain Gauge Channel Configuration."""
    model_config = ConfigDict(frozen=True)

    bridge_config: BridgeConfiguration = Field(
        default=BridgeConfiguration.FULL_BRIDGE,
        description="Bridge topology (FULL, HALF, QUARTER)"
    )
    nominal_resistance: float = Field(default=350.0, gt=0.0, description="Nominal bridge resistance (e.g. 120, 350, 1000 Ω)")
    gauge_factor: float = Field(default=2.0, gt=0.0, description="Strain gauge factor k (typically ~2.0 to 2.15)")
    excitation_source: str = Field(default="INTERNAL", description="Excitation power source")
    excitation_voltage: float = Field(default=5.0, ge=0.0, le=10.0, description="Bridge excitation voltage (V)")
    initial_bridge_voltage: float = Field(default=0.0, description="Zero-tare offset voltage (V)")
    units: str = Field(default="strain", description="Physical unit (e.g. 'strain', 'um/m')")


class NIDaqmxRTDConfig(BaseModel):
    """NI 9216 / NI 9217 RTD Channel Configuration (Callendar-Van Dusen equation)."""
    model_config = ConfigDict(frozen=True)

    rtd_type: str = Field(default="PT100", description="RTD sensor type (PT100 or PT1000)")
    wiring_config: RTDWiringConfig = Field(default=RTDWiringConfig.FOUR_WIRE, description="2-WIRE, 3-WIRE, or 4-WIRE")
    r0: float = Field(default=100.0, gt=0.0, description="Resistance at 0°C (100.0 Ω for PT100, 1000.0 Ω for PT1000)")
    # IEC 60751 / DIN 43760 standard Callendar-Van Dusen coefficients
    a: float = Field(default=3.9083e-3, description="Callendar-Van Dusen A coefficient (°C^-1)")
    b: float = Field(default=-5.775e-7, description="Callendar-Van Dusen B coefficient (°C^-2)")
    c: float = Field(default=-4.183e-12, description="Callendar-Van Dusen C coefficient (°C^-4 for T < 0°C)")
    temp_units: str = Field(default="degC", description="Engineering temperature unit")


class NIDaqmxIEPEConfig(BaseModel):
    """NI 9234 Dynamic IEPE Accelerometer / Dynamic Pressure Channel Configuration."""
    model_config = ConfigDict(frozen=True)

    iepe_current_ma: float = Field(default=4.0, ge=0.0, le=20.0, description="Constant current excitation in mA (typically 2 or 4 mA)")
    coupling: IEPECoupling = Field(default=IEPECoupling.AC, description="AC or DC coupling")
    sensitivity_mv_per_g: float = Field(default=100.0, gt=0.0, description="Transducer sensitivity in mV/g")
    units: str = Field(default="g", description="Vibration unit ('g' or 'm/s2')")


# ==============================================================================
# Master Hardware Channel & Device Configurations
# ==============================================================================

class NIDaqmxChannelConfig(BaseModel):
    """
    Complete configuration for a single DAQmx analog input physical channel.
    Binds hardware physical terminal to logical telemetry channel and sensor ID.
    """
    model_config = ConfigDict(frozen=True)

    physical_channel: str = Field(..., description="Hardware terminal identifier (e.g. 'cDAQ9189-ChassisMod1/ai0')")
    channel_id: str = Field(..., description="Logical telemetry channel ID (e.g. 'CH-001')")
    sensor_id: str = Field(..., description="Mapped sensor ID (e.g. 'PT-SYNTH-01')")
    module_model: CSeriesModuleModel = Field(..., description="C Series module type")
    module_slot: int = Field(..., ge=1, le=8, description="Chassis slot number (1 to 8)")
    signal_label: str = Field(..., description="Human-readable descriptor (e.g. 'Chamber Dynamic Pressure')")
    canonical_quantity: str = Field(..., description="Physical quantity (Voltage, Pressure, Temperature, Strain, Vibration)")
    engineering_unit: str = Field(..., description="Output engineering unit (e.g. 'kPa', 'degC', 'g')")
    config: dict[str, Any] = Field(default_factory=dict, description="Module-specific configuration parameters")


class NIDaqmxDeviceConfig(BaseModel):
    """
    Complete chassis and module configuration descriptor for NI-DAQmx.
    """
    model_config = ConfigDict(frozen=True)

    chassis_model: ChassisModel = Field(default=ChassisModel.CDAQ_9189, description="Target chassis model")
    chassis_name: str = Field(default="cDAQ9189-Chassis", description="Chassis identifier string in NI MAX")
    slot_modules: dict[int, CSeriesModuleModel] = Field(
        default_factory=lambda: {
            1: CSeriesModuleModel.NI_9205,
            2: CSeriesModuleModel.NI_9213,
            3: CSeriesModuleModel.NI_9237,
            4: CSeriesModuleModel.NI_9216,
            5: CSeriesModuleModel.NI_9234,
        },
        description="Module installed in each slot (1-8)"
    )
    sample_rate_hz: float = Field(default=1000.0, gt=0.0, description="Acquisition rate in Hz")
    channels: list[NIDaqmxChannelConfig] = Field(default_factory=list, description="Configured input channels")
    buffer_capacity_samples: int = Field(default=50000, description="Host circular read buffer capacity")
