"""Uncertainty Budget Engine informed by ISO/IEC 17025 and GUM (Guide to the Expression of Uncertainty in Measurement).

Reference Practices (Prototype; not certified or accredited):
- ISO/IEC Guide 98-3:2008 (GUM)
- Informed by ISO/IEC 17025:2017 Section 7.6 (Evaluation of Measurement Uncertainty)
- Master Specification v2.0, Section 9.2 (SEN-03 / SEN-04)
"""

from dataclasses import dataclass, field
from enum import Enum
import math
from typing import Any


class DistributionType(str, Enum):
    """Probability distributions for Type B uncertainty evaluation per GUM."""

    NORMAL = "NORMAL"                # Divisor = 1.0 (or k for expanded)
    RECTANGULAR = "RECTANGULAR"      # Uniform: Divisor = sqrt(3) = 1.7321
    TRIANGULAR = "TRIANGULAR"        # Symmetric triangular: Divisor = sqrt(6) = 2.4495
    U_SHAPED = "U_SHAPED"            # Sine/oscillatory: Divisor = sqrt(2) = 1.4142


@dataclass
class UncertaintyComponent:
    """Individual uncertainty contribution in a GUM uncertainty budget."""

    name: str
    half_width: float
    distribution: DistributionType
    sensitivity_coefficient: float = 1.0
    degrees_of_freedom: float = 100.0  # Infinite/large for well-characterized Type B
    unit: str = ""

    @property
    def divisor(self) -> float:
        """Divisor converting semi-range half-width to standard uncertainty u."""
        if self.distribution == DistributionType.RECTANGULAR:
            return math.sqrt(3.0)
        elif self.distribution == DistributionType.TRIANGULAR:
            return math.sqrt(6.0)
        elif self.distribution == DistributionType.U_SHAPED:
            return math.sqrt(2.0)
        elif self.distribution == DistributionType.NORMAL:
            return 1.0
        return 1.0

    @property
    def standard_uncertainty(self) -> float:
        """Standard uncertainty u(x_i) = half_width / divisor."""
        return self.half_width / self.divisor

    @property
    def effective_standard_uncertainty(self) -> float:
        """Product of sensitivity coefficient and standard uncertainty: c_i * u(x_i)."""
        return abs(self.sensitivity_coefficient) * self.standard_uncertainty

    @property
    def variance_contribution(self) -> float:
        """Squared contribution to combined variance: (c_i * u(x_i))^2."""
        eff = self.effective_standard_uncertainty
        return eff * eff


@dataclass
class UncertaintyBudget:
    """Uncertainty budget structured using practices informed by ISO/IEC 17025 and GUM."""

    measurand_name: str
    nominal_value: float
    unit: str
    components: list[UncertaintyComponent] = field(default_factory=list)
    coverage_factor_k: float = 2.0  # k=2.0 corresponds to ~95.45% confidence for large nu_eff

    @property
    def combined_variance(self) -> float:
        """Combined variance u_c^2 = sum (c_i * u_i)^2."""
        return sum(c.variance_contribution for c in self.components)

    @property
    def combined_standard_uncertainty(self) -> float:
        """Combined standard uncertainty u_c = sqrt(u_c^2)."""
        return math.sqrt(self.combined_variance)

    @property
    def effective_degrees_of_freedom(self) -> float:
        """
        Calculates effective degrees of freedom via the Welch-Satterthwaite equation:
            nu_eff = u_c^4 / sum( (c_i * u_i)^4 / nu_i )
        """
        uc4 = self.combined_variance ** 2
        denom = 0.0
        for c in self.components:
            ci_ui_4 = c.variance_contribution ** 2
            nu = max(1.0, c.degrees_of_freedom)
            denom += ci_ui_4 / nu

        return (uc4 / denom) if denom > 0.0 else 100.0

    @property
    def expanded_uncertainty(self) -> float:
        """Expanded uncertainty U_95 = k * u_c."""
        return self.coverage_factor_k * self.combined_standard_uncertainty

    @property
    def relative_expanded_uncertainty_pct(self) -> float:
        """Expanded uncertainty expressed as percentage of nominal value."""
        if abs(self.nominal_value) < 1e-12:
            return 0.0
        return (self.expanded_uncertainty / abs(self.nominal_value)) * 100.0

    def generate_iso17025_table(self) -> list[dict[str, Any]]:
        """Generates structured uncertainty table entries informed by ISO/IEC 17025 and GUM practices."""
        rows = []
        uc2 = max(1e-15, self.combined_variance)
        for c in self.components:
            pct_contrib = (c.variance_contribution / uc2) * 100.0
            rows.append({
                "source": c.name,
                "half_width": c.half_width,
                "distribution": c.distribution.value,
                "divisor": round(c.divisor, 4),
                "standard_uncertainty": round(c.standard_uncertainty, 6),
                "sensitivity_coefficient": round(c.sensitivity_coefficient, 4),
                "effective_uncertainty": round(c.effective_standard_uncertainty, 6),
                "degrees_of_freedom": c.degrees_of_freedom,
                "variance_percentage": round(pct_contrib, 2),
            })
        return rows


class GUMUncertaintyEngine:
    """Factory and calculation engine for standardized rocket transducer uncertainty budgets."""

    @staticmethod
    def calculate_pressure_transducer_budget(
        nominal_pressure_kpa: float,
        full_scale_kpa: float = 10000.0,
        non_linearity_pct_fs: float = 0.10,     # 0.10% FS
        hysteresis_pct_fs: float = 0.05,        # 0.05% FS
        thermal_shift_pct_fs: float = 0.15,     # 0.15% FS over test temperature range
        adc_bits: int = 24,
        adc_noise_floor_rms_mv: float = 1.2,    # NI 9220 ~1.2 mV RMS
        cal_lab_uncertainty_pct: float = 0.05,  # Primary standard lab cert (k=2)
    ) -> UncertaintyBudget:
        """
        Builds complete uncertainty budget for piezoresistive/piezoelectric pressure transducers.
        """
        # 1. Non-Linearity (Rectangular)
        nl_kpa = (non_linearity_pct_fs / 100.0) * full_scale_kpa
        c_nl = UncertaintyComponent("Sensor Non-Linearity", nl_kpa, DistributionType.RECTANGULAR, unit="kPa")

        # 2. Hysteresis (Rectangular)
        hys_kpa = (hysteresis_pct_fs / 100.0) * full_scale_kpa
        c_hys = UncertaintyComponent("Sensor Hysteresis", hys_kpa, DistributionType.RECTANGULAR, unit="kPa")

        # 3. Temperature Sensitivity Shift (Rectangular)
        temp_kpa = (thermal_shift_pct_fs / 100.0) * full_scale_kpa
        c_temp = UncertaintyComponent("Thermal Zero/Span Shift", temp_kpa, DistributionType.RECTANGULAR, unit="kPa")

        # 4. DAQ ADC Quantization & Noise Floor (Rectangular / Normal)
        # 24-bit over 10V FS gives quantization step q = 20V / 2^24 ~ 1.19 uV
        # Scaled to kPa (assuming 10V = full_scale_kpa)
        volts_per_kpa = 10.0 / full_scale_kpa
        noise_kpa = (adc_noise_floor_rms_mv / 1000.0) / volts_per_kpa
        c_adc = UncertaintyComponent("DAQ ADC Quantization & Noise Floor", noise_kpa, DistributionType.NORMAL, unit="kPa")

        # 5. Laboratory Primary Calibration Reference (Normal, k=2)
        lab_kpa = (cal_lab_uncertainty_pct / 100.0) * nominal_pressure_kpa
        c_cal = UncertaintyComponent("Accredited Lab Calibration Reference", lab_kpa / 2.0, DistributionType.NORMAL, unit="kPa")

        budget = UncertaintyBudget(
            measurand_name="Chamber / Feedline Static Pressure",
            nominal_value=nominal_pressure_kpa,
            unit="kPa",
            components=[c_nl, c_hys, c_temp, c_adc, c_cal],
            coverage_factor_k=2.0,
        )
        return budget

    @staticmethod
    def calculate_thrust_strain_gauge_budget(
        nominal_thrust_kn: float,
        full_scale_kn: float = 50.0,
        gauge_factor_tolerance_pct: float = 0.5,
        bridge_non_linearity_pct_fs: float = 0.1,
        shunt_calibration_residual_pct: float = 0.08,  # Shunt verification delta
        lead_wire_resistance_error_pct: float = 0.05,
    ) -> UncertaintyBudget:
        """
        Builds complete uncertainty budget for Wheatstone bridge thrust load cells.
        """
        c_gf = UncertaintyComponent(
            "Gauge Factor Manufacturer Tolerance",
            (gauge_factor_tolerance_pct / 100.0) * nominal_thrust_kn,
            DistributionType.RECTANGULAR,
            unit="kN",
        )
        c_nl = UncertaintyComponent(
            "Bridge Mechanics Non-Linearity",
            (bridge_non_linearity_pct_fs / 100.0) * full_scale_kn,
            DistributionType.RECTANGULAR,
            unit="kN",
        )
        c_shunt = UncertaintyComponent(
            "In-Situ Shunt Resistor Calibration Residual",
            (shunt_calibration_residual_pct / 100.0) * nominal_thrust_kn,
            DistributionType.NORMAL,
            unit="kN",
        )
        c_lead = UncertaintyComponent(
            "Lead Wire Resistance Unbalance",
            (lead_wire_resistance_error_pct / 100.0) * nominal_thrust_kn,
            DistributionType.RECTANGULAR,
            unit="kN",
        )

        budget = UncertaintyBudget(
            measurand_name="Rocket Engine Axial Thrust",
            nominal_value=nominal_thrust_kn,
            unit="kN",
            components=[c_gf, c_nl, c_shunt, c_lead],
            coverage_factor_k=2.0,
        )
        return budget
