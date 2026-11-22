"""Deterministic Rocket Propulsion Performance Engine (Gap 1).

Governing Specifications:
- NASA SP-8000 Series (Liquid Rocket Engine Combustion Stabilization & Testing)
- Sutton & Biblarz, 'Rocket Propulsion Elements' (9th Edition)
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Engineering Evaluation

Calculates:
- Total propellant mass flow: m_dot_total = m_dot_ox + m_dot_fuel
- Mixture ratio: O/F = m_dot_ox / m_dot_fuel
- Actual characteristic velocity: c* = (Pc * At) / m_dot_total
- Combustion efficiency: eta_c* = (c*_actual / c*_theoretical) * 100%
- Thrust coefficient: CF = Fz / (Pc * At)
- Specific impulse: Isp = Fz / (m_dot_total * g0)
- Effective exhaust velocity: c = Isp * g0
- Injector pressure drops & acoustic stiffness ratios: (delta_P_inj / Pc) * 100%
"""

import math
from typing import Any
import numpy as np

from astra_test.contracts.rocket_propulsion import (
    PropellantCombination,
    PropulsionGateCheck,
    RocketPropulsionInput,
    RocketPropulsionMetrics,
)


class RocketPropulsionEngine:
    """
    Evaluates rocket engine propulsion metrics and injector acoustic stiffness ratios.
    Enforces G-PROP-01 through G-PROP-06 physical validity gates.
    """

    STANDARD_G0: float = 9.80665  # Standard acceleration of gravity [m/s²]
    MIN_INJECTOR_STIFFNESS_PCT: float = 15.0  # Industry standard 15% threshold to suppress chug coupling

    THEORETICAL_C_STAR_DEFAULTS: dict[PropellantCombination, float] = {
        PropellantCombination.LOX_KEROSENE: 1780.0,
        PropellantCombination.LOX_METHANE: 1850.0,
        PropellantCombination.LOX_HYDROGEN: 2400.0,
        PropellantCombination.HYPERGOLIC: 1730.0,
    }

    @classmethod
    def evaluate(cls, inp: RocketPropulsionInput) -> RocketPropulsionMetrics:
        """
        Evaluates physical figures of merit from instantaneous rocket engine measurements.
        """
        gates: list[PropulsionGateCheck] = []

        # Gate G-PROP-01: Positive Finite Geometry & Chamber Pressure
        pc = inp.chamber_pressure_pa
        at = inp.throat_area_m2
        g1_pass = not math.isnan(pc) and not math.isinf(pc) and pc > 0 and not math.isnan(at) and not math.isinf(at) and at > 0
        gates.append(
            PropulsionGateCheck(
                gate_id="G-PROP-01",
                gate_name="Geometry & Pressure Finiteness",
                passed=g1_pass,
                detail=f"Pc={pc:.1f} Pa, At={at:.6e} m²" if g1_pass else "Pc or At non-finite or non-positive.",
            )
        )

        # Gate G-PROP-02: Positive Finite Mass Flows
        m_ox = inp.m_dot_ox_kg_s
        m_fuel = inp.m_dot_fuel_kg_s
        g2_pass = (
            not math.isnan(m_ox) and not math.isinf(m_ox) and m_ox > 0 and
            not math.isnan(m_fuel) and not math.isinf(m_fuel) and m_fuel > 0
        )
        gates.append(
            PropulsionGateCheck(
                gate_id="G-PROP-02",
                gate_name="Propellant Mass Flow Rates",
                passed=g2_pass,
                detail=f"m_dot_ox={m_ox:.3f} kg/s, m_dot_fuel={m_fuel:.3f} kg/s" if g2_pass else "Invalid mass flow rate.",
            )
        )

        # Gate G-PROP-03: Finiteness of Axial Thrust
        f_z = inp.thrust_n
        g3_pass = not math.isnan(f_z) and not math.isinf(f_z) and f_z >= 0
        gates.append(
            PropulsionGateCheck(
                gate_id="G-PROP-03",
                gate_name="Thrust Non-Negativity",
                passed=g3_pass,
                detail=f"Fz={f_z:.1f} N" if g3_pass else "Thrust is negative or non-finite.",
            )
        )

        # Basic Derived Values
        m_total = m_ox + m_fuel if g2_pass else float("nan")
        of_ratio = (m_ox / m_fuel) if (g2_pass and m_fuel > 0) else float("nan")

        # Gate G-PROP-04: Realistic O/F Envelope
        g4_pass = g2_pass and (0.3 <= of_ratio <= 15.0)
        gates.append(
            PropulsionGateCheck(
                gate_id="G-PROP-04",
                gate_name="Mixture Ratio Physical Envelope",
                passed=g4_pass,
                detail=f"O/F={of_ratio:.3f}" if g4_pass else f"O/F ratio ({of_ratio}) out of envelope [0.3, 15.0].",
            )
        )

        # Characteristic Velocity c* = (Pc * At) / m_total
        c_star = (pc * at / m_total) if (g1_pass and g2_pass and m_total > 0) else float("nan")

        # Gate G-PROP-05: Characteristic Velocity Sanity
        g5_pass = not math.isnan(c_star) and (700.0 <= c_star <= 3500.0)
        gates.append(
            PropulsionGateCheck(
                gate_id="G-PROP-05",
                gate_name="Characteristic Velocity Validity",
                passed=g5_pass,
                detail=f"c*={c_star:.1f} m/s" if g5_pass else f"c* ({c_star}) outside plausible physical bounds [700, 3500] m/s.",
            )
        )

        # Theoretical c* and Combustion Efficiency
        c_star_theo = inp.c_star_theoretical_m_s or cls.THEORETICAL_C_STAR_DEFAULTS.get(inp.propellant_combination)
        c_star_eff = ((c_star / c_star_theo) * 100.0) if (c_star_theo and c_star_theo > 0 and not math.isnan(c_star)) else None

        # Thrust Coefficient CF = F / (Pc * At)
        cf = (f_z / (pc * at)) if (g1_pass and g3_pass and pc > 0 and at > 0) else float("nan")

        # Specific Impulse Isp = F / (m_total * g0)
        isp = (f_z / (m_total * cls.STANDARD_G0)) if (g2_pass and g3_pass and m_total > 0) else float("nan")
        c_eff = (isp * cls.STANDARD_G0) if not math.isnan(isp) else float("nan")

        # Injector Hydraulic Drops & Stiffness Ratios
        delta_p_ox = None
        stiff_ox = None
        if inp.p_inj_ox_pa is not None:
            delta_p_ox = inp.p_inj_ox_pa - pc
            stiff_ox = (delta_p_ox / pc) * 100.0 if pc > 0 else None

        delta_p_fuel = None
        stiff_fuel = None
        if inp.p_inj_fuel_pa is not None:
            delta_p_fuel = inp.p_inj_fuel_pa - pc
            stiff_fuel = (delta_p_fuel / pc) * 100.0 if pc > 0 else None

        # Gate G-PROP-06: Injector Stiffness Safety Gate
        stiffness_safe = None
        if stiff_ox is not None or stiff_fuel is not None:
            ox_ok = (stiff_ox >= cls.MIN_INJECTOR_STIFFNESS_PCT) if stiff_ox is not None else True
            fuel_ok = (stiff_fuel >= cls.MIN_INJECTOR_STIFFNESS_PCT) if stiff_fuel is not None else True
            stiffness_safe = bool(ox_ok and fuel_ok)
            gates.append(
                PropulsionGateCheck(
                    gate_id="G-PROP-06",
                    gate_name="Injector Acoustic Stiffness Margin",
                    passed=stiffness_safe,
                    detail=(
                        f"Ox stiff={stiff_ox:.1f}%, Fuel stiff={stiff_fuel:.1f}% "
                        f"(Threshold: >={cls.MIN_INJECTOR_STIFFNESS_PCT}%)"
                        if (stiff_ox is not None and stiff_fuel is not None)
                        else "Partial manifold data provided."
                    ),
                )
            )

        all_passed = all(g.passed for g in gates)

        return RocketPropulsionMetrics(
            total_mass_flow_kg_s=float(m_total),
            mixture_ratio_of=float(of_ratio),
            c_star_actual_m_s=float(c_star),
            c_star_efficiency_pct=float(c_star_eff) if c_star_eff is not None else None,
            thrust_coefficient_cf=float(cf),
            specific_impulse_s=float(isp),
            effective_exhaust_velocity_m_s=float(c_eff),
            delta_p_ox_pa=float(delta_p_ox) if delta_p_ox is not None else None,
            delta_p_fuel_pa=float(delta_p_fuel) if delta_p_fuel is not None else None,
            stiffness_ratio_ox_pct=float(stiff_ox) if stiff_ox is not None else None,
            stiffness_ratio_fuel_pct=float(stiff_fuel) if stiff_fuel is not None else None,
            injector_stiffness_safe=stiffness_safe,
            gates=gates,
            all_gates_passed=all_passed,
        )

    @classmethod
    def evaluate_arrays(
        cls,
        pc_pa: np.ndarray,
        throat_area_m2: float,
        thrust_n: np.ndarray,
        m_ox_kg_s: np.ndarray,
        m_fuel_kg_s: np.ndarray,
        c_star_theo_m_s: float | None = None,
    ) -> dict[str, np.ndarray]:
        """
        High-throughput vectorised array evaluation for complete hot-fire time series.
        """
        m_total = m_ox_kg_s + m_fuel_kg_s
        with np.errstate(divide="ignore", invalid="ignore"):
            of_ratio = np.where(m_fuel_kg_s > 0, m_ox_kg_s / m_fuel_kg_s, np.nan)
            c_star = np.where(m_total > 0, (pc_pa * throat_area_m2) / m_total, np.nan)
            cf = np.where(pc_pa * throat_area_m2 > 0, thrust_n / (pc_pa * throat_area_m2), np.nan)
            isp = np.where(m_total > 0, thrust_n / (m_total * cls.STANDARD_G0), np.nan)
            c_eff = isp * cls.STANDARD_G0
            c_star_eff = ((c_star / c_star_theo_m_s) * 100.0) if c_star_theo_m_s else np.full_like(c_star, np.nan)

        return {
            "total_mass_flow_kg_s": m_total,
            "mixture_ratio_of": of_ratio,
            "c_star_actual_m_s": c_star,
            "c_star_efficiency_pct": c_star_eff,
            "thrust_coefficient_cf": cf,
            "specific_impulse_s": isp,
            "effective_exhaust_velocity_m_s": c_eff,
        }
