"""Deterministic Combustion Instability & Acoustic Frequency Tracker Engine (Gap 2).

Governing Specifications:
- NASA SP-194: Liquid Rocket Engine Combustion Instability
- Harrje & Reardon: 'Liquid Propellant Rocket Combustion Instability'
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Advisory Safety Analysis

Evaluates:
- Peak-to-peak dynamic pressure fluctuation delta_P_pk_pk
- Fluctuation ratio (delta_P_pk_pk / steady_Pc) * 100% relative to 5.0% warning threshold
- Spectral energy decomposition across Chugging (10-150 Hz), Buzzing (150-1000 Hz),
  and Screech (1000-25000+ Hz, 1T, 2T, 1L acoustic cavity modes)
- Theoretical acoustic chamber cavity mode estimation (1L, 2L, 1T, 2T, 1R)
- G-INSTAB-01 through G-INSTAB-04 physical validity gates
"""

import math
from typing import Any, Optional
import numpy as np

from astra_test.contracts.combustion_instability import (
    CombustionInstabilityConfig,
    CombustionInstabilityReport,
    InstabilityBandMetrics,
    InstabilityGateCheck,
    InstabilityRegime,
    InstabilitySeverity,
)


class CombustionInstabilityEngine:
    """
    Real-time and batch acoustic combustion instability tracker.
    Performs spectral energy decomposition and peak resonant mode tracking.
    """

    @classmethod
    def evaluate_window(
        cls,
        p_prime_pa: np.ndarray,
        sampling_rate_hz: float,
        steady_pc_pa: float,
        channel_id: str = "PT-DYNAMIC-01",
        config: Optional[CombustionInstabilityConfig] = None,
    ) -> CombustionInstabilityReport:
        """
        Analyzes a window of high-frequency dynamic pressure telemetry.
        """
        cfg = config or CombustionInstabilityConfig()
        gates: list[InstabilityGateCheck] = []

        # Gate G-INSTAB-01: Sampling Rate Finiteness & Nyquist Adequacy
        fs_ok = (
            not math.isnan(sampling_rate_hz)
            and not math.isinf(sampling_rate_hz)
            and sampling_rate_hz >= 200.0
        )
        gates.append(
            InstabilityGateCheck(
                gate_id="G-INSTAB-01",
                gate_name="Sampling Rate Sufficiency",
                passed=fs_ok,
                detail=f"fs={sampling_rate_hz:.1f} Hz (minimum: 200 Hz)" if fs_ok else "Sampling rate invalid.",
            )
        )

        # Gate G-INSTAB-02: Steady Chamber Pressure Validity
        pc_ok = (
            not math.isnan(steady_pc_pa)
            and not math.isinf(steady_pc_pa)
            and steady_pc_pa > 0.0
        )
        gates.append(
            InstabilityGateCheck(
                gate_id="G-INSTAB-02",
                gate_name="Steady Chamber Pressure Finiteness",
                passed=pc_ok,
                detail=f"Pc={steady_pc_pa:.1f} Pa" if pc_ok else "Steady Pc non-positive or non-finite.",
            )
        )

        # Gate G-INSTAB-03: Sample Count Adequacy
        n_samples = len(p_prime_pa) if p_prime_pa is not None else 0
        n_ok = n_samples >= 64
        gates.append(
            InstabilityGateCheck(
                gate_id="G-INSTAB-03",
                gate_name="Sample Window Length",
                passed=n_ok,
                detail=f"N={n_samples} samples (minimum: 64)" if n_ok else "Insufficient samples.",
            )
        )

        # Gate G-INSTAB-04: Finite Data & Signal Activity
        finite_data = bool(np.all(np.isfinite(p_prime_pa))) if n_samples > 0 else False
        has_variance = float(np.var(p_prime_pa)) > 1e-12 if (n_samples > 0 and finite_data) else False
        sig_ok = finite_data and has_variance
        gates.append(
            InstabilityGateCheck(
                gate_id="G-INSTAB-04",
                gate_name="Signal Finiteness & Dynamic Variance",
                passed=sig_ok,
                detail="Signal finite with active variance" if sig_ok else "Signal contains NaN/Inf or is flatlined.",
            )
        )

        all_passed = all(g.passed for g in gates)

        if not all_passed:
            # Safe degraded return when gates fail
            return CombustionInstabilityReport(
                channel_id=channel_id,
                sampling_rate_hz=float(sampling_rate_hz),
                steady_pc_pa=float(steady_pc_pa),
                delta_p_pk_pk_pa=0.0,
                fluctuation_ratio_pct=0.0,
                overall_rms_pa=0.0,
                dominant_frequency_hz=None,
                dominant_amplitude_pa=None,
                primary_regime=InstabilityRegime.STABLE,
                severity=InstabilitySeverity.NOMINAL,
                warning_active=False,
                bands=[],
                gates=gates,
                all_gates_passed=False,
            )

        # Remove any lingering DC offset so p_dyn is purely dynamic
        p_dyn = p_prime_pa - np.mean(p_prime_pa)
        p_pk_pk = float(np.ptp(p_dyn))
        overall_rms = float(np.sqrt(np.mean(p_dyn**2)))
        ratio_pct = (p_pk_pk / steady_pc_pa) * 100.0

        # Frequency spectrum via single-sided FFT with Hann window
        window = np.hanning(n_samples)
        coherent_gain = np.mean(window)
        fft_raw = np.fft.rfft(p_dyn * window)
        freqs = np.fft.rfftfreq(n_samples, d=1.0 / sampling_rate_hz)
        amplitudes = (np.abs(fft_raw) * 2.0) / (n_samples * coherent_gain)

        nyquist_hz = sampling_rate_hz / 2.0

        # Band Decompositions
        band_configs = [
            ("CHUG", cfg.chug_band_hz[0], min(cfg.chug_band_hz[1], nyquist_hz)),
            ("BUZZ", cfg.buzz_band_hz[0], min(cfg.buzz_band_hz[1], nyquist_hz)),
            ("SCREECH", cfg.screech_band_min_hz, nyquist_hz),
        ]

        band_results: list[InstabilityBandMetrics] = []
        band_peaks: dict[str, tuple[float, float, float]] = {}  # name -> (rms, peak_f, peak_amp)

        for b_name, f_min, f_max in band_configs:
            if f_min >= nyquist_hz or f_min >= f_max:
                continue
            idx = np.where((freqs >= f_min) & (freqs < f_max))[0]
            if len(idx) == 0:
                continue

            b_freqs = freqs[idx]
            b_amps = amplitudes[idx]
            max_i = int(np.argmax(b_amps))
            pk_freq = float(b_freqs[max_i])
            pk_amp = float(b_amps[max_i])

            # Band RMS: sqrt(sum(amp^2 / 2)) for single-sided sinusoids
            b_rms = float(np.sqrt(np.sum(b_amps**2) / 2.0))

            band_metrics = InstabilityBandMetrics(
                band_name=b_name,
                freq_min_hz=float(f_min),
                freq_max_hz=float(f_max),
                rms_pressure_pa=b_rms,
                peak_frequency_hz=pk_freq,
                peak_amplitude_pa=pk_amp,
            )
            band_results.append(band_metrics)
            band_peaks[b_name] = (b_rms, pk_freq, pk_amp)

        # Global dominant resonant frequency across valid active bands
        dominant_freq = None
        dominant_amp = None
        if len(band_results) > 0:
            highest_band = max(band_results, key=lambda b: (b.peak_amplitude_pa or 0.0))
            dominant_freq = highest_band.peak_frequency_hz
            dominant_amp = highest_band.peak_amplitude_pa

        # Severity Determination
        if ratio_pct >= cfg.critical_threshold_pct:
            severity = InstabilitySeverity.CRITICAL
        elif ratio_pct >= cfg.warning_threshold_pct:
            severity = InstabilitySeverity.WARNING
        elif ratio_pct >= 3.0:
            severity = InstabilitySeverity.ELEVATED
        else:
            severity = InstabilitySeverity.NOMINAL

        warning_active = ratio_pct >= cfg.warning_threshold_pct

        # Regime Identification
        if not warning_active:
            primary_regime = InstabilityRegime.STABLE
        else:
            # Count which bands have significant energy (> 30% of total RMS)
            elevated_bands = [
                b.band_name
                for b in band_results
                if b.rms_pressure_pa >= (0.35 * overall_rms)
            ]
            if len(elevated_bands) > 1:
                primary_regime = InstabilityRegime.MULTI_BAND
            elif len(elevated_bands) == 1:
                reg_name = elevated_bands[0]
                if reg_name == "CHUG":
                    primary_regime = InstabilityRegime.CHUGGING
                elif reg_name == "BUZZ":
                    primary_regime = InstabilityRegime.BUZZING
                else:
                    primary_regime = InstabilityRegime.SCREECH
            else:
                # Fallback to the band with the highest amplitude peak
                if dominant_freq is not None:
                    if dominant_freq < cfg.chug_band_hz[1]:
                        primary_regime = InstabilityRegime.CHUGGING
                    elif dominant_freq < cfg.buzz_band_hz[1]:
                        primary_regime = InstabilityRegime.BUZZING
                    else:
                        primary_regime = InstabilityRegime.SCREECH
                else:
                    primary_regime = InstabilityRegime.STABLE

        return CombustionInstabilityReport(
            channel_id=channel_id,
            sampling_rate_hz=float(sampling_rate_hz),
            steady_pc_pa=float(steady_pc_pa),
            delta_p_pk_pk_pa=p_pk_pk,
            fluctuation_ratio_pct=ratio_pct,
            overall_rms_pa=overall_rms,
            dominant_frequency_hz=dominant_freq,
            dominant_amplitude_pa=dominant_amp,
            primary_regime=primary_regime,
            severity=severity,
            warning_active=warning_active,
            bands=band_results,
            gates=gates,
            all_gates_passed=True,
        )

    @classmethod
    def estimate_acoustic_cavity_modes(
        cls,
        chamber_length_m: float,
        chamber_diam_m: float,
        speed_of_sound_m_s: float = 1100.0,
    ) -> dict[str, float]:
        """
        Estimates theoretical acoustic resonance frequencies of a cylindrical chamber cavity.
        Governed by Bessel functions and acoustic wave equations (NASA SP-194):
        - 1L (First Longitudinal): f = a / (2 * L)
        - 2L (Second Longitudinal): f = a / L
        - 1T (First Tangential): f = (1.841 * a) / (pi * D)
        - 2T (Second Tangential): f = (3.054 * a) / (pi * D)
        - 1R (First Radial): f = (3.832 * a) / (pi * D)
        """
        if chamber_length_m <= 0 or chamber_diam_m <= 0 or speed_of_sound_m_s <= 0:
            raise ValueError("Dimensions and speed of sound must be strictly positive.")

        a = speed_of_sound_m_s
        l_c = chamber_length_m
        d_c = chamber_diam_m

        f_1l = a / (2.0 * l_c)
        f_2l = a / l_c
        f_1t = (1.841 * a) / (math.pi * d_c)
        f_2t = (3.054 * a) / (math.pi * d_c)
        f_1r = (3.832 * a) / (math.pi * d_c)

        return {
            "1L_first_longitudinal_hz": float(f_1l),
            "2L_second_longitudinal_hz": float(f_2l),
            "1T_first_tangential_hz": float(f_1t),
            "2T_second_tangential_hz": float(f_2t),
            "1R_first_radial_hz": float(f_1r),
        }
