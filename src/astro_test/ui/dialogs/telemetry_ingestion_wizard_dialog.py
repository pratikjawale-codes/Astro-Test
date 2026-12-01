"""Universal Telemetry Data Ingestion Wizard Dialog for ASTRO-TEST.

Solves the multi-source external telemetry ingestion challenge:
- Auto-sniffs field delimiters (Comma, Semicolon, Tab, Pipe, Whitespace).
- Strips variable preamble metadata lines (#, //, --, /*) without operator intervention.
- Interactive column-to-channel mapping with physical domain and unit assignment.
- 10-row live verified preview table before committing ingestion.
- Full profile import/export for 1-click space agency dataset loading (NASA, ESA, ISRO, Flight Test).
"""

from datetime import datetime, timezone
import logging
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from astro_test.analytics.channel_alias_manager import (
    ChannelAliasManager,
    ChannelAliasProfile,
)
from astro_test.analytics.channel_router import ChannelRole, ChannelRouter
from astro_test.interchange.csv_importer import (
    CsvFormatProfile,
    CsvImportPreview,
    CsvImporter,
)

logger = logging.getLogger("astro_test.ui.dialogs.ingestion_wizard")


class TelemetryIngestionWizardDialog(QDialog):
    """
    Dedicated interactive wizard dialog for inspecting, configuring, and validating
    arbitrary external aerospace CSV/TSV telemetry datasets prior to live replay.
    """

    ingestion_confirmed = Signal(dict)

    DELIMITER_OPTIONS = [
        ("Comma ( , )", ","),
        ("Semicolon ( ; )", ";"),
        ("Tab ( \\t )", "\t"),
        ("Pipe ( | )", "|"),
        ("Whitespace / Space", " "),
    ]

    ENCODING_OPTIONS = [
        ("UTF-8 (Standard)", "utf-8"),
        ("UTF-8 with BOM (utf-8-sig)", "utf-8-sig"),
        ("Latin-1 (ISO-8859-1)", "latin-1"),
    ]

    PHYSICAL_DOMAINS = [
        ("Pressure", "bar", ["bar", "kPa", "psi", "MPa", "Pa", "atm"]),
        ("Temperature", "°C", ["°C", "°F", "K", "°R"]),
        ("Vibration & Accel", "g", ["g", "m/s²", "mm/s"]),
        ("Thrust & Force", "kN", ["kN", "N", "lbf"]),
        ("Mass Flow Rate", "kg/s", ["kg/s", "g/s", "lbm/s"]),
        ("Volumetric Flow", "L/min", ["L/min", "l/s", "gpm"]),
        ("Speed & Frequency", "rpm", ["rpm", "Hz", "kHz", "rad/s"]),
        ("Voltage / Electrical", "V", ["V", "mV", "mA", "A"]),
        ("General / Dimensionless", "", ["", "%", "ratio"]),
    ]

    def __init__(
        self,
        parent: QWidget | None = None,
        initial_file_path: Path | str | None = None,
        alias_manager: ChannelAliasManager | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("ASTRO-TEST // Universal Telemetry Data Ingestion Wizard")
        self.setMinimumSize(980, 700)
        self.setAcceptDrops(True)

        self.file_path: Path | None = Path(initial_file_path) if initial_file_path else None
        self.alias_manager = alias_manager or ChannelAliasManager()
        self.preview_obj: CsvImportPreview | None = None
        self.format_profile: CsvFormatProfile | None = None

        self._build_ui()

        if self.file_path and self.file_path.exists():
            self.txt_file_path.setText(str(self.file_path))
            self._analyze_file()

    def _build_ui(self) -> None:
        self.setStyleSheet("""
            QDialog {
                background-color: #0c0d0f;
                color: #ffffff;
            }
            QLabel {
                color: #d1d5db;
                font-family: 'Segoe UI', -apple-system, sans-serif;
            }
            QLineEdit, QSpinBox {
                background-color: #141416;
                color: #ffffff;
                border: 1px solid rgba(242, 242, 242, 0.20);
                border-radius: 2px;
                padding: 5px 8px;
                font-family: 'Geist Mono', 'Consolas', monospace;
                font-size: 11.5px;
            }
            QLineEdit:focus, QSpinBox:focus {
                border-color: #ffb829;
            }
            QComboBox {
                background-color: #141416;
                color: #ffffff;
                border: 1px solid rgba(242, 242, 242, 0.20);
                border-radius: 2px;
                padding: 4px 8px;
                font-size: 11.5px;
                font-weight: 600;
            }
            QComboBox:hover {
                border-color: #ffb829;
            }
            QComboBox QAbstractItemView {
                background-color: #161618;
                color: #ffffff;
                selection-background-color: #ffb829;
                selection-color: #000000;
                border: 1px solid #333333;
            }
            QTabWidget::pane {
                border: 1px solid rgba(242, 242, 242, 0.15);
                background-color: #111215;
            }
            QTabBar::tab {
                background-color: #16171a;
                color: #9ca3af;
                padding: 8px 16px;
                font-weight: 700;
                font-size: 11px;
                letter-spacing: 0.5px;
                border-top-left-radius: 2px;
                border-top-right-radius: 2px;
                margin-right: 2px;
            }
            QTabBar::tab:selected {
                background-color: #ffb829;
                color: #000000;
            }
            QTableWidget {
                background-color: #0f1013;
                color: #ededed;
                gridline-color: rgba(242, 242, 242, 0.10);
                border: none;
                font-family: 'Geist Mono', 'Consolas', monospace;
                font-size: 11px;
            }
            QTableWidget QHeaderView::section {
                background-color: #16171b;
                color: #ffb829;
                font-weight: 700;
                font-size: 11px;
                padding: 6px;
                border: 1px solid rgba(242, 242, 242, 0.12);
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(10)

        # 1. Header Banner
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        title_box = QVBoxLayout()
        lbl_title = QLabel("UNIVERSAL TELEMETRY DATA INGESTION WIZARD")
        lbl_title.setStyleSheet("color: #ffffff; font-weight: 800; font-size: 14px; letter-spacing: 1.0px;")
        lbl_sub = QLabel("Automated Delimiter Sniffing • Preamble Cleaning • Channel Role Mapping • 10-Row Verification")
        lbl_sub.setStyleSheet("color: #9ca3af; font-size: 11px;")
        title_box.addWidget(lbl_title)
        title_box.addWidget(lbl_sub)
        header.addLayout(title_box)
        header.addStretch(1)

        badge_doc = QLabel("STANDARD SPEC: ASTRO-MASTER-002 // REV 2.0")
        badge_doc.setStyleSheet("""
            background-color: rgba(255, 184, 41, 0.08);
            color: #ffb829;
            border: 1px solid rgba(255, 184, 41, 0.35);
            padding: 4px 8px;
            font-family: 'Geist Mono', monospace;
            font-size: 10px;
            font-weight: 700;
        """)
        header.addWidget(badge_doc)
        layout.addLayout(header)

        # 2. File Selection & Fingerprint Box
        file_card = QFrame()
        file_card.setStyleSheet("background-color: #121316; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 2px;")
        file_card_layout = QVBoxLayout(file_card)
        file_card_layout.setContentsMargins(12, 10, 12, 10)
        file_card_layout.setSpacing(8)

        file_browse_row = QHBoxLayout()
        file_browse_row.setContentsMargins(0, 0, 0, 0)
        file_browse_row.addWidget(QLabel("Telemetry Source File:"))

        self.txt_file_path = QLineEdit()
        self.txt_file_path.setPlaceholderText("Select CSV, TSV, or space-separated telemetry file (or drag & drop here)...")
        self.txt_file_path.textChanged.connect(self._on_file_path_changed)
        file_browse_row.addWidget(self.txt_file_path, 1)

        self.btn_browse = QPushButton("📁 BROWSE... +")
        self.btn_browse.setStyleSheet("""
            QPushButton {
                background-color: rgba(255, 184, 41, 0.12);
                color: #ffb829;
                border: 1px solid #ffb829;
                padding: 5px 12px;
                font-weight: 700;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #ffb829;
                color: #000000;
            }
        """)
        self.btn_browse.clicked.connect(self._browse_file)
        file_browse_row.addWidget(self.btn_browse)
        file_card_layout.addLayout(file_browse_row)

        # File Badges Row
        self.badges_layout = QHBoxLayout()
        self.badges_layout.setContentsMargins(0, 0, 0, 0)
        self.badges_layout.setSpacing(8)

        self.lbl_badge_size = QLabel("File Size: —")
        self.lbl_badge_size.setStyleSheet("background-color: #1a1b1f; color: #ededed; border: 1px solid #333333; padding: 2px 6px; font-size: 10px; font-weight: 600;")
        self.badges_layout.addWidget(self.lbl_badge_size)

        self.lbl_badge_hash = QLabel("SHA-256: —")
        self.lbl_badge_hash.setStyleSheet("background-color: #1a1b1f; color: #10b981; border: 1px solid #10b981; padding: 2px 6px; font-family: 'Geist Mono', monospace; font-size: 10px; font-weight: 600;")
        self.badges_layout.addWidget(self.lbl_badge_hash)

        self.lbl_badge_rows = QLabel("Estimated Rows: —")
        self.lbl_badge_rows.setStyleSheet("background-color: #1a1b1f; color: #00c0f0; border: 1px solid #00c0f0; padding: 2px 6px; font-size: 10px; font-weight: 600;")
        self.badges_layout.addWidget(self.lbl_badge_rows)

        self.lbl_badge_rate = QLabel("Sample Rate: —")
        self.lbl_badge_rate.setStyleSheet("background-color: #1a1b1f; color: #ffb829; border: 1px solid #ffb829; padding: 2px 6px; font-size: 10px; font-weight: 600;")
        self.badges_layout.addWidget(self.lbl_badge_rate)

        self.badges_layout.addStretch(1)
        file_card_layout.addLayout(self.badges_layout)

        layout.addWidget(file_card)

        # 3. Formatting & Sniffing Overrides Bar
        settings_card = QFrame()
        settings_card.setStyleSheet("background-color: #121316; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 2px;")
        settings_layout = QHBoxLayout(settings_card)
        settings_layout.setContentsMargins(12, 8, 12, 8)
        settings_layout.setSpacing(12)

        settings_layout.addWidget(QLabel("Delimiter:"))
        self.combo_delimiter = QComboBox()
        for label, val in self.DELIMITER_OPTIONS:
            self.combo_delimiter.addItem(label, val)
        self.combo_delimiter.currentIndexChanged.connect(self._reanalyze_from_ui)
        settings_layout.addWidget(self.combo_delimiter)

        settings_layout.addWidget(QLabel("Encoding:"))
        self.combo_encoding = QComboBox()
        for label, val in self.ENCODING_OPTIONS:
            self.combo_encoding.addItem(label, val)
        self.combo_encoding.currentIndexChanged.connect(self._reanalyze_from_ui)
        settings_layout.addWidget(self.combo_encoding)

        settings_layout.addWidget(QLabel("Header Row:"))
        self.spin_header_row = QSpinBox()
        self.spin_header_row.setRange(0, 100)
        self.spin_header_row.setValue(0)
        self.spin_header_row.setToolTip("0-based row index containing column headers")
        self.spin_header_row.valueChanged.connect(self._reanalyze_from_ui)
        settings_layout.addWidget(self.spin_header_row)

        settings_layout.addWidget(QLabel("Timezone:"))
        self.combo_tz = QComboBox()
        self.combo_tz.addItems(["UTC (Recommended)", "Local Machine Timezone"])
        settings_layout.addWidget(self.combo_tz)

        self.btn_refresh = QPushButton("🔄 RE-ANALYZE")
        self.btn_refresh.setStyleSheet("""
            QPushButton {
                background-color: rgba(0, 192, 240, 0.10);
                color: #00c0f0;
                border: 1px solid #00c0f0;
                padding: 4px 10px;
                font-weight: 700;
                font-size: 10.5px;
            }
            QPushButton:hover {
                background-color: #00c0f0;
                color: #000000;
            }
        """)
        self.btn_refresh.clicked.connect(self._reanalyze_from_ui)
        settings_layout.addWidget(self.btn_refresh)

        settings_layout.addStretch(1)
        layout.addWidget(settings_card)

        # Preamble comment lines alert label
        self.lbl_preamble = QLabel()
        self.lbl_preamble.setStyleSheet("color: #94a3b8; font-size: 10.5px; font-style: italic; padding-left: 4px;")
        self.lbl_preamble.setVisible(False)
        layout.addWidget(self.lbl_preamble)

        # 4. Tab Widget: Mapping vs Preview
        self.tabs = QTabWidget()

        # Tab 1: Interactive Schema & Channel Mapping
        tab_mapping = QWidget()
        tab_map_layout = QVBoxLayout(tab_mapping)
        tab_map_layout.setContentsMargins(8, 8, 8, 8)
        tab_map_layout.setSpacing(6)

        map_hint = QLabel("💡 Map each incoming file column to its standardized channel ID, physical domain, and engineering unit:")
        map_hint.setStyleSheet("color: #ffb829; font-size: 11px; font-weight: 600;")
        tab_map_layout.addWidget(map_hint)

        self.tbl_mapping = QTableWidget()
        self.tbl_mapping.setColumnCount(6)
        self.tbl_mapping.setHorizontalHeaderLabels([
            "File Column Header",
            "Row 1 Sample",
            "Telemetry Role",
            "Target Channel ID",
            "Physical Domain",
            "Engineering Unit",
        ])
        self.tbl_mapping.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_mapping.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_mapping.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_mapping.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.tbl_mapping.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_mapping.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        tab_map_layout.addWidget(self.tbl_mapping)

        self.tabs.addTab(tab_mapping, "📊 CHANNEL & UNIT SCHEMA MAPPING")

        # Tab 2: Live 10-Row Tabular Data Preview
        tab_preview = QWidget()
        tab_prev_layout = QVBoxLayout(tab_preview)
        tab_prev_layout.setContentsMargins(8, 8, 8, 8)
        tab_prev_layout.setSpacing(6)

        prev_hint = QLabel("🔍 Live 10-Row Tabular Data Preview using active delimiter, encoding, and mapped headers:")
        prev_hint.setStyleSheet("color: #00c0f0; font-size: 11px; font-weight: 600;")
        tab_prev_layout.addWidget(prev_hint)

        self.tbl_preview = QTableWidget()
        tab_prev_layout.addWidget(self.tbl_preview)

        self.tabs.addTab(tab_preview, "📋 10-ROW DATA VERIFICATION PREVIEW")

        layout.addWidget(self.tabs, 1)

        # 5. Advisory / Nyquist Bandwidth Banner
        self.lbl_advisory = QLabel()
        self.lbl_advisory.setStyleSheet("""
            background-color: rgba(255, 184, 41, 0.08);
            color: #ffb829;
            border: 1px solid rgba(255, 184, 41, 0.40);
            padding: 6px 10px;
            font-size: 11px;
            border-radius: 2px;
        """)
        self.lbl_advisory.setVisible(False)
        layout.addWidget(self.lbl_advisory)

        # 6. Action Bar
        action_bar = QHBoxLayout()
        action_bar.setContentsMargins(0, 4, 0, 0)
        action_bar.setSpacing(10)

        self.btn_load_profile = QPushButton("📂 LOAD PROFILE...")
        self.btn_load_profile.setToolTip("Load a pre-configured channel alias mapping profile from disk")
        self.btn_load_profile.setStyleSheet("""
            QPushButton {
                background-color: #1a1a1e;
                color: #ededed;
                border: 1px solid rgba(242, 242, 242, 0.25);
                padding: 6px 14px;
                font-weight: 600;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #26272b;
                border-color: #ffb829;
                color: #ffb829;
            }
        """)
        self.btn_load_profile.clicked.connect(self._load_profile_dialog)
        action_bar.addWidget(self.btn_load_profile)

        self.btn_save_profile = QPushButton("💾 SAVE PROFILE AS...")
        self.btn_save_profile.setToolTip("Save the current delimiter, timestamp, and channel mappings to reuse on future datasets")
        self.btn_save_profile.setStyleSheet("""
            QPushButton {
                background-color: #1a1a1e;
                color: #ededed;
                border: 1px solid rgba(242, 242, 242, 0.25);
                padding: 6px 14px;
                font-weight: 600;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #26272b;
                border-color: #10b981;
                color: #10b981;
            }
        """)
        self.btn_save_profile.clicked.connect(self._save_profile_dialog)
        action_bar.addWidget(self.btn_save_profile)

        action_bar.addStretch(1)

        self.btn_cancel = QPushButton("CANCEL")
        self.btn_cancel.setStyleSheet("""
            QPushButton {
                background-color: #1a1a1e;
                color: #9ca3af;
                border: 1px solid rgba(242, 242, 242, 0.15);
                padding: 6px 16px;
                font-weight: 600;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #2a1414;
                color: #ef4444;
                border-color: #ef4444;
            }
        """)
        self.btn_cancel.clicked.connect(self.reject)
        action_bar.addWidget(self.btn_cancel)

        self.btn_confirm = QPushButton("⚡ CONFIRM & INGEST TELEMETRY +")
        self.btn_confirm.setStyleSheet("""
            QPushButton {
                background-color: #ffb829;
                color: #000000;
                border: 1px solid #ffb829;
                padding: 7px 20px;
                font-weight: 800;
                font-size: 11.5px;
                letter-spacing: 0.5px;
            }
            QPushButton:hover {
                background-color: #e5a625;
            }
            QPushButton:pressed {
                background-color: #d97706;
                padding-top: 8px;
            }
            QPushButton:disabled {
                background-color: #2a2a2e;
                color: #6b7280;
                border-color: #3b3b40;
            }
        """)
        self.btn_confirm.setEnabled(False)
        self.btn_confirm.clicked.connect(self._confirm_and_ingest)
        action_bar.addWidget(self.btn_confirm)

        layout.addLayout(action_bar)

    def dragEnterEvent(self, event) -> None:
        """Accept file drag events."""
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        """Handle dropped file."""
        urls = event.mimeData().urls()
        if urls:
            path = Path(urls[0].toLocalFile())
            if path.exists() and path.is_file():
                self.txt_file_path.setText(str(path))

    def _browse_file(self) -> None:
        """Open native file dialog."""
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Select Telemetry Source File",
            "",
            "Telemetry Files (*.csv *.tsv *.txt *.dat);;All Files (*.*)",
        )
        if selected:
            self.txt_file_path.setText(selected)

    def _on_file_path_changed(self, text: str) -> None:
        """Trigger analysis when path changes."""
        p = Path(text.strip())
        if p.exists() and p.is_file():
            self.file_path = p
            self._analyze_file()
        else:
            self.btn_confirm.setEnabled(False)

    def _analyze_file(self) -> None:
        """Parses the file and updates formatting, mapping table, and 10-row preview."""
        if not self.file_path or not self.file_path.exists():
            return

        try:
            # 1. Initial format sniffing
            profile = CsvImporter.detect_format(self.file_path)
            self.format_profile = profile

            # 2. Update format override controls without firing events
            self.combo_delimiter.blockSignals(True)
            delim_map = {",": 0, ";": 1, "\t": 2, "|": 3, " ": 4}
            self.combo_delimiter.setCurrentIndex(delim_map.get(profile.delimiter, 0))
            self.combo_delimiter.blockSignals(False)

            self.combo_encoding.blockSignals(True)
            enc_map = {"utf-8": 0, "utf-8-sig": 1, "latin-1": 2}
            self.combo_encoding.setCurrentIndex(enc_map.get(profile.encoding.lower(), 0))
            self.combo_encoding.blockSignals(False)

            self.spin_header_row.blockSignals(True)
            self.spin_header_row.setValue(profile.header_row_index)
            self.spin_header_row.blockSignals(False)

            self._refresh_preview_and_mapping()
        except Exception as exc:
            logger.exception("Failed to analyze file: %s", exc)
            self._set_wizard_rejection_state(str(exc))
            if not getattr(self, "_suppress_dialogs_for_test", False):
                QMessageBox.critical(self, "File Rejected", f"Could not inspect telemetry file:\n{exc}")

    def _set_wizard_rejection_state(self, error_msg: str) -> None:
        """Disables confirmation, clears stale tables, and shows a red rejection banner."""
        self.preview_obj = None
        self.btn_confirm.setEnabled(False)
        self.btn_confirm.setToolTip(f"Blocked: {error_msg}")
        self.tbl_mapping.setRowCount(0)
        self.tbl_preview.setRowCount(0)
        self.tbl_preview.setColumnCount(0)
        self.lbl_badge_rows.setText("Est. Rows: Rejected")
        self.lbl_advisory.setStyleSheet(
            "background-color: #450a0a; border: 1px solid #ef4444; border-radius: 2px; "
            "color: #fecaca; padding: 6px 10px; font-weight: 600;"
        )
        self.lbl_advisory.setText(f"✕ FILE REJECTED: {error_msg}")
        self.lbl_advisory.setVisible(True)

    def _reanalyze_from_ui(self) -> None:
        """Re-analyzes file using operator overrides from UI widgets."""
        if not self.file_path or not self.file_path.exists():
            return

        delim = self.combo_delimiter.currentData() or ","
        enc = self.combo_encoding.currentData() or "utf-8"
        hdr_idx = self.spin_header_row.value()

        try:
            profile = CsvImporter.detect_format(
                self.file_path,
                override_delimiter=delim,
                override_encoding=enc,
                override_header_row=hdr_idx,
            )
            self.format_profile = profile
            self._refresh_preview_and_mapping()
        except Exception as exc:
            logger.warning("Re-analysis failed: %s", exc)
            self._set_wizard_rejection_state(str(exc))

    def _refresh_preview_and_mapping(self) -> None:
        """Generates 10-row preview and populates mapping table."""
        if not self.file_path or not self.format_profile:
            return

        preview_obj = CsvImporter.preview(self.file_path, profile=self.format_profile, max_rows=10)
        self.preview_obj = preview_obj

        # Update badges
        size_mb = preview_obj.file_size_bytes / (1024 * 1024)
        self.lbl_badge_size.setText(f"Size: {size_mb:.2f} MB")
        self.lbl_badge_hash.setText(f"SHA-256: {preview_obj.file_sha256[:10]}...{preview_obj.file_sha256[-6:]}")
        self.lbl_badge_rows.setText(f"Est. Rows: {preview_obj.total_rows_estimated:,}")

        rate = self.format_profile.estimated_sample_rate_hz
        if rate:
            self.lbl_badge_rate.setText(f"Rate: {rate:.1f} Hz (Nyquist: {rate/2:.1f} Hz)")
        else:
            self.lbl_badge_rate.setText("Rate: Event-Based / Mixed")

        # Preamble lines summary
        if self.format_profile.preamble_lines:
            p_count = len(self.format_profile.preamble_lines)
            first_p = self.format_profile.preamble_lines[0][:60]
            self.lbl_preamble.setText(f"Ignored {p_count} preamble line(s) before row {self.format_profile.header_row_index}: '{first_p}...'")
            self.lbl_preamble.setVisible(True)
        else:
            self.lbl_preamble.setVisible(False)

        # Advisory / Rejection banner
        if not preview_obj.is_valid:
            reasons = " • ".join(preview_obj.validation_warnings) if preview_obj.validation_warnings else "No valid numeric telemetry samples found."
            self.lbl_advisory.setStyleSheet(
                "background-color: #450a0a; border: 1px solid #ef4444; border-radius: 2px; "
                "color: #fecaca; padding: 6px 10px; font-weight: 600;"
            )
            self.lbl_advisory.setText(f"✕ FILE REJECTED — CANNOT IMPORT: {reasons}")
            self.lbl_advisory.setVisible(True)
            self.btn_confirm.setToolTip(f"Blocked: {reasons}")
        elif preview_obj.validation_warnings:
            self.lbl_advisory.setStyleSheet(
                "background-color: #272115; border: 1px solid #d97706; border-radius: 2px; "
                "color: #fde68a; padding: 6px 10px;"
            )
            self.lbl_advisory.setText(" • " + " • ".join(preview_obj.validation_warnings))
            self.lbl_advisory.setVisible(True)
            self.btn_confirm.setToolTip("")
        else:
            self.lbl_advisory.setVisible(False)
            self.btn_confirm.setToolTip("")

        # Populate Mapping Table
        self._populate_mapping_table()

        # Populate Preview Table
        self._populate_preview_table()

        self.btn_confirm.setEnabled(preview_obj.is_valid)

    def _populate_mapping_table(self) -> None:
        """Fills the column-to-channel mapping table."""
        if not self.format_profile or not self.preview_obj:
            return

        headers = self.format_profile.cleaned_headers
        row_count = len(headers)
        self.tbl_mapping.setRowCount(row_count)

        first_row = self.preview_obj.preview_rows[0] if self.preview_obj.preview_rows else {}

        for r_idx, h in enumerate(headers):
            # Col 0: File Column Header
            item_h = QTableWidgetItem(h)
            item_h.setFlags(item_h.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.tbl_mapping.setItem(r_idx, 0, item_h)

            # Col 1: Row 1 Sample Data
            sample_val = str(first_row.get(h, ""))
            item_s = QTableWidgetItem(sample_val[:32])
            item_s.setFlags(item_s.flags() & ~Qt.ItemFlag.ItemIsEditable)
            item_s.setForeground(Qt.GlobalColor.darkGray)
            self.tbl_mapping.setItem(r_idx, 1, item_s)

            # Col 2: Telemetry Role Dropdown
            combo_role = QComboBox()
            combo_role.addItems(["Physical Channel", "Timestamp Column", "Ignore Column"])
            if h == self.format_profile.timestamp_column or r_idx == self.format_profile.timestamp_column_index:
                combo_role.setCurrentIndex(1)
            else:
                combo_role.setCurrentIndex(0)
            self.tbl_mapping.setCellWidget(r_idx, 2, combo_role)

            # Col 3: Target Channel ID
            txt_cid = QLineEdit(h)
            txt_cid.textChanged.connect(self._on_mapping_changed)
            self.tbl_mapping.setCellWidget(r_idx, 3, txt_cid)

            # Col 4: Physical Domain Dropdown
            combo_domain = QComboBox()
            for d_name, d_unit, _ in self.PHYSICAL_DOMAINS:
                combo_domain.addItem(d_name, d_unit)

            # Infer default domain from channel name or role
            inferred_role = ChannelRouter.classify_channel(h)
            role_idx_map = {
                ChannelRole.PRESSURE: 0,
                ChannelRole.TEMPERATURE: 1,
                ChannelRole.VIBRATION: 2,
                ChannelRole.THRUST_FLOW: 3 if "thrust" in h.lower() else 4,
            }
            combo_domain.setCurrentIndex(role_idx_map.get(inferred_role, 8))
            self.tbl_mapping.setCellWidget(r_idx, 4, combo_domain)

            # Col 5: Engineering Unit Dropdown
            combo_unit = QComboBox()
            self._update_units_for_domain(combo_unit, combo_domain.currentIndex(), h)
            self.tbl_mapping.setCellWidget(r_idx, 5, combo_unit)

            # Connect domain change to update unit dropdown
            combo_domain.currentIndexChanged.connect(
                lambda idx, cu=combo_unit, ch=h: self._update_units_for_domain(cu, idx, ch)
            )

    def _update_units_for_domain(self, combo_unit: QComboBox, domain_idx: int, channel_name: str) -> None:
        """Updates units combo box with options appropriate for selected domain."""
        combo_unit.blockSignals(True)
        combo_unit.clear()
        if 0 <= domain_idx < len(self.PHYSICAL_DOMAINS):
            _, default_u, units_list = self.PHYSICAL_DOMAINS[domain_idx]
            combo_unit.addItems(units_list)

            # Check if format_profile already detected a unit from header e.g. [bar]
            detected_u = self.format_profile.channel_units.get(channel_name) if self.format_profile else None
            if detected_u and detected_u in units_list:
                combo_unit.setCurrentText(detected_u)
            elif default_u in units_list:
                combo_unit.setCurrentText(default_u)
        combo_unit.blockSignals(False)

    def _on_mapping_changed(self) -> None:
        """Updates preview headers in Tab 2 when Target Channel IDs are modified."""
        headers = []
        for r_idx in range(self.tbl_mapping.rowCount()):
            role_w = self.tbl_mapping.cellWidget(r_idx, 2)
            cid_w = self.tbl_mapping.cellWidget(r_idx, 3)
            if isinstance(role_w, QComboBox) and isinstance(cid_w, QLineEdit):
                if role_w.currentIndex() == 2:  # Ignored
                    continue
                headers.append(cid_w.text().strip() or f"CH_{r_idx+1}")
        self.tbl_preview.setHorizontalHeaderLabels(headers)

    def _populate_preview_table(self) -> None:
        """Populates the 10-row live verification table."""
        if not self.preview_obj or not self.preview_obj.preview_rows:
            self.tbl_preview.setRowCount(0)
            self.tbl_preview.setColumnCount(0)
            return

        headers = self.format_profile.cleaned_headers if self.format_profile else []
        rows = self.preview_obj.preview_rows

        self.tbl_preview.setColumnCount(len(headers))
        self.tbl_preview.setHorizontalHeaderLabels(headers)
        self.tbl_preview.setRowCount(len(rows))

        for r_idx, row_dict in enumerate(rows):
            for c_idx, h in enumerate(headers):
                val = row_dict.get(h, "")
                val_str = f"{float(val):.4f}" if isinstance(val, (int, float)) else str(val or "")
                self.tbl_preview.setItem(r_idx, c_idx, QTableWidgetItem(val_str))

    def _save_profile_dialog(self) -> None:
        """Saves current mapping schema to JSON profile file."""
        if not self.format_profile:
            return

        path, _ = QFileDialog.getSaveFileName(
            self,
            "Save Ingestion Mapping Profile",
            str(self.alias_manager.profiles_dir / f"{self.format_profile.cleaned_headers[0]}_PROFILE.json"),
            "JSON Profiles (*.json);;All Files (*.*)",
        )
        if not path:
            return

        aliases = {}
        units = {}
        ignored = []
        ts_col = None

        for r in range(self.tbl_mapping.rowCount()):
            raw_h = self.tbl_mapping.item(r, 0).text()
            role_w = self.tbl_mapping.cellWidget(r, 2)
            cid_w = self.tbl_mapping.cellWidget(r, 3)
            unit_w = self.tbl_mapping.cellWidget(r, 5)

            role_idx = role_w.currentIndex() if isinstance(role_w, QComboBox) else 0
            cid = cid_w.text().strip() if isinstance(cid_w, QLineEdit) else raw_h
            unit_str = unit_w.currentText().strip() if isinstance(unit_w, QComboBox) else "V"

            if role_idx == 1:
                ts_col = raw_h
            elif role_idx == 2:
                ignored.append(raw_h)
            else:
                aliases[raw_h] = cid
                units[cid] = unit_str

        profile = ChannelAliasProfile(
            profile_id=Path(path).stem.upper(),
            stand_id="CUSTOM_INGESTION",
            description=f"Auto-generated profile for {self.file_path.name if self.file_path else 'telemetry'}",
            delimiter=self.combo_delimiter.currentData() or ",",
            encoding=self.combo_encoding.currentData() or "utf-8",
            header_row_index=self.spin_header_row.value(),
            timestamp_column=ts_col,
            ignored_columns=ignored,
            aliases=aliases,
            units_override=units,
        )

        try:
            self.alias_manager.save_profile(profile)
            QMessageBox.information(self, "Profile Saved", f"Successfully saved ingestion profile to:\n{path}")
        except Exception as exc:
            QMessageBox.critical(self, "Save Error", f"Could not save profile: {exc}")

    def _load_profile_dialog(self) -> None:
        """Loads an existing channel alias profile from disk."""
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Load Ingestion Mapping Profile",
            str(self.alias_manager.profiles_dir),
            "JSON Profiles (*.json);;All Files (*.*)",
        )
        if not path:
            return

        try:
            import json
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            profile = ChannelAliasProfile.model_validate(data)

            # Apply profile settings
            if profile.delimiter:
                delim_map = {",": 0, ";": 1, "\t": 2, "|": 3, " ": 4}
                self.combo_delimiter.setCurrentIndex(delim_map.get(profile.delimiter, 0))
            if profile.encoding:
                enc_map = {"utf-8": 0, "utf-8-sig": 1, "latin-1": 2}
                self.combo_encoding.setCurrentIndex(enc_map.get(profile.encoding.lower(), 0))
            if profile.header_row_index is not None:
                self.spin_header_row.setValue(profile.header_row_index)

            # Re-analyze with new format
            self._reanalyze_from_ui()

            # Apply mapping aliases and units to table
            for r in range(self.tbl_mapping.rowCount()):
                raw_h = self.tbl_mapping.item(r, 0).text()
                cid_w = self.tbl_mapping.cellWidget(r, 3)
                unit_w = self.tbl_mapping.cellWidget(r, 5)
                role_w = self.tbl_mapping.cellWidget(r, 2)

                if profile.timestamp_column and (raw_h == profile.timestamp_column or raw_h.lower() == profile.timestamp_column.lower()):
                    if isinstance(role_w, QComboBox):
                        role_w.setCurrentIndex(1)
                elif raw_h in profile.ignored_columns:
                    if isinstance(role_w, QComboBox):
                        role_w.setCurrentIndex(2)
                elif raw_h in profile.aliases:
                    target_cid = profile.aliases[raw_h]
                    if isinstance(cid_w, QLineEdit):
                        cid_w.setText(target_cid)
                    if target_cid in profile.units_override and isinstance(unit_w, QComboBox):
                        unit_w.setCurrentText(profile.units_override[target_cid])

            QMessageBox.information(self, "Profile Loaded", f"Applied profile: {profile.profile_id} ({len(profile.aliases)} aliases)")
        except Exception as exc:
            QMessageBox.critical(self, "Load Error", f"Could not load profile: {exc}")

    def _confirm_and_ingest(self) -> None:
        """Validates operator configuration, builds ingestion profile, and closes dialog with accepted state."""
        if not self.file_path or not self.file_path.exists():
            QMessageBox.warning(self, "Invalid File", "Please select a valid telemetry file first.")
            return

        result = self.get_ingestion_result()
        self.ingestion_confirmed.emit(result)
        self.accept()

    def get_ingestion_result(self) -> dict[str, Any]:
        """Returns the full compiled configuration dictionary for CsvReplaySource."""
        aliases = {}
        units_override = {}
        ignored_columns = []
        ts_col = None

        for r in range(self.tbl_mapping.rowCount()):
            raw_h = self.tbl_mapping.item(r, 0).text()
            role_w = self.tbl_mapping.cellWidget(r, 2)
            cid_w = self.tbl_mapping.cellWidget(r, 3)
            unit_w = self.tbl_mapping.cellWidget(r, 5)

            role_idx = role_w.currentIndex() if isinstance(role_w, QComboBox) else 0
            cid = cid_w.text().strip() if isinstance(cid_w, QLineEdit) else raw_h
            unit_str = unit_w.currentText().strip() if isinstance(unit_w, QComboBox) else "V"

            if role_idx == 1:
                ts_col = raw_h
            elif role_idx == 2:
                ignored_columns.append(raw_h)
            else:
                aliases[raw_h] = cid
                units_override[cid] = unit_str

        delim = self.combo_delimiter.currentData() or ","
        enc = self.combo_encoding.currentData() or "utf-8"
        hdr_idx = self.spin_header_row.value()
        tz_sel = datetime.now().astimezone().tzinfo if self.combo_tz.currentIndex() == 1 else timezone.utc

        profile = CsvImporter.detect_format(
            self.file_path,
            alias_map=aliases,
            override_delimiter=delim,
            override_encoding=enc,
            override_header_row=hdr_idx,
            override_timestamp_col=ts_col,
            units_override=units_override,
            ignored_columns=ignored_columns,
        )

        return {
            "file_path": str(self.file_path),
            "format_profile": profile,
            "alias_map": aliases,
            "units_override": units_override,
            "ignored_columns": ignored_columns,
            "delimiter": delim,
            "encoding": enc,
            "header_row_index": hdr_idx,
            "default_timezone": tz_sel,
            "is_wide": profile.is_wide,
            "total_rows": self.preview_obj.total_rows_estimated if self.preview_obj else 0,
            "file_hash": self.preview_obj.file_sha256 if self.preview_obj else "",
        }
