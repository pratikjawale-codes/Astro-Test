"""Material & Component Registry View (UI-05).

Provides an offline-first browser for engineering materials, property-level
provenance, source citations, temperature validity intervals, and test conditions.
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from astra_test.contracts.material import (
    EvidenceDomain,
    MaterialFamily,
    MaterialRecord,
    ProvenanceQuality,
)
from astra_test.materials.seed_catalogue import get_seed_materials


class MaterialRegistryView(QWidget):
    """
    Material & Component Registry View (UI-05).
    Provides an offline-first, source-traceable material registry strictly separating
    Astrobase public statements from generic reference materials and hypothetical candidates.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._materials = get_seed_materials()
        self._selected_mat_id = "MAT-AL-6061-T6"
        self._build_ui()
        self._populate_tables()

    def _build_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 12, 16, 12)
        main_layout.setSpacing(12)

        # 1. Header Card with Safety & Provenance Policy
        header_card = QFrame()
        header_card.setStyleSheet("background-color: #111827; border: 1px solid #1f2937; border-radius: 8px; padding: 12px;")
        hc_layout = QVBoxLayout(header_card)
        hc_layout.setContentsMargins(12, 8, 12, 8)
        hc_layout.setSpacing(4)

        title = QLabel("MATERIAL & COMPONENT METROLOGY REGISTRY (OFFLINE-FIRST)")
        title.setStyleSheet("color: #38bdf8; font-size: 15px; font-weight: 800; letter-spacing: 0.8px;")
        hc_layout.addWidget(title)

        desc = QLabel(
            "Every property retains source citation, condition, and temperature validity. "
            "Astrobase public evidence is strictly segregated. Generic candidates are NOT certified design allowables. Fatigue life is hard-blocked."
        )
        desc.setStyleSheet("color: #94a3b8; font-size: 11px;")
        desc.setWordWrap(True)
        hc_layout.addWidget(desc)
        main_layout.addWidget(header_card)

        # 2. Main Tabs
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet("""
            QTabWidget::pane {
                border: 1px solid #1f2937;
                background-color: #0b0f19;
                border-radius: 6px;
            }
            QTabBar::tab {
                background-color: #111827;
                color: #94a3b8;
                padding: 8px 16px;
                font-weight: 600;
                font-size: 12px;
                border: 1px solid #1f2937;
                border-bottom: none;
                border-top-left-radius: 4px;
                border-top-right-radius: 4px;
                margin-right: 2px;
            }
            QTabBar::tab:selected {
                background-color: #1e293b;
                color: #38bdf8;
                border-bottom: 2px solid #38bdf8;
            }
        """)

        # Tab 1: Generic Candidates
        tab_generic = QWidget()
        tg_layout = QVBoxLayout(tab_generic)
        self.tbl_generic = self._create_material_table()
        self.tbl_generic.itemSelectionChanged.connect(self._on_generic_selection_changed)
        tg_layout.addWidget(self.tbl_generic)
        self.tabs.addTab(tab_generic, "Generic Reference Materials (Catalogue)")

        # Tab 2: Astrobase Public Statements
        tab_astro = QWidget()
        ta_layout = QVBoxLayout(tab_astro)
        banner_astro = QLabel(
            "HYPOTHETICAL ENGINEERING COMPARISON — Astrobase Public Statements Only. "
            "No internal materials, exact alloy chemistry, or CAD allowables are known or inferred."
        )
        banner_astro.setStyleSheet("background-color: #451a03; color: #fbbf24; padding: 8px; border-radius: 4px; font-weight: 700; font-size: 11px;")
        ta_layout.addWidget(banner_astro)
        self.tbl_astro = self._create_material_table()
        self.tbl_astro.itemSelectionChanged.connect(self._on_astro_selection_changed)
        ta_layout.addWidget(self.tbl_astro)
        self.tabs.addTab(tab_astro, "Astrobase Public Evidence (Grade Unknown)")

        # Tab 3: Property Provenance & Readiness Inspector
        tab_details = QWidget()
        td_layout = QVBoxLayout(tab_details)

        self.lbl_selected_mat = QLabel("Selected Material: None")
        self.lbl_selected_mat.setStyleSheet("color: #38bdf8; font-weight: 700; font-size: 13px;")
        td_layout.addWidget(self.lbl_selected_mat)

        # Readiness summary banner
        self.lbl_readiness_banner = QLabel("Calculation Readiness: Analyzing...")
        self.lbl_readiness_banner.setStyleSheet("background-color: #1e293b; color: #10b981; padding: 6px 10px; border-radius: 4px; font-size: 11px;")
        td_layout.addWidget(self.lbl_readiness_banner)

        self.tbl_properties = QTableWidget()
        self.tbl_properties.setColumnCount(8)
        self.tbl_properties.setHorizontalHeaderLabels([
            "Property", "Canonical SI", "Original Value", "Statistic", "Condition", "Source Publisher & Citation", "Quality", "Uncertainty"
        ])
        self.tbl_properties.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tbl_properties.setStyleSheet("""
            QTableWidget {
                background-color: #0f172a;
                border: 1px solid #1f2937;
                color: #e2e8f0;
                gridline-color: #1f2937;
                font-size: 11px;
            }
            QHeaderView::section {
                background-color: #1e293b;
                color: #94a3b8;
                font-weight: 700;
                padding: 6px;
                border: 1px solid #1f2937;
            }
        """)
        td_layout.addWidget(self.tbl_properties)
        self.tabs.addTab(tab_details, "Property Provenance & Calculation Readiness")

        main_layout.addWidget(self.tabs)

    def _create_material_table(self) -> QTableWidget:
        table = QTableWidget()
        table.setColumnCount(7)
        table.setHorizontalHeaderLabels([
            "Material ID", "Standard Designation", "UNS #", "Family", "Condition / Form", "Properties Count", "Status"
        ])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setStyleSheet("""
            QTableWidget {
                background-color: #0f172a;
                border: 1px solid #1f2937;
                color: #e2e8f0;
                gridline-color: #1f2937;
                font-size: 11px;
            }
            QHeaderView::section {
                background-color: #1e293b;
                color: #94a3b8;
                font-weight: 700;
                padding: 6px;
                border: 1px solid #1f2937;
            }
        """)
        return table

    def _populate_tables(self) -> None:
        generic_rows = [m for m in self._materials.values() if m.evidence_domain == EvidenceDomain.GENERIC_REFERENCE_CANDIDATE]
        astro_rows = [m for m in self._materials.values() if m.evidence_domain == EvidenceDomain.ASTROBASE_PUBLIC_EVIDENCE]

        # Populate Generic
        self.tbl_generic.setRowCount(len(generic_rows))
        for r, mat in enumerate(generic_rows):
            self.tbl_generic.setItem(r, 0, QTableWidgetItem(mat.material_id))
            self.tbl_generic.setItem(r, 1, QTableWidgetItem(mat.designation))
            self.tbl_generic.setItem(r, 2, QTableWidgetItem(mat.uns_number or "—"))
            self.tbl_generic.setItem(r, 3, QTableWidgetItem(mat.family.value))
            self.tbl_generic.setItem(r, 4, QTableWidgetItem(mat.condition))
            self.tbl_generic.setItem(r, 5, QTableWidgetItem(str(len(mat.properties))))
            status_text = "LOW-CONFIDENCE / REVIEW-REQ" if "CS-1020" in mat.material_id else "VERIFIED PROVENANCE"
            self.tbl_generic.setItem(r, 6, QTableWidgetItem(status_text))

        # Populate Astrobase
        self.tbl_astro.setRowCount(len(astro_rows))
        for r, mat in enumerate(astro_rows):
            self.tbl_astro.setItem(r, 0, QTableWidgetItem(mat.material_id))
            self.tbl_astro.setItem(r, 1, QTableWidgetItem(mat.designation))
            self.tbl_astro.setItem(r, 2, QTableWidgetItem("UNKNOWN"))
            self.tbl_astro.setItem(r, 3, QTableWidgetItem(mat.family.value))
            self.tbl_astro.setItem(r, 4, QTableWidgetItem(mat.condition))
            self.tbl_astro.setItem(r, 5, QTableWidgetItem("0 (UNKNOWN)"))
            self.tbl_astro.setItem(r, 6, QTableWidgetItem("GRADE UNKNOWN"))

        self._inspect_material(self._selected_mat_id)

    def _on_generic_selection_changed(self) -> None:
        selected = self.tbl_generic.selectedItems()
        if selected:
            mat_id = self.tbl_generic.item(selected[0].row(), 0).text()
            self._inspect_material(mat_id)

    def _on_astro_selection_changed(self) -> None:
        selected = self.tbl_astro.selectedItems()
        if selected:
            mat_id = self.tbl_astro.item(selected[0].row(), 0).text()
            self._inspect_material(mat_id)

    def _inspect_material(self, mat_id: str) -> None:
        mat = self._materials.get(mat_id)
        if not mat:
            return

        self._selected_mat_id = mat_id
        self.lbl_selected_mat.setText(f"Selected Material: {mat.designation} ({mat.material_id}) — {mat.evidence_domain.value}")

        props = list(mat.properties.values())
        self.tbl_properties.setRowCount(len(props))

        for r, p in enumerate(props):
            self.tbl_properties.setItem(r, 0, QTableWidgetItem(p.property_id.value))
            self.tbl_properties.setItem(r, 1, QTableWidgetItem(f"{p.value_si:.3e} {p.unit_si}"))
            self.tbl_properties.setItem(r, 2, QTableWidgetItem(f"{p.original_value} {p.original_unit}"))
            self.tbl_properties.setItem(r, 3, QTableWidgetItem(p.statistic_type.value))
            self.tbl_properties.setItem(r, 4, QTableWidgetItem(p.condition))
            src_str = f"{p.source_publisher}: {p.source_title} ({p.source_locator})"
            self.tbl_properties.setItem(r, 5, QTableWidgetItem(src_str))
            self.tbl_properties.setItem(r, 6, QTableWidgetItem(p.quality_status.value))
            self.tbl_properties.setItem(r, 7, QTableWidgetItem(p.uncertainty))

        # Update property qualification and calculation status
        avail_props = [p.property_id.value for p in props]
        prop_summary = ", ".join(avail_props[:4]) + ("..." if len(avail_props) > 4 else "")

        if mat.evidence_domain == EvidenceDomain.ASTROBASE_PUBLIC_EVIDENCE:
            self.lbl_readiness_banner.setText("PROPERTY STATUS: BLOCKED — No numerical properties exist for this public statement. Calculations cannot execute.")
            self.lbl_readiness_banner.setStyleSheet("background-color: #451a03; color: #fbbf24; padding: 6px 10px; border-radius: 4px; font-weight: 700;")
        elif "CS-1020" in mat.material_id:
            self.lbl_readiness_banner.setText("PROPERTY STATUS: REVIEW REQUIRED — Secondary source candidate unverified for engineering calculations. Fatigue: HARD-BLOCKED.")
            self.lbl_readiness_banner.setStyleSheet("background-color: #451a03; color: #fbbf24; padding: 6px 10px; border-radius: 4px; font-weight: 700;")
        else:
            self.lbl_readiness_banner.setText(
                f"PROPERTY STATUS: CANDIDATE PROPERTIES AVAILABLE ({prop_summary}) — "
                "CALCULATION ENGINE: DEFERRED (Pending calculation engine implementation; gates unverified). Fatigue: HARD-BLOCKED."
            )
            self.lbl_readiness_banner.setStyleSheet("background-color: #1e293b; color: #38bdf8; padding: 6px 10px; border-radius: 4px; font-weight: 700;")
