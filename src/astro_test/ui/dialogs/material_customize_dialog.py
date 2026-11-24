"""Material Customization and Addition Dialog with Automated 3-Unit System Conversion.

Supports:
- SI (Canonical: kg/m³, Pa, W/m·K, J/kg·K, K)
- Imperial (US Customary: lb/in³, Msi/ksi, BTU/hr·ft·°F, BTU/lb·°F, °F)
- Metric/CGS (Engineering: g/cm³, MPa/bar, cal/s·cm·°C, cal/g·°C, °C)
Enables cloning, custom grades, and automatic property conversions.
"""

from datetime import date
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from astro_test.contracts.material import (
    EvidenceDomain,
    MaterialFamily,
    MaterialPropertyRecord,
    MaterialPropertyType,
    MaterialRecord,
    ProvenanceQuality,
    StatisticType,
)
from astro_test.materials.custom_materials_manager import (
    CustomMaterialsManager,
    UnitConverter,
    UnitSystem,
)


class MaterialCustomizeDialog(QDialog):
    """Dialog for creating, customizing, and cloning aerospace materials with 3-unit systems."""

    def __init__(
        self,
        parent: QWidget | None = None,
        base_material: MaterialRecord | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add / Customize Material — AstroBase Multi-Unit Registry")
        self.resize(560, 680)
        self.setStyleSheet("""
            QDialog {
                background-color: #060709;
                color: #ededed;
            }
            QLabel {
                color: #898989;
                font-size: 11px;
                font-weight: 600;
            }
            QLineEdit, QComboBox, QDoubleSpinBox {
                background-color: #0d0d0d;
                color: #ededed;
                border: 1px solid rgba(242, 242, 242, 0.18);
                border-radius: 1px;
                padding: 5px 8px;
                font-size: 11px;
            }
            QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus {
                border-color: #ffb829;
            }
            QComboBox::drop-down {
                border: none;
            }
        """)

        self.base_material = base_material
        self.current_unit_system = UnitSystem.SI
        self.saved_material: MaterialRecord | None = None
        self._build_ui()
        if self.base_material:
            self._load_from_base()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        header = QLabel("CUSTOM MATERIAL SPECIFICATION & UNIT CONVERTER")
        header.setStyleSheet("color: #ffb829; font-weight: 700; font-size: 13px; letter-spacing: 0.5px;")
        layout.addWidget(header)

        sub = QLabel("Input properties in SI, Imperial, or Metric/CGS. Values automatically convert to canonical SI.")
        sub.setStyleSheet("color: #898989; font-size: 11px; margin-bottom: 6px;")
        layout.addWidget(sub)

        form_frame = QFrame()
        form_frame.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 1px; padding: 12px;")
        form = QFormLayout(form_frame)
        form.setSpacing(10)

        self.txt_id = QLineEdit()
        self.txt_id.setPlaceholderText("e.g. MAT-CUSTOM-INCONEL-718-LPBF")
        form.addRow("Material ID *:", self.txt_id)

        self.txt_designation = QLineEdit()
        self.txt_designation.setPlaceholderText("e.g. Custom Inconel 718 Additive")
        form.addRow("Designation *:", self.txt_designation)

        self.txt_uns = QLineEdit()
        self.txt_uns.setPlaceholderText("e.g. N07718")
        form.addRow("UNS Number:", self.txt_uns)

        self.cb_family = QComboBox()
        for f in MaterialFamily:
            self.cb_family.addItem(f.value.replace("_", " ").title(), f.value)
        form.addRow("Material Family:", self.cb_family)

        self.txt_condition = QLineEdit()
        self.txt_condition.setPlaceholderText("e.g. Direct Aged LPBF / AMS 5662")
        form.addRow("Condition / Temper:", self.txt_condition)

        # Unit System Selector
        self.cb_unit_system = QComboBox()
        self.cb_unit_system.addItem("1. SI Metric (kg/m³, GPa, MPa, W/(m·K), J/(kg·K), K)", UnitSystem.SI.value)
        self.cb_unit_system.addItem("2. Imperial US (lb/in³, Msi, ksi, BTU/hr·ft·°F, BTU/lb·°F, °F)", UnitSystem.IMPERIAL.value)
        self.cb_unit_system.addItem("3. Metric Technical / CGS (g/cm³, MPa, bar, cal/s·cm·°C, cal/g·°C, °C)", UnitSystem.METRIC_CGS.value)
        self.cb_unit_system.currentIndexChanged.connect(self._on_unit_system_changed)
        form.addRow("Unit System System *:", self.cb_unit_system)

        # Property Inputs
        self.spin_density = self._create_spin(0.0, 1e6, 8190.0, 2)
        self.lbl_density_unit = QLabel("kg/m³")
        form.addRow("Density:", self._wrap_with_unit(self.spin_density, self.lbl_density_unit))

        self.spin_modulus = self._create_spin(0.0, 1e6, 200.0, 2)
        self.lbl_modulus_unit = QLabel("GPa")
        form.addRow("Elastic Modulus:", self._wrap_with_unit(self.spin_modulus, self.lbl_modulus_unit))

        self.spin_yield = self._create_spin(0.0, 1e7, 1100.0, 2)
        self.lbl_yield_unit = QLabel("MPa")
        form.addRow("Yield Strength:", self._wrap_with_unit(self.spin_yield, self.lbl_yield_unit))

        self.spin_ultimate = self._create_spin(0.0, 1e7, 1375.0, 2)
        self.lbl_ultimate_unit = QLabel("Ultimate Strength:", )
        self.lbl_ultimate_unit = QLabel("MPa")
        form.addRow("Ultimate Strength:", self._wrap_with_unit(self.spin_ultimate, self.lbl_ultimate_unit))

        self.spin_k = self._create_spin(0.0, 1e4, 11.4, 3)
        self.lbl_k_unit = QLabel("W/(m·K)")
        form.addRow("Thermal Conductivity:", self._wrap_with_unit(self.spin_k, self.lbl_k_unit))

        self.spin_cp = self._create_spin(0.0, 1e5, 435.0, 2)
        self.lbl_cp_unit = QLabel("J/(kg·K)")
        form.addRow("Specific Heat:", self._wrap_with_unit(self.spin_cp, self.lbl_cp_unit))

        self.spin_cte = self._create_spin(0.0, 1e3, 13.0, 3)
        self.lbl_cte_unit = QLabel("1e-6/K")
        form.addRow("CTE:", self._wrap_with_unit(self.spin_cte, self.lbl_cte_unit))

        self.spin_melt = self._create_spin(0.0, 1e4, 1609.0, 2)
        self.lbl_melt_unit = QLabel("K")
        form.addRow("Melting Point:", self._wrap_with_unit(self.spin_melt, self.lbl_melt_unit))

        self.txt_source = QLineEdit()
        self.txt_source.setText("Internal AstroBase Engineering Specification / Test Stand Data")
        form.addRow("Source Citation:", self.txt_source)

        self.txt_notes = QLineEdit()
        self.txt_notes.setPlaceholderText("Usage guidelines, thermal limits, flight qualification")
        form.addRow("Engineering Notes:", self.txt_notes)

        layout.addWidget(form_frame)

        # Buttons
        btn_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        btn_box.accepted.connect(self._on_save)
        btn_box.rejected.connect(self.reject)
        layout.addWidget(btn_box)

    def _create_spin(self, min_v: float, max_v: float, def_v: float, decimals: int) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(min_v, max_v)
        spin.setValue(def_v)
        spin.setDecimals(decimals)
        return spin

    def _wrap_with_unit(self, spin: QDoubleSpinBox, lbl_unit: QLabel) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        h.addWidget(spin, 1)
        lbl_unit.setFixedWidth(85)
        lbl_unit.setStyleSheet("color: #ffb829; font-weight: 700; font-size: 11px;")
        h.addWidget(lbl_unit)
        return w

    def _load_from_base(self) -> None:
        if not self.base_material:
            return
        bm = self.base_material
        self.txt_id.setText(f"{bm.material_id}-CUSTOM")
        self.txt_designation.setText(f"{bm.designation} (Custom Grade)")
        self.txt_uns.setText(bm.uns_number or "")
        idx = self.cb_family.findData(bm.family.value)
        if idx >= 0:
            self.cb_family.setCurrentIndex(idx)
        self.txt_condition.setText(f"{bm.condition} (Modified)")
        self.txt_notes.setText(f"Customized from {bm.designation}.")

        # Populate SI values
        if prop := bm.get_property(MaterialPropertyType.DENSITY):
            self.spin_density.setValue(prop.value_si)
        if prop := bm.get_property(MaterialPropertyType.ELASTIC_MODULUS):
            self.spin_modulus.setValue(prop.value_si / 1e9)
        if prop := bm.get_property(MaterialPropertyType.YIELD_STRENGTH):
            self.spin_yield.setValue(prop.value_si / 1e6)
        if prop := bm.get_property(MaterialPropertyType.ULTIMATE_STRENGTH):
            self.spin_ultimate.setValue(prop.value_si / 1e6)
        if prop := bm.get_property(MaterialPropertyType.THERMAL_CONDUCTIVITY):
            self.spin_k.setValue(prop.value_si)
        if prop := bm.get_property(MaterialPropertyType.SPECIFIC_HEAT):
            self.spin_cp.setValue(prop.value_si)
        if prop := bm.get_property(MaterialPropertyType.CTE):
            self.spin_cte.setValue(prop.value_si * 1e6)
        if prop := bm.get_property(MaterialPropertyType.MELTING_POINT):
            self.spin_melt.setValue(prop.value_si)

    def _on_unit_system_changed(self) -> None:
        new_sys = UnitSystem(self.cb_unit_system.currentData())
        old_sys = self.current_unit_system
        if new_sys == old_sys:
            return

        # Properties mapping
        prop_spins = [
            (MaterialPropertyType.DENSITY, self.spin_density, self.lbl_density_unit),
            (MaterialPropertyType.ELASTIC_MODULUS, self.spin_modulus, self.lbl_modulus_unit),
            (MaterialPropertyType.YIELD_STRENGTH, self.spin_yield, self.lbl_yield_unit),
            (MaterialPropertyType.ULTIMATE_STRENGTH, self.spin_ultimate, self.lbl_ultimate_unit),
            (MaterialPropertyType.THERMAL_CONDUCTIVITY, self.spin_k, self.lbl_k_unit),
            (MaterialPropertyType.SPECIFIC_HEAT, self.spin_cp, self.lbl_cp_unit),
            (MaterialPropertyType.CTE, self.spin_cte, self.lbl_cte_unit),
            (MaterialPropertyType.MELTING_POINT, self.spin_melt, self.lbl_melt_unit),
        ]

        for p_type, spin, lbl in prop_spins:
            curr_val = spin.value()
            val_si, _, _, _ = UnitConverter.convert_to_si(p_type, curr_val, old_sys)
            conv_val, new_unit_label = UnitConverter.convert_from_si(p_type, val_si, new_sys)
            spin.setValue(conv_val)
            lbl.setText(new_unit_label)

        self.current_unit_system = new_sys

    def _on_save(self) -> None:
        m_id = self.txt_id.text().strip()
        desig = self.txt_designation.text().strip()
        if not m_id or not desig:
            QMessageBox.warning(self, "Validation Error", "Material ID and Designation are required.")
            return

        sys = self.current_unit_system
        props: dict[str, MaterialPropertyRecord] = {}

        def _add_prop(p_type: MaterialPropertyType, spin: QDoubleSpinBox):
            val = spin.value()
            val_si, unit_si, orig_val, orig_unit = UnitConverter.convert_to_si(p_type, val, sys)
            props[p_type.value] = MaterialPropertyRecord(
                property_id=p_type,
                value_si=val_si,
                unit_si=unit_si,
                original_value=orig_val,
                original_unit=orig_unit,
                statistic_type=StatisticType.NOMINAL,
                condition=self.txt_condition.text().strip() or "Custom Specification",
                temperature_k=293.15,
                source_publisher="AstroBase Engineering",
                source_title=self.txt_source.text().strip() or "Custom Materials Registry Entry",
                source_locator="AstroBase CAD / CAE Database",
                retrieval_date=date.today(),
                quality_status=ProvenanceQuality.VERIFIED,
                uncertainty="CUSTOM_QUALIFIED",
            )

        _add_prop(MaterialPropertyType.DENSITY, self.spin_density)
        _add_prop(MaterialPropertyType.ELASTIC_MODULUS, self.spin_modulus)
        _add_prop(MaterialPropertyType.YIELD_STRENGTH, self.spin_yield)
        _add_prop(MaterialPropertyType.ULTIMATE_STRENGTH, self.spin_ultimate)
        _add_prop(MaterialPropertyType.THERMAL_CONDUCTIVITY, self.spin_k)
        _add_prop(MaterialPropertyType.SPECIFIC_HEAT, self.spin_cp)
        _add_prop(MaterialPropertyType.CTE, self.spin_cte)
        _add_prop(MaterialPropertyType.MELTING_POINT, self.spin_melt)

        record = MaterialRecord(
            material_id=m_id,
            designation=desig,
            uns_number=self.txt_uns.text().strip() or None,
            family=MaterialFamily(self.cb_family.currentData()),
            condition=self.txt_condition.text().strip() or "Custom Specification",
            evidence_domain=EvidenceDomain.GENERIC_REFERENCE_CANDIDATE,
            properties=props,
            notes=self.txt_notes.text().strip(),
        )

        CustomMaterialsManager().save_custom_material(record)
        self.saved_material = record
        self.accept()
