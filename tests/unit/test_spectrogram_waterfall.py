"""Automated Verification Suite for Real-Time Spectrogram Waterfall Display (Gap 8).

Governing Specifications:
- NASA SP-194 / NASA SP-8000 Series (Combustion Instability in Liquid Rocket Motors)
- ISO 18431 / ISO 13373 (Vibration Condition Monitoring & Diagnostics)
- REQ-UI-001: Decoupled UI Rendering, 30 Hz Real-Time Plotting
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Metrology & Advisory Visualization
- Physical Validity Gates: G-SPEC-01 to G-SPEC-04
"""

from datetime import datetime, timezone
import time
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from astro_test.analytics.spectrogram_engine import SpectrogramEngine
from astro_test.contracts.measurement import MeasurementRecord, SequenceOrigin
from astro_test.contracts.quality_status import QualityStatus
from astro_test.contracts.spectrogram import (
    SpectrogramColorMap,
    SpectrogramConfig,
    SpectrogramSlice,
    SpectrogramWindowType,
)
from astro_test.contracts.workspace import WidgetCatalogType, WidgetConfig, WidgetPosition
from astro_test.ui.widgets.spectrogram_waterfall import SpectrogramWaterfallWidget


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def make_meas(channel_id: str, seq: int, val: float, unit: str = "bar", ts_ns: int | None = None) -> MeasurementRecord:
    now_utc = datetime.now(timezone.utc)
    return MeasurementRecord(
        run_id="RUN-SPEC-TEST",
        channel_id=channel_id,
        sensor_id=f"SENSOR_{channel_id}",
        source_id="TEST_SOURCE",
        sequence_number=seq,
        sequence_origin=SequenceOrigin.ADAPTER,
        source_timestamp=now_utc,
        receive_timestamp=now_utc,
        receive_monotonic_ns=ts_ns or time.monotonic_ns(),
        raw_value=float(val),
        raw_unit=unit,
        engineering_value=float(val),
        engineering_unit=unit,
        canonical_value=float(val),
        canonical_unit=unit,
        quality_status=QualityStatus.GOOD,
        acquisition_source="SPEC_TEST",
    )


# -----------------------------------------------------------------------------
# 1. Configuration & Validation Tests
# -----------------------------------------------------------------------------
def test_spectrogram_config_validation():
    """Verifies SpectrogramConfig constraints: power-of-2 nfft, overlap < nfft, Nyquist bounds."""
    # Valid default config
    cfg = SpectrogramConfig(
        channel_id="PC_DYNAMIC",
        sample_rate_hz=50000.0,
        nfft=1024,
        noverlap=512,
        history_seconds=10.0,
        freq_max_hz=25000.0,
    )
    assert cfg.nfft == 1024
    assert cfg.noverlap == 512
    assert cfg.colormap == SpectrogramColorMap.INFERNO

    # Non-power-of-2 rejected
    with pytest.raises(ValueError, match="power of 2"):
        SpectrogramConfig(nfft=1000)

    # Overlap >= nfft rejected
    with pytest.raises(ValueError, match="strictly less"):
        SpectrogramConfig(nfft=512, noverlap=512)

    # freq_max > Nyquist rejected
    with pytest.raises(ValueError, match="Nyquist"):
        SpectrogramConfig(sample_rate_hz=50000.0, freq_max_hz=30000.0)


# -----------------------------------------------------------------------------
# 2. STFT PSD Calculation & Parabolic Peak Accuracy
# -----------------------------------------------------------------------------
def test_spectrogram_engine_stft_psd_accuracy():
    """
    Synthesizes a 50 kS/s rocket signal with a prominent 500 Hz buzz mode.
    Verifies that SpectrogramEngine extracts peak frequency within 1% of true 500 Hz.
    """
    cfg = SpectrogramConfig(
        channel_id="PC_DYNAMIC",
        sample_rate_hz=50000.0,
        nfft=1024,
        noverlap=512,
        history_seconds=5.0,
        freq_max_hz=25000.0,
    )
    engine = SpectrogramEngine(cfg)

    fs = 50000.0
    duration_s = 0.1  # 5000 samples
    n_samples = int(fs * duration_s)
    t = np.arange(n_samples) / fs

    # 500 Hz buzz mode + 4000 Hz screech harmonic
    sig = 4.0 * np.sin(2.0 * np.pi * 500.0 * t) + 1.5 * np.sin(2.0 * np.pi * 4000.0 * t)

    slices = engine.add_samples(sig)
    assert len(slices) >= 5
    assert engine.total_slices_computed == len(slices)

    latest = engine.latest_slice
    assert latest is not None
    # Sub-bin parabolic interpolated peak must be very close to 500 Hz
    assert np.isclose(latest.peak_frequency_hz, 500.0, atol=3.0)
    assert latest.peak_psd_db > -20.0
    assert latest.dominant_regime == "BUZZING"


# -----------------------------------------------------------------------------
# 3. Rolling Waterfall Matrix FIFO Behavior
# -----------------------------------------------------------------------------
def test_spectrogram_waterfall_rolling_matrix_fifo():
    """Verifies that 2D matrix rolls circularly, maintaining exact time duration."""
    cfg = SpectrogramConfig(
        channel_id="ACCEL_AXIAL",
        sample_rate_hz=50000.0,
        nfft=512,
        noverlap=256,
        history_seconds=2.0,  # 2.0s history at ~5.12ms step -> ~390 slices
    )
    engine = SpectrogramEngine(cfg)
    mat = engine.matrix
    n_slices, n_bins = mat.shape
    assert n_slices > 300
    assert n_bins > 200

    # Ingest baseline
    engine.add_samples(np.zeros(2048))
    # Ingest a pulse burst
    pulse = np.ones(512) * 50.0
    engine.add_samples(pulse)

    # Verify latest row has elevated PSD compared to baseline db_min
    assert engine.matrix[-1, :].max() > cfg.db_min

    # Verify reset
    engine.reset()
    assert np.all(engine.matrix == cfg.db_min)
    assert engine.latest_slice is None


# -----------------------------------------------------------------------------
# 4. Combustion Instability Regime Classification
# -----------------------------------------------------------------------------
def test_acoustic_instability_regimes():
    """
    Verifies automatic acoustic regime categorization:
    - Chugging: 10 - 150 Hz
    - Buzzing: 150 - 1000 Hz
    - Screech: 1000 - 25000 Hz
    - Stable: No dominant tone
    """
    cfg = SpectrogramConfig(
        channel_id="PC_DYNAMIC",
        sample_rate_hz=50000.0,
        nfft=1024,
        noverlap=512,
    )
    engine = SpectrogramEngine(cfg)
    fs = 50000.0
    t = np.arange(2048) / fs

    # Case 1: Chugging at 75 Hz
    sig_chug = 5.0 * np.sin(2.0 * np.pi * 75.0 * t)
    engine.reset()
    engine.add_samples(sig_chug)
    assert engine.latest_slice.dominant_regime == "CHUGGING"

    # Case 2: Buzzing at 600 Hz
    sig_buzz = 5.0 * np.sin(2.0 * np.pi * 600.0 * t)
    engine.reset()
    engine.add_samples(sig_buzz)
    assert engine.latest_slice.dominant_regime == "BUZZING"

    # Case 3: Screech mode at 4500 Hz (1st Tangential mode)
    sig_screech = 5.0 * np.sin(2.0 * np.pi * 4500.0 * t)
    engine.reset()
    engine.add_samples(sig_screech)
    assert engine.latest_slice.dominant_regime == "SCREECH"


# -----------------------------------------------------------------------------
# 5. Physical Validity Exit Gates (G-SPEC-01 to G-SPEC-04)
# -----------------------------------------------------------------------------
def test_spectrogram_physical_gates():
    """Verifies that G-SPEC-01 to G-SPEC-04 pass successfully."""
    cfg = SpectrogramConfig(
        channel_id="PC_DYNAMIC",
        sample_rate_hz=50000.0,
        nfft=1024,
        noverlap=512,
    )
    engine = SpectrogramEngine(cfg)
    gates = engine.evaluate_gates()

    assert len(gates) == 4
    for gid, gcheck in gates.items():
        assert gcheck.passed is True, f"Gate {gid} failed: {gcheck.detail}"


# -----------------------------------------------------------------------------
# 6. SpectrogramWaterfallWidget Qt Lifecycle & GUI Interaction
# -----------------------------------------------------------------------------
def test_spectrogram_waterfall_widget_qt_lifecycle(qapp: QApplication):
    """
    Tests PySide6 SpectrogramWaterfallWidget initialization, channel switching,
    parameter modifications, sample handling, and decoupled timer refresh.
    """
    cfg = WidgetConfig(
        widget_id="W-SPECTROGRAM-01",
        widget_type=WidgetCatalogType.SPECTROGRAM_WATERFALL,
        title="Live Acoustic Spectrogram Waterfall",
        channel_ids=["PC_DYNAMIC", "INJ_OX_DYN"],
        parameters={
            "sample_rate_hz": 50000.0,
            "nfft": 1024,
            "history_seconds": 5.0,
            "colormap": "inferno",
        },
        position=WidgetPosition(dock_area="MAIN", row=0, col=0),
    )

    widget = SpectrogramWaterfallWidget(config=cfg)
    assert widget.target_channel == "PC_DYNAMIC"
    assert widget.waterfall_plot is not None
    assert widget.image_item is not None

    # Feed samples via single-record handler
    for i in range(1200):
        rec = make_meas("PC_DYNAMIC", i, 20.0 + 3.0 * np.sin(i * 0.1))
        widget.handle_measurement(rec)

    # Also test batch ingestion
    fs = 50000.0
    t_chunk = np.arange(1024) / fs
    sig_chunk = 4.0 * np.sin(2.0 * np.pi * 3200.0 * t_chunk)
    widget.feed_channel_samples("PC_DYNAMIC", sig_chunk)

    # Force GUI refresh display
    widget._refresh_display()
    assert widget.engine.latest_slice is not None
    assert "Peak:" in widget.lbl_peak_kpi.text()

    # Test combo box controls
    widget.cb_nfft.setCurrentText("512")
    assert widget.engine._nfft == 512

    widget.cb_lut.setCurrentText("viridis")
    assert widget._colormap_name == "viridis"

    widget.chk_overlay.setChecked(False)
    assert not widget.line_chug.isVisible()

    widget.chk_overlay.setChecked(True)
    assert widget.line_chug.isVisible()

    # Manual refresh
    widget.on_refresh()
    assert widget.engine.latest_slice is None

    widget.close()


# -----------------------------------------------------------------------------
# 7. Strict Safety Boundary Verification (REQ-SAFE-001 / REQ-SAFE-002)
# -----------------------------------------------------------------------------
def test_safety_boundary_compliance():
    """Verifies REQ-SAFE-001 & REQ-SAFE-002: strictly passive read-only advisory."""
    cfg = SpectrogramConfig(channel_id="PC_DYNAMIC")
    engine = SpectrogramEngine(cfg)

    prohibited = ["actuate", "command", "valve", "relay", "motor", "abort", "write_output"]
    attrs = [attr.lower() for attr in dir(engine)]
    for word in prohibited:
        assert not any(word in a for a in attrs), f"Prohibited actuation term '{word}' in SpectrogramEngine!"
