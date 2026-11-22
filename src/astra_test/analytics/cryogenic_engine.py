"""Cryogenic Metrology, Callendar-Van Dusen Engine, and Chilldown Detector (Gap 4).

Governing Specifications:
- IEC 60751: Industrial Platinum Resistance Thermometers (ITS-90)
- ASTM E1137: Standard Specification for Industrial Platinum Resistance Thermometers
- NASA SP-8000: Cryogenic Propellant Handling & Static Fire Testing
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Metrology & Advisory Invariant
"""

import math
from typing import Optional, Sequence
import numpy as np

from astra_test.contracts.cryogenic import (
    CallendarVanDusenConfig,
    ChilldownPhase,
    ChilldownStatus,
    CryoGateCheck,
    CryogenicFluid,
    RTDModelType,
    RTDTemperatureResult,
)


class CryogenicEngine:
    """
    Precision cryogenic temperature conversion and feedline chilldown analysis engine.
    Solves full 4th-order Callendar-Van Dusen equations for sub-zero temperatures (T < 0°C).
    """

    KELVIN_OFFSET: float = 273.15  # 0°C in Kelvin

    # Standard IEC 60751 Platinum RTD Coefficients (alpha = 0.003850)
    IEC_A: float = 3.9083e-3     # °C^-1
    IEC_B: float = -5.7750e-7    # °C^-2
    IEC_C: float = -4.1830e-12   # °C^-4 (Active strictly for T < 0°C)

    # Standard nominal fluid atmospheric boiling points [K]
    FLUID_BOILING_POINTS_K: dict[CryogenicFluid, float] = {
        CryogenicFluid.LOX: 90.19,     # Liquid Oxygen (-182.96°C)
        CryogenicFluid.LCH4: 111.66,   # Liquid Methane (-161.49°C)
        CryogenicFluid.LN2: 77.36,     # Liquid Nitrogen (-195.79°C)
        CryogenicFluid.LH2: 20.28,     # Liquid Hydrogen (-252.87°C)
    }

    @classmethod
    def get_default_config(cls, rtd_type: RTDModelType = RTDModelType.PT100) -> CallendarVanDusenConfig:
        """Returns standard IEC 60751 CVD configuration for PT100 or PT1000."""
        r0 = 1000.0 if rtd_type == RTDModelType.PT1000 else 100.0
        return CallendarVanDusenConfig(
            r0_ohms=r0,
            a_coef=cls.IEC_A,
            b_coef=cls.IEC_B,
            c_coef=cls.IEC_C,
        )

    # -------------------------------------------------------------------------
    # 1. Forward Callendar-Van Dusen: Temperature -> Resistance
    # -------------------------------------------------------------------------
    @classmethod
    def temperature_to_resistance(
        cls,
        temp_celsius: float,
        config: Optional[CallendarVanDusenConfig] = None,
        rtd_type: RTDModelType = RTDModelType.PT100,
    ) -> float:
        """
        Calculates theoretical resistance R(T) from temperature in Celsius.
        Applies full cryogenic C term for T < 0°C.
        """
        cfg = config or cls.get_default_config(rtd_type)
        t = float(temp_celsius)
        r0 = cfg.r0_ohms
        a = cfg.a_coef
        b = cfg.b_coef
        c = cfg.c_coef

        if t >= 0.0:
            return float(r0 * (1.0 + a * t + b * (t**2)))
        else:
            return float(r0 * (1.0 + a * t + b * (t**2) + c * (t - 100.0) * (t**3)))

    # -------------------------------------------------------------------------
    # 2. Inverse Callendar-Van Dusen: Resistance -> Temperature
    # -------------------------------------------------------------------------
    @classmethod
    def resistance_to_temperature(
        cls,
        resistance_ohms: float,
        config: Optional[CallendarVanDusenConfig] = None,
        rtd_type: RTDModelType = RTDModelType.PT100,
    ) -> RTDTemperatureResult:
        """
        Inverts measured resistance to temperature with full sub-zero Callendar-Van Dusen accuracy.
        For R >= R0 (T >= 0°C): Exact analytical quadratic inversion.
        For R < R0 (T < 0°C): Newton-Raphson iteration on 4th-degree CVD polynomial.
        """
        cfg = config or cls.get_default_config(rtd_type)
        r_meas = float(resistance_ohms)
        r0 = cfg.r0_ohms
        a = cfg.a_coef
        b = cfg.b_coef
        c = cfg.c_coef

        gates: list[CryoGateCheck] = []

        # Gate G-CRYO-01: Positive Finite Resistance
        r_ok = not math.isnan(r_meas) and not math.isinf(r_meas) and r_meas > 0.0
        gates.append(
            CryoGateCheck(
                gate_id="G-CRYO-01",
                gate_name="Resistance Positivity & Finiteness",
                passed=r_ok,
                detail=f"R={r_meas:.4f} Ohms" if r_ok else "Resistance is non-positive or non-finite.",
            )
        )

        if not r_ok:
            return RTDTemperatureResult(
                resistance_ohms=r_meas,
                temp_celsius=float("nan"),
                temp_kelvin=float("nan"),
                iterations_used=0,
                residual_ohms=float("nan"),
                gates=gates,
                all_gates_passed=False,
            )

        # Region A: T >= 0°C (R >= R0) -> Exact quadratic formula
        if r_meas >= r0:
            discriminant = a**2 - 4.0 * b * (1.0 - (r_meas / r0))
            if discriminant < 0:
                discriminant = 0.0
            t_c = (-a + math.sqrt(discriminant)) / (2.0 * b)
            t_k = t_c + cls.KELVIN_OFFSET

            gates.append(
                CryoGateCheck(
                    gate_id="G-CRYO-02",
                    gate_name="Thermodynamic Temperature Envelope",
                    passed=t_k > 0.0,
                    detail=f"T={t_k:.2f} K (> 0 K)",
                )
            )
            gates.append(
                CryoGateCheck(
                    gate_id="G-CRYO-03",
                    gate_name="CVD Exact Analytical Solution",
                    passed=True,
                    detail="Analytical quadratic inversion used (T >= 0°C).",
                )
            )

            return RTDTemperatureResult(
                resistance_ohms=r_meas,
                temp_celsius=float(t_c),
                temp_kelvin=float(t_k),
                iterations_used=0,
                residual_ohms=0.0,
                gates=gates,
                all_gates_passed=True,
            )

        # Region B: Sub-zero Cryogenic Regime (R < R0, T < 0°C)
        # Use full 4th order CVD with Newton-Raphson
        # Seed initial guess using quadratic solution
        disc = max(0.0, a**2 - 4.0 * b * (1.0 - (r_meas / r0)))
        t_guess = (-a + math.sqrt(disc)) / (2.0 * b)

        t_curr = t_guess
        iterations = 0
        residual = 0.0
        max_iters = 25
        tolerance = 1e-6  # Residual resistance tolerance [Ohms]

        for it in range(max_iters):
            iterations += 1
            # f(T) = R_calc - R_meas
            # R_calc = r0 * (1 + a*T + b*T^2 + c*(T - 100)*T^3)
            #        = r0 * (1 + a*T + b*T^2 + c*T^4 - 100*c*T^3)
            t2 = t_curr * t_curr
            t3 = t2 * t_curr
            t4 = t3 * t_curr
            r_calc = r0 * (1.0 + a * t_curr + b * t2 + c * t4 - 100.0 * c * t3)
            f_val = r_calc - r_meas

            # f'(T) = r0 * (a + 2*b*T + 4*c*T^3 - 300*c*T^2)
            f_prime = r0 * (a + 2.0 * b * t_curr + 4.0 * c * t3 - 300.0 * c * t2)

            if abs(f_prime) < 1e-12:
                break

            step = f_val / f_prime
            t_curr -= step

            residual = abs(f_val)
            if residual < tolerance:
                break

        t_c = float(t_curr)
        t_k = float(t_c + cls.KELVIN_OFFSET)

        # Gate G-CRYO-02: Physical Kelvin Temperature
        t_ok = t_k > 0.0 and t_c >= -273.15
        gates.append(
            CryoGateCheck(
                gate_id="G-CRYO-02",
                gate_name="Thermodynamic Temperature Envelope",
                passed=t_ok,
                detail=f"T={t_k:.2f} K ({t_c:.2f}°C)" if t_ok else "Sub-absolute-zero temperature violation.",
            )
        )

        # Gate G-CRYO-03: Newton-Raphson Convergence Gate
        conv_ok = residual < 1e-4
        gates.append(
            CryoGateCheck(
                gate_id="G-CRYO-03",
                gate_name="Newton-Raphson Convergence",
                passed=conv_ok,
                detail=f"Converged in {iterations} iters, residual={residual:.2e} Ohms"
                if conv_ok
                else f"Failed convergence (residual={residual:.2e} Ohms).",
            )
        )

        all_passed = all(g.passed for g in gates)

        return RTDTemperatureResult(
            resistance_ohms=r_meas,
            temp_celsius=t_c,
            temp_kelvin=t_k,
            iterations_used=iterations,
            residual_ohms=residual,
            gates=gates,
            all_gates_passed=all_passed,
        )

    # -------------------------------------------------------------------------
    # 3. Vectorized Time-Series Evaluation
    # -------------------------------------------------------------------------
    @classmethod
    def evaluate_rtd_arrays(
        cls,
        r_array_ohms: np.ndarray,
        rtd_type: RTDModelType = RTDModelType.PT100,
    ) -> np.ndarray:
        """
        High-throughput vectorised evaluation of RTD resistance array into Kelvin temperatures.
        """
        cfg = cls.get_default_config(rtd_type)
        r_flat = np.asarray(r_array_ohms, dtype=np.float64)
        temps_c = np.empty_like(r_flat)

        # Split into T >= 0 and T < 0 masks
        mask_pos = r_flat >= cfg.r0_ohms
        mask_neg = ~mask_pos

        # Positive regime: direct vectorized quadratic formula
        if np.any(mask_pos):
            r_pos = r_flat[mask_pos]
            disc = cfg.a_coef**2 - 4.0 * cfg.b_coef * (1.0 - (r_pos / cfg.r0_ohms))
            temps_c[mask_pos] = (-cfg.a_coef + np.sqrt(np.maximum(0.0, disc))) / (2.0 * cfg.b_coef)

        # Negative regime: vectorized Newton iterations
        if np.any(mask_neg):
            r_neg = r_flat[mask_neg]
            disc_neg = cfg.a_coef**2 - 4.0 * cfg.b_coef * (1.0 - (r_neg / cfg.r0_ohms))
            t_neg = (-cfg.a_coef + np.sqrt(np.maximum(0.0, disc_neg))) / (2.0 * cfg.b_coef)

            for _ in range(8):
                t2 = t_neg * t_neg
                t3 = t2 * t_neg
                t4 = t3 * t_neg
                r_calc = cfg.r0_ohms * (1.0 + cfg.a_coef * t_neg + cfg.b_coef * t2 + cfg.c_coef * t4 - 100.0 * cfg.c_coef * t3)
                f_val = r_calc - r_neg
                f_prime = cfg.r0_ohms * (cfg.a_coef + 2.0 * cfg.b_coef * t_neg + 4.0 * cfg.c_coef * t3 - 300.0 * cfg.c_coef * t2)
                step = f_val / f_prime
                t_neg -= step

            temps_c[mask_neg] = t_neg

        return temps_c + cls.KELVIN_OFFSET

    # -------------------------------------------------------------------------
    # 4. Propellant Feedline Chilldown Detector
    # -------------------------------------------------------------------------
    @classmethod
    def evaluate_chilldown(
        cls,
        timestamps_s: np.ndarray,
        temperatures_k: np.ndarray,
        fluid: CryogenicFluid = CryogenicFluid.LOX,
        custom_target_k: Optional[float] = None,
        allowed_band_k: float = 5.0,
        max_slope_k_s: float = 0.05,
        required_hold_s: float = 5.0,
    ) -> ChilldownStatus:
        """
        Analyzes cryogenic line temperature telemetry to detect when steady liquid phase is reached.
        """
        t_target = custom_target_k or cls.FLUID_BOILING_POINTS_K.get(fluid, 90.19)
        t_arr = np.asarray(temperatures_k, dtype=np.float64)
        time_arr = np.asarray(timestamps_s, dtype=np.float64)

        if len(t_arr) < 2 or len(time_arr) < 2:
            return ChilldownStatus(
                fluid=fluid,
                target_boiling_temp_k=t_target,
                current_temp_k=float(t_arr[-1]) if len(t_arr) > 0 else 300.0,
                rate_of_change_k_s=0.0,
                phase=ChilldownPhase.WARM,
                hold_duration_achieved_s=0.0,
                required_hold_s=required_hold_s,
                chilldown_complete=False,
            )

        current_t = float(t_arr[-1])

        # Compute instantaneous cooling rate dT/dt over last few points
        n_recent = min(10, len(t_arr))
        dt_recent = float(time_arr[-1] - time_arr[-n_recent])
        if dt_recent > 1e-4:
            # Linear fit over recent window
            slope, _ = np.polyfit(time_arr[-n_recent:], t_arr[-n_recent:], 1)
            rate_of_change = float(slope)
        else:
            rate_of_change = float((t_arr[-1] - t_arr[-2]) / max(time_arr[-1] - time_arr[-2], 1e-6))

        # Check phase
        upper_limit = t_target + allowed_band_k
        lower_limit = t_target - allowed_band_k

        if current_t > upper_limit:
            phase = ChilldownPhase.WARM
            hold_achieved = 0.0
            complete = False
        elif current_t < lower_limit:
            phase = ChilldownPhase.SUPERCOOLED
            hold_achieved = 0.0
            complete = False
        else:
            # Within liquid boiling band
            if abs(rate_of_change) > max_slope_k_s:
                phase = ChilldownPhase.CHILLING  # Still boiling / fluctuating rapidly
                hold_achieved = 0.0
                complete = False
            else:
                phase = ChilldownPhase.STEADY_LIQUID
                # Measure how long it has been in the steady window
                in_band_mask = (t_arr <= upper_limit) & (t_arr >= lower_limit)
                # Count backwards from current time
                hold_pts = 0
                for i in range(len(t_arr) - 1, -1, -1):
                    if in_band_mask[i]:
                        hold_pts += 1
                    else:
                        break

                first_in_idx = len(t_arr) - hold_pts
                hold_achieved = float(time_arr[-1] - time_arr[first_in_idx])
                complete = hold_achieved >= required_hold_s

        return ChilldownStatus(
            fluid=fluid,
            target_boiling_temp_k=t_target,
            current_temp_k=current_t,
            rate_of_change_k_s=rate_of_change,
            phase=phase,
            hold_duration_achieved_s=hold_achieved,
            required_hold_s=required_hold_s,
            chilldown_complete=complete,
        )
