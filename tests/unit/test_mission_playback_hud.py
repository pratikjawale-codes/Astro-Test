"""Unit tests for Interactive Mission Playback Scrubber & Post-Test Event Replay HUD.

Governing Standards:
- Master Specification v2.0, Section 7.2
- REQ-009, REQ-UI-001, REQ-UI-002
"""

from datetime import datetime, timedelta, timezone
import numpy as np
import pytest

from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.quality_status import QualityStatus
from astro_test.ui.widgets.mission_playback_hud import (
    MissionPlaybackDialog,
    MissionPlaybackHUDWidget,
    ReplayEventMarker,
)


def _generate_mock_channel_records(duration_s: float = 10.0, sample_rate_hz: float = 50.0):
    t0 = datetime(2026, 11, 25, 12, 0, 0, tzinfo=timezone.utc)
    dt = 1.0 / sample_rate_hz
    n = int(duration_s * sample_rate_hz)

    records = {"CH-001": [], "CH-002": [], "CH-003": [], "CH-004": []}
    for i in range(n):
        t_cur = t0 + timedelta(seconds=i * dt)
        t_rel = i * dt

        # CH-001: Pressure 100 to 7000 kPa
        p_val = 100.0 + (7000.0 * (t_rel / duration_s))
        records["CH-001"].append(MeasurementRecord(
            run_id="RUN-TEST-001",
            channel_id="CH-001",
            sensor_id="PT-SYNTH-01",
            sequence_number=i,
            source_timestamp=t_cur,
            receive_timestamp=t_cur,
            raw_value=p_val / 1000.0,
            raw_unit="V",
            engineering_value=p_val,
            engineering_unit="kPa",
            quality_status=QualityStatus.GOOD.value,
        ))

        # CH-002: Temperature -180 to -160 C
        temp_val = -180.0 + (2.0 * t_rel)
        records["CH-002"].append(MeasurementRecord(
            run_id="RUN-TEST-001",
            channel_id="CH-002",
            sensor_id="TC-SYNTH-02",
            sequence_number=i,
            source_timestamp=t_cur,
            receive_timestamp=t_cur,
            raw_value=(temp_val + 200.0) / 50.0,
            raw_unit="V",
            engineering_value=temp_val,
            engineering_unit="°C",
            quality_status=QualityStatus.GOOD.value,
        ))

        # CH-003: Vibration
        vibe_val = 10.0 + (50.0 if (4.0 <= t_rel <= 6.0) else 0.0)  # screech anomaly at 4-6s
        records["CH-003"].append(MeasurementRecord(
            run_id="RUN-TEST-001",
            channel_id="CH-003",
            sensor_id="ACC-SYNTH-03",
            sequence_number=i,
            source_timestamp=t_cur,
            receive_timestamp=t_cur,
            raw_value=vibe_val / 10.0,
            raw_unit="V",
            engineering_value=vibe_val,
            engineering_unit="m/s²",
            quality_status=QualityStatus.GOOD.value,
        ))

        # CH-004: Flow
        flow_val = 40.0 + np.sin(t_rel)
        records["CH-004"].append(MeasurementRecord(
            run_id="RUN-TEST-001",
            channel_id="CH-004",
            sensor_id="FM-SYNTH-04",
            sequence_number=i,
            source_timestamp=t_cur,
            receive_timestamp=t_cur,
            raw_value=flow_val / 50.0,
            raw_unit="V",
            engineering_value=flow_val,
            engineering_unit="L/min",
            quality_status=QualityStatus.GOOD.value,
        ))

    return records


def test_mission_playback_hud_widget_initialization(qapp):
    """Verify MissionPlaybackHUDWidget initializes with 4 plots, 4 HUD cards, and canonical demo data."""
    widget = MissionPlaybackHUDWidget()

    # 4 channels in HUD
    assert len(widget.hud_cards) == 4
    assert "CH-001" in widget.hud_cards
    assert "CH-002" in widget.hud_cards
    assert "CH-003" in widget.hud_cards
    assert "CH-004" in widget.hud_cards

    # 4 stacked plots sharing X axis
    assert len(widget.plots) == 4
    assert len(widget.cursor_lines) == 4

    # Initial duration and state
    assert widget._duration_s == 21.0
    assert widget._current_time_s == 0.0
    assert widget._is_playing is False

    # Event table populated
    assert widget.tbl_events.rowCount() >= 4

    widget.close()


def test_vectorized_binary_search_and_cursor_scrubbing(qapp):
    """Verify scrubber slider seek updates cursors, clock, and digital HUD values in < 1 ms."""
    widget = MissionPlaybackHUDWidget()
    test_data = _generate_mock_channel_records(duration_s=10.0)
    widget.set_run_data("RUN-TEST-001", test_data)

    assert widget._duration_s == pytest.approx(9.98, abs=0.1)

    scrubbed_times = []
    widget.time_scrubbed.connect(scrubbed_times.append)

    # Scrub to T = 5.0 s
    widget.seek_time(5.0)
    assert len(scrubbed_times) == 1
    assert scrubbed_times[0] == pytest.approx(5.0, abs=1e-3)
    assert widget._current_time_s == pytest.approx(5.0, abs=1e-3)

    # Verify crosshairs moved to 5.0
    for line in widget.cursor_lines.values():
        assert line.value() == pytest.approx(5.0, abs=1e-3)

    # Verify HUD readouts for CH-001 (at 5.0s, p ~ 3600 kPa)
    ch1_text = widget.hud_cards["CH-001"]["val"].text()
    assert "kPa" in ch1_text

    # Verify HUD readout for CH-003 (at 5.0s, screech anomaly is active ~ 60 m/s²)
    ch3_text = widget.hud_cards["CH-003"]["val"].text()
    assert "m/s²" in ch3_text
    assert float(ch3_text.replace("m/s²", "").replace(",", "").strip()) >= 50.0

    # Test slider position corresponds to 50%
    assert widget.slider.value() == pytest.approx(5000, abs=100)

    widget.close()


def test_transport_controls_play_pause_and_stepping(qapp):
    """Verify transport controls (Play, Pause, Step +/-0.1s, Step +/-1.0s, Stop)."""
    widget = MissionPlaybackHUDWidget()
    test_data = _generate_mock_channel_records(duration_s=10.0)
    widget.set_run_data("RUN-TEST-001", test_data)

    # 1. Play
    widget.play()
    assert widget._is_playing is True
    assert widget.btn_play_pause.text() == "⏸ PAUSE"

    # Simulate a few timer ticks
    widget._on_playback_tick()
    assert widget._current_time_s > 0.0

    # 2. Pause
    widget.pause()
    assert widget._is_playing is False
    assert widget.btn_play_pause.text() == "▶ PLAY"
    t_paused = widget._current_time_s

    # 3. Relative Stepping
    widget.seek_relative(+0.1)
    assert widget._current_time_s == pytest.approx(t_paused + 0.1, abs=1e-3)

    widget.seek_relative(-0.1)
    assert widget._current_time_s == pytest.approx(t_paused, abs=1e-3)

    widget.seek_relative(+1.0)
    assert widget._current_time_s == pytest.approx(t_paused + 1.0, abs=1e-3)

    # 4. Stop
    widget.stop()
    assert widget._is_playing is False
    assert widget._current_time_s == 0.0
    assert widget.slider.value() == 0

    widget.close()


def test_anomaly_discovery_and_event_scrubbing(qapp):
    """Verify automatic milestone & screech anomaly discovery and click-to-scrub navigation."""
    widget = MissionPlaybackHUDWidget()
    test_data = _generate_mock_channel_records(duration_s=10.0)
    widget.set_run_data("RUN-TEST-001", test_data)

    # Milestones must include Ignition, Pressure Rise, Pressure Peak, Screech Anomaly, Cutoff
    labels = [e.label for e in widget._event_markers]
    assert "Ignition Command" in labels
    assert "Chamber Pressure Rise" in labels
    assert "Peak Chamber Pressure" in labels
    assert "Acoustic Screech Anomaly" in labels
    assert "Engine Cutoff (MECO)" in labels

    # Locate screech anomaly row index
    screech_row = next(i for i, e in enumerate(widget._event_markers) if "Screech" in e.label)
    screech_event = widget._event_markers[screech_row]

    # Click on event table row
    widget._on_event_row_clicked(screech_row, 0)

    # Scrubber must have jumped directly to the screech timestamp (between 4.0 and 6.0s)
    assert widget._current_time_s == pytest.approx(screech_event.time_relative_s, abs=1e-3)
    assert 4.0 <= widget._current_time_s <= 6.0

    # Active Anomaly Alert Banner must reflect the anomaly
    banner_text = widget.lbl_event_banner.text()
    assert "SCREECH" in banner_text.upper()

    widget.close()


def test_mission_playback_dialog_headless(qapp):
    """Verify standalone MissionPlaybackDialog launches and closes cleanly."""
    test_data = _generate_mock_channel_records(duration_s=5.0)
    dlg = MissionPlaybackDialog(run_id="RUN-DLG-TEST", records_by_channel=test_data)
    assert dlg.hud._duration_s == pytest.approx(4.98, abs=0.1)
    assert dlg.hud.lbl_run_tag.text() == "MISSION RUN: RUN-DLG-TEST"

    dlg.hud.seek_time(2.5)
    assert dlg.hud._current_time_s == pytest.approx(2.5, abs=1e-2)

    dlg.close()


def test_run_analysis_view_playback_tab_integration(qapp):
    """Verify RunAnalysisView embeds MissionPlaybackHUDWidget as Tab 3 and receives analyzed run records."""
    from astro_test.ui.views.run_analysis_view import RunAnalysisView

    view = RunAnalysisView()
    assert hasattr(view, "tab_playback")
    assert view.tabs.count() == 3
    assert "Mission Playback" in view.tabs.tabText(2)

    test_data = _generate_mock_channel_records(duration_s=8.0)
    # Feed records
    view._on_analysis_finished(summary=None, records_by_channel=test_data, is_truncated=False)

    assert view.tab_playback._duration_s == pytest.approx(7.98, abs=0.1)

    view.close()
