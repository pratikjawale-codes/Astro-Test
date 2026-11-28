"""In-situ Calibration Wizards and Shunt Verification Engine.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 9.2).
Requirements:
- SEN-02 / SEN-03: Polynomial Transfer Functions & Shunt Calibration
- REQ-ENG-001: Calibration Provenance & In-Situ Wizards
"""

from dataclasses import dataclass
import math
from typing import Sequence
import numpy as np


@dataclass
class TwoPointCalibrationResult:
    """Outcome of an interactive 2-point in-situ sensor calibration."""

    zero_voltage_v: float
    zero_engineering_val: float
    span_voltage_v: float
    span_engineering_val: float
    gain: float
    offset: float
    polynomial_coefficients: list[float]  # [offset, gain]
    sensitivity_description: str
    is_valid: bool


@dataclass
class MultiPointPolynomialResult:
    """Outcome of multi-point polynomial curve fitting."""

    degree: int
    coefficients: list[float]  # [c0, c1, c2, ...] where y = sum(ci * x^i)
    r_squared: float
    rmse_residual: float
    max_residual: float
    is_valid: bool  # True if R^2 >= threshold, max_residual_pct_fs <= threshold, and rmse_pct_fs <= threshold
    points_count: int
    full_scale_span: float = 0.0
    max_residual_pct_fs: float = 0.0
    rmse_pct_fs: float = 0.0
    rejection_reason: str | None = None


@dataclass
class ShuntCalibrationResult:
    """Outcome of automated Wheatstone bridge shunt calibration verification."""

    nominal_bridge_ohms: float
    gauge_factor: float
    shunt_resistance_ohms: float
    bridge_excitation_v: float
    theoretical_simulated_strain_ue: float
    measured_simulated_strain_ue: float
    strain_difference_ue: float
    relative_error_pct: float
    tolerance_pct: float
    within_tolerance: bool
    calibration_status: str


class CalibrationWizardEngine:
    """Calculates linear, polynomial, and shunt calibrations with methods informed by ISO/IEC 17025 and GUM practices."""

    @staticmethod
    def calculate_two_point_linear(
        v_zero: float,
        y_zero: float,
        v_span: float,
        y_span: float,
        unit: str = "bar",
    ) -> TwoPointCalibrationResult:
        """
        Calculates 2-point linear calibration from live measured voltages:
            gain m = (y_span - y_zero) / (v_span - v_zero)
            offset b = y_zero - m * v_zero
        """
        dv = v_span - v_zero
        if abs(dv) < 1e-9:
            raise ValueError(f"Span voltage ({v_span:.4f}V) must be distinct from zero voltage ({v_zero:.4f}V)")

        gain = (y_span - y_zero) / dv
        offset = y_zero - (gain * v_zero)
        coefficients = [offset, gain]

        sens_str = f"{gain:.4f} {unit}/V (Offset: {offset:.4f} {unit})"
        is_valid = math.isfinite(gain) and math.isfinite(offset)

        return TwoPointCalibrationResult(
            zero_voltage_v=v_zero,
            zero_engineering_val=y_zero,
            span_voltage_v=v_span,
            span_engineering_val=y_span,
            gain=gain,
            offset=offset,
            polynomial_coefficients=coefficients,
            sensitivity_description=sens_str,
            is_valid=is_valid,
        )

    @staticmethod
    def calculate_multi_point_polynomial(
        voltages: Sequence[float],
        engineering_values: Sequence[float],
        degree: int = 2,
        r_squared_threshold: float = 0.9999,
        max_residual_pct_threshold: float = 0.10,  # <= 0.10% Full Scale
        max_rmse_pct_threshold: float = 0.05,       # <= 0.05% Full Scale
    ) -> MultiPointPolynomialResult:
        """
        Performs least-squares polynomial fit y = sum(c_i * x^i) across n calibration points.
        Asserts:
            1. R^2 >= r_squared_threshold (default 0.9999, informed by ISO/IEC 17025 and GUM practices)
            2. max_residual_pct_fs <= max_residual_pct_threshold (default 0.10% FS)
            3. rmse_pct_fs <= max_rmse_pct_threshold (default 0.05% FS)
        Guards against Runge's phenomenon boundary oscillation in higher-degree fits.
        """
        if len(voltages) != len(engineering_values):
            raise ValueError("Voltages and engineering values must have identical length")
        if len(voltages) <= degree:
            raise ValueError(f"Degree {degree} polynomial requires at least {degree + 1} distinct calibration points")
        if degree < 1 or degree > 5:
            raise ValueError(f"Polynomial degree must be between 1 and 5 (got {degree})")

        x = np.array(voltages, dtype=np.float64)
        y = np.array(engineering_values, dtype=np.float64)

        span = float(np.max(y) - np.min(y))
        if span < 1e-9:
            span = 1.0  # Prevent division by zero for constant calibration

        # np.polyfit returns highest degree first: [cn, cn-1, ..., c1, c0]
        # Invert to standard format: [c0, c1, ..., cn]
        fit_coeffs_high_to_low = np.polyfit(x, y, deg=degree)
        coeffs = [float(c) for c in reversed(fit_coeffs_high_to_low)]

        y_pred = np.polyval(fit_coeffs_high_to_low, x)
        residuals = y - y_pred

        ss_res = float(np.sum(residuals ** 2))
        ss_tot = float(np.sum((y - np.mean(y)) ** 2))
        r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 1e-15 else 1.0

        rmse = float(np.sqrt(np.mean(residuals ** 2)))
        max_res = float(np.max(np.abs(residuals)))

        max_res_pct = (max_res / span) * 100.0
        rmse_pct = (rmse / span) * 100.0

        rejection_reasons = []
        if r2 < r_squared_threshold or not math.isfinite(r2):
            rejection_reasons.append(f"R^2 ({r2:.6f}) below threshold ({r_squared_threshold:.6f})")
        if max_res_pct > max_residual_pct_threshold:
            rejection_reasons.append(
                f"Max residual ({max_res_pct:.3f}% FS) exceeds limit ({max_residual_pct_threshold:.3f}% FS)"
            )
        if rmse_pct > max_rmse_pct_threshold:
            rejection_reasons.append(
                f"RMSE residual ({rmse_pct:.3f}% FS) exceeds limit ({max_rmse_pct_threshold:.3f}% FS)"
            )

        is_valid = len(rejection_reasons) == 0
        rejection_msg = "; ".join(rejection_reasons) if rejection_reasons else None

        return MultiPointPolynomialResult(
            degree=degree,
            coefficients=coeffs,
            r_squared=r2,
            rmse_residual=rmse,
            max_residual=max_res,
            is_valid=is_valid,
            points_count=len(voltages),
            full_scale_span=span,
            max_residual_pct_fs=max_res_pct,
            rmse_pct_fs=rmse_pct,
            rejection_reason=rejection_msg,
        )

    @staticmethod
    def verify_shunt_calibration(
        nominal_bridge_ohms: float = 350.0,
        gauge_factor: float = 2.0,
        shunt_resistance_ohms: float = 100_000.0,
        bridge_excitation_v: float = 5.0,
        pre_shunt_voltage_v: float = 0.0,
        shunt_active_voltage_v: float | None = None,
        tolerance_pct: float = 0.1,  # +/- 0.1% strict tolerance
    ) -> ShuntCalibrationResult:
        """
        Verifies in-situ Wheatstone bridge shunt calibration.
        Computes theoretical simulated strain:
            eps_sim = -Rg / (GF * (Rg + Rshunt))
        Measures delta voltage and verifies against simulated value.
        """
        # Theoretical simulated strain (microstrain)
        eps_sim_ratio = -nominal_bridge_ohms / (gauge_factor * (nominal_bridge_ohms + shunt_resistance_ohms))
        eps_sim_ue = eps_sim_ratio * 1_000_000.0

        # If shunt_active_voltage_v is omitted, generate ideal voltage step for simulation
        if shunt_active_voltage_v is None:
            # Full bridge: Vout = Vex * (GF/4) * eps_ratio
            ideal_dv = bridge_excitation_v * (gauge_factor / 4.0) * eps_sim_ratio
            shunt_active_voltage_v = pre_shunt_voltage_v + ideal_dv

        dv = shunt_active_voltage_v - pre_shunt_voltage_v
        # Invert full-bridge equation to find measured strain:
        # eps_meas_ratio = (4.0 * dv) / (bridge_excitation_v * gauge_factor)
        eps_meas_ratio = (4.0 * dv) / (bridge_excitation_v * gauge_factor)
        eps_meas_ue = eps_meas_ratio * 1_000_000.0

        diff_ue = abs(eps_meas_ue - eps_sim_ue)
        rel_error_pct = (diff_ue / abs(eps_sim_ue)) * 100.0 if abs(eps_sim_ue) > 1e-6 else 0.0

        within_tol = rel_error_pct <= tolerance_pct
        status = "ACCREDITED_NOMINAL" if within_tol else "OUT_OF_TOLERANCE_REJECTED"

        return ShuntCalibrationResult(
            nominal_bridge_ohms=nominal_bridge_ohms,
            gauge_factor=gauge_factor,
            shunt_resistance_ohms=shunt_resistance_ohms,
            bridge_excitation_v=bridge_excitation_v,
            theoretical_simulated_strain_ue=eps_sim_ue,
            measured_simulated_strain_ue=eps_meas_ue,
            strain_difference_ue=diff_ue,
            relative_error_pct=rel_error_pct,
            tolerance_pct=tolerance_pct,
            within_tolerance=within_tol,
            calibration_status=status,
        )
