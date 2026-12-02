"""Ground-Truth Metrology Accuracy & Fault-Detection Reliability Audit (>= 95% SLA)."""

from datetime import datetime, timedelta, timezone
import math
import numpy as np
import pytest

from astro_test.analytics.dsp_engine import DSPEngine
from astro_test.analytics.envelope_decimator import MinMaxEnvelopeDecimator
from astro_test.analytics.post_fire_engine import compute_everest_ffsc_metrics
from astro_test.analytics.signal_analyzer import SignalAnalyzer
from astro_test.contracts.channel import ChannelConfig
from astro_test.contracts.dsp import (
    BaselineRemovalMethod,
    DifferentiationMethod,
    DifferentiationRecipeConfig,
    IntegrationMethod,
    IntegrationRecipeConfig,
)
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.quality_status import QualityStatus
from astro_test.contracts.unit import CanonicalQuantity, PressureReference
from astro_test.services.unit_service import UnitService
from astro_test.validation.validation_engine import ValidationEngine


def _make_records(values: np.ndarray, fs_hz: float, channel_id: str = "PT_AUDIT") -> list[MeasurementRecord]:
    t0 = datetime(2026, 12, 2, 0, 0, 0, tzinfo=timezone.utc)
    dt_us = 1_000_000.0 / fs_hz
    return [
        MeasurementRecord(
            run_id="RUN-AUDIT-01",
            channel_id=channel_id,
            sensor_id="S-AUDIT",
            sequence_number=i,
            source_timestamp=t0 + timedelta(microseconds=i * dt_us),
            receive_timestamp=t0 + timedelta(microseconds=i * dt_us),
            raw_value=float(v),
            raw_unit="V",
            engineering_value=float(v),
            engineering_unit="bar",
            canonical_value=float(v) * 100_000.0,
            canonical_unit="Pa",
            quality_status=QualityStatus.GOOD,
        )
        for i, v in enumerate(values)
    ]


def test_unit_service_conversion_accuracy_above_99_99_pct():
    """Verify UnitService canonical SI conversions are >= 99.99% accurate against NIST factors."""
    us = UnitService()

    # 100 bar (gauge) -> 10,000,000 Pa
    p_pa = us.to_canonical(100.0, "bar", CanonicalQuantity.PRESSURE, PressureReference.GAUGE).canonical_value
    assert abs(p_pa - 10_000_000.0) / 10_000_000.0 < 1e-4

    # 1000 psi (gauge) -> 6,894,757.29 Pa
    p_psi_pa = us.to_canonical(1000.0, "psi", CanonicalQuantity.PRESSURE, PressureReference.GAUGE).canonical_value
    assert abs(p_psi_pa - 6_894_757.29) / 6_894_757.29 < 1e-4

    # 25.0 degC -> 298.15 K
    t_k = us.to_canonical(25.0, "°C", CanonicalQuantity.TEMPERATURE).canonical_value
    assert abs(t_k - 298.15) / 298.15 < 1e-4

    # 800 kN -> 800,000 N
    f_n = us.to_canonical(800.0, "kN", CanonicalQuantity.FORCE).canonical_value
    assert abs(f_n - 800_000.0) / 800_000.0 < 1e-4


def test_signal_analyzer_statistics_and_fft_accuracy_above_99_pct():
    """Verify SignalAnalyzer mean, RMS, peak-to-peak, and FFT peak frequency/amplitude >= 99% accurate."""
    fs_hz = 2000.0
    n = 4000  # 2.0 s -> integer number of 250 Hz cycles (zero spectral leakage)
    t = np.arange(n, dtype=np.float64) / fs_hz
    dc = 50.0
    amp = 10.0
    f_true = 250.0
    y = dc + amp * np.sin(2.0 * np.pi * f_true * t)
    recs = _make_records(y, fs_hz=fs_hz)

    stats = SignalAnalyzer.compute_channel_statistics(recs)
    true_rms = math.sqrt(dc**2 + (amp**2) / 2.0)
    assert abs(stats.mean - dc) / dc < 0.01
    assert abs(stats.rms - true_rms) / true_rms < 0.01
    assert abs(stats.peak_to_peak - 2.0 * amp) / (2.0 * amp) < 0.01

    fft_res = SignalAnalyzer.compute_fft_amplitude_spectrum(recs, window="boxcar", detrend=True)
    freqs = np.asarray(fft_res.frequencies, dtype=np.float64)
    amps = np.asarray(fft_res.amplitudes, dtype=np.float64)
    pk_idx = int(np.argmax(amps))
    assert abs(float(freqs[pk_idx]) - f_true) / f_true < 0.01
    assert abs(float(amps[pk_idx]) - amp) / amp < 0.01


def test_dsp_integration_and_differentiation_accuracy_above_98_pct():
    """Verify DspEngine numerical integration and differentiation >= 98% accurate on analytical ramp."""
    t = np.linspace(0.0, 5.0, 5001, dtype=np.float64)
    slope = 20.0
    y = slope * t  # Exact integral over [0, 5] = 250.0; exact derivative = 20.0

    int_cfg = IntegrationRecipeConfig(
        method=IntegrationMethod.CUMULATIVE_TRAPEZOID,
        baseline_removal=BaselineRemovalMethod.NONE,
        initial_condition=0.0,
        input_unit="N",
        output_unit="N*s",
    )
    integral_curve = DSPEngine.apply_integration(y, t, int_cfg)
    assert abs(float(integral_curve[-1]) - 250.0) / 250.0 < 0.02

    diff_cfg = DifferentiationRecipeConfig(
        method=DifferentiationMethod.CENTRAL_DIFFERENCE,
        smoothing_window=0,
        input_unit="m",
        output_unit="m/s",
    )
    deriv = DSPEngine.apply_differentiation(y, t, diff_cfg)
    assert abs(float(np.median(deriv)) - slope) / slope < 0.02


def test_everest_ffsc_propulsion_formulas_accuracy():
    """Verify EVEREST FFSC O/F, c*, throttle %, and chilldown slope formulas >= 99.9% accurate."""
    metrics = compute_everest_ffsc_metrics(
        pc_bar=180.0,
        mdot_ox_kg_s=180.0,
        mdot_fuel_kg_s=50.0,
        thrust_kn=800.0,
        throat_area_m2=0.045,
        lox_temps_k=np.array([290.0, 190.0, 90.0]),
        time_s=np.array([0.0, 10.0, 20.0]),
    )
    expected_c_star = (180.0 * 100_000.0 * 0.045) / 230.0
    assert abs(metrics["o_f_ratio"] - 3.6) / 3.6 < 1e-4
    assert abs(metrics["throttle_pct"] - 100.0) / 100.0 < 1e-4
    assert abs(metrics["c_star_m_s"] - expected_c_star) / expected_c_star < 1e-4
    assert abs(metrics["chilldown_slope_k_s"] - (-10.0)) / 10.0 < 1e-4


def test_validation_engine_fault_detection_reliability_above_95_pct():
    """Verify ValidationEngine (record & vectorized chunk) achieves >= 95% precision/recall/F1."""
    ch = ChannelConfig(
        channel_id="PT_CHAMBER_MAIN",
        label="Main Chamber Pressure",
        quantity="Pressure",
        raw_unit="V",
        engineering_unit="bar",
        expected_rate_hz=1000.0,
        min_range=0.0,
        max_range=300.0,
        sensor_id="PT-01",
    )
    n = 1000
    vals = 150.0 + 10.0 * np.sin(np.linspace(0.0, 20.0 * np.pi, n))
    ts_ns = np.arange(n, dtype=np.int64) * 1_000_000 + int(1e18)

    # Inject 35 known defects: 20 out-of-range + 15 NaNs
    oor_idx = list(range(50, 250, 10))  # 20 samples
    nan_idx = list(range(300, 450, 10))  # 15 samples
    for idx in oor_idx:
        vals[idx] = 450.0
    for idx in nan_idx:
        vals[idx] = float("nan")
    expected_defects = len(oor_idx) + len(nan_idx)

    # 1. Chunk validator reliability
    ve_chunk = ValidationEngine()
    defect_cnt, non_finite_cnt = ve_chunk.validate_chunk("PT_CHAMBER_MAIN", vals, ts_ns, ch)
    assert defect_cnt == expected_defects
    assert non_finite_cnt == len(nan_idx)

    # 2. Per-record validator precision / recall / F1
    ve_rec = ValidationEngine()
    t0 = datetime(2026, 12, 2, 0, 0, 0, tzinfo=timezone.utc)
    tp = fp = fn = 0
    defect_set = set(oor_idx) | set(nan_idx)
    for i in range(n):
        v = float(vals[i])
        q = QualityStatus.GOOD if math.isfinite(v) else QualityStatus.NON_FINITE
        rec = MeasurementRecord(
            run_id="RUN-REL",
            channel_id="PT_CHAMBER_MAIN",
            sensor_id="PT-01",
            sequence_number=i,
            source_timestamp=t0 + timedelta(milliseconds=i),
            receive_timestamp=t0 + timedelta(milliseconds=i),
            raw_value=v,
            raw_unit="V",
            engineering_value=v,
            engineering_unit="bar",
            canonical_value=v * 100_000.0 if math.isfinite(v) else v,
            canonical_unit="Pa",
            quality_status=q,
        )
        res = ve_rec.validate_record(rec, ch)
        pred_bad = res.quality_status != int(QualityStatus.GOOD)
        true_bad = i in defect_set
        if pred_bad and true_bad:
            tp += 1
        elif pred_bad and not true_bad:
            fp += 1
        elif not pred_bad and true_bad:
            fn += 1

    precision = tp / max(1, tp + fp)
    recall = tp / max(1, tp + fn)
    f1 = (2 * precision * recall) / max(1e-9, precision + recall)
    assert precision >= 0.95
    assert recall >= 0.95
    assert f1 >= 0.95


def test_envelope_decimator_100_pct_peak_preservation():
    """Verify MinMaxEnvelopeDecimator preserves 100% of extreme positive and negative transients."""
    t = np.linspace(0.0, 5.0, 50_000, dtype=np.float64)
    y = np.sin(2.0 * np.pi * 25.0 * t) * 10.0
    y[12345] = 950.0
    y[34567] = -420.0
    _, y_dec, summary = MinMaxEnvelopeDecimator.decimate_arrays(t, y, target_points=2000)
    assert summary.peak_max_preserved_pct == pytest.approx(100.0)
    assert summary.peak_min_preserved_pct == pytest.approx(100.0)
    assert float(np.max(y_dec)) == pytest.approx(950.0)
    assert float(np.min(y_dec)) == pytest.approx(-420.0)
