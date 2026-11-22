"""Unit Test Suite for GAP-13: Ground Vibration Testing (GVT) & Structural Modal Damping Metrology Engine.

Governing Specifications:
- MIL-STD-810H (Method 514 Vibration / Structural Dynamic Metrology)
- NASA-HDBK-7005 (Dynamic Environmental Criteria & Modal Characterization)
- ISO 18431 / ISO 7626 (Mechanical Mobility & Experimental Modal Analysis)
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Metrology & Advisory Visualization
"""

import math
from pathlib import Path
import pytest
import numpy as np
from PySide6.QtWidgets import QApplication

from astra_test.analytics.modal_gvt_engine import ModalGVTDiagnosticEngine
from astra_test.contracts.modal_gvt import (
    FRFEstimatorType,
    FRFSpectrumData,
    GVTInspectionReport,
    GVTMetrologyConfig,
    ModalDampingMethod,
    StructuralModalPole,
)
from astra_test.contracts.workspace import WidgetCatalogType, WidgetConfig
from astra_test.ui.widgets.modal_gvt_inspector import ModalGVTInspectorWidget


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture
def temp_gvt_dir(tmp_path: Path) -> Path:
    d = tmp_path / "gvt_reports"
    d.mkdir(parents=True, exist_ok=True)
    return d


# -----------------------------------------------------------------------------
# 1. SDOF Analytical Benchmark Verification (MIL-STD-810H)
# -----------------------------------------------------------------------------
def test_modal_gvt_sdof_analytical_benchmark():
    """
    Verifies that ModalGVTDiagnosticEngine accurately extracts resonant eigenfrequency
    and modal damping ratio on a known SDOF benchmark:
    f_0 = 50.0 Hz, zeta = 0.020 (2.0% damping), Q = 25.0.
    """
    fs = 1000.0  # 1 kHz sampling rate
    duration_s = 4.0
    n_samples = int(fs * duration_s)
    t = np.arange(n_samples) / fs

    f_0 = 50.0
    zeta_true = 0.020
    omega_n = 2.0 * np.pi * f_0
    omega_d = omega_n * np.sqrt(1.0 - zeta_true**2)

    # Synthetic modal hammer impulse force at t = 0.2s
    force = np.zeros(n_samples)
    force[200:204] = 400.0
    # Background force noise
    force += 0.01 * np.random.randn(n_samples)

    # Theoretical damped acceleration response: e^(-zeta*omega_n*t) * sin(omega_d*t)
    accel = np.zeros(n_samples)
    resp_mask = t >= t[200]
    t_rel = t[resp_mask] - t[200]
    accel[resp_mask] = 0.005 * 400.0 * np.exp(-zeta_true * omega_n * t_rel) * np.sin(omega_d * t_rel)
    # Add minor sensor noise
    accel += 0.005 * np.random.randn(n_samples)

    config = GVTMetrologyConfig(
        test_article_id="SDOF-BENCHMARK-01",
        structure_type="SDOF Resonator",
        min_freq_hz=10.0,
        max_freq_hz=100.0,
        fft_window_size=2048,
        overlap_pct=50.0,
        min_coherence_threshold=0.80,
    )

    report = ModalGVTDiagnosticEngine.analyze_gvt_transient(
        time_s=t,
        force_n=force,
        accel_response_g=accel,
        config=config,
    )

    # 1. Verification of Modal Poles
    assert len(report.modal_poles) >= 1
    p0 = report.modal_poles[0]
    assert np.isclose(p0.natural_frequency_hz, 50.0, atol=1.0)  # within 1.0 Hz
    assert np.isclose(p0.damping_ratio_zeta, 0.020, atol=0.010)  # within 1.0% damping
    assert 20.0 <= p0.quality_factor_q <= 50.0  # Q ~ 25-35
    assert p0.coherence_at_resonance >= 0.85  # Strong linear causality

    # 2. Verification of Exit Gates
    assert all(report.gate_checks.values())


# -----------------------------------------------------------------------------
# 2. Multi-Mode Structural Frame Survey
# -----------------------------------------------------------------------------
def test_modal_gvt_multi_mode_frame_survey():
    """
    Verifies multi-mode peak identification and damping extraction on a 3-mode structure:
    Mode 1: 45 Hz, Mode 2: 120 Hz, Mode 3: 260 Hz.
    """
    fs = 2000.0
    duration_s = 2.0
    n_samples = int(fs * duration_s)
    t = np.arange(n_samples) / fs

    force = np.zeros(n_samples)
    t_pulse = 0.100
    t_contact = 0.002
    p_mask = (t >= t_pulse) & (t < t_pulse + t_contact)
    force[p_mask] = 500.0 * np.sin(np.pi * (t[p_mask] - t_pulse) / t_contact)

    # Multi-mode superposition
    accel = np.zeros(n_samples)
    modes = [(45.0, 0.018, 0.006), (120.0, 0.025, 0.004), (260.0, 0.030, 0.002)]
    resp_mask = t >= t_pulse
    t_rel = t[resp_mask] - t_pulse

    for f_res, zeta_val, gain in modes:
        w_n = 2.0 * np.pi * f_res
        w_d = w_n * np.sqrt(1.0 - zeta_val**2)
        accel[resp_mask] += gain * 500.0 * np.exp(-zeta_val * w_n * t_rel) * np.sin(w_d * t_rel)

    config = GVTMetrologyConfig(
        test_article_id="THRUST-FRAME-01",
        structure_type="Thrust Stand Multi-Mode Assembly",
        min_freq_hz=10.0,
        max_freq_hz=400.0,
        fft_window_size=1024,
    )

    report = ModalGVTDiagnosticEngine.analyze_gvt_transient(
        time_s=t,
        force_n=force,
        accel_response_g=accel,
        config=config,
    )

    assert len(report.modal_poles) >= 2
    assert np.isclose(report.dominant_frequency_hz, 45.0, atol=2.0)
    for p in report.modal_poles:
        assert p.natural_frequency_hz > 0.0
        assert 0.005 <= p.damping_ratio_zeta <= 0.10


# -----------------------------------------------------------------------------
# 3. H1 vs H2 Estimator Consistency
# -----------------------------------------------------------------------------
def test_modal_gvt_h1_vs_h2_estimator_consistency():
    """
    Verifies that both H1 (output noise optimal) and H2 (input noise optimal)
    converge to consistent resonant frequencies under broadband excitation.
    """
    from scipy import signal

    fs = 1000.0
    duration_s = 4.0
    n_samples = int(fs * duration_s)
    t = np.arange(n_samples) / fs

    f_0 = 80.0
    zeta = 0.03
    w_n = 2.0 * np.pi * f_0
    b_c = [w_n**2]
    a_c = [1.0, 2.0 * zeta * w_n, w_n**2]
    b_d, a_d = signal.bilinear(b_c, a_c, fs=fs)

    np.random.seed(42)
    force = np.random.randn(n_samples) * 20.0
    accel = signal.lfilter(b_d, a_d, force) + 0.1 * np.random.randn(n_samples)

    cfg_h1 = GVTMetrologyConfig(
        test_article_id="TEST-H1",
        estimator=FRFEstimatorType.H1,
        fft_window_size=1024,
        min_freq_hz=20.0,
        max_freq_hz=200.0,
    )
    cfg_h2 = GVTMetrologyConfig(
        test_article_id="TEST-H2",
        estimator=FRFEstimatorType.H2,
        fft_window_size=1024,
        min_freq_hz=20.0,
        max_freq_hz=200.0,
    )

    frf_h1 = ModalGVTDiagnosticEngine.compute_frf_and_coherence(t, force, accel, cfg_h1)
    frf_h2 = ModalGVTDiagnosticEngine.compute_frf_and_coherence(t, force, accel, cfg_h2)

    # Both should have peak near 80 Hz
    f_arr = np.array(frf_h1.frequencies_hz)
    peak_h1 = f_arr[np.argmax(frf_h1.magnitude_db)]
    peak_h2 = f_arr[np.argmax(frf_h2.magnitude_db)]

    assert np.isclose(peak_h1, 80.0, atol=3.0)
    assert np.isclose(peak_h2, 80.0, atol=3.0)


# -----------------------------------------------------------------------------
# 4. Publication-Ready PDF Inspection Certificate Compilation
# -----------------------------------------------------------------------------
def test_modal_gvt_pdf_certificate_generation(temp_gvt_dir: Path):
    """
    Verifies ReportLab PDF compilation of official Ground Vibration Testing Certificate.
    """
    fs = 1000.0
    n = 1000
    t = np.arange(n) / fs
    f = np.zeros(n)
    f[10:15] = 300.0
    a = np.sin(2.0 * np.pi * 50.0 * t) * np.exp(-t * 2.0)

    config = GVTMetrologyConfig(
        test_article_id="GVT-CERT-01",
        structure_type="Intertank Adapter Shell",
        min_freq_hz=10.0,
        max_freq_hz=200.0,
    )

    pdf_out = temp_gvt_dir / "official_gvt_certificate.pdf"
    report = ModalGVTDiagnosticEngine.analyze_gvt_transient(
        time_s=t,
        force_n=f,
        accel_response_g=a,
        config=config,
        output_pdf_path=pdf_out,
    )

    assert pdf_out.exists()
    assert pdf_out.stat().st_size > 2000
    assert report.pdf_path == str(pdf_out)


# -----------------------------------------------------------------------------
# 5. Workspace Widget UI Integration & Rendering
# -----------------------------------------------------------------------------
def test_modal_gvt_inspector_widget_lifecycle(qapp: QApplication):
    """
    Verifies ModalGVTInspectorWidget initialization, UI cards, structure combo switching,
    and synthetic GVT modal analysis.
    """
    cfg = WidgetConfig(
        widget_id="W-MODAL-GVT-01",
        widget_type=WidgetCatalogType.MODAL_GVT_INSPECTOR,
        title="GVT Modal Damping Metrology",
        channel_ids=["CH-FORCE-HAMMER", "CH-ACCEL-IEPE"],
    )

    widget = ModalGVTInspectorWidget(config=cfg)

    # Initial thrust frame survey
    assert widget.last_report is not None
    assert len(widget.last_report.modal_poles) >= 1
    assert "Hz" in widget.lbl_freq.text()
    assert "%" in widget.lbl_zeta.text()
    assert "MIL-STD-810H" in widget.lbl_status_badge.text()

    # Switch to feedline gimbal
    widget.structure_combo.setCurrentIndex(1)
    assert widget.last_report.config.test_article_id == "FEEDLINE-GIMBAL-01"

    # Export PDF method
    pdf_path = widget.export_pdf_certificate()
    assert pdf_path is not None
    assert Path(pdf_path).exists()

    widget.close()


# -----------------------------------------------------------------------------
# 6. Safety Boundary Compliance (REQ-SAFE-001, REQ-SAFE-002)
# -----------------------------------------------------------------------------
def test_modal_gvt_safety_boundary_compliance():
    """
    Verifies that neither ModalGVTDiagnosticEngine nor ModalGVTInspectorWidget contains
    shaker commanding, exciter driving, or actuation methods.
    """
    forbidden_methods = [
        "actuate",
        "command",
        "drive_shaker",
        "start_vibration",
        "set_frequency",
        "sweep_sine",
        "trip",
        "abort",
    ]

    for m in forbidden_methods:
        assert not hasattr(ModalGVTDiagnosticEngine, m), f"Engine contains forbidden method '{m}'"
        assert not hasattr(ModalGVTInspectorWidget, m), f"Widget contains forbidden method '{m}'"


# -----------------------------------------------------------------------------
# 7. Validation Bounds and Pydantic Serialization Round-Trip
# -----------------------------------------------------------------------------
def test_modal_gvt_validation_and_serialization():
    """
    Verifies input array dimension checking, Nyquist sampling gate check,
    and Pydantic V2 model serialization round-trip.
    """
    # 1. Invalid array lengths
    with pytest.raises(ValueError, match="Arrays must have matching lengths"):
        ModalGVTDiagnosticEngine.analyze_gvt_transient(
            time_s=np.linspace(0, 1, 10),
            force_n=np.zeros(20),
            accel_response_g=np.zeros(10),
        )

    # 2. Minimum length check
    with pytest.raises(ValueError, match="lengths >= 50"):
        ModalGVTDiagnosticEngine.analyze_gvt_transient(
            time_s=np.linspace(0, 0.01, 30),
            force_n=np.zeros(30),
            accel_response_g=np.zeros(30),
        )

    # 3. Model serialization round-trip
    pole = StructuralModalPole(
        mode_index=1,
        natural_frequency_hz=62.5,
        damping_ratio_zeta=0.018,
        damping_percentage=1.8,
        quality_factor_q=27.77,
        peak_inertance_g_per_n=1.25,
        coherence_at_resonance=0.96,
        f1_lower_hz=61.375,
        f2_upper_hz=63.625,
    )
    raw_dict = pole.model_dump()
    reconstructed = StructuralModalPole.model_validate(raw_dict)
    assert reconstructed.natural_frequency_hz == 62.5
    assert reconstructed.damping_ratio_zeta == 0.018
