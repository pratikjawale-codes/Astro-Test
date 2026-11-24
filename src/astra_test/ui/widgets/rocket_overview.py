"""Synoptic Rocket Test Stand Overview & Health Dashboard Widget.

Provides real-time visual synoptics for liquid rocket propulsion test bays, integrating:
- Chamber pressure (Pc) and combustion acoustic stability.
- Decoupled axial thrust (Fz), side forces (Fx, Fy), and misalignment angle.
- Dual propellant feedlines (Oxidizer and Fuel) with manifold pressures, injector Delta-P,
  acoustic stiffness ratios (>=15% margin), and mass flow rates.
- Live O/F mixture ratio, characteristic exhaust velocity (c*), and combustion efficiency.
- Cryogenic feedline temperatures and chilldown readiness indicators.

Governing Safety Standards:
- REQ-SAFE-001: Zero actuator, valve, relay, or abort commanding interfaces.
- REQ-SAFE-002: Advisory telemetry visualization only.
"""

import math
from typing import Any
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from astra_test.contracts.measurement import MeasurementRecord
from astra_test.contracts.workspace import WidgetConfig
from astra_test.ui.widgets.base_widget import BaseWorkspaceWidget
from astra_test.analytics.channel_router import ChannelRole, ChannelRouter


class RocketOverviewWidget(BaseWorkspaceWidget):
    """
    Aerospace propulsion test stand synoptic dashboard widget.
    Computes and displays live chamber dynamics, thrust vectors, feedline hydraulics,
    acoustic stiffness margins, and propellant flow parameters.
    """

    def __init__(
        self,
        config: WidgetConfig,
        coordinator=None,
        parent: QWidget | None = None,
    ) -> None:
        # Default physical parameters
        self._throat_area_m2 = float(config.parameters.get("throat_area_m2", 0.005))
        self._target_of = float(config.parameters.get("target_of_ratio", 2.40))
        self._cstar_theo = float(config.parameters.get("cstar_theoretical", 1780.0))

        # Channel mapping bindings
        self._ch_pc = config.parameters.get("pc_channel_id", "CH-001")
        self._ch_pox = config.parameters.get("pox_channel_id", "CH-002")
        self._ch_pf = config.parameters.get("pf_channel_id", "CH-003")
        self._ch_fz = config.parameters.get("thrust_z_channel_id", "CH-004")
        self._ch_fx = config.parameters.get("thrust_x_channel_id", "CH-FX")
        self._ch_fy = config.parameters.get("thrust_y_channel_id", "CH-FY")
        self._ch_tox = config.parameters.get("tox_channel_id", "CH-TOX")
        self._ch_tf = config.parameters.get("tf_channel_id", "CH-TF")
        self._ch_mdot_ox = config.parameters.get("mdot_ox_channel_id", "CH-MDOT-OX")
        self._ch_mdot_f = config.parameters.get("mdot_f_channel_id", "CH-MDOT-F")
        self._alias_map: dict[str, str] = dict(config.parameters.get("alias_map", {}))

        # Telemetry state cache (pressures in bar, forces in kN, flows in kg/s, temps in K)
        self._state: dict[str, float] = {
            "pc": 0.0,
            "pox": 0.0,
            "pf": 0.0,
            "fz": 0.0,
            "fx": 0.0,
            "fy": 0.0,
            "tox": 293.15,
            "tf": 293.15,
            "mdot_ox": 0.0,
            "mdot_f": 0.0,
        }

        super().__init__(config=config, coordinator=coordinator, parent=parent)

    def setup_ui(self, layout: QVBoxLayout) -> None:
        """Constructs the high-contrast aerospace synoptic dashboard UI."""
        # 1. Top Readiness Banner
        banner_frame = QFrame()
        banner_frame.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 4px;")
        banner_layout = QHBoxLayout(banner_frame)
        banner_layout.setContentsMargins(6, 2, 6, 2)

        self.lbl_system_status = QLabel("TEST STAND: STANDBY / ARMED")
        self.lbl_system_status.setStyleSheet("color: #ffb829; font-weight: 800; font-size: 11px; letter-spacing: 0.8px; font-family: 'Geist Mono', monospace; text-transform: uppercase;")
        banner_layout.addWidget(self.lbl_system_status)

        banner_layout.addStretch(1)

        disclaimer = QLabel("ADVISORY MONITORING • ZERO ACTUATION")
        disclaimer.setStyleSheet("color: #888888; font-size: 9px; font-weight: 700; letter-spacing: 0.5px; font-family: 'Geist Mono', monospace;")
        banner_layout.addWidget(disclaimer)

        layout.addWidget(banner_frame)

        # 2. Main KPI Grid (Chamber, Thrust, O/F, Efficiency)
        kpi_grid = QGridLayout()
        kpi_grid.setContentsMargins(0, 4, 0, 4)
        kpi_grid.setSpacing(6)

        # Box 1: Chamber Pressure (Pc)
        self.card_pc = self._create_card("CHAMBER PRESSURE (Pc)", "#00c0f0")
        self.lbl_pc_val = QLabel("0.00 bar")
        self.lbl_pc_val.setStyleSheet("color: #00c0f0; font-size: 16px; font-weight: 800; font-family: 'Geist Mono', monospace;")
        self.card_pc.layout().addWidget(self.lbl_pc_val)
        self.bar_pc = QProgressBar()
        self.bar_pc.setRange(0, 100)
        self.bar_pc.setValue(0)
        self.bar_pc.setFixedHeight(6)
        self.bar_pc.setTextVisible(False)
        self.bar_pc.setStyleSheet("QProgressBar { background-color: #060709; border: 1px solid rgba(242, 242, 242, 0.12); border-radius: 1px; } QProgressBar::chunk { background-color: #00c0f0; border-radius: 1px; }")
        self.card_pc.layout().addWidget(self.bar_pc)
        kpi_grid.addWidget(self.card_pc, 0, 0)

        # Box 2: Axial Thrust & Alignment
        self.card_thrust = self._create_card("AXIAL THRUST (Fz)", "#10b981")
        self.lbl_thrust_val = QLabel("0.00 kN")
        self.lbl_thrust_val.setStyleSheet("color: #10b981; font-size: 16px; font-weight: 800; font-family: 'Geist Mono', monospace;")
        self.lbl_thrust_align = QLabel("θ: 0.00° | F_side: 0.0 kN")
        self.lbl_thrust_align.setStyleSheet("color: #888888; font-size: 10px; font-weight: 600; font-family: 'Geist Mono', monospace;")
        self.card_thrust.layout().addWidget(self.lbl_thrust_val)
        self.card_thrust.layout().addWidget(self.lbl_thrust_align)
        kpi_grid.addWidget(self.card_thrust, 0, 1)

        # Box 3: Mixture Ratio (O/F)
        self.card_of = self._create_card("MIXTURE RATIO (O/F)", "#ffb829")
        self.lbl_of_val = QLabel(f"0.00 (Tgt: {self._target_of:.2f})")
        self.lbl_of_val.setStyleSheet("color: #ffb829; font-size: 16px; font-weight: 800; font-family: 'Geist Mono', monospace;")
        self.lbl_of_dev = QLabel("Dev: 0.0%")
        self.lbl_of_dev.setStyleSheet("color: #888888; font-size: 10px; font-weight: 600; font-family: 'Geist Mono', monospace;")
        self.card_of.layout().addWidget(self.lbl_of_val)
        self.card_of.layout().addWidget(self.lbl_of_dev)
        kpi_grid.addWidget(self.card_of, 0, 2)

        # Box 4: Combustion Performance (c* & eta)
        self.card_cstar = self._create_card("COMBUSTION EFFICIENCY (η_c*)", "#e5bca3")
        self.lbl_cstar_val = QLabel("c*: 0 m/s")
        self.lbl_cstar_val.setStyleSheet("color: #e5bca3; font-size: 14px; font-weight: 800; font-family: 'Geist Mono', monospace;")
        self.lbl_eta_val = QLabel("η_c*: 0.0%")
        self.lbl_eta_val.setStyleSheet("color: #888888; font-size: 11px; font-weight: 700; font-family: 'Geist Mono', monospace;")
        self.card_cstar.layout().addWidget(self.lbl_cstar_val)
        self.card_cstar.layout().addWidget(self.lbl_eta_val)
        kpi_grid.addWidget(self.card_cstar, 0, 3)

        layout.addLayout(kpi_grid)

        # 3. Dual Propellant Feedlines Synoptic (Oxidizer vs Fuel)
        feed_grid = QGridLayout()
        feed_grid.setContentsMargins(0, 4, 0, 0)
        feed_grid.setSpacing(6)

        # Left Column: Oxidizer Feedline (LOX)
        self.card_ox = self._create_feedline_card("OXIDIZER (LOX) FEED SYSTEM", "#00c0f0")
        ox_layout = self.card_ox.layout()
        self.lbl_ox_p = QLabel("Manifold P_ox: 0.00 bar | ΔP_inj: 0.00 bar")
        self.lbl_ox_stiffness = QLabel("Acoustic Stiffness: 0.0% (Margin: STANDBY)")
        self.lbl_ox_flow = QLabel("Flow ṁ_ox: 0.00 kg/s")
        self.lbl_ox_temp = QLabel("Feedline T_ox: 293.2 K | Chilldown: WARM")
        for w in (self.lbl_ox_p, self.lbl_ox_stiffness, self.lbl_ox_flow, self.lbl_ox_temp):
            w.setStyleSheet("color: #ededed; font-size: 11px; font-family: 'Geist Mono', 'Consolas', monospace;")
            ox_layout.addWidget(w)
        feed_grid.addWidget(self.card_ox, 0, 0)

        # Right Column: Fuel Feedline (RP-1 / LCH4)
        self.card_f = self._create_feedline_card("FUEL (RP-1/LCH4) FEED SYSTEM", "#ffb829")
        f_layout = self.card_f.layout()
        self.lbl_f_p = QLabel("Manifold P_f: 0.00 bar | ΔP_inj: 0.00 bar")
        self.lbl_f_stiffness = QLabel("Acoustic Stiffness: 0.0% (Margin: STANDBY)")
        self.lbl_f_flow = QLabel("Flow ṁ_f: 0.00 kg/s")
        self.lbl_f_temp = QLabel("Feedline T_f: 293.2 K")
        for w in (self.lbl_f_p, self.lbl_f_stiffness, self.lbl_f_flow, self.lbl_f_temp):
            w.setStyleSheet("color: #ededed; font-size: 11px; font-family: 'Geist Mono', 'Consolas', monospace;")
            f_layout.addWidget(w)
        feed_grid.addWidget(self.card_f, 0, 1)

        layout.addLayout(feed_grid)

    def _create_card(self, title: str, accent_color: str) -> QFrame:
        """Helper to create a stylized telemetry metric card."""
        card = QFrame()
        card.setStyleSheet(f"""
            QFrame {{
                background-color: #111111;
                border: 1px solid rgba(242, 242, 242, 0.15);
                border-top: 2px solid {accent_color};
                border-radius: 1px;
                padding: 6px;
            }}
        """)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(4, 4, 4, 4)
        card_layout.setSpacing(2)

        lbl = QLabel(title)
        lbl.setStyleSheet("color: #888888; font-size: 9px; font-weight: 700; letter-spacing: 0.5px; font-family: 'Geist Mono', monospace;")
        card_layout.addWidget(lbl)
        return card

    def _create_feedline_card(self, title: str, accent_color: str) -> QFrame:
        """Helper to create a stylized feedline section card."""
        card = QFrame()
        card.setStyleSheet(f"""
            QFrame {{
                background-color: #111111;
                border: 1px solid rgba(242, 242, 242, 0.15);
                border-left: 3px solid {accent_color};
                border-radius: 1px;
                padding: 8px;
            }}
        """)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(6, 6, 6, 6)
        card_layout.setSpacing(4)

        lbl = QLabel(title)
        lbl.setStyleSheet(f"color: {accent_color}; font-size: 11px; font-weight: 800; letter-spacing: 0.5px; font-family: 'Geist Mono', monospace;")
        card_layout.addWidget(lbl)
        return card

    def set_alias_map(self, alias_map: dict[str, str]) -> None:
        """Sets or updates the hardware channel alias map for live synoptics."""
        self._alias_map = dict(alias_map)

    def handle_measurement(self, record: MeasurementRecord) -> None:
        """
        Dispatches live measurement to the corresponding propulsion variable
        and recomputes all derived rocket test stand parameters.
        """
        cid = record.channel_id
        if self._alias_map:
            from astra_test.analytics.channel_alias_manager import ChannelAliasManager
            cid = ChannelAliasManager.resolve_channel(cid, self._alias_map)

        val = getattr(record, "canonical_value", None)
        if val is None:
            val = getattr(record, "engineering_value", None)
        if val is None:
            val = getattr(record, "raw_value", 0.0)
        val = float(val)

        # 1. Exact channel configuration bindings (highest priority)
        cid_upper = cid.upper()
        if cid in (self._ch_pc, "CH-001", "CH-PC"):
            self._state["pc"] = val / 1e5 if val > 1000.0 else val
        elif cid in (self._ch_pox, "CH-002", "CH-POX"):
            self._state["pox"] = val / 1e5 if val > 1000.0 else val
        elif cid in (self._ch_pf, "CH-003", "CH-PF"):
            self._state["pf"] = val / 1e5 if val > 1000.0 else val
        elif cid in (self._ch_fz, "CH-004", "CH-FZ"):
            self._state["fz"] = val / 1000.0 if abs(val) >= 100.0 else val
        elif cid in (self._ch_fx, "CH-FX"):
            self._state["fx"] = val / 1000.0 if abs(val) >= 100.0 else val
        elif cid in (self._ch_fy, "CH-FY"):
            self._state["fy"] = val / 1000.0 if abs(val) >= 100.0 else val
        elif cid in (self._ch_mdot_ox, "CH-MDOT-OX"):
            self._state["mdot_ox"] = val
        elif cid in (self._ch_mdot_f, "CH-MDOT-F"):
            self._state["mdot_f"] = val
        elif cid in (self._ch_tox, "CH-TOX"):
            self._state["tox"] = val
        elif cid in (self._ch_tf, "CH-TF"):
            self._state["tf"] = val
        # 2. Semantic matching for custom channel names
        elif ("CHAMBER" in cid_upper and any(p in cid_upper for p in ("P", "PRESS", "PT"))) or cid_upper == "PC":
            self._state["pc"] = val / 1e5 if val > 1000.0 else val
        elif ("OX" in cid_upper and any(p in cid_upper for p in ("PRESS", "POX", "PT_OX")) and "CHAMBER" not in cid_upper) or cid_upper == "POX":
            self._state["pox"] = val / 1e5 if val > 1000.0 else val
        elif (any(f in cid_upper for f in ("FUEL", "PF", "CH4", "RP1", "KEROSENE")) and any(p in cid_upper for p in ("PRESS", "PF", "PT_F")) and "CHAMBER" not in cid_upper):
            self._state["pf"] = val / 1e5 if val > 1000.0 else val
        elif ("THRUST" in cid_upper and "X" not in cid_upper and "Y" not in cid_upper) or cid_upper in ("FZ", "F_AXIAL", "THRUST_AXIAL"):
            self._state["fz"] = val / 1000.0 if abs(val) >= 100.0 else val
        elif "SIDE_X" in cid_upper or cid_upper in ("FX", "THRUST_X"):
            self._state["fx"] = val / 1000.0 if abs(val) >= 100.0 else val
        elif "SIDE_Y" in cid_upper or cid_upper in ("FY", "THRUST_Y"):
            self._state["fy"] = val / 1000.0 if abs(val) >= 100.0 else val
        elif ("OX" in cid_upper or "LOX" in cid_upper) and any(m in cid_upper for m in ("MDOT", "FLOW", "MASS")):
            self._state["mdot_ox"] = val
        elif any(f in cid_upper for f in ("FUEL", "CH4", "RP1")) and any(m in cid_upper for m in ("MDOT", "FLOW", "MASS")):
            self._state["mdot_f"] = val
        elif ("OX" in cid_upper or "LOX" in cid_upper) and any(t in cid_upper for t in ("TEMP", "TC", "TOX", "_T")):
            self._state["tox"] = val
        elif any(f in cid_upper for f in ("FUEL", "CH4", "RP1")) and any(t in cid_upper for t in ("TEMP", "TC", "TF", "_T")):
            self._state["tf"] = val
        else:
            role = ChannelRouter.classify_channel(cid)
            if role == ChannelRole.PRESSURE:
                if self._state["pc"] == 0.0 or cid == self._ch_pc:
                    self._state["pc"] = val / 1e5 if val > 1000.0 else val
                elif self._state["pox"] == 0.0 or cid == self._ch_pox:
                    self._state["pox"] = val / 1e5 if val > 1000.0 else val
                elif self._state["pf"] == 0.0 or cid == self._ch_pf:
                    self._state["pf"] = val / 1e5 if val > 1000.0 else val
            elif role == ChannelRole.THRUST_FLOW:
                if self._state["fz"] == 0.0 or cid == self._ch_fz:
                    self._state["fz"] = val / 1000.0 if abs(val) >= 100.0 else val
            elif role == ChannelRole.TEMPERATURE:
                if self._state["tox"] == 293.15 or cid == self._ch_tox:
                    self._state["tox"] = val
                elif self._state["tf"] == 293.15 or cid == self._ch_tf:
                    self._state["tf"] = val

        self._update_synoptic_calculations()

    def _update_synoptic_calculations(self) -> None:
        """Computes derived propulsion metrics and updates visual widgets."""
        pc = self._state["pc"]
        pox = self._state["pox"]
        pf = self._state["pf"]
        fz = self._state["fz"]
        fx = self._state["fx"]
        fy = self._state["fy"]
        tox = self._state["tox"]
        tf = self._state["tf"]
        mdot_ox = self._state["mdot_ox"]
        mdot_f = self._state["mdot_f"]

        # 1. Update Pc
        self.lbl_pc_val.setText(f"{pc:.2f} bar")
        self.bar_pc.setValue(min(int(pc), 100))

        # 2. Update Thrust & Alignment
        f_side = math.sqrt(fx**2 + fy**2)
        misalignment_deg = 0.0
        if abs(fz) > 1e-3:
            misalignment_deg = math.degrees(math.atan2(f_side, abs(fz)))
        self.lbl_thrust_val.setText(f"{fz:.2f} kN")
        self.lbl_thrust_align.setText(f"θ: {misalignment_deg:.2f}° | F_side: {f_side:.2f} kN")

        # 3. Update O/F Mixture Ratio
        of_ratio = 0.0
        dev_pct = 0.0
        if mdot_f > 1e-4:
            of_ratio = mdot_ox / mdot_f
            dev_pct = ((of_ratio - self._target_of) / self._target_of) * 100.0
        self.lbl_of_val.setText(f"{of_ratio:.2f} (Tgt: {self._target_of:.2f})")
        self.lbl_of_dev.setText(f"Dev: {dev_pct:+.1f}%")

        # 4. Update c* and eta_c*
        mdot_total = mdot_ox + mdot_f
        cstar_act = 0.0
        eta_cstar = 0.0
        if mdot_total > 1e-4 and pc > 0.1:
            pc_pa = pc * 1e5
            cstar_act = (pc_pa * self._throat_area_m2) / mdot_total
            eta_cstar = (cstar_act / self._cstar_theo) * 100.0
        self.lbl_cstar_val.setText(f"c*: {cstar_act:.1f} m/s")
        self.lbl_eta_val.setText(f"η_c*: {eta_cstar:.1f}%")

        # 5. Oxidizer Feedline Calculations
        dp_ox = pox - pc
        stiffness_ox = (dp_ox / pc) * 100.0 if pc > 0.1 else 0.0
        stiff_ox_status = "SAFE (>=15%)" if stiffness_ox >= 15.0 else ("DEGRADED (<15%)" if pc > 1.0 else "STANDBY")
        chill_ox_status = "STEADY_READY" if tox <= 95.0 else ("CHILLING" if tox < 200.0 else "WARM")
        self.lbl_ox_p.setText(f"Manifold P_ox: {pox:.2f} bar | ΔP_inj: {dp_ox:.2f} bar")
        self.lbl_ox_stiffness.setText(f"Acoustic Stiffness: {stiffness_ox:.1f}% ({stiff_ox_status})")
        self.lbl_ox_flow.setText(f"Flow ṁ_ox: {mdot_ox:.2f} kg/s")
        self.lbl_ox_temp.setText(f"Feedline T_ox: {tox:.1f} K | Chilldown: {chill_ox_status}")

        # 6. Fuel Feedline Calculations
        dp_f = pf - pc
        stiffness_f = (dp_f / pc) * 100.0 if pc > 0.1 else 0.0
        stiff_f_status = "SAFE (>=15%)" if stiffness_f >= 15.0 else ("DEGRADED (<15%)" if pc > 1.0 else "STANDBY")
        self.lbl_f_p.setText(f"Manifold P_f: {pf:.2f} bar | ΔP_inj: {dp_f:.2f} bar")
        self.lbl_f_stiffness.setText(f"Acoustic Stiffness: {stiffness_f:.1f}% ({stiff_f_status})")
        self.lbl_f_flow.setText(f"Flow ṁ_f: {mdot_f:.2f} kg/s")
        self.lbl_f_temp.setText(f"Feedline T_f: {tf:.1f} K")

        # 7. Global Readiness State
        if pc >= 5.0:
            if stiffness_ox >= 15.0 and stiffness_f >= 15.0 and abs(dev_pct) <= 10.0:
                self.lbl_system_status.setText("MAINSTAGE HOT-FIRE: NOMINAL")
                self.lbl_system_status.setStyleSheet("color: #10b981; font-weight: 800; font-size: 11px; font-family: 'Geist Mono', monospace;")
            else:
                self.lbl_system_status.setText("MAINSTAGE HOT-FIRE: OFF-NOMINAL ALERT")
                self.lbl_system_status.setStyleSheet("color: #ef4444; font-weight: 800; font-size: 11px; font-family: 'Geist Mono', monospace;")
        elif chill_ox_status == "STEADY_READY":
            self.lbl_system_status.setText("PRE-IGNITION: CHILLDOWN VERIFIED (READY)")
            self.lbl_system_status.setStyleSheet("color: #00c0f0; font-weight: 800; font-size: 11px; font-family: 'Geist Mono', monospace;")
        else:
            self.lbl_system_status.setText("TEST STAND: STANDBY / ARMED")
            self.lbl_system_status.setStyleSheet("color: #ffb829; font-weight: 800; font-size: 11px; font-family: 'Geist Mono', monospace;")

    def on_refresh(self) -> None:
        """Resets the synoptic state cache and GUI labels to nominal standby."""
        for k in self._state:
            self._state[k] = 293.15 if "t" in k and k != "fz" and k != "mdot_f" and k != "mdot_ox" else 0.0
        self._update_synoptic_calculations()
