"""Unit tests for expanded rocket materials catalog, custom materials manager, and 3-unit converter.

Governing Specification: REQ-MAT-001 & Material Registry Expansion.
"""

from pathlib import Path
import pytest

from astro_test.contracts.material import MaterialFamily, MaterialPropertyType
from astro_test.materials.seed_catalogue import get_seed_materials, get_material_record
from astro_test.materials.custom_materials_manager import (
    CustomMaterialsManager,
    UnitConverter,
    UnitSystem,
)


def test_seed_catalogue_contains_all_aerospace_rocket_materials():
    """Verify presence and properties of standard aerospace rocket materials."""
    materials = get_seed_materials()

    # Superalloys
    assert "MAT-INCONEL-718" in materials
    in718 = materials["MAT-INCONEL-718"]
    assert in718.family == MaterialFamily.NICKEL_ALLOY
    assert in718.get_property(MaterialPropertyType.YIELD_STRENGTH).value_si >= 1000e6

    assert "MAT-INCONEL-625" in materials
    assert "MAT-HAYNES-230" in materials

    # Combustion chamber copper alloys
    assert "MAT-GRCOP-42" in materials
    grcop42 = materials["MAT-GRCOP-42"]
    assert grcop42.family == MaterialFamily.COPPER_ALLOY
    assert grcop42.get_property(MaterialPropertyType.THERMAL_CONDUCTIVITY).value_si >= 300.0

    assert "MAT-GRCOP-84" in materials
    assert "MAT-COPPER-C18150" in materials

    # Cryogenic and aerospace steels
    assert "MAT-SS-316L" in materials
    assert "MAT-SS-17-4PH" in materials
    assert "MAT-SS-321" in materials

    # Titanium & Refractory
    assert "MAT-TI-6AL-4V-ELI" in materials
    assert "MAT-NIOBIUM-C103" in materials
    c103 = materials["MAT-NIOBIUM-C103"]
    assert c103.family == MaterialFamily.REFRACTORY_METAL
    assert c103.get_property(MaterialPropertyType.MELTING_POINT).value_si > 2500.0

    # Propellants & Fluids
    assert "MAT-LOX" in materials
    assert "MAT-LCH4" in materials
    assert "MAT-RP1" in materials
    assert "MAT-GHE" in materials
    assert "MAT-GN2" in materials


def test_unit_converter_three_systems():
    """Verify bidirectional 3-unit system conversions for aerospace properties."""
    # 1. Density: 8.19 g/cm³ (Metric/CGS) -> 8190 kg/m³ (SI)
    val_si, unit_si, _, _ = UnitConverter.convert_to_si(
        MaterialPropertyType.DENSITY, 8.19, UnitSystem.METRIC_CGS
    )
    assert pytest.approx(val_si, rel=1e-3) == 8190.0
    assert unit_si == "kg/m³"

    # From SI to Imperial lb/in³
    val_imp, unit_imp = UnitConverter.convert_from_si(
        MaterialPropertyType.DENSITY, val_si, UnitSystem.IMPERIAL
    )
    assert pytest.approx(val_imp, rel=1e-3) == 0.2959
    assert unit_imp == "lb/in³"

    # 2. Strength: 160 ksi (Imperial) -> ~1103 MPa (SI)
    val_si_str, _, _, _ = UnitConverter.convert_to_si(
        MaterialPropertyType.YIELD_STRENGTH, 160.0, UnitSystem.IMPERIAL
    )
    assert pytest.approx(val_si_str / 1e6, rel=1e-3) == 1103.16

    # 3. Temperature: 212 °F -> 373.15 K
    val_si_t, _, _, _ = UnitConverter.convert_to_si(
        MaterialPropertyType.MELTING_POINT, 212.0, UnitSystem.IMPERIAL
    )
    assert pytest.approx(val_si_t, rel=1e-3) == 373.15

    # 100 °C -> 373.15 K
    val_si_c, _, _, _ = UnitConverter.convert_to_si(
        MaterialPropertyType.MELTING_POINT, 100.0, UnitSystem.METRIC_CGS
    )
    assert pytest.approx(val_si_c, rel=1e-3) == 373.15


def test_custom_materials_cloning_and_persistence(tmp_path: Path):
    """Verify material cloning, editing, JSON persistence, and retrieval."""
    test_storage = tmp_path / "custom_mats.json"
    mgr = CustomMaterialsManager(storage_path=test_storage)

    base = get_material_record("MAT-INCONEL-718")
    assert base is not None

    cloned = mgr.clone_material(
        base_record=base,
        new_id="MAT-INCONEL-718-SPEC-A",
        new_designation="Inconel 718 Custom AM Batch",
        new_condition="Additive LPBF + Direct Age",
    )
    assert cloned.material_id == "MAT-INCONEL-718-SPEC-A"
    assert "Direct Age" in cloned.condition

    # Verify reload from disk
    loaded = mgr.load_custom_materials()
    assert "MAT-INCONEL-718-SPEC-A" in loaded
    assert loaded["MAT-INCONEL-718-SPEC-A"].designation == "Inconel 718 Custom AM Batch"

    # Clean delete
    mgr.delete_custom_material("MAT-INCONEL-718-SPEC-A")
    assert "MAT-INCONEL-718-SPEC-A" not in mgr.load_custom_materials()
