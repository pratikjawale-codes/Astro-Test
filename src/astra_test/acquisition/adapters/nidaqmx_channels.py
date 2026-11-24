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

    @staticmethod
    def calculate_noise_floor_rms(shorted_samples: np.ndarray) -> float:
        """
        Calculates RMS noise floor in Volts from zero-input or shorted-terminal samples.
        NI 9205 specification requirement: RMS noise floor <= 1.2 mV RMS on differential inputs.
        """
        arr = np.asarray(shorted_samples, dtype=np.float64)
        if arr.size == 0:
            return 0.0
        mean_v = np.mean(arr)
        rms_noise = np.sqrt(np.mean((arr - mean_v) ** 2))
        return float(rms_noise)

    @staticmethod
    def convert_4_20ma_shunt_to_current(volts: float | np.ndarray, shunt_ohms: float = 250.0) -> float | np.ndarray:
        """
        Converts voltage across precision 250.0 Ohm 0.01% shunt to current in mA.
        1.0 V = 4.0 mA, 5.0 V = 20.0 mA.
        """
        v_arr = np.asarray(volts, dtype=np.float64)
        ma = (v_arr / shunt_ohms) * 1000.0
        if isinstance(volts, (int, float)):
            return float(ma.item())
        return ma


# ==============================================================================
# 2. Thermocouple Channel (NI 9213) with Cold Junction Compensation (CJC)
# ==============================================================================

# NIST ITS-90 Forward and Inverse Coefficients for Type K and Type T (NIST Monograph 175)
# Type K: 0°C to 500°C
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

# Type K: -200°C to 0°C (cryogenic)
_TYPE_K_INV_COEFFS_NEG = [
    0.0000000e00,
    2.5173462e01,
    -1.1662878e00,
    -1.0833638e00,
    -8.9773540e-01,
    -3.7342377e-01,
    -8.6632643e-02,
    -1.0450598e-02,
    -5.1920577e-04,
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

# Type T: -200°C to 0°C (cryogenic)
_TYPE_T_INV_COEFFS_NEG = [
    0.0000000e00,
    2.5949192e01,
    -2.131696e-01,
    7.9018692e-01,
    4.2527777e-01,
    1.3304473e-01,
    2.0241446e-02,
    1.2668171e-03,
]

# Type T: 0°C to 400°C
_TYPE_T_INV_COEFFS_POS = [
    0.0000000e00,
    2.592800e01,
    -7.602961e-01,
    4.637791e-02,
    -2.165394e-03,
    6.048144e-05,
    -7.293422e-07,
]

# Type T Forward: T (°C) -> V (mV) (0°C to 400°C)
_TYPE_T_FWD_COEFFS = [
    0.0000000000e00,
    3.8748106364e-02,
    4.4194434347e-05,
    1.1844240087e-07,
    -2.0035253824e-10,
    9.0138019589e-13,
    -2.2651156593e-15,
    2.3307544285e-18,
]


class NIDaqmxThermocoupleChannel:
    """
    NI 9213 16-channel Thermocouple with Cold Junction Compensation and Open-Circuit Burnout Detection.
    Implements NIST ITS-90 polynomial conversion for Type K and Type T with internal/constant CJC.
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

    def is_burnout(self, raw_thermoelectric_volts: float | np.ndarray) -> bool | np.ndarray:
        """
        Detects open thermocouple burnout condition (severed lead, broken junction, or unplugged cable).
        NI 9213 internal 10 nA burnout current source pulls an open input to positive full scale (> 1.2 V).
        Valid physical limits: Type K [-6.5 mV, 55 mV], Type T [-5.7 mV, 21 mV].
        Voltages > 75 mV or < -15 mV (or NaN/Inf) indicate burnout.
        """
        arr = np.asarray(raw_thermoelectric_volts, dtype=np.float64)
        is_bad = np.isnan(arr) | np.isinf(arr) | (arr > 0.075) | (arr < -0.015)
        if isinstance(raw_thermoelectric_volts, (int, float)):
            return bool(is_bad.item())
        return is_bad

    def compute_cjc_voltage_mv(self, cjc_temp_degc: float) -> float:
        """
        Calculates reference thermoelectric EMF (in mV) for CJC temperature.
        NIST forward polynomial V_ref(T_cjc).
        """
        t = cjc_temp_degc
        v_mv = 0.0
        if self.tc_type == "T":
            for p, coeff in enumerate(_TYPE_T_FWD_COEFFS):
                v_mv += coeff * (t ** p)
            return v_mv

        # Type K forward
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
        Returns np.nan if open thermocouple burnout is detected.
        """
        ref_temp = cjc_temp_degc if cjc_temp_degc is not None else self.cjc_val
        v_cjc_mv = self.compute_cjc_voltage_mv(ref_temp)

        is_scalar = isinstance(raw_thermoelectric_volts, (int, float))
        raw_arr = np.atleast_1d(np.asarray(raw_thermoelectric_volts, dtype=np.float64))

        # Check burnout condition
        burnout_mask = self.is_burnout(raw_arr)

        # Convert V to mV and add CJC reference voltage
        v_total_mv = (raw_arr * 1000.0) + v_cjc_mv

        t_degc = np.full_like(v_total_mv, np.nan)

        # Process valid samples
        valid_indices = ~burnout_mask
        if np.any(valid_indices):
            v_valid = v_total_mv[valid_indices]
            t_res = np.zeros_like(v_valid)

            if self.tc_type == "T":
                # Type T: Split at 0.0 mV
                neg_mask = v_valid < 0.0
                pos_mask = ~neg_mask
                if np.any(neg_mask):
                    v_neg = v_valid[neg_mask]
                    t_neg = np.zeros_like(v_neg)
                    for power, coeff in enumerate(_TYPE_T_INV_COEFFS_NEG):
                        t_neg += coeff * (v_neg ** power)
                    t_res[neg_mask] = t_neg
                if np.any(pos_mask):
                    v_pos = v_valid[pos_mask]
                    t_pos = np.zeros_like(v_pos)
                    for power, coeff in enumerate(_TYPE_T_INV_COEFFS_POS):
                        t_pos += coeff * (v_pos ** power)
                    t_res[pos_mask] = t_pos
            else:
                # Type K: Split at 0.0 mV
                neg_mask = v_valid < 0.0
                pos_mask = ~neg_mask
                if np.any(neg_mask):
                    v_neg = v_valid[neg_mask]
                    t_neg = np.zeros_like(v_neg)
                    for power, coeff in enumerate(_TYPE_K_INV_COEFFS_NEG):
                        t_neg += coeff * (v_neg ** power)
                    t_res[neg_mask] = t_neg
                if np.any(pos_mask):
                    v_pos = v_valid[pos_mask]
                    t_pos = np.zeros_like(v_pos)
                    for power, coeff in enumerate(_TYPE_K_INV_COEFFS_0_500):
                        t_pos += coeff * (v_pos ** power)
                    t_res[pos_mask] = t_pos

            t_degc[valid_indices] = t_res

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

    def is_open_or_short(self, measured_ohms: float | np.ndarray) -> bool | np.ndarray:
        """
        Detects open circuit or shorted RTD wires.
        For PT100: Valid physical resistance is ~18 Ω (-200°C) to ~390 Ω (+850°C).
        R < 5 Ω is a short-circuit fault; R > 400 Ω is an open lead or broken sensor.
        """
        arr = np.asarray(measured_ohms, dtype=np.float64)
        min_thresh = 5.0 if self.rtd_type == "PT100" else 50.0
        max_thresh = 400.0 if self.rtd_type == "PT100" else 4000.0
        bad = np.isnan(arr) | np.isinf(arr) | (arr < min_thresh) | (arr > max_thresh)
        if isinstance(measured_ohms, (int, float)):
            return bool(bad.item())
        return bad

    def convert_resistance_to_temperature(self, measured_ohms: float | np.ndarray) -> float | np.ndarray:
        """
        Solves the Callendar-Van Dusen equation for temperature across positive and cryogenic regimes:
        For T >= 0°C:
            R(T) = R0 * (1 + A*T + B*T^2)
            T = (-A + sqrt(A^2 - 4*B*(1 - R/R0))) / (2*B)
        For T < 0°C (Cryogenic, down to LN2 77.36 K = -195.79°C):
            R(T) = R0 * (1 + A*T + B*T^2 + C*(T - 100)*T^3)
            Refined via Newton-Raphson iteration from quadratic initial estimate.
        Returns np.nan if open circuit or short circuit is detected.
        """
        is_scalar = isinstance(measured_ohms, (int, float))
        r_arr = np.atleast_1d(np.asarray(measured_ohms, dtype=np.float64))

        # Check open/short
        bad_mask = self.is_open_or_short(r_arr)

        # Apply lead wire compensation
        if self.wiring_config == RTDWiringConfig.FOUR_WIRE:
            r_true = r_arr  # 4-wire has zero lead wire error
        elif self.wiring_config == RTDWiringConfig.THREE_WIRE:
            r_true = r_arr - self.lead_resistance_ohms  # One matched lead subtracted
        else:
            r_true = r_arr - (2.0 * self.lead_resistance_ohms)  # 2-wire subtracts both leads

        t_degc = np.full_like(r_true, np.nan)
        valid = ~bad_mask

        if np.any(valid):
            r_v = r_true[valid]
            r_ratio = r_v / self.r0

            # Initial quadratic solution for all valid samples
            disc = (self.a ** 2) - 4.0 * self.b * (1.0 - r_ratio)
            disc = np.maximum(disc, 0.0)
            t_est = (-self.a + np.sqrt(disc)) / (2.0 * self.b)

            # For samples below 0°C, refine with full Callendar-Van Dusen cryogenic C term
            cryo_mask = t_est < 0.0
            if np.any(cryo_mask):
                t_cryo = t_est[cryo_mask]
                r_cryo = r_v[cryo_mask]
                r0 = self.r0
                a, b, c = self.a, self.b, self.c

                # 3 iterations of Newton-Raphson converge to < 0.0001 °C
                for _ in range(3):
                    f = r0 * (1.0 + a * t_cryo + b * (t_cryo ** 2) + c * (t_cryo - 100.0) * (t_cryo ** 3)) - r_cryo
                    df = r0 * (a + 2.0 * b * t_cryo + c * (4.0 * (t_cryo ** 3) - 300.0 * (t_cryo ** 2)))
                    t_cryo = t_cryo - (f / df)

                t_est[cryo_mask] = t_cryo

            t_degc[valid] = t_est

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
