"""Custom materials manager, persistence, and multi-unit engineering converter.

Supports:
- SI (Metric Standard)
- Imperial (US Customary)
- Metric/CGS (Laboratory / Practical Engineering)
Automated bidirectional conversion to Canonical SI properties with full provenance.
"""

from datetime import date
from enum import Enum
import json
import logging
from pathlib import Path
from typing import Any

from astra_test.contracts.material import (
    EvidenceDomain,
    MaterialFamily,
    MaterialPropertyRecord,
    MaterialPropertyType,
    MaterialRecord,
    ProvenanceQuality,
    StatisticType,
)

logger = logging.getLogger("astra_test.materials.custom_materials_manager")

CUSTOM_MATERIALS_FILE = Path("data/custom_materials.json")


class UnitSystem(str, Enum):
    """Supported standard engineering unit systems."""
    SI = "SI"                    # SI Canonical (kg, m, s, Pa, K, W, J)
    IMPERIAL = "IMPERIAL"        # US Customary / Imperial (lb, in, psi/ksi, °F, BTU)
    METRIC_CGS = "METRIC_CGS"    # Metric Technical / CGS (g, cm, bar, °C, cal)


class UnitConverter:
    """Rigorous conversion engine between SI, Imperial, and Metric/CGS unit systems."""

    # Units table: {prop_type: {system: (unit_label, to_si_func, from_si_func)}}
    CONVERSIONS: dict[MaterialPropertyType, dict[UnitSystem, tuple[str, Any, Any]]] = {
        MaterialPropertyType.DENSITY: {
            UnitSystem.SI: ("kg/m³", lambda v: v, lambda v: v),
            UnitSystem.IMPERIAL: ("lb/in³", lambda v: v * 27679.9047, lambda v: v / 27679.9047),
            UnitSystem.METRIC_CGS: ("g/cm³", lambda v: v * 1000.0, lambda v: v / 1000.0),
        },
        MaterialPropertyType.ELASTIC_MODULUS: {
            UnitSystem.SI: ("GPa", lambda v: v * 1e9, lambda v: v / 1e9),
            UnitSystem.IMPERIAL: ("Msi", lambda v: v * 6.894757e9, lambda v: v / 6.894757e9),
            UnitSystem.METRIC_CGS: ("MPa", lambda v: v * 1e6, lambda v: v / 1e6),
        },
        MaterialPropertyType.YIELD_STRENGTH: {
            UnitSystem.SI: ("MPa", lambda v: v * 1e6, lambda v: v / 1e6),
            UnitSystem.IMPERIAL: ("ksi", lambda v: v * 6.894757e6, lambda v: v / 6.894757e6),
            UnitSystem.METRIC_CGS: ("bar", lambda v: v * 1e5, lambda v: v / 1e5),
        },
        MaterialPropertyType.ULTIMATE_STRENGTH: {
            UnitSystem.SI: ("MPa", lambda v: v * 1e6, lambda v: v / 1e6),
            UnitSystem.IMPERIAL: ("ksi", lambda v: v * 6.894757e6, lambda v: v / 6.894757e6),
            UnitSystem.METRIC_CGS: ("bar", lambda v: v * 1e5, lambda v: v / 1e5),
        },
        MaterialPropertyType.POISSON_RATIO: {
            UnitSystem.SI: ("-", lambda v: v, lambda v: v),
            UnitSystem.IMPERIAL: ("-", lambda v: v, lambda v: v),
            UnitSystem.METRIC_CGS: ("-", lambda v: v, lambda v: v),
        },
        MaterialPropertyType.THERMAL_CONDUCTIVITY: {
            UnitSystem.SI: ("W/(m·K)", lambda v: v, lambda v: v),
            UnitSystem.IMPERIAL: ("BTU/(hr·ft·°F)", lambda v: v * 1.730735, lambda v: v / 1.730735),
            UnitSystem.METRIC_CGS: ("cal/(s·cm·°C)", lambda v: v * 418.4, lambda v: v / 418.4),
        },
        MaterialPropertyType.SPECIFIC_HEAT: {
            UnitSystem.SI: ("J/(kg·K)", lambda v: v, lambda v: v),
            UnitSystem.IMPERIAL: ("BTU/(lb·°F)", lambda v: v * 4186.8, lambda v: v / 4186.8),
            UnitSystem.METRIC_CGS: ("cal/(g·°C)", lambda v: v * 4184.0, lambda v: v / 4184.0),
        },
        MaterialPropertyType.CTE: {
            UnitSystem.SI: ("1e-6/K", lambda v: v * 1e-6, lambda v: v * 1e6),
            UnitSystem.IMPERIAL: ("1e-6/°F", lambda v: v * 1.8e-6, lambda v: (v / 1.8) * 1e6),
            UnitSystem.METRIC_CGS: ("1e-6/°C", lambda v: v * 1e-6, lambda v: v * 1e6),
        },
        MaterialPropertyType.MELTING_POINT: {
            UnitSystem.SI: ("K", lambda v: v, lambda v: v),
            UnitSystem.IMPERIAL: ("°F", lambda v: (v - 32.0) * (5.0 / 9.0) + 273.15, lambda v: (v - 273.15) * 1.8 + 32.0),
            UnitSystem.METRIC_CGS: ("°C", lambda v: v + 273.15, lambda v: v - 273.15),
        },
        MaterialPropertyType.BOILING_POINT: {
            UnitSystem.SI: ("K", lambda v: v, lambda v: v),
            UnitSystem.IMPERIAL: ("°F", lambda v: (v - 32.0) * (5.0 / 9.0) + 273.15, lambda v: (v - 273.15) * 1.8 + 32.0),
            UnitSystem.METRIC_CGS: ("°C", lambda v: v + 273.15, lambda v: v - 273.15),
        },
        MaterialPropertyType.FRACTURE_TOUGHNESS: {
            UnitSystem.SI: ("MPa·m^0.5", lambda v: v * 1e6, lambda v: v / 1e6),
            UnitSystem.IMPERIAL: ("ksi·in^0.5", lambda v: v * 1.09884e6, lambda v: v / 1.09884e6),
            UnitSystem.METRIC_CGS: ("MPa·m^0.5", lambda v: v * 1e6, lambda v: v / 1e6),
        },
    }

    CANONICAL_SI_UNITS: dict[MaterialPropertyType, str] = {
        MaterialPropertyType.DENSITY: "kg/m³",
        MaterialPropertyType.ELASTIC_MODULUS: "Pa",
        MaterialPropertyType.YIELD_STRENGTH: "Pa",
        MaterialPropertyType.ULTIMATE_STRENGTH: "Pa",
        MaterialPropertyType.POISSON_RATIO: "-",
        MaterialPropertyType.THERMAL_CONDUCTIVITY: "W/(m·K)",
        MaterialPropertyType.SPECIFIC_HEAT: "J/(kg·K)",
        MaterialPropertyType.CTE: "1/K",
        MaterialPropertyType.MELTING_POINT: "K",
        MaterialPropertyType.BOILING_POINT: "K",
        MaterialPropertyType.FRACTURE_TOUGHNESS: "Pa·m^0.5",
    }

    @classmethod
    def get_unit_label(cls, prop_type: MaterialPropertyType, system: UnitSystem) -> str:
        """Returns the display unit string for a given property and unit system."""
        entry = cls.CONVERSIONS.get(prop_type, {}).get(system)
        if entry:
            return entry[0]
        return "-"

    @classmethod
    def convert_to_si(
        cls, prop_type: MaterialPropertyType, value: float, system: UnitSystem
    ) -> tuple[float, str, float, str]:
        """
        Converts an input value from the given unit system to canonical SI.
        Returns: (value_si, unit_si, original_value, original_unit)
        """
        entry = cls.CONVERSIONS.get(prop_type, {}).get(system)
        if entry:
            unit_label, to_si_func, _ = entry
            value_si = to_si_func(value)
            unit_si = cls.CANONICAL_SI_UNITS.get(prop_type, unit_label)
            return value_si, unit_si, value, unit_label
        return value, "-", value, "-"

    @classmethod
    def convert_from_si(
        cls, prop_type: MaterialPropertyType, value_si: float, system: UnitSystem
    ) -> tuple[float, str]:
        """
        Converts a canonical SI value into the requested unit system.
        Returns: (converted_value, unit_label)
        """
        entry = cls.CONVERSIONS.get(prop_type, {}).get(system)
        if entry:
            unit_label, _, from_si_func = entry
            converted = from_si_func(value_si)
            return converted, unit_label
        return value_si, "-"


class CustomMaterialsManager:
    """Manages custom, cloned, and user-defined rocket materials with persistence."""

    def __init__(self, storage_path: Path | str = CUSTOM_MATERIALS_FILE) -> None:
        self.storage_path = Path(storage_path)

    def load_custom_materials(self) -> dict[str, MaterialRecord]:
        """Loads all custom materials from disk."""
        if not self.storage_path.exists():
            return {}
        try:
            with open(self.storage_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            materials = {}
            for k, v in data.items():
                try:
                    materials[k] = MaterialRecord.model_validate(v)
                except Exception as e:
                    logger.warning("Error parsing custom material %s: %s", k, e)
            return materials
        except Exception as e:
            logger.error("Failed to read custom materials file %s: %s", self.storage_path, e)
            return {}

    def save_custom_material(self, record: MaterialRecord) -> None:
        """Saves or updates a custom material record on disk."""
        materials = self.load_custom_materials()
        materials[record.material_id] = record
        self._write_all(materials)

    def delete_custom_material(self, material_id: str) -> bool:
        """Deletes a custom material by ID."""
        materials = self.load_custom_materials()
        if material_id in materials:
            del materials[material_id]
            self._write_all(materials)
            return True
        return False

    def clone_material(
        self,
        base_record: MaterialRecord,
        new_id: str,
        new_designation: str,
        new_condition: str,
    ) -> MaterialRecord:
        """Clones an existing material to create a customized grade/temper."""
        dumped = base_record.model_dump()
        dumped["material_id"] = new_id
        dumped["designation"] = new_designation
        dumped["condition"] = new_condition
        dumped["evidence_domain"] = EvidenceDomain.GENERIC_REFERENCE_CANDIDATE.value
        dumped["notes"] = f"Custom grade cloned from {base_record.designation}. {base_record.notes}".strip()
        cloned = MaterialRecord.model_validate(dumped)
        self.save_custom_material(cloned)
        return cloned

    def _write_all(self, materials: dict[str, MaterialRecord]) -> None:
        """Serializes materials dictionary to JSON file."""
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        serializable = {k: v.model_dump(mode="json") for k, v in materials.items()}
        with open(self.storage_path, "w", encoding="utf-8") as f:
            json.dump(serializable, f, indent=2)
