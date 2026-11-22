"""Turbine Flowmeter Metrology Engine & Propellant Mass Flow Rate Integrator.

Implements high-accuracy digital pulse frequency conversion, polynomial and piecewise
K-factor interpolation, physical flow regime classification, and trapezoidal mass
and volume totalization for rocket propulsion test stands.

Governing Standards & Literature:
- ISO 2715: Liquid hydrocarbons — Volumetric measurement by turbine meter systems.
- ASME MFC-4M: Measurement of Fluid Flow Using Turbine Meters.
- George P. Sutton & Oscar Biblarz, 'Rocket Propulsion Elements', 9th Edition, Chapter 8.
"""

from typing import Sequence
import numpy as np

from astra_test.contracts.calculation import CalculationGateCheck
from astra_test.contracts.turbine_flow import (
    FlowRegime,
    InstantaneousFlowResult,
    TurbineFlowReport,
    TurbineFlowmeterConfig,
)


class TurbineFlowEngine:
    """
    Precision turbine flowmeter analytics engine.
    Calculates instantaneous volumetric and mass flow rates and numerically
    integrates total propellant consumption across test stand burns.
    """

    def __init__(self, config: TurbineFlowmeterConfig) -> None:
        self.config = config

    def get_k_factor(self, frequency_hz: float) -> float:
        """
        Determines the meter K-factor (pulses/L) at the given frequency using:
        1. Polynomial calibration if polynomial coefficients are provided.
        2. Piecewise linear interpolation if calibration points are provided.
        3. Nominal K-factor fallback.
        """
        if frequency_hz <= 0.0:
            return self.config.nominal_k_factor

        # 1. Polynomial evaluation: K(f) = a0 + a1*f + a2*f^2 + ...
        if self.config.calibration_polynomial is not None and len(self.config.calibration_polynomial) > 0:
            k_val = 0.0
            for power, coeff in enumerate(self.config.calibration_polynomial):
                k_val += coeff * (frequency_hz ** power)
            if k_val > 0.0:
                return float(k_val)

        # 2. Piecewise linear interpolation
        if len(self.config.calibration_points) >= 2:
            sorted_points = sorted(self.config.calibration_points, key=lambda p: p.frequency_hz)
            freqs = [p.frequency_hz for p in sorted_points]
            k_factors = [p.k_factor_pulses_per_liter for p in sorted_points]
            interpolated = float(np.interp(frequency_hz, freqs, k_factors))
            if interpolated > 0.0:
                return interpolated

        # 3. Nominal fallback
        return self.config.nominal_k_factor

    def calculate_instantaneous_flow(
        self,
        frequency_hz: float,
        timestamp_s: float = 0.0,
        fluid_density_kg_m3: float | None = None,
    ) -> InstantaneousFlowResult:
        """
        Calculates instantaneous volumetric and mass flow rate from pulse frequency.
        Enforces G-FLOW-01 through G-FLOW-04 validity gates.
        """
        gate_checks: list[CalculationGateCheck] = []
        is_valid = True

        # Gate G-FLOW-01: Frequency Non-Negative
        g_freq_passed = frequency_hz >= 0.0
        gate_checks.append(
            CalculationGateCheck(
                gate_id="G-FLOW-01",
                gate_name="Frequency Non-Negative Gate",
                passed=g_freq_passed,
                observed_value=float(frequency_hz),
                threshold=">= 0.0 Hz",
                message="Frequency is nominal non-negative." if g_freq_passed else "Negative frequency rejected.",
            )
        )
        if not g_freq_passed:
            is_valid = False
            return InstantaneousFlowResult(
                timestamp_s=timestamp_s,
                frequency_hz=frequency_hz,
                k_factor=self.config.nominal_k_factor,
                volumetric_flow_lps=0.0,
                volumetric_flow_m3_s=0.0,
                mass_flow_rate_kg_s=0.0,
                regime=FlowRegime.ZERO,
                gate_checks=gate_checks,
                is_valid=False,
            )

        # Density resolution & Gate G-FLOW-02: Density Physical Sanity
        density = fluid_density_kg_m3 if fluid_density_kg_m3 is not None else self.config.reference_density_kg_m3
        g_dens_passed = 1.0 <= density <= 3500.0
        gate_checks.append(
            CalculationGateCheck(
                gate_id="G-FLOW-02",
                gate_name="Fluid Density Sanity Gate",
                passed=g_dens_passed,
                observed_value=float(density),
                threshold="1.0 <= rho <= 3500.0 kg/m^3",
                message="Density within physical limits." if g_dens_passed else "Density outside valid limits; fallback used.",
            )
        )
        if not g_dens_passed:
            density = self.config.reference_density_kg_m3

        # Zero-velocity cutoff
        if frequency_hz <= self.config.zero_cutoff_hz:
            return InstantaneousFlowResult(
                timestamp_s=timestamp_s,
                frequency_hz=frequency_hz,
                k_factor=self.get_k_factor(frequency_hz),
                volumetric_flow_lps=0.0,
                volumetric_flow_m3_s=0.0,
                mass_flow_rate_kg_s=0.0,
                regime=FlowRegime.ZERO,
                gate_checks=gate_checks,
                is_valid=is_valid,
            )

        # Operational Regime Classification & Gate G-FLOW-03: Linear Flow Range Gate
        if frequency_hz < self.config.min_linear_frequency_hz:
            regime = FlowRegime.STALL_SUBLINEAR
            g_range_passed = True  # Still measurable, but flagged as sublinear
            regime_msg = f"Frequency {frequency_hz:.1f} Hz below linear cutoff {self.config.min_linear_frequency_hz:.1f} Hz."
        elif frequency_hz > self.config.max_linear_frequency_hz:
            regime = FlowRegime.OVERSPEED_WARNING
            g_range_passed = False
            regime_msg = f"OVERSPEED: Frequency {frequency_hz:.1f} Hz exceeds max rating {self.config.max_linear_frequency_hz:.1f} Hz."
        else:
            regime = FlowRegime.LINEAR_NOMINAL
            g_range_passed = True
            regime_msg = "Frequency is within calibrated linear operating range."

        gate_checks.append(
            CalculationGateCheck(
                gate_id="G-FLOW-03",
                gate_name="Linear Flow Range Gate",
                passed=g_range_passed,
                observed_value=float(frequency_hz),
                threshold=f"{self.config.min_linear_frequency_hz} - {self.config.max_linear_frequency_hz} Hz",
                message=regime_msg,
            )
        )

        # Calculate K-factor, volumetric flow, and mass flow
        k_factor = self.get_k_factor(frequency_hz)
        volumetric_flow_lps = frequency_hz / k_factor
        volumetric_flow_m3_s = volumetric_flow_lps / 1000.0
        mass_flow_rate_kg_s = density * volumetric_flow_m3_s

        return InstantaneousFlowResult(
            timestamp_s=timestamp_s,
            frequency_hz=frequency_hz,
            k_factor=k_factor,
            volumetric_flow_lps=volumetric_flow_lps,
            volumetric_flow_m3_s=volumetric_flow_m3_s,
            mass_flow_rate_kg_s=mass_flow_rate_kg_s,
            regime=regime,
            gate_checks=gate_checks,
            is_valid=is_valid,
        )

    @staticmethod
    def estimate_frequency_from_pulse_edges(
        pulse_timestamps_s: Sequence[float],
    ) -> tuple[np.ndarray, np.ndarray]:
        """
        Calculates instantaneous pulse frequency via reciprocal interval counting:
        f_i = 1.0 / (t_{i+1} - t_i) evaluated at midpoints t_{mid} = (t_i + t_{i+1})/2.
        """
        arr = np.asarray(pulse_timestamps_s, dtype=float)
        if len(arr) < 2:
            return np.empty(0, dtype=float), np.empty(0, dtype=float)

        dt = np.diff(arr)
        # Filter non-positive intervals to prevent division by zero
        valid_mask = dt > 1e-9
        if not np.any(valid_mask):
            return np.empty(0, dtype=float), np.empty(0, dtype=float)

        freqs = 1.0 / dt[valid_mask]
        midpoints = (arr[:-1] + arr[1:]) / 2.0
        return midpoints[valid_mask], freqs

    def integrate_flow_series(
        self,
        timestamps_s: Sequence[float],
        frequencies_hz: Sequence[float],
        densities_kg_m3: Sequence[float] | float | None = None,
    ) -> tuple[list[InstantaneousFlowResult], TurbineFlowReport]:
        """
        Evaluates a complete time series of pulse frequencies, calculating flow rates
        and numerically integrating total volume and total propellant mass.
        """
        t_arr = np.asarray(timestamps_s, dtype=float)
        f_arr = np.asarray(frequencies_hz, dtype=float)

        if len(t_arr) != len(f_arr):
            raise ValueError(
                f"Timestamps length ({len(t_arr)}) must match frequencies length ({len(f_arr)})."
            )

        n_samples = len(t_arr)
        if n_samples == 0:
            report = TurbineFlowReport(
                meter_id=self.config.meter_id,
                fluid_name=self.config.fluid_name,
                sample_count=0,
                duration_seconds=0.0,
                total_volume_liters=0.0,
                total_mass_kg=0.0,
                peak_volumetric_flow_lps=0.0,
                mean_volumetric_flow_lps=0.0,
                peak_mass_flow_kg_s=0.0,
                mean_mass_flow_kg_s=0.0,
                overspeed_samples=0,
                stall_samples=0,
                is_valid=False,
            )
            return [], report

        # Resolve density array
        if densities_kg_m3 is None or isinstance(densities_kg_m3, (int, float)):
            fixed_dens = float(densities_kg_m3) if densities_kg_m3 is not None else self.config.reference_density_kg_m3
            d_arr = np.full(n_samples, fixed_dens, dtype=float)
        else:
            d_arr = np.asarray(densities_kg_m3, dtype=float)
            if len(d_arr) != n_samples:
                raise ValueError("Densities series length must match timestamps length.")

        # Compute instantaneous results
        results: list[InstantaneousFlowResult] = []
        overspeed_count = 0
        stall_count = 0

        for i in range(n_samples):
            res = self.calculate_instantaneous_flow(
                frequency_hz=float(f_arr[i]),
                timestamp_s=float(t_arr[i]),
                fluid_density_kg_m3=float(d_arr[i]),
            )
            results.append(res)
            if res.regime == FlowRegime.OVERSPEED_WARNING:
                overspeed_count += 1
            elif res.regime == FlowRegime.STALL_SUBLINEAR:
                stall_count += 1

        # Trapezoidal numerical integration
        q_lps = np.array([r.volumetric_flow_lps for r in results], dtype=float)
        m_dot = np.array([r.mass_flow_rate_kg_s for r in results], dtype=float)

        duration = float(t_arr[-1] - t_arr[0]) if n_samples > 1 else 0.0

        if n_samples >= 2:
            dt = np.diff(t_arr)
            # Gate G-FLOW-04: Monotonic Timestamps
            time_monotonic = np.all(dt > 0.0)
            total_vol_l = float(np.sum((q_lps[:-1] + q_lps[1:]) * 0.5 * dt))
            total_mass_kg = float(np.sum((m_dot[:-1] + m_dot[1:]) * 0.5 * dt))
        else:
            time_monotonic = True
            total_vol_l = 0.0
            total_mass_kg = 0.0

        gate_checks = [
            CalculationGateCheck(
                gate_id="G-FLOW-04",
                gate_name="Time Monotonicity Gate",
                passed=bool(time_monotonic),
                observed_value=float(np.min(dt)) if n_samples >= 2 else 0.0,
                threshold="delta_t > 0.0 s",
                message="Timestamps are strictly monotonically increasing." if time_monotonic else "Non-monotonic time detected.",
            )
        ]

        report = TurbineFlowReport(
            meter_id=self.config.meter_id,
            fluid_name=self.config.fluid_name,
            sample_count=n_samples,
            duration_seconds=max(duration, 0.0),
            total_volume_liters=max(total_vol_l, 0.0),
            total_mass_kg=max(total_mass_kg, 0.0),
            peak_volumetric_flow_lps=float(np.max(q_lps)),
            mean_volumetric_flow_lps=float(np.mean(q_lps)),
            peak_mass_flow_kg_s=float(np.max(m_dot)),
            mean_mass_flow_kg_s=float(np.mean(m_dot)),
            overspeed_samples=overspeed_count,
            stall_samples=stall_count,
            gate_checks=gate_checks,
            is_valid=bool(time_monotonic),
        )

        return results, report
