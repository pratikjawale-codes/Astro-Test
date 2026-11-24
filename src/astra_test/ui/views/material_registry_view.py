"""Material & Component Registry View (UI-05).

Provides an offline-first browser for engineering materials, property-level
provenance, source citations, temperature validity intervals, test conditions,
and preliminary engineering calculations evaluated against G0-G6 verification gates.
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from astra_test.contracts.calculation import (
    CalculationResult,
    CalculationStatus,
    CalculationType,
)
from astra_test.contracts.material import (
    EvidenceDomain,
    MaterialRecord,
)
from astra_test.materials.calculation_engine import EngineeringCalculationEngine
from astra_test.materials.seed_catalogue import get_seed_materials
from astra_test.ui.dialogs.material_customize_dialog import MaterialCustomizeDialog


class MaterialRegistryView(QWidget):
    """
    Material & Component Registry View (UI-05).
    Provides an offline-first, source-traceable material registry strictly separating
    Astrobase public statements from generic reference materials and hypothetical candidates.
    Integrates the preliminary Engineering Calculation Engine with G0-G6 verification gates.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.materials = get_seed_materials()
        self._selected_material: MaterialRecord | None = None
        self._build_ui()
        self._populate_catalogue()

    def _build_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 16, 16, 16)
        main_layout.setSpacing(12)

        # Header Title
        title_row = QHBoxLayout()
        title = QLabel("MATERIAL & COMPONENT PROPERTY REGISTRY")
        title.setStyleSheet("color: #ffffff; font-size: 14px; font-weight: 700; letter-spacing: 0.8px;")
        title_row.addWidget(title)

        lbl_stage = QLabel("Offline Seed Catalogue • Source Provenance • G0-G6 Gates Enforced")
        lbl_stage.setStyleSheet("color: #898989; font-size: 11px;")
        title_row.addWidget(lbl_stage)
        title_row.addStretch()

        btn_add = QPushButton("ADD MATERIAL +")
        btn_add.setStyleSheet("""
            QPushButton {
                background-color: #ffb829; color: #020203; border: 1px solid #ffb829;
                border-radius: 1px; padding: 5px 14px; font-weight: 700; font-size: 11px;
            }
            QPushButton:hover { background-color: #e5a420; }
        """)
        btn_add.clicked.connect(self._on_add_material)
        title_row.addWidget(btn_add)

        btn_clone = QPushButton("CLONE / CUSTOMIZE ⧉")
        btn_clone.setStyleSheet("""
            QPushButton {
                background-color: #111111; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.25);
                border-radius: 1px; padding: 5px 14px; font-weight: 700; font-size: 11px;
            }
            QPushButton:hover { background-color: #1a1a1a; border-color: #ffb829; }
        """)
        btn_clone.clicked.connect(self._on_clone_material)
        title_row.addWidget(btn_clone)

        main_layout.addLayout(title_row)

        # Disclaimers Banner
        banner = QLabel(
            "METROLOGICAL PROVENANCE NOTICE: Generic materials sourced from verified literature (MIL-HDBK-5J / MatWeb). "
            "Astrobase references represent unverified public statements only. Never use for flight hardware or uncalibrated stress design."
        )
        banner.setStyleSheet("background-color: rgba(255, 184, 41, 0.08); color: #ffb829; padding: 6px 10px; border-radius: 1px; font-size: 11px; border: 1px solid #ffb829;")
        main_layout.addWidget(banner)

        # Tabs for Categories
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet("""
            QTabWidget::pane {
                border: 1px solid rgba(242, 242, 242, 0.18);
                background-color: #020203;
                border-radius: 1px;
            }
            QTabBar::tab {
                background-color: #0d0d0d;
                color: #898989;
                padding: 8px 18px;
                border: 1px solid rgba(242, 242, 242, 0.15);
                border-bottom: 2px solid transparent;
                border-radius: 1px;
                font-weight: 600;
                font-size: 11px;
                text-transform: uppercase;
                letter-spacing: 0.5px;
                margin-right: 2px;
            }
            QTabBar::tab:selected {
                background-color: #141414;
                color: #ffb829;
                border-bottom: 2px solid #ffb829;
                font-weight: 700;
            }
            QTabBar::tab:hover:!selected {
                background-color: #1a1a1a;
                color: #ffffff;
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
        banner_astro.setStyleSheet("background-color: rgba(255, 184, 41, 0.08); color: #ffb829; padding: 8px 12px; border-radius: 1px; border: 1px solid #ffb829; font-weight: 700; font-size: 11px; font-family: 'Geist Mono', monospace;")
        ta_layout.addWidget(banner_astro)
        self.tbl_astro = self._create_material_table()
        self.tbl_astro.itemSelectionChanged.connect(self._on_astro_selection_changed)
        ta_layout.addWidget(self.tbl_astro)
        self.tabs.addTab(tab_astro, "Astrobase Public Evidence (Grade Unknown)")

        # Tab 3: Property Provenance & Readiness Inspector
        tab_details = QWidget()
        td_layout = QVBoxLayout(tab_details)

        self.lbl_selected_mat = QLabel("Selected Material: None")
        self.lbl_selected_mat.setStyleSheet("color: #ffffff; font-weight: 700; font-size: 13px; letter-spacing: 0.5px;")
        td_layout.addWidget(self.lbl_selected_mat)

        # Readiness summary banner
        self.lbl_readiness_banner = QLabel("Calculation Readiness: Analyzing...")
        self.lbl_readiness_banner.setStyleSheet("background-color: rgba(16, 185, 129, 0.10); color: #10b981; border: 1px solid #10b981; padding: 6px 10px; border-radius: 1px; font-size: 11px; font-weight: 600;")
        td_layout.addWidget(self.lbl_readiness_banner)

        self.tbl_properties = QTableWidget()
        self.tbl_properties.setColumnCount(8)
        self.tbl_properties.setHorizontalHeaderLabels([
            "Property", "Canonical SI", "Original Value", "Statistic", "Condition", "Source Publisher & Citation", "Quality", "Uncertainty"
        ])
        self.tbl_properties.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tbl_properties.setStyleSheet("""
            QTableWidget {
                background-color: #060709;
                border: 1px solid rgba(242, 242, 242, 0.15);
                border-radius: 1px;
                color: #ededed;
                gridline-color: rgba(242, 242, 242, 0.10);
                font-size: 11px;
            }
            QHeaderView::section {
                background-color: #111111;
                color: #898989;
                font-weight: 700;
                padding: 6px;
                border: none;
                border-bottom: 1px solid rgba(242, 242, 242, 0.15);
            }
        """)
        td_layout.addWidget(self.tbl_properties)
        self.tabs.addTab(tab_details, "Property Provenance & Calculation Readiness")

        # Tab 4: Engineering Calculations (G0-G6 Gates)
        tab_calc = QWidget()
        tc_layout = QVBoxLayout(tab_calc)
        tc_layout.setContentsMargins(12, 12, 12, 12)
        tc_layout.setSpacing(10)

        calc_ctrl_card = QFrame()
        calc_ctrl_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 10px;")
        cc_layout = QVBoxLayout(calc_ctrl_card)

        # Controls Row
        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(12)

        lbl_select_calc = QLabel("Calculation Module:")
        lbl_select_calc.setStyleSheet("color: #ffffff; font-weight: 700; font-size: 12px;")
        ctrl_row.addWidget(lbl_select_calc)

        self.cb_calculation_type = QComboBox()
        self.cb_calculation_type.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 4px 8px; font-weight: 600;")
        for ct in CalculationType:
            self.cb_calculation_type.addItem(ct.value.replace("_", " ").title(), ct.value)
        self.cb_calculation_type.currentIndexChanged.connect(self._on_calc_type_changed)
        ctrl_row.addWidget(self.cb_calculation_type, 1)

        self.btn_execute_calc = QPushButton("EXECUTE CALCULATION +")
        self.btn_execute_calc.setStyleSheet("""
            QPushButton {
                background-color: #ffb829; color: #020203; border: 1px solid #ffb829; border-radius: 1px; padding: 6px 16px; font-weight: 700; font-size: 11px; letter-spacing: 0.4px;
            }
            QPushButton:hover { background-color: #e5a420; border-color: #ffffff; }
        """)
        self.btn_execute_calc.clicked.connect(self._on_execute_calculation)
        self.btn_execute_calc.clicked.connect(self._on_execute_calculation)
        ctrl_row.addWidget(self.btn_execute_calc)
        cc_layout.addLayout(ctrl_row)

        # Dynamic Inputs Form
        self.inputs_form = QFormLayout()
        self.inputs_form.setSpacing(8)

        self.spin_param1 = QDoubleSpinBox()
        self.spin_param1.setRange(-1e9, 1e9)
        self.spin_param1.setDecimals(4)
        self.spin_param1.setValue(1.0)
        self.spin_param1.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 3px;")
        self.lbl_param1 = QLabel("Initial Length (m):")
        self.lbl_param1.setStyleSheet("color: #898989; font-size: 11px;")
        self.inputs_form.addRow(self.lbl_param1, self.spin_param1)

        self.spin_param2 = QDoubleSpinBox()
        self.spin_param2.setRange(-1e9, 1e9)
        self.spin_param2.setDecimals(4)
        self.spin_param2.setValue(50.0)
        self.spin_param2.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 3px;")
        self.lbl_param2 = QLabel("Delta Temperature (K):")
        self.lbl_param2.setStyleSheet("color: #898989; font-size: 11px;")
        self.inputs_form.addRow(self.lbl_param2, self.spin_param2)

        self.spin_param3 = QDoubleSpinBox()
        self.spin_param3.setRange(0.0, 1e9)
        self.spin_param3.setDecimals(4)
        self.spin_param3.setValue(0.01)
        self.spin_param3.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 3px;")
        self.lbl_param3 = QLabel("Thickness (m):")
        self.lbl_param3.setStyleSheet("color: #898989; font-size: 11px;")
        self.inputs_form.addRow(self.lbl_param3, self.spin_param3)
        self.lbl_param3.setVisible(False)
        self.spin_param3.setVisible(False)

        cc_layout.addLayout(self.inputs_form)
        tc_layout.addWidget(calc_ctrl_card)

        # Status and Gate Checks Splitter
        calc_res_splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left: Gate Checks Table (G0-G6)
        gate_card = QFrame()
        gate_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 8px;")
        gc_layout = QVBoxLayout(gate_card)
        gc_title = QLabel("VERIFICATION GATES STATUS (G0-G6)")
        gc_title.setStyleSheet("color: #ffffff; font-weight: 700; font-size: 11px; letter-spacing: 0.5px;")
        gc_layout.addWidget(gc_title)

        self.tbl_gates = QTableWidget()
        self.tbl_gates.setColumnCount(4)
        self.tbl_gates.setHorizontalHeaderLabels(["Gate ID", "Gate Check", "Status", "Rejection / Disclosed Reason"])
        self.tbl_gates.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_gates.horizontalHeader().setStretchLastSection(True)
        self.tbl_gates.setStyleSheet("""
            QTableWidget {
                background-color: #060709;
                border: 1px solid rgba(242, 242, 242, 0.15);
                border-radius: 1px;
                color: #ededed;
                gridline-color: rgba(242, 242, 242, 0.10);
                font-size: 11px;
            }
            QHeaderView::section {
                background-color: #111111;
                color: #898989;
                font-weight: 700;
                padding: 4px;
                border: none;
                border-bottom: 1px solid rgba(242, 242, 242, 0.15);
            }
        """)
        gc_layout.addWidget(self.tbl_gates)
        calc_res_splitter.addWidget(gate_card)

        # Right: Calculation Output & Assumptions
        out_card = QFrame()
        out_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 8px;")
        oc_layout = QVBoxLayout(out_card)
        oc_title = QLabel("CALCULATION RESULTS & ACTIONABLE CAVEATS")
        oc_title.setStyleSheet("color: #ffffff; font-weight: 700; font-size: 11px; letter-spacing: 0.5px;")
        oc_layout.addWidget(oc_title)

        self.lbl_calc_status_badge = QLabel("STATUS: AWAITING EXECUTION")
        self.lbl_calc_status_badge.setStyleSheet("background-color: #111111; color: #898989; border: 1px solid rgba(242, 242, 242, 0.18); padding: 6px; border-radius: 1px; font-weight: 700; font-size: 11px; font-family: 'Geist Mono', monospace;")
        oc_layout.addWidget(self.lbl_calc_status_badge)

        self.txt_calc_output = QTextEdit()
        self.txt_calc_output.setReadOnly(True)
        self.txt_calc_output.setStyleSheet("background-color: #060709; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 1px; color: #ededed; font-family: 'Geist Mono', 'Consolas', monospace; font-size: 11px;")
        oc_layout.addWidget(self.txt_calc_output)

        calc_res_splitter.addWidget(out_card)
        tc_layout.addWidget(calc_res_splitter, 1)

        self.tabs.addTab(tab_calc, "Engineering Calculations (G0-G6 Gates)")

        main_layout.addWidget(self.tabs)
        self._on_calc_type_changed()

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
                background-color: #060709;
                border: 1px solid rgba(242, 242, 242, 0.15);
                border-radius: 1px;
                color: #ededed;
                gridline-color: rgba(242, 242, 242, 0.10);
                font-size: 11px;
            }
            QHeaderView::section {
                background-color: #111111;
                color: #898989;
                font-weight: 700;
                padding: 6px;
                border: none;
                border-bottom: 1px solid rgba(242, 242, 242, 0.15);
            }
        """)
        return table

    def _populate_catalogue(self) -> None:
        generic_mats = [m for m in self.materials.values() if m.evidence_domain != EvidenceDomain.ASTROBASE_PUBLIC_EVIDENCE]
        astro_mats = [m for m in self.materials.values() if m.evidence_domain == EvidenceDomain.ASTROBASE_PUBLIC_EVIDENCE]

        self._fill_table(self.tbl_generic, generic_mats)
        self._fill_table(self.tbl_astro, astro_mats)

        # Select first generic item by default
        if generic_mats:
            self._inspect_material(generic_mats[0].material_id)

    def _fill_table(self, table: QTableWidget, mats: list[MaterialRecord]) -> None:
        table.setRowCount(len(mats))
        for row, m in enumerate(mats):
            table.setItem(row, 0, QTableWidgetItem(m.material_id))
            table.setItem(row, 1, QTableWidgetItem(m.designation))
            table.setItem(row, 2, QTableWidgetItem(m.uns_number or "N/A"))
            table.setItem(row, 3, QTableWidgetItem(m.family.value))
            table.setItem(row, 4, QTableWidgetItem(m.condition))
            table.setItem(row, 5, QTableWidgetItem(str(len(m.properties))))
            status_item = QTableWidgetItem(m.evidence_domain.value)
            if m.evidence_domain == EvidenceDomain.ASTROBASE_PUBLIC_EVIDENCE:
                status_item.setForeground(Qt.GlobalColor.yellow)
            else:
                status_item.setForeground(Qt.GlobalColor.cyan)
            table.setItem(row, 6, status_item)

    def _on_add_material(self) -> None:
        dlg = MaterialCustomizeDialog(self)
        if dlg.exec():
            self.materials = get_seed_materials()
            self._populate_catalogue()
            if dlg.saved_material:
                self._inspect_material(dlg.saved_material.material_id)

    def _on_clone_material(self) -> None:
        dlg = MaterialCustomizeDialog(self, base_material=self._selected_material)
        if dlg.exec():
            self.materials = get_seed_materials()
            self._populate_catalogue()
            if dlg.saved_material:
                self._inspect_material(dlg.saved_material.material_id)

    def _on_generic_selection_changed(self) -> None:
        sel = self.tbl_generic.selectedItems()
        if sel:
            mat_id = self.tbl_generic.item(sel[0].row(), 0).text()
            self._inspect_material(mat_id)

    def _on_astro_selection_changed(self) -> None:
        sel = self.tbl_astro.selectedItems()
        if sel:
            mat_id = self.tbl_astro.item(sel[0].row(), 0).text()
            self._inspect_material(mat_id)

    def _inspect_material(self, material_id: str) -> None:
        mat = self.materials.get(material_id)
        if not mat:
            return

        self._selected_material = mat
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
            self.lbl_readiness_banner.setStyleSheet("background-color: rgba(255, 184, 41, 0.12); color: #ffb829; border: 1px solid rgba(255, 184, 41, 0.3); border-radius: 1px; padding: 6px 10px; font-family: 'Geist Mono', 'Consolas', monospace; font-size: 11px; font-weight: 700;")
        elif "CS-1020" in mat.material_id:
            self.lbl_readiness_banner.setText("PROPERTY STATUS: REVIEW REQUIRED — Secondary source candidate unverified for engineering calculations. Fatigue: HARD-BLOCKED.")
            self.lbl_readiness_banner.setStyleSheet("background-color: rgba(255, 184, 41, 0.12); color: #ffb829; border: 1px solid rgba(255, 184, 41, 0.3); border-radius: 1px; padding: 6px 10px; font-family: 'Geist Mono', 'Consolas', monospace; font-size: 11px; font-weight: 700;")
        else:
            self.lbl_readiness_banner.setText(
                f"PROPERTY STATUS: CANDIDATE PROPERTIES AVAILABLE ({prop_summary}) — "
                "CALCULATION ENGINE: OPERATIONAL (Gates G0-G6 enforced; preliminary estimates only). Fatigue: HARD-BLOCKED."
            )
            self.lbl_readiness_banner.setStyleSheet("background-color: rgba(0, 192, 240, 0.12); color: #00c0f0; border: 1px solid rgba(0, 192, 240, 0.3); border-radius: 1px; padding: 6px 10px; font-family: 'Geist Mono', 'Consolas', monospace; font-size: 11px; font-weight: 700;")

    def _on_calc_type_changed(self) -> None:
        calc_id = self.cb_calculation_type.currentData()
        if not calc_id:
            return

        self.lbl_param3.setVisible(False)
        self.spin_param3.setVisible(False)

        if calc_id == CalculationType.LINEAR_THERMAL_EXPANSION.value:
            self.lbl_param1.setText("Initial Length (m):")
            self.spin_param1.setValue(1.0)
            self.lbl_param2.setText("Delta Temperature (K):")
            self.spin_param2.setValue(50.0)
        elif calc_id == CalculationType.VOLUMETRIC_THERMAL_EXPANSION.value:
            self.lbl_param1.setText("Initial Volume (m³):")
            self.spin_param1.setValue(0.001)
            self.lbl_param2.setText("Delta Temperature (K):")
            self.spin_param2.setValue(50.0)
        elif calc_id == CalculationType.MASS_FROM_DENSITY_VOLUME.value:
            self.lbl_param1.setText("Volume (m³):")
            self.spin_param1.setValue(0.005)
            self.lbl_param2.setText("Unused:")
            self.spin_param2.setValue(0.0)
        elif calc_id == CalculationType.STEADY_CONDUCTION_1D.value:
            self.lbl_param1.setText("Area (m²):")
            self.spin_param1.setValue(0.05)
            self.lbl_param2.setText("Delta Temperature (K):")
            self.spin_param2.setValue(100.0)
            self.lbl_param3.setText("Thickness (m):")
            self.spin_param3.setValue(0.01)
            self.lbl_param3.setVisible(True)
            self.spin_param3.setVisible(True)
        elif calc_id == CalculationType.THERMAL_ENERGY.value:
            self.lbl_param1.setText("Mass (kg):")
            self.spin_param1.setValue(2.5)
            self.lbl_param2.setText("Delta Temperature (K):")
            self.spin_param2.setValue(30.0)
        elif calc_id == CalculationType.ELASTIC_AXIAL_STRESS_STRAIN.value:
            self.lbl_param1.setText("Axial Force (N):")
            self.spin_param1.setValue(5000.0)
            self.lbl_param2.setText("Cross-Section Area (m²):")
            self.spin_param2.setValue(0.0001)
        elif calc_id == CalculationType.IDEAL_CONSTRAINED_THERMAL_STRESS.value:
            self.lbl_param1.setText("Delta Temperature (K):")
            self.spin_param1.setValue(40.0)
            self.lbl_param2.setText("Unused:")
            self.spin_param2.setValue(0.0)
        elif calc_id == CalculationType.THERMAL_RESISTANCE.value:
            self.lbl_param1.setText("Thickness (m):")
            self.spin_param1.setValue(0.005)
            self.lbl_param2.setText("Area (m²):")
            self.spin_param2.setValue(0.02)
        elif calc_id == CalculationType.SAFETY_FACTOR.value:
            self.lbl_param1.setText("Applied Stress (Pa):")
            self.spin_param1.setValue(1.5e8)
            self.lbl_param2.setText("Unused:")
            self.spin_param2.setValue(0.0)
        elif calc_id == CalculationType.FATIGUE_ASSESSMENT.value:
            self.lbl_param1.setText("Stress Amplitude (Pa):")
            self.spin_param1.setValue(1.0e8)
            self.lbl_param2.setText("Mean Stress (Pa):")
            self.spin_param2.setValue(5.0e7)

    def _on_execute_calculation(self) -> None:
        if not self._selected_material:
            self.lbl_calc_status_badge.setText("STATUS: ERROR — No material selected")
            self.lbl_calc_status_badge.setStyleSheet("background-color: #450a0a; color: #ef4444; padding: 6px; border-radius: 4px; font-weight: 700;")
            return

        calc_id = self.cb_calculation_type.currentData()
        inputs: dict[str, float] = {}

        if calc_id == CalculationType.LINEAR_THERMAL_EXPANSION.value:
            inputs["initial_length"] = self.spin_param1.value()
            inputs["delta_temperature"] = self.spin_param2.value()
        elif calc_id == CalculationType.VOLUMETRIC_THERMAL_EXPANSION.value:
            inputs["initial_volume"] = self.spin_param1.value()
            inputs["delta_temperature"] = self.spin_param2.value()
        elif calc_id == CalculationType.MASS_FROM_DENSITY_VOLUME.value:
            inputs["volume"] = self.spin_param1.value()
        elif calc_id == CalculationType.STEADY_CONDUCTION_1D.value:
            inputs["area"] = self.spin_param1.value()
            inputs["delta_temperature"] = self.spin_param2.value()
            inputs["thickness"] = self.spin_param3.value()
        elif calc_id == CalculationType.THERMAL_ENERGY.value:
            inputs["mass"] = self.spin_param1.value()
            inputs["delta_temperature"] = self.spin_param2.value()
        elif calc_id == CalculationType.ELASTIC_AXIAL_STRESS_STRAIN.value:
            inputs["force"] = self.spin_param1.value()
            inputs["area"] = self.spin_param2.value()
        elif calc_id == CalculationType.IDEAL_CONSTRAINED_THERMAL_STRESS.value:
            inputs["delta_temperature"] = self.spin_param1.value()
        elif calc_id == CalculationType.THERMAL_RESISTANCE.value:
            inputs["thickness"] = self.spin_param1.value()
            inputs["area"] = self.spin_param2.value()
        elif calc_id == CalculationType.SAFETY_FACTOR.value:
            inputs["applied_stress"] = self.spin_param1.value()
        elif calc_id == CalculationType.FATIGUE_ASSESSMENT.value:
            inputs["stress_amplitude"] = self.spin_param1.value()
            inputs["mean_stress"] = self.spin_param2.value()

        try:
            res: CalculationResult = EngineeringCalculationEngine.execute(
                calc_type=calc_id,
                material=self._selected_material,
                inputs=inputs,
            )
        except Exception as exc:
            self.lbl_calc_status_badge.setText(f"STATUS: EXECUTION EXCEPTION — {exc}")
            self.lbl_calc_status_badge.setStyleSheet("background-color: rgba(239, 68, 68, 0.12); color: #ef4444; border: 1px solid #ef4444; padding: 6px; border-radius: 1px; font-weight: 700; font-family: 'Geist Mono', monospace;")
            return

        # Update Badge
        if res.status == CalculationStatus.CALCULATED:
            self.lbl_calc_status_badge.setText(f"STATUS: {res.status.value} (All G0-G6 Gates Passed)")
            self.lbl_calc_status_badge.setStyleSheet("background-color: rgba(16, 185, 129, 0.12); color: #10b981; border: 1px solid #10b981; padding: 6px; border-radius: 1px; font-weight: 700; font-family: 'Geist Mono', monospace;")
        else:
            self.lbl_calc_status_badge.setText(f"STATUS: {res.status.value} (Gate Rejection / Hard-Blocked)")
            self.lbl_calc_status_badge.setStyleSheet("background-color: rgba(255, 184, 41, 0.12); color: #ffb829; border: 1px solid #ffb829; padding: 6px; border-radius: 1px; font-weight: 700; font-family: 'Geist Mono', monospace;")

        # Populate Gates Table
        self.tbl_gates.setRowCount(len(res.gate_checks))
        for r_idx, g in enumerate(res.gate_checks):
            self.tbl_gates.setItem(r_idx, 0, QTableWidgetItem(g.gate_id))
            self.tbl_gates.setItem(r_idx, 1, QTableWidgetItem(g.gate_name))
            status_item = QTableWidgetItem("PASSED" if g.passed else "BLOCKED")
            status_item.setForeground(Qt.GlobalColor.green if g.passed else Qt.GlobalColor.red)
            self.tbl_gates.setItem(r_idx, 2, status_item)
            self.tbl_gates.setItem(r_idx, 3, QTableWidgetItem(g.rejection_reason or "Criteria satisfied"))

        # Populate Output Text
        lines = [
            f"=== CALCULATION MANIFEST: {res.calculation_id.value.upper()} ===",
            f"Material ID: {res.material_id_used or 'None'}",
            f"Status: {res.status.value}",
            f"Properties Consumed: {', '.join(res.property_ids_used) or 'None'}",
            "",
            "--- CALCULATED OUTPUTS ---",
        ]
        if res.outputs:
            for out in res.outputs:
                disp_str = f" ({out.display_value:.4g} {out.display_unit})" if out.display_value is not None and out.display_unit else ""
                lines.append(f"  • {out.name}: {out.value:.6g} {out.unit}{disp_str}")
        else:
            lines.append("  (No numerical outputs generated due to gate blocking)")

        lines.append("")
        lines.append("--- PHYSICAL ASSUMPTIONS ---")
        for asm in res.assumptions:
            lines.append(f"  [A] {asm}")

        if res.warnings:
            lines.append("")
            lines.append("--- ACTIONABLE WARNINGS ---")
            for w in res.warnings:
                lines.append(f"  [!] {w}")

        lines.append("")
        lines.append(f"LEGAL NOTICE: {res.disclaimer}")

        self.txt_calc_output.setPlainText("\n".join(lines))
