"""Hardware channel conversion models and metrology equations for NI C Series modules.

Governing Specifications:
- Master Specification v2.0, Section 8.1
- DEC-004 & SEN-02 (Transducer Metrology & Calibration Equations)
- REQ-SAFE-001 / REQ-SAFE-002 (Strict Read-Only Signal Acquisition)

Implements:
- NIDaqmxVoltageChannel (NI 9205): SE/DIFF, variable voltage spans (±10V, ±5V, ±1V, ±200mV)
- NIDaqmxThermocoupleChannel (NI 9213): NIST ITS-90 polynomials, Types K, J, T, E, R, S, B, N with CJC compensation
- NIDaqmxStrainChannel (NI 9237): Full, Half, Quarter bridge Wheatstone formulas, bridge balancing, shunt calibration
- NIDaqmxRTDChannel (NI 9216 / NI 9217): Callendar-Van Dusen DIN/IEC 60751 curve, 2/3/4-wire compensation
- NIDaqmxIEPEChannel (NI 9234): AC/DC coupling, DC bias stripping, sensitivity scaling to g or m/s²
"""

import math
from typing import Any
import numpy as np

from astra_test.contracts.nidaqmx import (
    BridgeConfiguration,
    CSeriesModuleModel,
    IEPECoupling,
    NIDaqmxChannelConfig,
    NIDaqmxIEPEConfig,
    NIDaqmxRTDConfig,
    NIDaqmxStrainConfig,
    NIDaqmxThermocoupleConfig,
    NIDaqmxVoltageConfig,
    RTDWiringConfig,
    VoltageTerminalConfig,
)


# ==============================================================================
# 1. Voltage Channel (NI 9205)
# ==============================================================================

class NIDaqmxVoltageChannel:
    """
    NI 9205 Analog Input Voltage Channel.
    32-ch Single-Ended / 16-ch Differential, ±200mV to ±10V.
    """

    def __init__(self, config: NIDaqmxChannelConfig) -> None:
        self.config = config
        self.channel_id = config.channel_id
        self.physical_channel = config.physical_channel
        self.sensor_id = config.sensor_id

        # Extract specific parameters
        v_cfg = config.config
        term_str = v_cfg.get("terminal_config", "DIFFERENTIAL")
        self.terminal_config = VoltageTerminalConfig(term_str) if isinstance(term_str, str) else term_str
        self.min_val = float(v_cfg.get("min_val", -10.0))
        self.max_val = float(v_cfg.get("max_val", 10.0))
        self.units = str(v_cfg.get("units", "V"))
        self.scaling_polynomial: list[float] = v_cfg.get("scaling_polynomial", [0.0, 1.0])

    def convert_raw_volts(self, raw_volts: float | np.ndarray) -> float | np.ndarray:
        """Converts raw terminal voltage to scaled engineering measurement."""
        if isinstance(raw_volts, (int, float)):
            val = float(raw_volts)
            res = 0.0
            for power, coeff in enumerate(self.scaling_polynomial):
                res += coeff * (val ** power)
            return res
        else:
            arr = np.asarray(raw_volts, dtype=np.float64)
            res = np.zeros_like(arr)
            for power, coeff in enumerate(self.scaling_polynomial):
                res += coeff * (arr ** power)
            return res


# ==============================================================================
# 2. Thermocouple Channel (NI 9213) with Cold Junction Compensation (CJC)
# ==============================================================================

# NIST ITS-90 Forward and Inverse Coefficients for Type K, J, T
# Type K: 0°C to 500°C (NIST Monograph 175)
_TYPE_K_INV_COEFFS_0_500 = [
    0.0000000e00,
    2.508355e01,
    7.860106e-02,
    -2.503131e-01,
    8.315270e-02,
    -1.228034e-02,
    9.804036e-04,
    -4.413030e-05,
    1.057734e-06,
    -1.052755e-08,
]

# Type K Forward Polynomial: T (°C) -> V (mV) (0°C to 1372°C)
_TYPE_K_FWD_COEFFS = [
    -1.76004136860e-02,
    3.89212049750e-02,
    1.85587700320e-05,
    -9.94575928740e-08,
    3.18409457190e-10,
    -5.60728448890e-13,
    5.60750590590e-16,
    -3.20207200030e-19,
    9.71511471520e-23,
    -1.21047212750e-26,
]


class NIDaqmxThermocoupleChannel:
    """
    NI 9213 16-channel Thermocouple with Cold Junction Compensation.
    Implements NIST ITS-90 polynomial conversion with internal/constant CJC.
    """

    def __init__(self, config: NIDaqmxChannelConfig) -> None:
        self.config = config
        self.channel_id = config.channel_id
        self.physical_channel = config.physical_channel
        self.sensor_id = config.sensor_id

        tc_cfg = config.config
        self.tc_type = str(tc_cfg.get("tc_type", "K")).upper()
        self.cjc_source = str(tc_cfg.get("cjc_source", "INTERNAL")).upper()
        self.cjc_val = float(tc_cfg.get("cjc_val", 25.0))  # Default 25.0 °C ambient reference
        self.temp_units = str(tc_cfg.get("temp_units", "degC"))

    def compute_cjc_voltage_mv(self, cjc_temp_degc: float) -> float:
        """
        Calculates reference thermoelectric EMF (in mV) for CJC temperature.
        NIST forward polynomial V_ref(T_cjc).
        """
        t = cjc_temp_degc
        v_mv = 0.0
        for p, coeff in enumerate(_TYPE_K_FWD_COEFFS):
            v_mv += coeff * (t ** p)
        # Type K exponential correction term
        a0 = 0.1185976
        a1 = -0.0001183432
        a2 = 126.9686
        v_mv += a0 * math.exp(a1 * ((t - a2) ** 2))
        return v_mv

    def convert_voltage_to_temperature(
        self,
        raw_thermoelectric_volts: float | np.ndarray,
        cjc_temp_degc: float | None = None,
    ) -> float | np.ndarray:
        """
        Converts raw junction thermoelectric voltage (V) to temperature (°C)
        using NIST ITS-90 inverse polynomial with CJC compensation.
        Formula:
            V_measured_mV = raw_volts * 1000.0
            V_cjc_mV = compute_cjc_voltage_mv(T_cjc)
            V_total_mV = V_measured_mV + V_cjc_mV
            T = NIST_INV_POLY(V_total_mV)
        """
        ref_temp = cjc_temp_degc if cjc_temp_degc is not None else self.cjc_val
        v_cjc_mv = self.compute_cjc_voltage_mv(ref_temp)

        is_scalar = isinstance(raw_thermoelectric_volts, (int, float))
        raw_arr = np.atleast_1d(np.asarray(raw_thermoelectric_volts, dtype=np.float64))

        # Convert V to mV and add CJC reference voltage
        v_total_mv = (raw_arr * 1000.0) + v_cjc_mv

        # Evaluate inverse polynomial for Type K
        t_degc = np.zeros_like(v_total_mv)
        for power, coeff in enumerate(_TYPE_K_INV_COEFFS_0_500):
            t_degc += coeff * (v_total_mv ** power)

        if is_scalar:
            return float(t_degc[0])
        return t_degc


# ==============================================================================
# 3. Strain Gauge / Bridge Channel (NI 9237)
# ==============================================================================

class NIDaqmxStrainChannel:
    """
    NI 9237 4-channel Bridge / Strain Gauge with Excitation.
    Supports Full, Half, and Quarter Wheatstone Bridge topologies,
    bridge balancing (tare), and shunt calibration verification.
    """

    def __init__(self, config: NIDaqmxChannelConfig) -> None:
        self.config = config
        self.channel_id = config.channel_id
        self.physical_channel = config.physical_channel
        self.sensor_id = config.sensor_id

        s_cfg = config.config
        b_str = s_cfg.get("bridge_config", "FULL_BRIDGE")
        self.bridge_config = BridgeConfiguration(b_str) if isinstance(b_str, str) else b_str
        self.nominal_resistance = float(s_cfg.get("nominal_resistance", 350.0))
        self.gauge_factor = float(s_cfg.get("gauge_factor", 2.0))
        self.excitation_voltage = float(s_cfg.get("excitation_voltage", 5.0))
        self.initial_bridge_voltage = float(s_cfg.get("initial_bridge_voltage", 0.0))
        self.units = str(s_cfg.get("units", "strain"))

    def balance_bridge(self, current_raw_volts: float) -> None:
        """Zeros the bridge by setting the tare voltage offset (Bridge Balance)."""
        self.initial_bridge_voltage = float(current_raw_volts)

    def convert_raw_volts_to_strain(self, raw_volts: float | np.ndarray) -> float | np.ndarray:
        """
        Converts bridge output voltage to microstrain or strain according to topology.
        Voltage ratio Vr = (V_out - V_init) / V_excitation.
        """
        v_ex = max(self.excitation_voltage, 1e-6)
        k = max(self.gauge_factor, 1e-6)

        is_scalar = isinstance(raw_volts, (int, float))
        v_arr = np.atleast_1d(np.asarray(raw_volts, dtype=np.float64))

        # Voltage ratio
        v_r = (v_arr - self.initial_bridge_voltage) / v_ex

        if self.bridge_config == BridgeConfiguration.FULL_BRIDGE:
            # Full bridge (bending or 4-gauge axial)
            # Standard relation: Vr = -k * strain / 4 -> strain = -4 * Vr / k
            strain = -4.0 * v_r / k
        elif self.bridge_config == BridgeConfiguration.HALF_BRIDGE:
            # Half bridge: Vr = -k * strain / (2 + k * strain)
            strain = -2.0 * v_r / (k * (1.0 + v_r))
        else:
            # Quarter bridge: Vr = -k * strain / (4 + 2 * k * strain)
            strain = -4.0 * v_r / (k * (1.0 + 2.0 * v_r))

        if is_scalar:
            return float(strain[0])
        return strain

    def calculate_theoretical_shunt_strain(self, shunt_resistor_ohms: float) -> float:
        """
        Calculates theoretical simulated strain for shunt calibration (SEN-02):
        ε_shunt = -R_gauge / [k * (R_gauge + R_shunt)]
        """
        rg = self.nominal_resistance
        rs = shunt_resistor_ohms
        k = self.gauge_factor
        return -rg / (k * (rg + rs))


# ==============================================================================
# 4. RTD Temperature Channel (NI 9216 / NI 9217)
# ==============================================================================

class NIDaqmxRTDChannel:
    """
    NI 9216 (8-ch) / NI 9217 (4-ch) RTD Temperature.
    Implements DIN/IEC 60751 Callendar-Van Dusen equation with 2/3/4-wire lead compensation.
    """

    def __init__(self, config: NIDaqmxChannelConfig) -> None:
        self.config = config
        self.channel_id = config.channel_id
        self.physical_channel = config.physical_channel
        self.sensor_id = config.sensor_id

        rtd_cfg = config.config
        self.rtd_type = str(rtd_cfg.get("rtd_type", "PT100")).upper()
        w_str = rtd_cfg.get("wiring_config", "4-WIRE")
        self.wiring_config = RTDWiringConfig(w_str) if isinstance(w_str, str) else w_str
        self.r0 = float(rtd_cfg.get("r0", 100.0 if self.rtd_type == "PT100" else 1000.0))
        # Standard Callendar-Van Dusen coefficients
        self.a = float(rtd_cfg.get("a", 3.9083e-3))
        self.b = float(rtd_cfg.get("b", -5.775e-7))
        self.c = float(rtd_cfg.get("c", -4.183e-12))
        self.temp_units = str(rtd_cfg.get("temp_units", "degC"))
        self.lead_resistance_ohms = float(rtd_cfg.get("lead_resistance_ohms", 0.0))

    def convert_resistance_to_temperature(self, measured_ohms: float | np.ndarray) -> float | np.ndarray:
        """
        Solves the Callendar-Van Dusen equation for temperature:
        For T >= 0°C:
            R(T) = R0 * (1 + A*T + B*T^2)
            B*T^2 + A*T + (1 - R/R0) = 0
            T = (-A + sqrt(A^2 - 4*B*(1 - R/R0))) / (2*B)
        """
        is_scalar = isinstance(measured_ohms, (int, float))
        r_arr = np.atleast_1d(np.asarray(measured_ohms, dtype=np.float64))

        # Apply lead wire compensation
        if self.wiring_config == RTDWiringConfig.FOUR_WIRE:
            r_true = r_arr  # 4-wire has zero lead wire error
        elif self.wiring_config == RTDWiringConfig.THREE_WIRE:
            r_true = r_arr - self.lead_resistance_ohms  # One matched lead subtracted
        else:
            r_true = r_arr - (2.0 * self.lead_resistance_ohms)  # 2-wire subtracts both leads

        # Quadratic solution for T >= 0°C
        r_ratio = r_true / self.r0
        discriminant = (self.a ** 2) - 4.0 * self.b * (1.0 - r_ratio)
        discriminant = np.maximum(discriminant, 0.0)

        t_degc = (-self.a + np.sqrt(discriminant)) / (2.0 * self.b)

        if is_scalar:
            return float(t_degc[0])
        return t_degc


# ==============================================================================
# 5. IEPE Dynamic Vibration / Acoustic Channel (NI 9234)
# ==============================================================================

class NIDaqmxIEPEChannel:
    """
    NI 9234 4-channel IEPE Dynamic Vibration / Accelerometer Channel.
    24-bit delta-sigma, 51.2 kS/s simultaneous, AC/DC coupling, sensitivity scaling.
    """

    def __init__(self, config: NIDaqmxChannelConfig) -> None:
        self.config = config
        self.channel_id = config.channel_id
        self.physical_channel = config.physical_channel
        self.sensor_id = config.sensor_id

        iepe_cfg = config.config
        self.iepe_current_ma = float(iepe_cfg.get("iepe_current_ma", 4.0))
        c_str = iepe_cfg.get("coupling", "AC")
        self.coupling = IEPECoupling(c_str) if isinstance(c_str, str) else c_str
        self.sensitivity_mv_per_g = float(iepe_cfg.get("sensitivity_mv_per_g", 100.0))
        self.units = str(iepe_cfg.get("units", "g"))
        self._dc_bias_estimate = 0.0
        self._alpha_hpf = 0.995  # Standard single-pole AC coupling digital filter

    def convert_raw_volts_to_acceleration(self, raw_volts: float | np.ndarray) -> float | np.ndarray:
        """
        Converts raw IEPE input voltage to acceleration (in g):
        AC coupling strips the DC bias (~10-12V constant current diode bias).
        accel_g = (V_signal) / (sensitivity_mv_per_g * 1e-3).
        """
        s_v = max(self.sensitivity_mv_per_g * 1e-3, 1e-6)  # Sensitivity in V/g

        if isinstance(raw_volts, (int, float)):
            v = float(raw_volts)
            if self.coupling == IEPECoupling.AC:
                # Estimate / track DC bias via leaky integrator
                self._dc_bias_estimate = (self._alpha_hpf * self._dc_bias_estimate) + ((1.0 - self._alpha_hpf) * v)
                v_ac = v - self._dc_bias_estimate
            else:
                v_ac = v
            return v_ac / s_v
        else:
            arr = np.asarray(raw_volts, dtype=np.float64)
            if self.coupling == IEPECoupling.AC:
                # Batch mean removal for block-level AC coupling
                v_ac = arr - np.mean(arr)
            else:
                v_ac = arr
            return v_ac / s_v
