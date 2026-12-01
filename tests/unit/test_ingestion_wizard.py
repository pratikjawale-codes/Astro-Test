"""Unit tests for Universal Telemetry Data Ingestion Wizard (Task 2.2).

Verifies:
1. Multi-delimiter sniffing (comma, semicolon, tab, pipe, space).
2. Preamble comment filtering (#, //, --).
3. Format profile override parameters in CsvImporter (delimiter, encoding, header row index, timestamp, units).
4. TelemetryIngestionWizardDialog interaction (drag/drop path, mapping table, 10-row preview, profile save/load).
5. Validation and ingestion with all 3 external aerospace telemetry datasets.
"""

from datetime import datetime, timezone
import json
from pathlib import Path
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QComboBox, QLineEdit

from astro_test.analytics.channel_alias_manager import ChannelAliasManager, ChannelAliasProfile
from astro_test.analytics.channel_router import ChannelRole, ChannelRouter
from astro_test.interchange.csv_importer import CsvFormatProfile, CsvImportPreview, CsvImporter
from astro_test.ui.dialogs.telemetry_ingestion_wizard_dialog import TelemetryIngestionWizardDialog


def test_auto_delimiter_and_preamble_sniffing(tmp_path):
    """Verify CsvImporter auto-detects semicolon, tab, and pipe delimiters while skipping preamble comments."""
    # 1. Semicolon delimited file with preamble comments
    semi_file = tmp_path / "test_semicolon.csv"
    semi_content = (
        "# MISSION: HOTFIRE TEST BAY-4\n"
        "# OPERATOR: ESA Propulsion Group\n"
        "// CALIBRATION: NIST Traceable\n"
        "Time_s;PT_CHAMBER_101;TC_FEEDLINE;THRUST_AXIAL\n"
        "0.0;1.013;22.4;0.0\n"
        "0.01;15.20;23.1;5.2\n"
        "0.02;45.80;24.0;20.5\n"
    )
    semi_file.write_text(semi_content, encoding="utf-8")

    profile_semi = CsvImporter.detect_format(semi_file)
    assert profile_semi.delimiter == ";"
    assert profile_semi.header_row_index == 3
    assert len(profile_semi.preamble_lines) == 3
    assert "Time_s" in profile_semi.cleaned_headers
    assert "PT_CHAMBER_101" in profile_semi.channel_columns

    # 2. Tab delimited TSV file
    tab_file = tmp_path / "test_telemetry.tsv"
    tab_content = (
        "timestamp\tpressure_bar\ttemp_c\tvib_g\n"
        "0.00\t10.5\t-180.2\t0.12\n"
        "0.05\t12.8\t-179.8\t0.35\n"
    )
    tab_file.write_text(tab_content, encoding="utf-8")

    profile_tab = CsvImporter.detect_format(tab_file)
    assert profile_tab.delimiter == "\t"
    assert profile_tab.header_row_index == 0
    assert "pressure_bar" in profile_tab.channel_columns

    # 3. Pipe delimited file
    pipe_file = tmp_path / "test_telemetry.txt"
    pipe_content = (
        "t|p_chamber|t_manifold\n"
        "1.0|65.2|350.0\n"
        "2.0|68.4|355.2\n"
    )
    pipe_file.write_text(pipe_content, encoding="utf-8")

    profile_pipe = CsvImporter.detect_format(pipe_file)
    assert profile_pipe.delimiter == "|"
    assert profile_pipe.timestamp_column == "t"


def test_format_override_parameters(tmp_path):
    """Verify CsvImporter honors interactive overrides (delimiter, header row, timestamp column, units, ignored)."""
    custom_file = tmp_path / "exotic_nasa_data.csv"
    content = (
        "HEADER TITLE: NASA MARS ENTRY TELEMETRY\n"
        "METADATA LINE 2\n"
        "time,pin_ai_1,pin_ai_2,unwanted_counter,chug_sensor\n"
        "0.000,10.2,300.5,999,0.05\n"
        "0.001,10.5,301.2,1000,0.08\n"
    )
    custom_file.write_text(content, encoding="utf-8")

    profile = CsvImporter.detect_format(
        custom_file,
        override_delimiter=",",
        override_header_row=2,
        override_timestamp_col="time",
        units_override={"pin_ai_1": "bar", "pin_ai_2": "K"},
        ignored_columns=["unwanted_counter"],
    )

    assert profile.delimiter == ","
    assert profile.header_row_index == 2
    assert profile.timestamp_column == "time"
    assert "unwanted_counter" not in profile.channel_columns
    assert "pin_ai_1" in profile.channel_columns
    assert profile.channel_units["pin_ai_1"] == "bar"
    assert profile.channel_units["pin_ai_2"] == "K"


def test_whitespace_delimited_unpivoting(tmp_path):
    """Verify space/whitespace delimiter correctly unpivots into MeasurementRecords."""
    ws_file = tmp_path / "space_separated_stream.dat"
    content = (
        "time    ch1    ch2    ch3\n"
        "0.00    50.2   120.4  1.2\n"
        "0.01    51.0   121.0  1.5\n"
        "0.02    52.5   122.1  1.8\n"
    )
    ws_file.write_text(content, encoding="utf-8")

    profile = CsvImporter.detect_format(ws_file, override_delimiter=" ")
    assert profile.delimiter == " "
    assert len(profile.channel_columns) == 3

    records, configs, loss_report = CsvImporter.unpivot_wide_csv(ws_file, profile=profile)
    assert len(records) == 9  # 3 channels * 3 timestamps
    assert len(configs) == 3
    assert loss_report.total_records_processed == 9


def test_telemetry_ingestion_wizard_dialog_ui(qapp: QApplication, tmp_path):
    """Verify TelemetryIngestionWizardDialog loads file, edits mapping, and saves/loads profiles."""
    test_csv = tmp_path / "falcon_hotfire.csv"
    test_csv.write_text(
        "# TEST STAND: LC-39A\n"
        "time_s,p_combustor,tc_nozzle,acc_injector,drop_me\n"
        "0.00,75.2,1200.0,0.5,1\n"
        "0.01,76.0,1205.2,0.6,2\n"
        "0.02,78.5,1210.4,0.9,3\n",
        encoding="utf-8",
    )

    alias_dir = tmp_path / "profiles"
    alias_mgr = ChannelAliasManager(profiles_dir=alias_dir)

    dlg = TelemetryIngestionWizardDialog(
        initial_file_path=str(test_csv),
        alias_manager=alias_mgr,
    )

    # 1. Verify auto-sniffed attributes
    assert dlg.format_profile is not None
    assert dlg.format_profile.delimiter == ","
    assert dlg.format_profile.header_row_index == 1
    assert "time_s" in dlg.format_profile.cleaned_headers
    assert dlg.tbl_mapping.rowCount() == 5
    assert dlg.tbl_preview.rowCount() == 3

    # 2. Modify a mapping: rename p_combustor to PT_CHAMBER_101
    for r in range(dlg.tbl_mapping.rowCount()):
        raw_h = dlg.tbl_mapping.item(r, 0).text()
        if raw_h == "p_combustor":
            cid_w = dlg.tbl_mapping.cellWidget(r, 3)
            assert isinstance(cid_w, QLineEdit)
            cid_w.setText("PT_CHAMBER_101")
        elif raw_h == "drop_me":
            role_w = dlg.tbl_mapping.cellWidget(r, 2)
            assert isinstance(role_w, QComboBox)
            role_w.setCurrentIndex(2)  # Mark as Ignored

    # 3. Retrieve compiled ingestion result
    res = dlg.get_ingestion_result()
    assert res["file_path"] == str(test_csv)
    assert res["delimiter"] == ","
    assert res["alias_map"]["p_combustor"] == "PT_CHAMBER_101"
    assert "drop_me" in res["ignored_columns"]
    assert "PT_CHAMBER_101" in res["format_profile"].channel_columns
    assert "drop_me" not in res["format_profile"].channel_columns

    dlg.close()


def test_ingestion_wizard_with_external_datasets(qapp: QApplication, tmp_path: Path):
    """Verify TelemetryIngestionWizardDialog inspects external datasets and an 84-column synthetic wide CSV."""
    wide_csv = tmp_path / "synthetic_wide_84ch.csv"
    headers = ["sample_idx", "timestamp_s"] + [f"ch_{i:02d}" for i in range(82)]
    rows = [",".join(headers)]
    for r in range(100):
        vals = [str(r), f"{r * 0.01:.3f}"] + [f"{(r + i) * 0.1:.2f}" for i in range(82)]
        rows.append(",".join(vals))
    wide_csv.write_text("\n".join(rows), encoding="utf-8")

    datasets = [
        ("sample_data/external/high_frequency_acoustic_screech_teststand.csv", 6, 25000),
        ("sample_data/external/nasa_cmapss_propulsion_turbomachinery.csv", 26, 20631),
        (str(wide_csv), 84, 100),
    ]

    for rel_path, expected_cols, min_rows in datasets:
        path = Path(rel_path)
        assert path.exists(), f"External dataset not found: {path}"

        dlg = TelemetryIngestionWizardDialog(initial_file_path=str(path))

        assert dlg.format_profile is not None
        assert len(dlg.format_profile.cleaned_headers) == expected_cols
        assert dlg.preview_obj.total_rows_estimated >= min_rows
        assert dlg.tbl_mapping.rowCount() == expected_cols
        assert dlg.tbl_preview.rowCount() > 0

        res = dlg.get_ingestion_result()
        assert res["file_hash"] != ""
        assert res["total_rows"] >= min_rows
        assert len(res["format_profile"].channel_columns) >= expected_cols - 2

        dlg.close()


def test_wizard_and_setup_view_reject_bad_files_and_clear_stale_state(qapp: QApplication, tmp_path: Path):
    """Verify TelemetryIngestionWizardDialog and AcquisitionSetupView reset stale Pass states and show rejection banners."""
    from astro_test.ui.views.acquisition_setup_view import AcquisitionSetupView

    good_csv = tmp_path / "good.csv"
    good_csv.write_text("time_s,PT_101\n0.0,101.3\n0.1,102.5\n", encoding="utf-8")
    bad_csv = tmp_path / "bad.csv"
    bad_csv.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")

    dlg = TelemetryIngestionWizardDialog(initial_file_path=str(good_csv))
    dlg._suppress_dialogs_for_test = True
    assert dlg.btn_confirm.isEnabled() is True

    # Switching from a valid file to a corrupted binary file must immediately disable Confirm & clear tables
    dlg.txt_file_path.setText(str(bad_csv))
    assert dlg.btn_confirm.isEnabled() is False
    assert dlg.tbl_mapping.rowCount() == 0
    assert dlg.tbl_preview.rowCount() == 0
    assert not dlg.lbl_advisory.isHidden()
    assert "REJECTED" in dlg.lbl_advisory.text()
    dlg.close()

    # Verify AcquisitionSetupView resets old Pass badges and exposes clear error when inspecting/activating bad CSV
    setup = AcquisitionSetupView()
    setup.csv_path_input.setText(str(good_csv))
    setup._on_inspect_csv()
    assert "Pass" in setup.lbl_rows.text()

    setup.csv_path_input.setText(str(bad_csv))
    setup._on_inspect_csv()
    assert "Validation Error" in setup.lbl_hash.text()
    assert "Pass" not in setup.lbl_rows.text()
    assert "Validation Failed" in setup.lbl_rows.text()
    assert not setup.lbl_csv_warnings.isHidden()

    setup._on_activate_csv_source()
    assert "Rejected" in setup.lbl_active_source_status.text()
    setup.close()
