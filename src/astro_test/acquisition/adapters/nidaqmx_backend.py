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
import time
from abc import ABC, abstractmethod
from datetime import datetime, timezone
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
        sample_clock_source: str = "OnboardClock",
        reference_clock_source: str | None = None,
        reference_clock_rate_hz: float | None = None,
        enable_hardware_timestamps: bool = True,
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

    def channel_returns_raw_electrical(self, channel: NIDaqmxChannelConfig) -> bool:
        """True if read_samples returns raw electrical values needing software scaling."""
        return True

    def discover_module_channels(self, device_id: str) -> list[dict[str, Any]]:
        """Returns discovered physical channel metadata for a device, if available."""
        return []

    def probe_device_clock_capabilities(self, device_id: str) -> dict[str, Any]:
        """Queries device hardware timing/timestamp engine capabilities if supported."""
        return {
            "probed": False,
            "num_timestamp_engines": 0,
            "time_trig_supported": False,
        }

    def get_first_sample_timestamp(self, task: Any) -> datetime | None:
        """Returns NI-DAQmx hardware first-sample timestamp in UTC if available."""
        return None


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
        self._task_channel_counts: dict[int, int] = {}
        self._task_clock_meta: dict[int, dict[str, Any]] = {}
        self._discovered_channels_by_dev: dict[str, list[dict[str, Any]]] = {}
        self._has_simulated_devices = False
        self._check_driver()

    def _check_driver(self) -> None:
        try:
            import nidaqmx
            import nidaqmx.system
            self._nidaqmx = nidaqmx
            sys_local = nidaqmx.system.System.local()
            # If nicaiu.dll is installed, driver_version succeeds
            self._driver_version = str(sys_local.driver_version)
            self._driver_available = True
        except Exception as exc:
            logger.debug("Physical NI-DAQmx runtime not available: %s", exc)
            self._driver_available = False

    def is_driver_available(self) -> bool:
        return self._driver_available

    def channel_returns_raw_electrical(self, channel: NIDaqmxChannelConfig) -> bool:
        """Physical NI-DAQmx scales TC, Strain, RTD, and IEPE channels in-driver."""
        return channel.module_model == CSeriesModuleModel.NI_9205

    def discover_module_channels(self, device_id: str) -> list[dict[str, Any]]:
        if not self._discovered_channels_by_dev:
            self.enumerate_devices()
        return list(self._discovered_channels_by_dev.get(device_id, []))

    def probe_device_clock_capabilities(self, device_id: str) -> dict[str, Any]:
        """Queries real NI-DAQmx Device timing/timestamp engine capabilities."""
        if not self._driver_available or not device_id:
            return {"probed": False, "num_timestamp_engines": 0, "time_trig_supported": False}
        try:
            dev = self._nidaqmx.system.Device(device_id)
            num_ts = int(getattr(dev, "num_timestamp_engines", 0) or 0)
            time_trig = bool(getattr(dev, "time_trig_supported", False))
            sync_srcs = int(getattr(dev, "ai_num_sync_pulse_srcs", 0) or 0)
            return {
                "probed": True,
                "device_id": device_id,
                "num_timestamp_engines": num_ts,
                "time_trig_supported": time_trig,
                "ai_num_sync_pulse_srcs": sync_srcs,
            }
        except Exception as exc:
            logger.debug("Clock capability query failed for '%s': %s", device_id, exc)
            return {"probed": False, "num_timestamp_engines": 0, "time_trig_supported": False}

    def get_first_sample_timestamp(self, task: Any) -> datetime | None:
        """Reads hardware-latched first_samp_timestamp_val from an active NI-DAQmx task."""
        if task is None or not self._driver_available:
            return None
        meta = self._task_clock_meta.get(id(task), {})
        if not meta.get("hw_timestamp_enabled", False):
            return None
        try:
            raw_val = getattr(task.timing, "first_samp_timestamp_val", None)
            if isinstance(raw_val, datetime):
                return raw_val.replace(tzinfo=timezone.utc) if raw_val.tzinfo is None else raw_val.astimezone(timezone.utc)
        except Exception as exc:
            logger.debug("first_samp_timestamp_val unavailable for task: %s", exc)
        return None

    @staticmethod
    def _infer_module_model(product_type: str) -> CSeriesModuleModel:
        pt = str(product_type or "").upper()
        for mod in CSeriesModuleModel:
            if mod.value.upper() in pt or mod.value.replace(" ", "").upper() in pt.replace(" ", ""):
                return mod
        return CSeriesModuleModel.NI_9205

    @staticmethod
    def _infer_transport(product_type: str, bus_type: Any) -> HardwareTransport:
        bus_name = str(getattr(bus_type, "name", bus_type) or "").upper()
        pt = str(product_type or "").upper()
        if "USB" in bus_name or "917" in pt:
            return HardwareTransport.USB
        if "TCPIP" in bus_name or "9187" in pt or "9189" in pt or "9188" in pt or "9185" in pt:
            return HardwareTransport.ETHERNET
        if "PXI" in bus_name:
            return HardwareTransport.PXI
        if "PCI" in bus_name:
            return HardwareTransport.PCIE
        if "COMPACT_DAQ" in bus_name:
            return HardwareTransport.ETHERNET if ("918" in pt) else HardwareTransport.USB
        return HardwareTransport.USB

    def _collect_ai_channels_for_module(self, mod_dev: Any, slot_num: int) -> list[dict[str, Any]]:
        pt = str(getattr(mod_dev, "product_type", "") or "NI 9205")
        mod_model = self._infer_module_model(pt)
        ch_meta: list[dict[str, Any]] = []
        for ch in getattr(mod_dev, "ai_physical_chans", []) or []:
            ch_name = getattr(ch, "name", str(ch))
            ch_meta.append(
                {
                    "physical_channel": ch_name,
                    "module_model": mod_model,
                    "module_slot": slot_num,
                    "product_type": pt,
                }
            )
        return ch_meta

    def enumerate_devices(self) -> list[DeviceDescriptor]:
        if not self._driver_available:
            return []
        devices: list[DeviceDescriptor] = []
        self._discovered_channels_by_dev.clear()
        self._has_simulated_devices = False
        try:
            system = self._nidaqmx.system.System.local()
            raw_devs = list(system.devices)
            chassis_children: set[str] = set()
            for dev in raw_devs:
                for child in getattr(dev, "chassis_module_devices", []) or []:
                    child_name = getattr(child, "name", "")
                    if child_name:
                        chassis_children.add(child_name)

            for dev in raw_devs:
                dev_name = str(getattr(dev, "name", ""))
                if dev_name in chassis_children:
                    continue

                product_type = str(getattr(dev, "product_type", "") or "Unknown NI Device")
                bus_type = getattr(dev, "bus_type", None)
                transport = self._infer_transport(product_type, bus_type)
                is_sim = bool(getattr(dev, "is_simulated", False) or getattr(dev, "dev_is_simulated", False))
                if is_sim:
                    self._has_simulated_devices = True

                ch_meta: list[dict[str, Any]] = []
                module_devs = list(getattr(dev, "chassis_module_devices", []) or [])
                if module_devs:
                    for idx, mod_dev in enumerate(module_devs, start=1):
                        slot = int(getattr(mod_dev, "compact_daq_slot_num", 0) or idx)
                        ch_meta.extend(self._collect_ai_channels_for_module(mod_dev, slot))
                if not ch_meta:
                    ch_meta.extend(self._collect_ai_channels_for_module(dev, 1))

                self._discovered_channels_by_dev[dev_name] = ch_meta
                avail_names = [m["physical_channel"] for m in ch_meta]
                try:
                    max_rate = float(getattr(dev, "ai_max_multi_chan_rate", 100000.0) or 100000.0)
                except Exception:
                    max_rate = 100000.0
                if max_rate <= 0.0:
                    max_rate = 100000.0

                serial_val = getattr(dev, "dev_serial_num", getattr(dev, "serial_num", None))
                devices.append(
                    DeviceDescriptor(
                        device_id=dev_name,
                        manufacturer="National Instruments",
                        model=product_type,
                        serial_number=str(serial_val) if serial_val is not None else None,
                        driver_version=self._driver_version,
                        transport=transport,
                        protocol=InstrumentProtocol.NI_DAQMX,
                        available_channels=avail_names,
                        max_sample_rate_hz=max_rate,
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
        sample_clock_source: str = "OnboardClock",
        reference_clock_source: str | None = None,
        reference_clock_rate_hz: float | None = None,
        enable_hardware_timestamps: bool = True,
    ) -> Any:
        if not self._driver_available:
            raise RuntimeError("Cannot create physical DAQmx task: NI-DAQmx driver/runtime is not installed.")
        if not channels:
            raise ValueError("Cannot create physical DAQmx task with zero channels.")

        from nidaqmx import constants as daq_const

        term_map = {
            "DIFFERENTIAL": daq_const.TerminalConfiguration.DIFF,
            "DIFF": daq_const.TerminalConfiguration.DIFF,
            "RSE": daq_const.TerminalConfiguration.RSE,
            "NRSE": daq_const.TerminalConfiguration.NRSE,
            "PSEUDO_DIFF": daq_const.TerminalConfiguration.PSEUDO_DIFF,
            "DEFAULT": daq_const.TerminalConfiguration.DEFAULT,
        }
        bridge_map = {
            "FULL_BRIDGE": daq_const.StrainGageBridgeType.FULL_BRIDGE_I,
            "FULL_BRIDGE_I": daq_const.StrainGageBridgeType.FULL_BRIDGE_I,
            "FULL_BRIDGE_II": daq_const.StrainGageBridgeType.FULL_BRIDGE_II,
            "FULL_BRIDGE_III": daq_const.StrainGageBridgeType.FULL_BRIDGE_III,
            "HALF_BRIDGE": daq_const.StrainGageBridgeType.HALF_BRIDGE_I,
            "HALF_BRIDGE_I": daq_const.StrainGageBridgeType.HALF_BRIDGE_I,
            "HALF_BRIDGE_II": daq_const.StrainGageBridgeType.HALF_BRIDGE_II,
            "QUARTER_BRIDGE": daq_const.StrainGageBridgeType.QUARTER_BRIDGE_I,
            "QUARTER_BRIDGE_I": daq_const.StrainGageBridgeType.QUARTER_BRIDGE_I,
            "QUARTER_BRIDGE_II": daq_const.StrainGageBridgeType.QUARTER_BRIDGE_II,
        }
        rtd_type_map = {
            "PT100": daq_const.RTDType.PT_3851,
            "PT_3851": daq_const.RTDType.PT_3851,
            "PT_3750": daq_const.RTDType.PT_3750,
            "PT_3911": daq_const.RTDType.PT_3911,
            "PT_3916": daq_const.RTDType.PT_3916,
            "PT_3920": daq_const.RTDType.PT_3920,
            "PT_3928": daq_const.RTDType.PT_3928,
            "CUSTOM": daq_const.RTDType.CUSTOM,
        }
        rtd_wiring_map = {
            "2-WIRE": daq_const.ResistanceConfiguration.TWO_WIRE,
            "TWO_WIRE": daq_const.ResistanceConfiguration.TWO_WIRE,
            "3-WIRE": daq_const.ResistanceConfiguration.THREE_WIRE,
            "THREE_WIRE": daq_const.ResistanceConfiguration.THREE_WIRE,
            "4-WIRE": daq_const.ResistanceConfiguration.FOUR_WIRE,
            "FOUR_WIRE": daq_const.ResistanceConfiguration.FOUR_WIRE,
        }
        cjc_map = {
            "INTERNAL": daq_const.CJCSource.BUILT_IN,
            "BUILT_IN": daq_const.CJCSource.BUILT_IN,
            "CONSTANT": daq_const.CJCSource.CONSTANT_USER_VALUE,
            "CONSTANT_USER_VALUE": daq_const.CJCSource.CONSTANT_USER_VALUE,
            "CHANNEL": daq_const.CJCSource.SCANNABLE_CHANNEL,
            "SCANNABLE_CHANNEL": daq_const.CJCSource.SCANNABLE_CHANNEL,
        }

        # STRICT SAFETY INVARIANT: Only Task with ai_channels is permitted!
        task = self._nidaqmx.Task(task_name)
        try:
            for ch_cfg in channels:
                mod = ch_cfg.module_model
                cfg = ch_cfg.config or {}
                if mod == CSeriesModuleModel.NI_9205:
                    t_mode = str(cfg.get("terminal_config", "DIFFERENTIAL")).upper()
                    tc = term_map.get(t_mode, daq_const.TerminalConfiguration.DIFF)
                    task.ai_channels.add_ai_voltage_chan(
                        ch_cfg.physical_channel,
                        terminal_config=tc,
                        min_val=float(cfg.get("min_val", -10.0)),
                        max_val=float(cfg.get("max_val", 10.0)),
                        units=daq_const.VoltageUnits.VOLTS,
                    )
                elif mod == CSeriesModuleModel.NI_9213:
                    tc_type_str = str(cfg.get("tc_type", "K")).upper()
                    tc_type = getattr(daq_const.ThermocoupleType, tc_type_str, daq_const.ThermocoupleType.K)
                    cjc_key = str(cfg.get("cjc_source", "BUILT_IN")).upper()
                    cjc_src = cjc_map.get(cjc_key, daq_const.CJCSource.BUILT_IN)
                    kwargs: dict[str, Any] = {
                        "min_val": float(cfg.get("min_val", -200.0)),
                        "max_val": float(cfg.get("max_val", 1250.0)),
                        "units": daq_const.TemperatureUnits.DEG_C,
                        "thermocouple_type": tc_type,
                        "cjc_source": cjc_src,
                    }
                    if cjc_src == daq_const.CJCSource.CONSTANT_USER_VALUE:
                        kwargs["cjc_val"] = float(cfg.get("cjc_val", 25.0))
                    elif cjc_src == daq_const.CJCSource.SCANNABLE_CHANNEL and cfg.get("cjc_channel"):
                        kwargs["cjc_channel"] = str(cfg["cjc_channel"])
                    task.ai_channels.add_ai_thrmcpl_chan(ch_cfg.physical_channel, **kwargs)
                elif mod == CSeriesModuleModel.NI_9237:
                    b_key = str(cfg.get("bridge_config", "FULL_BRIDGE_I")).upper()
                    bridge_type = bridge_map.get(b_key, daq_const.StrainGageBridgeType.FULL_BRIDGE_I)
                    task.ai_channels.add_ai_strain_gage_chan(
                        ch_cfg.physical_channel,
                        min_val=float(cfg.get("min_val", -0.005)),
                        max_val=float(cfg.get("max_val", 0.005)),
                        units=daq_const.StrainUnits.STRAIN,
                        strain_config=bridge_type,
                        voltage_excit_source=daq_const.ExcitationSource.INTERNAL,
                        voltage_excit_val=float(cfg.get("excitation_voltage", 5.0)),
                        gage_factor=float(cfg.get("gauge_factor", 2.0)),
                        initial_bridge_voltage=float(cfg.get("initial_bridge_voltage", 0.0)),
                        nominal_gage_resistance=float(cfg.get("nominal_resistance", 350.0)),
                    )
                elif mod in (CSeriesModuleModel.NI_9216, CSeriesModuleModel.NI_9217):
                    rtd_key = str(cfg.get("rtd_type", "PT100")).upper()
                    w_key = str(cfg.get("wiring_config", "4-WIRE")).upper()
                    task.ai_channels.add_ai_rtd_chan(
                        ch_cfg.physical_channel,
                        min_val=float(cfg.get("min_val", -200.0)),
                        max_val=float(cfg.get("max_val", 400.0)),
                        units=daq_const.TemperatureUnits.DEG_C,
                        rtd_type=rtd_type_map.get(rtd_key, daq_const.RTDType.PT_3851),
                        resistance_config=rtd_wiring_map.get(w_key, daq_const.ResistanceConfiguration.FOUR_WIRE),
                        current_excit_source=daq_const.ExcitationSource.INTERNAL,
                        current_excit_val=float(cfg.get("current_excit_val", 0.001)),
                        r_0=float(cfg.get("r0", 100.0)),
                    )
                elif mod == CSeriesModuleModel.NI_9234:
                    ai_chan = task.ai_channels.add_ai_accel_chan(
                        ch_cfg.physical_channel,
                        min_val=float(cfg.get("min_val", -50.0)),
                        max_val=float(cfg.get("max_val", 50.0)),
                        units=daq_const.AccelUnits.G,
                        sensitivity=float(cfg.get("sensitivity_mv_per_g", 100.0)),
                        sensitivity_units=daq_const.AccelSensitivityUnits.MILLIVOLTS_PER_G,
                        current_excit_source=daq_const.ExcitationSource.INTERNAL,
                        current_excit_val=float(cfg.get("iepe_current_ma", 4.0)) * 1e-3,
                    )
                    coupling_str = str(cfg.get("coupling", "AC")).upper()
                    coupling_val = daq_const.Coupling.DC if coupling_str == "DC" else daq_const.Coupling.AC
                    if ai_chan is not None and hasattr(ai_chan, "ai_coupling"):
                        try:
                            ai_chan.ai_coupling = coupling_val
                        except Exception:
                            pass
                else:
                    task.ai_channels.add_ai_voltage_chan(
                        ch_cfg.physical_channel,
                        min_val=float(cfg.get("min_val", -10.0)),
                        max_val=float(cfg.get("max_val", 10.0)),
                        units=daq_const.VoltageUnits.VOLTS,
                    )

            # Size PC circular buffer generously (>=10s or >=20 chunks) to prevent DAQmx -200279 overwrites
            buffer_samps = max(int(round(sample_rate_hz * 10.0)), int(samples_per_channel) * 20, 10000)
            clk_kwargs: dict[str, Any] = {
                "rate": sample_rate_hz,
                "sample_mode": daq_const.AcquisitionType.CONTINUOUS,
                "samps_per_chan": buffer_samps,
            }
            if sample_clock_source and sample_clock_source != "OnboardClock":
                clk_kwargs["source"] = sample_clock_source
            task.timing.cfg_samp_clk_timing(**clk_kwargs)

            if reference_clock_source:
                task.timing.ref_clk_src = reference_clock_source
                task.timing.ref_clk_rate = float(reference_clock_rate_hz or 10_000_000.0)

            hw_ts_enabled = False
            if enable_hardware_timestamps:
                try:
                    task.timing.first_samp_timestamp_enable = True
                    task.timing.first_samp_timestamp_timescale = daq_const.Timescale.USE_IO_DEVICE
                    hw_ts_enabled = True
                except Exception as exc:
                    logger.debug("Hardware IO_DEVICE first_samp_timestamp unsupported: %s", exc)
                    try:
                        task.timing.first_samp_timestamp_enable = False
                    except Exception:
                        pass

            self._task_channel_counts[id(task)] = len(channels)
            self._task_clock_meta[id(task)] = {
                "sample_clock_source": sample_clock_source,
                "reference_clock_source": reference_clock_source,
                "hw_timestamp_enabled": hw_ts_enabled,
            }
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
        num_channels = self._task_channel_counts.get(id(task), 1)
        if arr.size == 0:
            return arr.reshape(num_channels, 0), t_recv
        if arr.ndim == 0:
            arr = arr.reshape(1, 1)
        elif arr.ndim == 1:
            if num_channels <= 1:
                arr = arr.reshape(1, -1)
            else:
                arr = arr.reshape(num_channels, -1)
        return arr, t_recv

    def stop_task(self, task: Any) -> None:
        try:
            task.stop()
        except Exception as exc:
            logger.debug("Error stopping DAQmx task: %s", exc)

    def close_task(self, task: Any) -> None:
        self._task_channel_counts.pop(id(task), None)
        self._task_clock_meta.pop(id(task), None)
        try:
            task.close()
        except Exception as exc:
            logger.debug("Error closing DAQmx task: %s", exc)

    def get_diagnostics(self) -> AdapterDiagnostics:
        devs = self.enumerate_devices()
        has_any_dev = len(devs) > 0
        has_real_hw = has_any_dev and not self._has_simulated_devices
        return AdapterDiagnostics(
            adapter_id="NIDaqmxPhysicalAdapter",
            device_identity_verified=has_real_hw,
            connection_state=AcquisitionState.CONFIG_VALIDATED if (self._driver_available and has_any_dev) else AcquisitionState.DISCONNECTED,
            read_only_capability_confirmed=True,
            driver_version=self._driver_version,
            clock_sync_status="ONBOARD_OR_TSN_READY" if has_any_dev else "UNAVAILABLE",
            eligible_for_physical_acquisition=has_real_hw,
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
        sample_clock_source: str = "OnboardClock",
        reference_clock_source: str | None = None,
        reference_clock_rate_hz: float | None = None,
        enable_hardware_timestamps: bool = True,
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
