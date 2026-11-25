"""Interactive Engineering Unit Converter Dialog.

Compliant with SI Brochure and NIST SP 811 standards.
Provides dimensionally validated real-time conversions for all aerospace
and test-stand physical quantities.
"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from astro_test.contracts.unit import CanonicalQuantity
from astro_test.services.unit_service import unit_service


class EngineeringUnitConverterDialog(QDialog):
    """
    Dedicated interactive dialog for converting readings between engineering units.
    Features real-time recalculation, formula breakdown, and common aerospace presets.
    """

    QUANTITY_OPTIONS: list[tuple[str, CanonicalQuantity]] = [
        ("Pressure (Fluid / Pneumatic / Chamber)", CanonicalQuantity.PRESSURE),
        ("Temperature (Cryogenic / Combustion)", CanonicalQuantity.TEMPERATURE),
        ("Force & Thrust (Engine / Actuator)", CanonicalQuantity.FORCE),
        ("Acceleration & Vibration (Structural)", CanonicalQuantity.ACCELERATION),
        ("Mass Flow Rate (Propellant Ingestion)", CanonicalQuantity.MASS_FLOW),
        ("Volumetric Flow Rate (Hydraulic / Coolant)", CanonicalQuantity.VOLUMETRIC_FLOW),
        ("Frequency & Shaft Speed (Turbomachinery)", CanonicalQuantity.FREQUENCY),
        ("Voltage (Transducer / Excitation)", CanonicalQuantity.VOLTAGE),
        ("Current (Power / Instrumentation)", CanonicalQuantity.CURRENT),
        ("Length & Deflection (Extensometer)", CanonicalQuantity.LENGTH),
        ("Power (Turbopump Shaft Power)", CanonicalQuantity.POWER),
        ("Energy & Heat Work (Calorimetry)", CanonicalQuantity.ENERGY),
        ("Stress & Modulus (Proof / Burst)", CanonicalQuantity.STRESS),
    ]

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("ASTRO-TEST // Engineering Unit Converter")
        self.setMinimumSize(560, 440)
        self._build_ui()
        self._recalculate()

    def _build_ui(self) -> None:
        self.setStyleSheet("""
            QDialog {
                background-color: #0c0d0f;
                color: #ffffff;
            }
            QLabel {
                color: #d1d5db;
                font-family: 'Segoe UI', sans-serif;
            }
            QComboBox {
                background-color: #161616;
                color: #ffffff;
                border: 1px solid rgba(242, 242, 242, 0.20);
                border-radius: 2px;
                padding: 5px 8px;
                font-size: 11.5px;
                font-weight: 600;
            }
            QComboBox:hover {
                border-color: #ffb829;
            }
            QComboBox QAbstractItemView {
                background-color: #1a1a1a;
                color: #ffffff;
                selection-background-color: #ffb829;
                selection-color: #000000;
                border: 1px solid #333333;
                padding: 4px;
            }
            QDoubleSpinBox {
                background-color: #161616;
                color: #ffffff;
                border: 1px solid rgba(242, 242, 242, 0.20);
                border-radius: 2px;
                padding: 5px 8px;
                font-family: 'Geist Mono', 'Consolas', monospace;
                font-size: 13px;
                font-weight: 700;
            }
            QDoubleSpinBox:focus {
                border-color: #ffb829;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        # 1. Header Row
        header_frame = QFrame()
        header_frame.setStyleSheet("background-color: transparent;")
        h_box = QVBoxLayout(header_frame)
        h_box.setContentsMargins(0, 0, 0, 0)
        h_box.setSpacing(2)

        lbl_title = QLabel("ENGINEERING UNIT CONVERTER // AEROSPACE DAQ")
        lbl_title.setStyleSheet("color: #ffb829; font-weight: 800; font-size: 12.5px; letter-spacing: 1px; font-family: 'Geist Mono', 'Consolas', monospace;")
        h_box.addWidget(lbl_title)

        lbl_sub = QLabel("NIST SP 811 & SI Brochure compliant affine transformations with exact arithmetic caching.")
        lbl_sub.setStyleSheet("color: #898989; font-size: 11px;")
        h_box.addWidget(lbl_sub)
        layout.addWidget(header_frame)

        # 2. Physical Quantity Selection
        qty_box = QHBoxLayout()
        qty_box.setSpacing(8)
        lbl_qty = QLabel("Physical Dimension:")
        lbl_qty.setStyleSheet("font-weight: 600; font-size: 11.5px; color: #ededed;")
        qty_box.addWidget(lbl_qty)

        self.combo_quantity = QComboBox()
        for label, qty_enum in self.QUANTITY_OPTIONS:
            self.combo_quantity.addItem(label, qty_enum)
        self.combo_quantity.currentIndexChanged.connect(self._on_quantity_changed)
        qty_box.addWidget(self.combo_quantity, 1)
        layout.addLayout(qty_box)

        # 3. Input & Conversion Grid Card
        conv_card = QFrame()
        conv_card.setStyleSheet("""
            QFrame {
                background-color: #111111;
                border: 1px solid rgba(242, 242, 242, 0.18);
                border-radius: 2px;
                padding: 12px;
            }
        """)
        card_grid = QGridLayout(conv_card)
        card_grid.setSpacing(10)
        card_grid.setContentsMargins(8, 8, 8, 8)

        card_grid.addWidget(QLabel("Reading Input Value:"), 0, 0)
        self.spin_value = QDoubleSpinBox()
        self.spin_value.setRange(-1e9, 1e9)
        self.spin_value.setDecimals(4)
        self.spin_value.setValue(100.0)
        self.spin_value.valueChanged.connect(self._recalculate)
        card_grid.addWidget(self.spin_value, 1, 0)

        card_grid.addWidget(QLabel("From Unit:"), 0, 1)
        self.combo_from = QComboBox()
        self.combo_from.currentIndexChanged.connect(self._recalculate)
        card_grid.addWidget(self.combo_from, 1, 1)

        # Swap button
        self.btn_swap = QPushButton("⇄")
        self.btn_swap.setToolTip("Swap From and To units")
        self.btn_swap.setStyleSheet("""
            QPushButton {
                background-color: rgba(255, 184, 41, 0.10);
                color: #ffb829;
                border: 1px solid #ffb829;
                font-size: 14px;
                font-weight: 800;
                border-radius: 2px;
                padding: 4px 10px;
            }
            QPushButton:hover {
                background-color: #ffb829;
                color: #000000;
            }
        """)
        self.btn_swap.clicked.connect(self._swap_units)
        card_grid.addWidget(self.btn_swap, 1, 2)

        card_grid.addWidget(QLabel("To Target Unit:"), 0, 3)
        self.combo_to = QComboBox()
        self.combo_to.currentIndexChanged.connect(self._recalculate)
        card_grid.addWidget(self.combo_to, 1, 3)

        layout.addWidget(conv_card)

        # 4. Converted Result Display Card
        res_card = QFrame()
        res_card.setStyleSheet("""
            QFrame {
                background-color: #141414;
                border: 1px solid rgba(255, 184, 41, 0.35);
                border-radius: 2px;
                padding: 12px;
            }
        """)
        res_box = QVBoxLayout(res_card)
        res_box.setSpacing(4)
        res_box.setContentsMargins(12, 10, 12, 10)

        lbl_res_tag = QLabel("CONVERTED ENGINEERING READOUT:")
        lbl_res_tag.setStyleSheet("color: #898989; font-size: 10px; font-weight: 700; letter-spacing: 0.8px; font-family: 'Geist Mono', monospace;")
        res_box.addWidget(lbl_res_tag)

        self.lbl_result = QLabel("—")
        self.lbl_result.setStyleSheet("""
            color: #ffffff;
            font-size: 26px;
            font-weight: 800;
            font-family: 'Geist Mono', 'Consolas', monospace;
            letter-spacing: 0.5px;
        """)
        res_box.addWidget(self.lbl_result)

        self.lbl_formula = QLabel("Formula: y = m · x + c")
        self.lbl_formula.setStyleSheet("color: #ffb829; font-size: 11px; font-family: 'Consolas', monospace;")
        res_box.addWidget(self.lbl_formula)

        self.lbl_status = QLabel("● Dimensionally Compatible (NIST SP 811)")
        self.lbl_status.setStyleSheet("color: #10b981; font-size: 10.5px; font-weight: 600;")
        res_box.addWidget(self.lbl_status)

        layout.addWidget(res_card)

        # 5. Quick Aerospace Presets Bar
        preset_frame = QFrame()
        preset_layout = QHBoxLayout(preset_frame)
        preset_layout.setContentsMargins(0, 0, 0, 0)
        preset_layout.setSpacing(6)

        lbl_pre = QLabel("Presets:")
        lbl_pre.setStyleSheet("color: #898989; font-size: 11px; font-weight: 600;")
        preset_layout.addWidget(lbl_pre)

        presets = [
            ("100 bar → psi", CanonicalQuantity.PRESSURE, 100.0, "bar", "psi"),
            ("20 °C → °F", CanonicalQuantity.TEMPERATURE, 20.0, "°C", "°F"),
            ("50 kN → lbf", CanonicalQuantity.FORCE, 50.0, "kN", "lbf"),
            ("1 atm → bar", CanonicalQuantity.PRESSURE, 1.0, "atm", "bar"),
            ("9.81 m/s² → g", CanonicalQuantity.ACCELERATION, 9.80665, "m/s²", "g"),
            ("2500 rpm → Hz", CanonicalQuantity.FREQUENCY, 2500.0, "rpm", "Hz"),
        ]

        for label, q_enum, val, u_from, u_to in presets:
            btn_p = QPushButton(label)
            btn_p.setStyleSheet("""
                QPushButton {
                    background-color: rgba(227, 227, 227, 0.05);
                    color: #ededed;
                    border: 1px solid rgba(242, 242, 242, 0.25);
                    border-radius: 1px;
                    padding: 3px 7px;
                    font-size: 10px;
                    font-family: 'Consolas', monospace;
                }
                QPushButton:hover {
                    background-color: rgba(255, 184, 41, 0.15);
                    border-color: #ffb829;
                    color: #ffb829;
                }
            """)
            btn_p.clicked.connect(lambda _, qe=q_enum, v=val, uf=u_from, ut=u_to: self.load_preset(qe, v, uf, ut))
            preset_layout.addWidget(btn_p)

        preset_layout.addStretch(1)
        layout.addWidget(preset_frame)

        # 6. Action Buttons Footer
        footer = QHBoxLayout()
        footer.setSpacing(10)

        self.btn_copy = QPushButton("📋 COPY VALUE")
        self.btn_copy.setStyleSheet("""
            QPushButton {
                background-color: rgba(255, 184, 41, 0.12);
                color: #ffb829;
                border: 1px solid #ffb829;
                border-radius: 2px;
                padding: 6px 14px;
                font-weight: 700;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #ffb829;
                color: #000000;
            }
        """)
        self.btn_copy.clicked.connect(self._copy_to_clipboard)
        footer.addWidget(self.btn_copy)

        footer.addStretch(1)

        btn_close = QPushButton("CLOSE")
        btn_close.setStyleSheet("""
            QPushButton {
                background-color: #1a1a1a;
                color: #ededed;
                border: 1px solid rgba(242, 242, 242, 0.25);
                border-radius: 2px;
                padding: 6px 16px;
                font-weight: 600;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #262626;
                color: #ffffff;
            }
        """)
        btn_close.clicked.connect(self.accept)
        footer.addWidget(btn_close)

        layout.addLayout(footer)

        # Initialize unit dropdowns for first quantity
        self._populate_units(CanonicalQuantity.PRESSURE)

    def _on_quantity_changed(self, index: int) -> None:
        qty = self.combo_quantity.currentData()
        if qty:
            self._populate_units(qty)
            self._recalculate()

    def _populate_units(self, quantity: CanonicalQuantity) -> None:
        self.combo_from.blockSignals(True)
        self.combo_to.blockSignals(True)
        self.combo_from.clear()
        self.combo_to.clear()

        units = unit_service.COMMON_ENGINEERING_UNITS.get(quantity, [])
        self.combo_from.addItems(units)
        self.combo_to.addItems(units)

        if len(units) >= 2:
            self.combo_from.setCurrentIndex(0)
            self.combo_to.setCurrentIndex(1)
        elif len(units) == 1:
            self.combo_from.setCurrentIndex(0)
            self.combo_to.setCurrentIndex(0)

        self.combo_from.blockSignals(False)
        self.combo_to.blockSignals(False)

    def _swap_units(self) -> None:
        from_idx = self.combo_from.currentIndex()
        to_idx = self.combo_to.currentIndex()
        self.combo_from.blockSignals(True)
        self.combo_to.blockSignals(True)
        self.combo_from.setCurrentIndex(to_idx)
        self.combo_to.setCurrentIndex(from_idx)
        self.combo_from.blockSignals(False)
        self.combo_to.blockSignals(False)
        self._recalculate()

    def load_preset(self, quantity: CanonicalQuantity, val: float, u_from: str, u_to: str) -> None:
        """Loads a defined conversion preset."""
        # Find quantity in combo
        for idx in range(self.combo_quantity.count()):
            if self.combo_quantity.itemData(idx) == quantity:
                self.combo_quantity.setCurrentIndex(idx)
                break

        self.spin_value.setValue(val)
        idx_f = self.combo_from.findText(u_from)
        if idx_f >= 0:
            self.combo_from.setCurrentIndex(idx_f)
        idx_t = self.combo_to.findText(u_to)
        if idx_t >= 0:
            self.combo_to.setCurrentIndex(idx_t)

        self._recalculate()

    def _recalculate(self) -> None:
        """Executes real-time unit conversion and updates UI display."""
        val = self.spin_value.value()
        u_from = self.combo_from.currentText()
        u_to = self.combo_to.currentText()

        if not u_from or not u_to:
            self.lbl_result.setText("—")
            self.lbl_formula.setText("Formula: —")
            return

        try:
            converted = unit_service.convert_display_fast(val, u_from, u_to)
            m, c, formula = unit_service.get_conversion_formula(u_from, u_to)

            self.lbl_result.setText(f"{converted:,.4f} {u_to}")
            self.lbl_formula.setText(f"Formula: {formula}")
            self.lbl_status.setText("● Dimensionally Validated & Cached (NIST SP 811)")
            self.lbl_status.setStyleSheet("color: #10b981; font-size: 10.5px; font-weight: 600;")
        except Exception as exc:
            self.lbl_result.setText("ERR")
            self.lbl_formula.setText(f"Incompatible: {exc}")
            self.lbl_status.setText("▲ Dimensional Mismatch")
            self.lbl_status.setStyleSheet("color: #ef4444; font-size: 10.5px; font-weight: 600;")

    def _copy_to_clipboard(self) -> None:
        clipboard = QGuiApplication.clipboard()
        if clipboard:
            text = self.lbl_result.text()
            clipboard.setText(text)
            self.btn_copy.setText("✓ COPIED!")
            from PySide6.QtCore import QTimer
            QTimer.singleShot(1500, lambda: self.btn_copy.setText("📋 COPY VALUE"))
