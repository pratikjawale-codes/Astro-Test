"""Automated Unit Tests for Cryogenic Metrology & Callendar-Van Dusen Engine (Gap 4).

Verifies:
- IEC 60751 Callendar-Van Dusen forward and inverse conversion (PT100, PT1000)
- Cryogenic temperature accuracy for LOX (~90 K), LCH4 (~112 K), LN2 (~77 K)
- Newton-Raphson convergence on 4th-order sub-zero CVD polynomial
- Propellant feedline chilldown phase detection (WARM -> CHILLING -> STEADY_LIQUID)
- Vectorised high-throughput array evaluation
- G-CRYO-01 through G-CRYO-03 validity gates
"""

import math
import numpy as np
import pytest

from astra_test.contracts.cryogenic import (
    CallendarVanDusenConfig,
    ChilldownPhase,
    ChilldownStatus,
    CryogenicFluid,
    RTDModelType,
    RTDTemperatureResult,
)
from astra_test.analytics.cryogenic_engine import CryogenicEngine


class TestCryogenicEngine:
    """Verification suite for CryogenicEngine."""

    def test_pt100_standard_calibration_points(self):
        """Verifies standard IEC 60751 calibration points at 0°C and 100°C."""
        # 0°C Ice point -> exactly 100.000 Ohms
        r_0 = CryogenicEngine.temperature_to_resistance(0.0)
        assert r_0 == pytest.approx(100.0, rel=1e-5)
        res_0 = CryogenicEngine.resistance_to_temperature(100.0)
        assert res_0.temp_celsius == pytest.approx(0.0, abs=1e-4)
        assert res_0.temp_kelvin == pytest.approx(273.15, abs=1e-4)
        assert res_0.all_gates_passed is True

        # 100°C Steam point -> standard IEC 60751 resistance: 138.5055 Ohms
        r_100 = CryogenicEngine.temperature_to_resistance(100.0)
        assert r_100 == pytest.approx(138.5055, rel=1e-4)
        res_100 = CryogenicEngine.resistance_to_temperature(r_100)
        assert res_100.temp_celsius == pytest.approx(100.0, abs=1e-4)
        assert res_100.temp_kelvin == pytest.approx(373.15, abs=1e-4)

    def test_pt100_cryogenic_sub_zero_newton_inversion(self):
        """Verifies cryogenic liquid temperatures: LN2 (~77 K), LOX (~90 K), LCH4 (~112 K)."""
        test_points = [
            ("LN2", 77.36, -195.79),     # Liquid Nitrogen
            ("LOX", 90.19, -182.96),     # Liquid Oxygen
            ("LCH4", 111.66, -161.49),   # Liquid Methane
            ("DRY_ICE", 194.65, -78.50), # Solid CO2
        ]

        for name, expected_k, t_c in test_points:
            # 1. Forward CVD with full cryogenic C coefficient
            r_val = CryogenicEngine.temperature_to_resistance(t_c)
            assert r_val < 100.0, f"Cryogenic resistance for {name} must be < 100 Ohms"

            # 2. Invert back via Newton-Raphson
            res = CryogenicEngine.resistance_to_temperature(r_val)
            assert res.temp_celsius == pytest.approx(t_c, abs=1e-3), f"Failed for {name}"
            assert res.temp_kelvin == pytest.approx(expected_k, abs=1e-3), f"Failed for {name}"
            assert res.iterations_used >= 1
            assert res.residual_ohms < 1e-5
            assert res.all_gates_passed is True

    def test_pt1000_scaling(self):
        """Verifies PT1000 sensor conversion is exactly 10x scaled resistance of PT100."""
        t_target = -182.96  # LOX temperature
        r_pt100 = CryogenicEngine.temperature_to_resistance(t_target, rtd_type=RTDModelType.PT100)
        r_pt1000 = CryogenicEngine.temperature_to_resistance(t_target, rtd_type=RTDModelType.PT1000)

        assert r_pt1000 == pytest.approx(10.0 * r_pt100, rel=1e-5)

        # Inversion of PT1000
        res = CryogenicEngine.resistance_to_temperature(r_pt1000, rtd_type=RTDModelType.PT1000)
        assert res.temp_celsius == pytest.approx(t_target, abs=1e-3)

    def test_feedline_chilldown_phases(self):
        """Verifies propellant line chilldown transitions: WARM -> CHILLING -> STEADY_LIQUID."""
        # Timeline:
        # 0s to 5s: Ambient warm line at 295 K
        # 5s to 15s: Rapid LOX transient (chilling) down from 295 K to 90 K
        # 15s to 25s: Steady liquid hold at ~90.2 K
        times = np.linspace(0.0, 25.0, 250)

        t_profile = np.zeros_like(times)
        for i, t in enumerate(times):
            if t < 5.0:
                t_profile[i] = 295.0
            elif t < 15.0:
                # Fast chill slope: -20.5 K/s
                t_profile[i] = 295.0 - ((t - 5.0) / 10.0) * (295.0 - 90.2)
            else:
                # Flat steady liquid with small micro-noise
                t_profile[i] = 90.2 + 0.1 * math.sin(t)

        # At t = 3.0s: Line is WARM
        idx_warm = np.where(times <= 3.0)[0]
        stat_warm = CryogenicEngine.evaluate_chilldown(
            timestamps_s=times[idx_warm],
            temperatures_k=t_profile[idx_warm],
            fluid=CryogenicFluid.LOX,
        )
        assert stat_warm.phase == ChilldownPhase.WARM
        assert stat_warm.chilldown_complete is False

        # At t = 10.0s: Line is in active CHILLING transient
        idx_chill = np.where(times <= 10.0)[0]
        stat_chill = CryogenicEngine.evaluate_chilldown(
            timestamps_s=times[idx_chill],
            temperatures_k=t_profile[idx_chill],
            fluid=CryogenicFluid.LOX,
        )
        assert stat_chill.phase in (ChilldownPhase.WARM, ChilldownPhase.CHILLING)
        assert stat_chill.chilldown_complete is False

        # At t = 24.0s: Line has been steady at 90.2 K for 9.0s (> 5.0s hold) -> STEADY_LIQUID & COMPLETE
        idx_steady = np.where(times <= 24.0)[0]
        stat_steady = CryogenicEngine.evaluate_chilldown(
            timestamps_s=times[idx_steady],
            temperatures_k=t_profile[idx_steady],
            fluid=CryogenicFluid.LOX,
            required_hold_s=5.0,
        )
        assert stat_steady.phase == ChilldownPhase.STEADY_LIQUID
        assert stat_steady.hold_duration_achieved_s >= 5.0
        assert stat_steady.chilldown_complete is True

    def test_vectorized_rtd_array_evaluation(self):
        """Validates high-throughput vectorized NumPy conversion across mixed temperature regimes."""
        temps_true_c = np.linspace(-200.0, 150.0, 351)
        r_inputs = np.array([CryogenicEngine.temperature_to_resistance(tc) for tc in temps_true_c])

        # Vectorized evaluation
        temps_calc_k = CryogenicEngine.evaluate_rtd_arrays(r_inputs, rtd_type=RTDModelType.PT100)

        expected_k = temps_true_c + 273.15
        assert np.allclose(temps_calc_k, expected_k, atol=1e-3)

    def test_gate_rejection_on_invalid_resistance(self):
        """Verifies that non-positive or non-finite resistances fail Gate G-CRYO-01."""
        res_neg = CryogenicEngine.resistance_to_temperature(-10.0)
        assert res_neg.all_gates_passed is False
        g1 = next(g for g in res_neg.gates if g.gate_id == "G-CRYO-01")
        assert g1.passed is False
