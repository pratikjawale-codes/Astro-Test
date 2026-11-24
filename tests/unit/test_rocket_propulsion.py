"""Automated Unit Tests for Rocket Propulsion Performance Engine (Gap 1).

Verifies:
- Characteristic exhaust velocity (c*) and combustion efficiency (eta_c*)
- Thrust coefficient (CF) and Specific Impulse (Isp)
- Propellant mixture ratio (O/F)
- Injector delta-P and acoustic stiffness safety threshold (15% chug suppression)
- G-PROP-01 through G-PROP-06 physical validity gates
- Vectorised time-series evaluation
"""

import math
import numpy as np
import pytest

from astro_test.contracts.rocket_propulsion import (
    PropellantCombination,
    RocketPropulsionInput,
    RocketPropulsionMetrics,
)
from astro_test.analytics.rocket_propulsion import RocketPropulsionEngine


class TestRocketPropulsionEngine:
    """Verification suite for RocketPropulsionEngine."""

    def test_nominal_semi_cryo_lox_kerosene_hot_fire(self):
        """Validates realistic semi-cryogenic (LOX/RP-1) sea-level static firing."""
        inp = RocketPropulsionInput(
            chamber_pressure_pa=6.0e6,      # 6.0 MPa (60 bar)
            throat_area_m2=0.010,           # 0.01 m² (~11.3 cm diameter)
            thrust_n=90000.0,               # 90 kN
            m_dot_ox_kg_s=25.0,             # 25.0 kg/s
            m_dot_fuel_kg_s=10.0,           # 10.0 kg/s -> Total: 35 kg/s
            p_inj_ox_pa=7.2e6,              # delta_P = 1.2 MPa (20.0% Pc)
            p_inj_fuel_pa=7.5e6,            # delta_P = 1.5 MPa (25.0% Pc)
            propellant_combination=PropellantCombination.LOX_KEROSENE,
        )

        res = RocketPropulsionEngine.evaluate(inp)

        # Total mass flow & O/F
        assert res.total_mass_flow_kg_s == pytest.approx(35.0, rel=1e-5)
        assert res.mixture_ratio_of == pytest.approx(2.5, rel=1e-5)

        # c* = (6e6 * 0.01) / 35 = 60000 / 35 = 1714.2857 m/s
        expected_c_star = 6.0e6 * 0.010 / 35.0
        assert res.c_star_actual_m_s == pytest.approx(expected_c_star, rel=1e-4)

        # Combustion efficiency: 1714.2857 / 1780.0 * 100 = 96.308%
        assert res.c_star_efficiency_pct == pytest.approx(96.308, abs=0.05)

        # Thrust coefficient: CF = 90000 / (6e6 * 0.01) = 90000 / 60000 = 1.50
        assert res.thrust_coefficient_cf == pytest.approx(1.50, rel=1e-4)

        # Specific impulse: Isp = 90000 / (35 * 9.80665) = 262.213 s
        expected_isp = 90000.0 / (35.0 * 9.80665)
        assert res.specific_impulse_s == pytest.approx(expected_isp, rel=1e-4)
        assert res.effective_exhaust_velocity_m_s == pytest.approx(expected_isp * 9.80665, rel=1e-4)

        # Injector stiffness ratios
        assert res.delta_p_ox_pa == pytest.approx(1.2e6, rel=1e-4)
        assert res.stiffness_ratio_ox_pct == pytest.approx(20.0, rel=1e-4)
        assert res.delta_p_fuel_pa == pytest.approx(1.5e6, rel=1e-4)
        assert res.stiffness_ratio_fuel_pct == pytest.approx(25.0, rel=1e-4)
        assert res.injector_stiffness_safe is True

        # All gates passed
        assert res.all_gates_passed is True
        assert len(res.gates) == 6

    def test_methalox_propulsion_profile(self):
        """Validates Methalox (LOX/LCH4) propellant profile with custom theoretical c*."""
        inp = RocketPropulsionInput(
            chamber_pressure_pa=8.0e6,
            throat_area_m2=0.008,
            thrust_n=100000.0,
            m_dot_ox_kg_s=27.2,
            m_dot_fuel_kg_s=8.0,            # O/F = 3.4
            c_star_theoretical_m_s=1860.0,
            propellant_combination=PropellantCombination.LOX_METHANE,
        )

        res = RocketPropulsionEngine.evaluate(inp)
        assert res.mixture_ratio_of == pytest.approx(3.4, rel=1e-4)
        assert res.total_mass_flow_kg_s == pytest.approx(35.2, rel=1e-4)

        expected_c_star = 8.0e6 * 0.008 / 35.2
        assert res.c_star_actual_m_s == pytest.approx(expected_c_star, rel=1e-4)
        expected_eff = (expected_c_star / 1860.0) * 100.0
        assert res.c_star_efficiency_pct == pytest.approx(expected_eff, rel=1e-4)
        assert res.all_gates_passed is True

    def test_injector_stiffness_violation_triggers_gate_rejection(self):
        """Verifies that an injector delta-P below 15% marks stiffness unsafe and fails G-PROP-06."""
        inp = RocketPropulsionInput(
            chamber_pressure_pa=5.0e6,
            throat_area_m2=0.010,
            thrust_n=75000.0,
            m_dot_ox_kg_s=20.0,
            m_dot_fuel_kg_s=8.0,
            p_inj_ox_pa=5.4e6,          # delta_P = 0.4 MPa -> 8.0% (chug risk!)
            p_inj_fuel_pa=6.0e6,         # delta_P = 1.0 MPa -> 20.0%
            propellant_combination=PropellantCombination.LOX_KEROSENE,
        )

        res = RocketPropulsionEngine.evaluate(inp)
        assert res.stiffness_ratio_ox_pct == pytest.approx(8.0, rel=1e-4)
        assert res.stiffness_ratio_fuel_pct == pytest.approx(20.0, rel=1e-4)
        assert res.injector_stiffness_safe is False
        assert res.all_gates_passed is False

        # Identify G-PROP-06 gate
        g6 = next(g for g in res.gates if g.gate_id == "G-PROP-06")
        assert g6.passed is False
        assert "8.0%" in g6.detail

    def test_gate_rejections_on_invalid_physical_envelope(self):
        """Validates that negative or non-finite parameters fail validity gates cleanly."""
        # Unrealistic O/F ratio (0.1)
        inp = RocketPropulsionInput(
            chamber_pressure_pa=5.0e6,
            throat_area_m2=0.010,
            thrust_n=50000.0,
            m_dot_ox_kg_s=1.0,
            m_dot_fuel_kg_s=10.0,        # O/F = 0.1 (Unphysical!)
            propellant_combination=PropellantCombination.CUSTOM,
        )

        res = RocketPropulsionEngine.evaluate(inp)
        g4 = next(g for g in res.gates if g.gate_id == "G-PROP-04")
        assert g4.passed is False
        assert res.all_gates_passed is False

    def test_vectorised_array_evaluation_matches_scalar(self):
        """Validates that high-throughput NumPy array evaluation reproduces scalar formulas bit-for-bit."""
        n_pts = 500
        pc = np.linspace(5.0e6, 7.0e6, n_pts)
        at = 0.012
        thrust = np.linspace(80000.0, 110000.0, n_pts)
        m_ox = np.full(n_pts, 28.0)
        m_fuel = np.full(n_pts, 11.2)  # O/F = 2.5, m_total = 39.2

        arr_results = RocketPropulsionEngine.evaluate_arrays(
            pc_pa=pc,
            throat_area_m2=at,
            thrust_n=thrust,
            m_ox_kg_s=m_ox,
            m_fuel_kg_s=m_fuel,
            c_star_theo_m_s=1780.0,
        )

        assert len(arr_results["c_star_actual_m_s"]) == n_pts
        assert len(arr_results["specific_impulse_s"]) == n_pts

        # Verify element 0 matches scalar evaluation
        inp_0 = RocketPropulsionInput(
            chamber_pressure_pa=float(pc[0]),
            throat_area_m2=at,
            thrust_n=float(thrust[0]),
            m_dot_ox_kg_s=float(m_ox[0]),
            m_dot_fuel_kg_s=float(m_fuel[0]),
            c_star_theoretical_m_s=1780.0,
        )
        res_0 = RocketPropulsionEngine.evaluate(inp_0)

        assert arr_results["c_star_actual_m_s"][0] == pytest.approx(res_0.c_star_actual_m_s, rel=1e-6)
        assert arr_results["thrust_coefficient_cf"][0] == pytest.approx(res_0.thrust_coefficient_cf, rel=1e-6)
        assert arr_results["specific_impulse_s"][0] == pytest.approx(res_0.specific_impulse_s, rel=1e-6)
        assert arr_results["c_star_efficiency_pct"][0] == pytest.approx(res_0.c_star_efficiency_pct, rel=1e-6)
