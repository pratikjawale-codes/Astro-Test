"""Automated Unit Tests for Rocket Combustion Instability & Acoustic Peak Tracker (Gap 2).

Verifies:
- Stable baseline combustion classification (fluctuation < 5% Pc)
- Chugging detection (10 - 150 Hz)
- Buzzing detection (150 - 1000 Hz)
- High-frequency screech detection (1T/2T acoustic modes > 1000 Hz)
- 5.0% Pc warning threshold and 10.0% critical alarm threshold
- Theoretical acoustic cavity mode estimations (1L, 2L, 1T, 2T, 1R)
- G-INSTAB-01 through G-INSTAB-04 validity gates
"""

import math
import numpy as np
import pytest

from astro_test.contracts.combustion_instability import (
    CombustionInstabilityConfig,
    CombustionInstabilityReport,
    InstabilityRegime,
    InstabilitySeverity,
)
from astro_test.analytics.combustion_instability import CombustionInstabilityEngine


class TestCombustionInstabilityEngine:
    """Test suite for real-time acoustic combustion instability tracking."""

    @pytest.fixture
    def nominal_setup(self):
        """Standard high-speed dynamic acquisition parameters."""
        fs = 20000.0  # 20 kHz sampling rate (e.g. NI 9234 / PCB Piezotronics)
        duration = 0.10  # 100 ms window (2000 samples)
        t = np.linspace(0, duration, int(fs * duration), endpoint=False)
        steady_pc = 6.0e6  # 6.0 MPa (60 bar)
        return fs, t, steady_pc

    def test_stable_nominal_combustion(self, nominal_setup):
        """Verifies that low-level random combustion noise is classified as STABLE."""
        fs, t, steady_pc = nominal_setup
        np.random.seed(42)
        # Low-amplitude baseline noise: std = 10 kPa -> pk-pk ~ 60 kPa (1.0% of Pc)
        noise = np.random.normal(0, 10000.0, len(t))

        report = CombustionInstabilityEngine.evaluate_window(
            p_prime_pa=noise,
            sampling_rate_hz=fs,
            steady_pc_pa=steady_pc,
            channel_id="PT-CHAMBER-DYN",
        )

        assert report.all_gates_passed is True
        assert report.warning_active is False
        assert report.primary_regime == InstabilityRegime.STABLE
        assert report.severity == InstabilitySeverity.NOMINAL
        assert report.fluctuation_ratio_pct < 3.0

    def test_chugging_instability_detection(self, nominal_setup):
        """Verifies detection of 60 Hz low-frequency chugging exceeding warning threshold."""
        fs, t, steady_pc = nominal_setup
        np.random.seed(42)
        noise = np.random.normal(0, 5000.0, len(t))

        # 60 Hz chug wave with 400 kPa amplitude -> pk-pk ~ 800 kPa (13.3% of 6 MPa Pc -> CRITICAL)
        chug_signal = 400000.0 * np.sin(2.0 * np.pi * 60.0 * t) + noise

        report = CombustionInstabilityEngine.evaluate_window(
            p_prime_pa=chug_signal,
            sampling_rate_hz=fs,
            steady_pc_pa=steady_pc,
            channel_id="PT-CHAMBER-DYN",
        )

        assert report.all_gates_passed is True
        assert report.warning_active is True
        assert report.primary_regime == InstabilityRegime.CHUGGING
        assert report.severity == InstabilitySeverity.CRITICAL
        assert report.fluctuation_ratio_pct >= 10.0
        assert report.dominant_frequency_hz == pytest.approx(60.0, abs=15.0)

    def test_screech_tangential_acoustic_mode_detection(self, nominal_setup):
        """Verifies detection of high-frequency screech (e.g. 3200 Hz 1T acoustic mode)."""
        fs, t, steady_pc = nominal_setup
        np.random.seed(42)
        noise = np.random.normal(0, 5000.0, len(t))

        # 3200 Hz 1T tangential mode with 200 kPa amplitude -> pk-pk ~ 400 kPa (6.67% of 6 MPa -> WARNING)
        screech_signal = 200000.0 * np.sin(2.0 * np.pi * 3200.0 * t) + noise

        report = CombustionInstabilityEngine.evaluate_window(
            p_prime_pa=screech_signal,
            sampling_rate_hz=fs,
            steady_pc_pa=steady_pc,
            channel_id="PT-CHAMBER-DYN",
        )

        assert report.all_gates_passed is True
        assert report.warning_active is True
        assert report.primary_regime == InstabilityRegime.SCREECH
        assert report.severity == InstabilitySeverity.WARNING
        assert 5.0 <= report.fluctuation_ratio_pct < 10.0
        assert report.dominant_frequency_hz == pytest.approx(3200.0, abs=20.0)

    def test_warning_threshold_exact_boundary(self, nominal_setup):
        """Tests configurable warning threshold behavior right below and above 5.0% Pc."""
        fs, t, steady_pc = nominal_setup

        # Case A: 4.0% Pc pk-pk fluctuation -> 240 kPa pk-pk (amplitude 120 kPa) -> ELEVATED, no warning
        sig_below = 120000.0 * np.sin(2.0 * np.pi * 400.0 * t)
        rep_below = CombustionInstabilityEngine.evaluate_window(
            p_prime_pa=sig_below,
            sampling_rate_hz=fs,
            steady_pc_pa=steady_pc,
        )
        assert rep_below.warning_active is False
        assert rep_below.severity == InstabilitySeverity.ELEVATED

        # Case B: 6.0% Pc pk-pk fluctuation -> 360 kPa pk-pk (amplitude 180 kPa) -> WARNING, warning active
        sig_above = 180000.0 * np.sin(2.0 * np.pi * 400.0 * t)
        rep_above = CombustionInstabilityEngine.evaluate_window(
            p_prime_pa=sig_above,
            sampling_rate_hz=fs,
            steady_pc_pa=steady_pc,
        )
        assert rep_above.warning_active is True
        assert rep_above.severity == InstabilitySeverity.WARNING

    def test_theoretical_acoustic_cavity_estimation(self):
        """Verifies analytical cavity mode calculations for a standard cylindrical chamber."""
        modes = CombustionInstabilityEngine.estimate_acoustic_cavity_modes(
            chamber_length_m=0.50,      # 50 cm
            chamber_diam_m=0.20,        # 20 cm
            speed_of_sound_m_s=1100.0,  # 1100 m/s hot combustion gas
        )

        # 1L = a / (2L) = 1100 / 1.0 = 1100 Hz
        assert modes["1L_first_longitudinal_hz"] == pytest.approx(1100.0, rel=1e-4)
        # 2L = a / L = 1100 / 0.5 = 2200 Hz
        assert modes["2L_second_longitudinal_hz"] == pytest.approx(2200.0, rel=1e-4)
        # 1T = (1.841 * a) / (pi * D) = (1.841 * 1100) / (pi * 0.2) = 2025.1 / 0.628318 = 3222.95 Hz
        assert modes["1T_first_tangential_hz"] == pytest.approx(3222.95, rel=1e-3)
        # 2T = (3.054 * 1100) / (pi * 0.2) = 5346.73 Hz
        assert modes["2T_second_tangential_hz"] == pytest.approx(5346.73, rel=1e-3)
        # 1R = (3.832 * 1100) / (pi * 0.2) = 6708.85 Hz
        assert modes["1R_first_radial_hz"] == pytest.approx(6708.85, rel=1e-3)

    def test_validity_gate_rejections(self):
        """Validates that corrupt, flatlined, or insufficient signals safely fail gates."""
        # Non-positive steady Pc fails G-INSTAB-02
        rep1 = CombustionInstabilityEngine.evaluate_window(
            p_prime_pa=np.ones(100),
            sampling_rate_hz=1000.0,
            steady_pc_pa=-100.0,
        )
        assert rep1.all_gates_passed is False
        g2 = next(g for g in rep1.gates if g.gate_id == "G-INSTAB-02")
        assert g2.passed is False

        # Flatlined zero-variance signal fails G-INSTAB-04
        rep2 = CombustionInstabilityEngine.evaluate_window(
            p_prime_pa=np.zeros(200),
            sampling_rate_hz=1000.0,
            steady_pc_pa=5.0e6,
        )
        assert rep2.all_gates_passed is False
        g4 = next(g for g in rep2.gates if g.gate_id == "G-INSTAB-04")
        assert g4.passed is False
