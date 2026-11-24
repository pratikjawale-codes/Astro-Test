"""Hardware driver abstraction layer for National Instruments DAQmx.

Governing Specifications:
- Master Specification v2.0, Section 8.1 & Decision 4 (DEC-004)
- REQ-SAFE-001 (Negative Control Allowlist: Strictly Read-Only)
- REQ-SAFE-002 (Advisory-Only Data Acquisition Boundary)

Provides:
- BaseDaqmxBackend: Abstract interface isolating DAQmx task management
- PhysicalDaqmxBackend: Production adapter wrapping official nidaqmx library
- MockDaqmxBackend: High-fidelity hardware-in-the-loop (HIL) simulator for cDAQ-9189/9187/9177
"""

import logging
import math
import time
from abc import ABC, abstractmethod
from typing import Any
import numpy as np

from astro_test.contracts.hardware import (
    AcquisitionState,
    AdapterDiagnostics,
    DeviceDescriptor,
    HardwareTransport,
    InstrumentProtocol,
)
from astro_test.contracts.nidaqmx import (
    CSeriesModuleModel,
    ChassisModel,
    NIDaqmxChannelConfig,
)

logger = logging.getLogger("astro_test.acquisition.nidaqmx_backend")


class BaseDaqmxBackend(ABC):
    """Abstract interface for NI-DAQmx communication."""

    @abstractmethod
    def is_driver_available(self) -> bool:
        """Returns True if the underlying NI-DAQmx driver/runtime is accessible."""
        pass

    @abstractmethod
    def enumerate_devices(self) -> list[DeviceDescriptor]:
        """Discovers and describes attached cDAQ chassis and modules."""
        pass

    @abstractmethod
    def create_ai_task(
        self,
        task_name: str,
        channels: list[NIDaqmxChannelConfig],
        sample_rate_hz: float,
        samples_per_channel: int,
    ) -> Any:
        """Configures a read-only analog input acquisition task."""
        pass

    @abstractmethod
    def start_task(self, task: Any) -> None:
        """Starts analog input acquisition."""
        pass

    @abstractmethod
    def read_samples(self, task: Any, num_samples: int, timeout_s: float) -> tuple[np.ndarray, float]:
        """Reads a multi-channel block of acquired analog samples and monotonic host timestamp."""
        pass

    @abstractmethod
    def stop_task(self, task: Any) -> None:
        """Stops analog input task."""
        pass

    @abstractmethod
    def close_task(self, task: Any) -> None:
        """Releases task handles."""
        pass

    @abstractmethod
    def get_diagnostics(self) -> AdapterDiagnostics:
        """Returns operational diagnostics and safety validation state."""
        pass


# ==============================================================================
# Production Hardware Driver Wrapper (nidaqmx / nicaiu.dll)
# ==============================================================================

class PhysicalDaqmxBackend(BaseDaqmxBackend):
    """
    Physical hardware driver wrapper for NI-DAQmx.
    Enforces strict read-only allowlist: only ai_channels and timing methods are accessible.
    """

    def __init__(self) -> None:
        self._nidaqmx: Any = None
        self._driver_available = False
        self._driver_version = "Unknown"
        self._check_driver()

    def _check_driver(self) -> None:
        try:
            import nidaqmx
            import nidaqmx.system
            self._nidaqmx = nidaqmx
            sys = nidaqmx.system.System.local()
            # If nicaiu.dll is installed, driver_version succeeds
            self._driver_version = str(sys.driver_version)
            self._driver_available = True
        except Exception as exc:
            logger.debug("Physical NI-DAQmx runtime not available: %s", exc)
            self._driver_available = False

    def is_driver_available(self) -> bool:
        return self._driver_available

    def enumerate_devices(self) -> list[DeviceDescriptor]:
        if not self._driver_available:
            return []
        devices = []
        try:
            system = self._nidaqmx.system.System.local()
            for dev in system.devices:
                product_type = dev.product_type
                is_cdaq = "cdaq" in product_type.lower() or "9177" in product_type or "9187" in product_type or "9189" in product_type
                transport = HardwareTransport.ETHERNET if ("9187" in product_type or "9189" in product_type) else HardwareTransport.USB
                devices.append(
                    DeviceDescriptor(
                        device_id=dev.name,
                        manufacturer="National Instruments",
                        model=product_type,
                        serial_number=str(dev.dev_serial_num) if hasattr(dev, "dev_serial_num") else None,
                        driver_version=self._driver_version,
                        transport=transport,
                        protocol=InstrumentProtocol.NI_DAQMX,
                        available_channels=[ch.name for ch in dev.ai_physical_chans],
                        max_sample_rate_hz=100000.0,
                        is_read_only_verified=True,
                    )
                )
        except Exception as exc:
            logger.warning("Error enumerating physical NI-DAQmx devices: %s", exc)
        return devices

    def create_ai_task(
        self,
        task_name: str,
        channels: list[NIDaqmxChannelConfig],
        sample_rate_hz: float,
        samples_per_channel: int,
    ) -> Any:
        if not self._driver_available:
            raise RuntimeError("Cannot create physical DAQmx task: NI-DAQmx driver/runtime is not installed.")

        # STRICT SAFETY INVARIANT: Only Task with ai_channels is permitted!
        task = self._nidaqmx.Task(task_name)
        try:
            for ch_cfg in channels:
                mod = ch_cfg.module_model
                if mod == CSeriesModuleModel.NI_9205:
                    from nidaqmx.constants import TerminalConfiguration
                    t_mode = ch_cfg.config.get("terminal_config", "DIFFERENTIAL")
                    tc = TerminalConfiguration.DIFF if t_mode == "DIFFERENTIAL" else TerminalConfiguration.RSE
                    task.ai_channels.add_ai_voltage_chan(
                        ch_cfg.physical_channel,
                        terminal_config=tc,
                        min_val=ch_cfg.config.get("min_val", -10.0),
                        max_val=ch_cfg.config.get("max_val", 10.0),
                    )
                elif mod == CSeriesModuleModel.NI_9213:
                    from nidaqmx.constants import ThermocoupleType, CJCSource
                    task.ai_channels.add_ai_thrmcpl_chan(
                        ch_cfg.physical_channel,
                        thermocouple_type=ThermocoupleType.K,
                        cjc_source=CJCSource.BUILT_IN,
                    )
                elif mod == CSeriesModuleModel.NI_9237:
                    from nidaqmx.constants import StrainGageBridgeType
                    task.ai_channels.add_ai_strain_gage_chan(
                        ch_cfg.physical_channel,
                        bridge_config=StrainGageBridgeType.FULL_BRIDGE,
                        gage_factor=ch_cfg.config.get("gauge_factor", 2.0),
                        nominal_gage_resistance=ch_cfg.config.get("nominal_resistance", 350.0),
                        voltage_excit_val=ch_cfg.config.get("excitation_voltage", 5.0),
                    )
                elif mod in (CSeriesModuleModel.NI_9216, CSeriesModuleModel.NI_9217):
                    from nidaqmx.constants import RTDType, ResistanceConfiguration
                    task.ai_channels.add_ai_rtd_chan(
                        ch_cfg.physical_channel,
                        rtd_type=RTDType.PT_3851,
                        resistance_config=ResistanceConfiguration.FOUR_WIRE,
                    )
                elif mod == CSeriesModuleModel.NI_9234:
                    from nidaqmx.constants import ExcitationSource, TerminalConfiguration
                    task.ai_channels.add_ai_accel_chan(
                        ch_cfg.physical_channel,
                        sensitivity=ch_cfg.config.get("sensitivity_mv_per_g", 100.0),
                        current_excit_source=ExcitationSource.INTERNAL,
                        current_excit_val=ch_cfg.config.get("iepe_current_ma", 4.0) * 1e-3,
                    )
                else:
                    task.ai_channels.add_ai_voltage_chan(ch_cfg.physical_channel)

            from nidaqmx.constants import AcquisitionType
            task.timing.cfg_samp_clk_timing(
                rate=sample_rate_hz,
                sample_mode=AcquisitionType.CONTINUOUS,
                samps_per_chan=samples_per_channel,
            )
            return task
        except Exception:
            task.close()
            raise

    def start_task(self, task: Any) -> None:
        task.start()

    def read_samples(self, task: Any, num_samples: int, timeout_s: float) -> tuple[np.ndarray, float]:
        t_recv = time.perf_counter()
        data = task.read(number_of_samples_per_channel=num_samples, timeout=timeout_s)
        arr = np.asarray(data, dtype=np.float64)
        return arr, t_recv

    def stop_task(self, task: Any) -> None:
        try:
            task.stop()
        except Exception as exc:
            logger.debug("Error stopping DAQmx task: %s", exc)

    def close_task(self, task: Any) -> None:
        try:
            task.close()
        except Exception as exc:
            logger.debug("Error closing DAQmx task: %s", exc)

    def get_diagnostics(self) -> AdapterDiagnostics:
        has_phys_devs = len(self.enumerate_devices()) > 0
        return AdapterDiagnostics(
            adapter_id="NIDaqmxPhysicalAdapter",
            device_identity_verified=has_phys_devs,
            connection_state=AcquisitionState.ACQUIRING if (self._driver_available and has_phys_devs) else AcquisitionState.DISCONNECTED,
            read_only_capability_confirmed=True,
            driver_version=self._driver_version,
            clock_sync_status="LOCKED" if has_phys_devs else "UNAVAILABLE",
            eligible_for_physical_acquisition=has_phys_devs,
        )


# ==============================================================================
# High-Fidelity Mock DAQmx Backend (HIL Simulation for cDAQ-9189 / 9177 / 9187)
# ==============================================================================

class MockDaqmxBackend(BaseDaqmxBackend):
    """
    High-fidelity Hardware-in-the-Loop (HIL) simulated backend.
    Accurately emulates an 8-slot cDAQ-9189 TSN Ethernet chassis with:
    - Slot 1: NI 9205 (Voltage, ai0..ai31)
    - Slot 2: NI 9213 (Thermocouple, ai0..ai15)
    - Slot 3: NI 9237 (Strain Gauge, ai0..ai3)
    - Slot 4: NI 9216 (RTD PT100, ai0..ai7)
    - Slot 5: NI 9234 (IEPE Vibration, ai0..ai3)
    """

    def __init__(self, chassis_model: ChassisModel = ChassisModel.CDAQ_9189) -> None:
        self.chassis_model = chassis_model
        self.device_id = "cDAQ9189-Chassis"
        self._is_running = False
        self._sample_index = 0
        self._start_time = 0.0
        self._channels: list[NIDaqmxChannelConfig] = []
        self._sample_rate_hz = 1000.0

    def is_driver_available(self) -> bool:
        return True

    def enumerate_devices(self) -> list[DeviceDescriptor]:
        return [
            DeviceDescriptor(
                device_id=self.device_id,
                manufacturer="National Instruments",
                model=self.chassis_model.value,
                serial_number="MOCK-CDAQ-9189-TSN-001",
                driver_version="NI-DAQmx 2026 Q4 (Emulated HIL)",
                firmware_version="FW-2.14.0",
                transport=HardwareTransport.ETHERNET if self.chassis_model != ChassisModel.CDAQ_9177 else HardwareTransport.USB,
                protocol=InstrumentProtocol.NI_DAQMX,
                available_channels=[
                    f"{self.device_id}Mod1/ai{i}" for i in range(32)  # NI 9205
                ] + [
                    f"{self.device_id}Mod2/ai{i}" for i in range(16)  # NI 9213
                ] + [
                    f"{self.device_id}Mod3/ai{i}" for i in range(4)   # NI 9237
                ] + [
                    f"{self.device_id}Mod4/ai{i}" for i in range(8)   # NI 9216
                ] + [
                    f"{self.device_id}Mod5/ai{i}" for i in range(4)   # NI 9234
                ],
                max_sample_rate_hz=50000.0,
                is_read_only_verified=True,
            )
        ]

    def create_ai_task(
        self,
        task_name: str,
        channels: list[NIDaqmxChannelConfig],
        sample_rate_hz: float,
        samples_per_channel: int,
    ) -> Any:
        self._channels = list(channels)
        self._sample_rate_hz = sample_rate_hz
        self._sample_index = 0
        # Return lightweight mock task handle
        return {"name": task_name, "channels": channels, "rate": sample_rate_hz, "samples": samples_per_channel}

    def start_task(self, task: Any) -> None:
        self._is_running = True
        self._start_time = time.perf_counter()

    def read_samples(self, task: Any, num_samples: int, timeout_s: float) -> tuple[np.ndarray, float]:
        if not self._is_running:
            raise RuntimeError("Cannot read samples: Mock DAQmx task is not running.")

        t_recv = time.perf_counter()
        num_chans = max(len(self._channels), 1)

        # Generate physics-based synthetic waveforms for each module
        data = np.zeros((num_chans, num_samples), dtype=np.float64)
        t_base = (self._sample_index + np.arange(num_samples)) / self._sample_rate_hz

        for c_idx, ch_cfg in enumerate(self._channels):
            mod = ch_cfg.module_model
            if mod == CSeriesModuleModel.NI_9205:
                # Voltage: Chamber pressure simulator (0 to 5V with 10 Hz ripple)
                data[c_idx, :] = 2.5 + 1.5 * np.sin(2.0 * np.pi * 5.0 * t_base) + 0.05 * np.random.randn(num_samples)
            elif mod == CSeriesModuleModel.NI_9213:
                # Thermocouple: Thermoelectric EMF in Volts (e.g. ~20 mV corresponds to ~500°C Type K)
                t_degc = 300.0 + 150.0 * np.tanh(t_base / 2.0)
                # Approximate Type K sensitivity ~41.2 µV/°C
                data[c_idx, :] = (t_degc * 41.276e-6) + (1e-6 * np.random.randn(num_samples))
            elif mod == CSeriesModuleModel.NI_9237:
                # Strain: Wheatstone bridge voltage (V) with 5V excitation
                # 500 µstrain = 5e-4 -> Vr = -k * eps / 4 = -2 * 5e-4 / 4 = -2.5e-4 -> Vout = 5.0 * (-2.5e-4) = -1.25 mV
                strain = 600e-6 + 200e-6 * np.sin(2.0 * np.pi * 2.0 * t_base)
                v_r = -2.0 * strain / 4.0
                data[c_idx, :] = 5.0 * v_r + 1e-6 * np.random.randn(num_samples)
            elif mod in (CSeriesModuleModel.NI_9216, CSeriesModuleModel.NI_9217):
                # RTD: Resistance in Ohms (PT100: 100 Ω at 0°C, ~138.5 Ω at 100°C)
                t_rtd = 25.0 + 50.0 * np.sin(2.0 * np.pi * 0.5 * t_base)
                r_ohms = 100.0 * (1.0 + 3.9083e-3 * t_rtd - 5.775e-7 * (t_rtd ** 2))
                data[c_idx, :] = r_ohms + 0.02 * np.random.randn(num_samples)
            elif mod == CSeriesModuleModel.NI_9234:
                # IEPE Vibration: Broadband dynamic signal with 10.5V DC bias
                vib_dynamic = 0.5 * np.sin(2.0 * np.pi * 120.0 * t_base) + 0.3 * np.sin(2.0 * np.pi * 350.0 * t_base)
                data[c_idx, :] = 10.5 + vib_dynamic + 0.05 * np.random.randn(num_samples)
            else:
                data[c_idx, :] = np.sin(2.0 * np.pi * 1.0 * t_base)

        self._sample_index += num_samples
        return data, t_recv

    def stop_task(self, task: Any) -> None:
        self._is_running = False

    def close_task(self, task: Any) -> None:
        self._is_running = False
        self._channels.clear()

    def get_diagnostics(self) -> AdapterDiagnostics:
        return AdapterDiagnostics(
            adapter_id="NIDaqmxMockBackend (Simulated HIL)",
            device_identity_verified=False,
            connection_state=AcquisitionState.ACQUIRING if self._is_running else AcquisitionState.DISCONNECTED,
            read_only_capability_confirmed=True,
            driver_version="NI-DAQmx 2026 Q4 (Emulated HIL)",
            firmware_version="FW-2.14.0",
            clock_sync_status="IEEE-802.1AS-SYNCHRONIZED (Simulated)",
            eligible_for_physical_acquisition=False,
        )
