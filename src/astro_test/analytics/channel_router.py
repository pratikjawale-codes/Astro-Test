"""Semantic Channel Auto-Router and Telemetry Slot Mapper for ASTRO-TEST.

Solves Problem 1:
- Eliminates hardcoded CH-001..CH-004 restrictions.
- Semantically classifies arbitrary channel names (e.g. PT_CHAMBER_101, TC_LOX_FEEDLINE, THRUST_AXIAL).
- Auto-routes channels to primary 4 dashboard cards/plots and auxiliary channels.
- Routes live readings to executive KPI metrics (Peak Pressure, Max Temp, Peak Vibe, Flow/Thrust).
"""

from enum import Enum
import re
from typing import Any
from pydantic import BaseModel, ConfigDict


class ChannelRole(str, Enum):
    """Semantic physical role of a telemetry channel."""
    PRESSURE = "PRESSURE"
    TEMPERATURE = "TEMPERATURE"
    VIBRATION = "VIBRATION"
    THRUST_FLOW = "THRUST_FLOW"
    GENERIC = "GENERIC"


class ChannelBinding(BaseModel):
    """Routing and presentation binding for a single channel."""
    model_config = ConfigDict(frozen=True)

    channel_id: str
    display_title: str
    engineering_unit: str
    raw_unit: str = "V"
    role: ChannelRole
    color: str
    slot_index: int | None = None  # 0..3 for primary slots, None for auxiliary


class ChannelRouter:
    """Semantic classifier and auto-routing engine for incoming DAQ channels."""

    PRIMARY_COLORS = ["#00c0f0", "#ffb829", "#10b981", "#e5bca3"]
    AUXILIARY_COLORS = ["#a855f7", "#ec4899", "#3b82f6", "#14b8a6", "#f97316", "#84cc16"]

    PRESSURE_KEYWORDS = {"pressure", "press", "chamber", "pt", "pc", "p1", "p2", "cc", "pb", "oxpb", "fpb", "bar", "kpa", "mpa", "psi", "manifold", "dome", "injector"}
    TEMPERATURE_KEYWORDS = {"temp", "tc", "rtd", "temperature", "degc", "thermocouple", "feedline", "cryo", "lox", "lch4", "skin", "wall"}
    VIBRATION_KEYWORDS = {"vib", "vibe", "vibration", "accel", "accelerometer", "acc", "turbopump", "bearing", "acoustic", "g", "shock"}
    FLOW_THRUST_KEYWORDS = {"thrust", "flow", "mass_flow", "lpm", "gpm", "kg/s", "kn", "lbf", "force", "axial"}

    @classmethod
    def classify_channel(
        cls,
        channel_id: str,
        unit: str = "",
        alias_map: dict[str, str] | None = None,
    ) -> ChannelRole:
        """Classifies channel into physical semantic role based on name, unit, and optional alias map."""
        if alias_map:
            from astro_test.analytics.channel_alias_manager import ChannelAliasManager
            channel_id = ChannelAliasManager.resolve_channel(channel_id, alias_map)

        lower_id = channel_id.lower().replace("_", " ").replace("-", " ")
        tokens = set(re.findall(r"[a-z0-9]+", lower_id))
        u = unit.lower().strip()

        # Check unit first if explicit
        if u in ("bar", "kpa", "mpa", "pa", "psi", "atm"):
            return ChannelRole.PRESSURE
        if u in ("°c", "c", "k", "degc", "f", "degf"):
            return ChannelRole.TEMPERATURE
        if u in ("g", "m/s2", "m/s^2", "m/s²", "mm/s"):
            return ChannelRole.VIBRATION
        if u in ("kn", "n", "lbf", "kg/s", "l/min", "l/s", "gpm"):
            return ChannelRole.THRUST_FLOW

        # Check keywords
        if (tokens & cls.PRESSURE_KEYWORDS) or lower_id.startswith("p "):
            return ChannelRole.PRESSURE
        if tokens & cls.TEMPERATURE_KEYWORDS:
            return ChannelRole.TEMPERATURE
        if tokens & cls.VIBRATION_KEYWORDS:
            return ChannelRole.VIBRATION
        if tokens & cls.FLOW_THRUST_KEYWORDS:
            return ChannelRole.THRUST_FLOW

        return ChannelRole.GENERIC

    AEROSPACE_GLOSSARY: dict[str, str] = {
        "pt": "",
        "tc": "",
        "rtd": "RTD",
        "cc": "Main Chamber",
        "oxpb": "Ox-Rich Preburner",
        "fpb": "Fuel-Rich Preburner",
        "pb": "Preburner",
        "lox": "LOX",
        "lch4": "LCH4",
        "ch4": "LCH4",
        "lng": "LNG",
        "rp1": "RP-1",
        "gn2": "GN2",
        "gh2": "GH2",
        "n2o": "N2O",
        "ox": "Oxidizer",
        "oxy": "Oxidizer",
        "tp": "Turbopump",
        "inj": "Injector",
        "mfv": "Main Fuel Valve",
        "mov": "Main Oxidizer Valve",
        "vib": "Vibration",
        "vibe": "Vibration",
        "acc": "Accelerometer",
        "accel": "Accelerometer",
        "temp": "Temperature",
        "press": "Pressure",
        "rpm": "RPM",
        "ai": "AI",
        "ao": "AO",
        "daq": "DAQ",
        "pxi": "PXI",
        "ffsc": "FFSC",
    }

    @classmethod
    def format_display_title(cls, channel_id: str, role: ChannelRole) -> str:
        """Generates a clear aerospace engineering display title using domain glossary & acronym rules."""
        # Split camelCase, underscores, and hyphens into clean tokens
        spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", channel_id)
        spaced = spaced.replace("_", " ").replace("-", " ")
        raw_tokens = [t for t in spaced.split() if t]

        expanded: list[str] = []
        for idx, tok in enumerate(raw_tokens):
            low = tok.lower()
            if low == "p" and idx == 0 and len(raw_tokens) > 1:
                # Leading "P_" prefix denotes Pressure (handled by role/suffix)
                continue
            if low in cls.AEROSPACE_GLOSSARY:
                mapped = cls.AEROSPACE_GLOSSARY[low]
                if mapped:
                    expanded.append(mapped)
            elif tok.isupper() and len(tok) <= 4 and any(c.isalpha() for c in tok):
                expanded.append(tok)
            else:
                expanded.append(tok.title())

        clean = " ".join(expanded).strip() or channel_id
        lower_clean = clean.lower()

        if role == ChannelRole.PRESSURE and "pressure" not in lower_clean:
            return f"{clean} Pressure"
        if role == ChannelRole.TEMPERATURE and "temp" not in lower_clean:
            return f"{clean} Temperature"
        if role == ChannelRole.VIBRATION and "vibration" not in lower_clean and "accel" not in lower_clean:
            return f"{clean} Vibration"
        if role == ChannelRole.THRUST_FLOW and "thrust" not in lower_clean and "flow" not in lower_clean:
            return f"{clean} Thrust/Flow"

        return clean

    @classmethod
    def route_channels(
        cls,
        channel_specs: list[dict[str, Any]],
        alias_map: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """
        Auto-routes a list of channel specifications into primary 4 slots and auxiliary channels.
        Input format per channel: {"channel_id": "...", "unit": "..."}
        Returns:
            {
                "primary": dict[int, ChannelBinding],  # 0..3
                "auxiliary": dict[str, ChannelBinding],
                "all_by_id": dict[str, ChannelBinding],
                "kpi_mapping": dict[str, str], # role -> channel_id for KPIs
            }
        """
        bindings_by_role: dict[ChannelRole, list[ChannelBinding]] = {
            ChannelRole.PRESSURE: [],
            ChannelRole.TEMPERATURE: [],
            ChannelRole.VIBRATION: [],
            ChannelRole.THRUST_FLOW: [],
            ChannelRole.GENERIC: [],
        }

        all_bindings: list[ChannelBinding] = []
        for idx, spec in enumerate(channel_specs):
            cid = spec.get("channel_id", f"CH-{idx+1:03d}")
            if alias_map:
                from astro_test.analytics.channel_alias_manager import ChannelAliasManager
                cid = ChannelAliasManager.resolve_channel(cid, alias_map)

            unit = spec.get("unit", spec.get("engineering_unit", "unit unknown"))
            raw_unit = spec.get("raw_unit", "V")
            role = cls.classify_channel(cid, unit)
            title = spec.get("label") or cls.format_display_title(cid, role)
            
            # Color assignment
            color = cls.PRIMARY_COLORS[idx % len(cls.PRIMARY_COLORS)] if idx < 4 else cls.AUXILIARY_COLORS[idx % len(cls.AUXILIARY_COLORS)]

            binding = ChannelBinding(
                channel_id=cid,
                display_title=title,
                engineering_unit=unit,
                raw_unit=raw_unit,
                role=role,
                color=color,
            )
            bindings_by_role[role].append(binding)
            all_bindings.append(binding)

        # Assign primary 4 slots (Slot 0: Pressure, Slot 1: Temp, Slot 2: Vibe, Slot 3: Thrust/Flow)
        target_roles = [ChannelRole.PRESSURE, ChannelRole.TEMPERATURE, ChannelRole.VIBRATION, ChannelRole.THRUST_FLOW]
        assigned_ids: set[str] = set()
        primary_slots: dict[int, ChannelBinding] = {}

        # 1. Fill slots with semantic matches
        for slot_idx, target_role in enumerate(target_roles):
            candidates = [b for b in bindings_by_role[target_role] if b.channel_id not in assigned_ids]
            if candidates:
                chosen = candidates[0]
                primary_slots[slot_idx] = ChannelBinding(
                    channel_id=chosen.channel_id,
                    display_title=chosen.display_title,
                    engineering_unit=chosen.engineering_unit,
                    raw_unit=chosen.raw_unit,
                    role=chosen.role,
                    color=cls.PRIMARY_COLORS[slot_idx],
                    slot_index=slot_idx,
                )
                assigned_ids.add(chosen.channel_id)

        # 2. Fill any unassigned primary slots with remaining channels
        remaining_pool = [b for b in all_bindings if b.channel_id not in assigned_ids]
        for slot_idx in range(4):
            if slot_idx not in primary_slots and remaining_pool:
                chosen = remaining_pool.pop(0)
                primary_slots[slot_idx] = ChannelBinding(
                    channel_id=chosen.channel_id,
                    display_title=chosen.display_title,
                    engineering_unit=chosen.engineering_unit,
                    raw_unit=chosen.raw_unit,
                    role=chosen.role,
                    color=cls.PRIMARY_COLORS[slot_idx],
                    slot_index=slot_idx,
                )
                assigned_ids.add(chosen.channel_id)

        # 3. Auxiliary channels (channels not in primary slots)
        auxiliary: dict[str, ChannelBinding] = {}
        for aux_idx, b in enumerate(all_bindings):
            if b.channel_id not in assigned_ids:
                color = cls.AUXILIARY_COLORS[aux_idx % len(cls.AUXILIARY_COLORS)]
                auxiliary[b.channel_id] = ChannelBinding(
                    channel_id=b.channel_id,
                    display_title=b.display_title,
                    engineering_unit=b.engineering_unit,
                    raw_unit=b.raw_unit,
                    role=b.role,
                    color=color,
                    slot_index=None,
                )

        # 4. Map channel to KPI roles
        kpi_mapping = {
            "PRESSURE": primary_slots.get(0).channel_id if 0 in primary_slots else None,
            "TEMPERATURE": primary_slots.get(1).channel_id if 1 in primary_slots else None,
            "VIBRATION": primary_slots.get(2).channel_id if 2 in primary_slots else None,
            "THRUST_FLOW": primary_slots.get(3).channel_id if 3 in primary_slots else None,
        }

        all_by_id: dict[str, ChannelBinding] = {}
        for b in primary_slots.values():
            all_by_id[b.channel_id] = b
        for b in auxiliary.values():
            all_by_id[b.channel_id] = b

        return {
            "primary": primary_slots,
            "auxiliary": auxiliary,
            "all_by_id": all_by_id,
            "kpi_mapping": kpi_mapping,
        }
