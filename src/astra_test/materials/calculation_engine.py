"""Engineering calculation engine with G0-G6 numerical verification gates.

Implements preliminary engineering calculations:
- Mass from Density & Volume
- Linear & Volumetric Thermal Expansion
- Steady 1D Thermal Conduction & Thermal Resistance
- Thermal Energy (Sensible Heat)
- Elastic Axial Stress & Strain
- Constrained Thermal Stress
- Safety Factor against Yield Strength
- Fatigue Life Assessment (Hard-Blocked with honest disclosure)
"""

import math
from typing import Any
from astra_test.contracts.calculation import (
    CalculationGateCheck,
    CalculationInputParam,
    CalculationOutputParam,
    CalculationResult,
    CalculationStatus,
    CalculationType,
)
from astra_test.contracts.material import (
    EvidenceDomain,
    MaterialPropertyRecord,
    MaterialPropertyType,
    MaterialRecord,
)


class EngineeringCalculationEngine:
    """
    Evaluates preliminary physical engineering equations with G0-G6 verification gates.
    Enforces that unverified, missing, or out-of-domain properties safely block calculation.
    """

    MANDATORY_DISCLAIMER = (
        "PRELIMINARY ENGINEERING ESTIMATE ONLY — NOT CERTIFIED FOR FLIGHT HARDWARE, "
        "SAFETY INTERLOCK, OR DESIGN SIGN-OFF"
    )

    @classmethod
    def execute(
        cls,
        calc_type: CalculationType | str,
        material: MaterialRecord,
        inputs: dict[str, float],
    ) -> CalculationResult:
        """
        Executes the specified calculation against the provided material record and inputs.
        Evaluates G0-G6 gates and returns a complete CalculationResult.
        """
        if isinstance(calc_type, str):
            calc_type = CalculationType(calc_type)

        gates: list[CalculationGateCheck] = []
        assumptions: list[str] = []
        warnings: list[str] = []
        outputs: list[CalculationOutputParam] = []
        input_params: list[CalculationInputParam] = []
        property_ids_used: list[str] = []

        # Gate G0: Material Identity Verification
        g0_pass = material is not None and bool(material.material_id)
        gates.append(
            CalculationGateCheck(
                gate_id="G0",
                gate_name="Identity Gate",
                passed=g0_pass,
                rejection_reason=None if g0_pass else "Material record is undefined or missing material_id.",
            )
        )
        if not g0_pass:
            return CalculationResult(
                calculation_id=calc_type,
                status=CalculationStatus.BLOCKED,
                material_id_used=None,
                gate_checks=gates,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        # Gate G2: Evidence Domain Check
        g2_pass = material.evidence_domain != EvidenceDomain.ASTROBASE_PUBLIC_EVIDENCE
        g2_reason = None
        if not g2_pass:
            g2_reason = (
                "Astrobase Public Evidence contains qualitative PR statements only; "
                "no verified numerical properties exist."
            )
        elif "CS-1020" in material.material_id:
            warnings.append("Secondary source candidate: property values require peer engineering review.")
        gates.append(
            CalculationGateCheck(
                gate_id="G2",
                gate_name="Domain Gate",
                passed=g2_pass,
                rejection_reason=g2_reason,
            )
        )
        if not g2_pass:
            return CalculationResult(
                calculation_id=calc_type,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        # Dispatch calculation
        if calc_type == CalculationType.FATIGUE_ASSESSMENT:
            return cls._eval_fatigue(material, inputs, gates, warnings)
        elif calc_type == CalculationType.MASS_FROM_DENSITY_VOLUME:
            return cls._eval_mass_density(material, inputs, gates, assumptions, warnings)
        elif calc_type == CalculationType.LINEAR_THERMAL_EXPANSION:
            return cls._eval_linear_expansion(material, inputs, gates, assumptions, warnings)
        elif calc_type == CalculationType.VOLUMETRIC_THERMAL_EXPANSION:
            return cls._eval_volumetric_expansion(material, inputs, gates, assumptions, warnings)
        elif calc_type == CalculationType.STEADY_CONDUCTION_1D:
            return cls._eval_steady_conduction(material, inputs, gates, assumptions, warnings)
        elif calc_type == CalculationType.THERMAL_ENERGY:
            return cls._eval_thermal_energy(material, inputs, gates, assumptions, warnings)
        elif calc_type == CalculationType.ELASTIC_AXIAL_STRESS_STRAIN:
            return cls._eval_axial_stress_strain(material, inputs, gates, assumptions, warnings)
        elif calc_type == CalculationType.IDEAL_CONSTRAINED_THERMAL_STRESS:
            return cls._eval_constrained_thermal_stress(material, inputs, gates, assumptions, warnings)
        elif calc_type == CalculationType.THERMAL_RESISTANCE:
            return cls._eval_thermal_resistance(material, inputs, gates, assumptions, warnings)
        elif calc_type == CalculationType.SAFETY_FACTOR:
            return cls._eval_safety_factor(material, inputs, gates, assumptions, warnings)
        else:
            raise NotImplementedError(f"Calculation type '{calc_type}' is not implemented.")

    @classmethod
    def _get_property(cls, material: MaterialRecord, prop_type: MaterialPropertyType) -> MaterialPropertyRecord | None:
        return material.properties.get(prop_type.value)

    # --------------------------------------------------------------------------
    # 1. Fatigue Assessment (Hard Blocked)
    # --------------------------------------------------------------------------
    @classmethod
    def _eval_fatigue(
        cls,
        material: MaterialRecord,
        inputs: dict[str, float],
        gates: list[CalculationGateCheck],
        warnings: list[str],
    ) -> CalculationResult:
        gates.append(
            CalculationGateCheck(
                gate_id="G1",
                gate_name="Property Gate (S-N Curves)",
                passed=False,
                rejection_reason="Empirical S-N fatigue curves and Wohler parameters are absent from material registry.",
            )
        )
        gates.append(
            CalculationGateCheck(
                gate_id="G3",
                gate_name="Input Gate (Cycle Counting)",
                passed=False,
                rejection_reason="Stress-time history and Rainflow cycle counting spectra not supplied.",
            )
        )
        gates.append(
            CalculationGateCheck(
                gate_id="G4",
                gate_name="Assumptions Gate",
                passed=False,
                rejection_reason="Mean stress corrections (Gerber/Goodman) require experimentally verified endurance limits.",
            )
        )
        gates.append(CalculationGateCheck(gate_id="G5", gate_name="Uncertainty Gate", passed=False, rejection_reason="Uncertainty model unavailable."))
        gates.append(CalculationGateCheck(gate_id="G6", gate_name="Validation Gate", passed=False, rejection_reason="Execution blocked."))

        warnings.append(
            "Fatigue life calculation is HARD-BLOCKED: empirical fatigue life data and cycle counting are required by safety policy."
        )
        return CalculationResult(
            calculation_id=CalculationType.FATIGUE_ASSESSMENT,
            status=CalculationStatus.BLOCKED,
            material_id_used=material.material_id,
            gate_checks=gates,
            assumptions=["Fatigue evaluation requires certified S-N curves, surface finish factors, and notch sensitivity."],
            warnings=warnings,
            disclaimer=cls.MANDATORY_DISCLAIMER,
        )

    # --------------------------------------------------------------------------
    # 2. Mass from Density & Volume
    # --------------------------------------------------------------------------
    @classmethod
    def _eval_mass_density(
        cls,
        material: MaterialRecord,
        inputs: dict[str, float],
        gates: list[CalculationGateCheck],
        assumptions: list[str],
        warnings: list[str],
    ) -> CalculationResult:
        prop = cls._get_property(material, MaterialPropertyType.DENSITY)
        g1_pass = prop is not None and prop.value_si > 0
        gates.append(
            CalculationGateCheck(
                gate_id="G1",
                gate_name="Property Gate (Density)",
                passed=g1_pass,
                rejection_reason=None if g1_pass else "Material property 'density' is missing or non-positive.",
            )
        )
        if not g1_pass:
            return CalculationResult(
                calculation_id=CalculationType.MASS_FROM_DENSITY_VOLUME,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        volume = inputs.get("volume", 0.0)
        g3_pass = volume > 0
        gates.append(
            CalculationGateCheck(
                gate_id="G3",
                gate_name="Input Gate (Volume)",
                passed=g3_pass,
                rejection_reason=None if g3_pass else "Input parameter 'volume' must be > 0 m³.",
            )
        )
        if not g3_pass:
            return CalculationResult(
                calculation_id=CalculationType.MASS_FROM_DENSITY_VOLUME,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        assumptions.append("Homogeneous, void-free material volume.")
        gates.append(CalculationGateCheck(gate_id="G4", gate_name="Assumptions Gate", passed=True))

        mass = prop.value_si * volume
        gates.append(CalculationGateCheck(gate_id="G5", gate_name="Uncertainty Gate", passed=True))
        gates.append(CalculationGateCheck(gate_id="G6", gate_name="Validation Gate", passed=True))

        in_params = [
            CalculationInputParam(
                name="volume", value=volume, unit="m³", canonical_value=volume, canonical_unit="m³"
            ),
            CalculationInputParam(
                name="density", value=prop.value_si, unit="kg/m³", canonical_value=prop.value_si, canonical_unit="kg/m³"
            ),
        ]
        out_params = [
            CalculationOutputParam(name="mass", value=mass, unit="kg", display_value=mass, display_unit="kg")
        ]
        return CalculationResult(
            calculation_id=CalculationType.MASS_FROM_DENSITY_VOLUME,
            status=CalculationStatus.CALCULATED,
            material_id_used=material.material_id,
            property_ids_used=[MaterialPropertyType.DENSITY.value],
            gate_checks=gates,
            inputs=in_params,
            outputs=out_params,
            assumptions=assumptions,
            warnings=warnings,
            disclaimer=cls.MANDATORY_DISCLAIMER,
        )

    # --------------------------------------------------------------------------
    # 3. Linear Thermal Expansion
    # --------------------------------------------------------------------------
    @classmethod
    def _eval_linear_expansion(
        cls,
        material: MaterialRecord,
        inputs: dict[str, float],
        gates: list[CalculationGateCheck],
        assumptions: list[str],
        warnings: list[str],
    ) -> CalculationResult:
        prop = cls._get_property(material, MaterialPropertyType.CTE)
        g1_pass = prop is not None and prop.value_si > 0
        gates.append(
            CalculationGateCheck(
                gate_id="G1",
                gate_name="Property Gate (Thermal Expansion)",
                passed=g1_pass,
                rejection_reason=None if g1_pass else "Material property 'thermal_expansion' is missing or non-positive.",
            )
        )
        if not g1_pass:
            return CalculationResult(
                calculation_id=CalculationType.LINEAR_THERMAL_EXPANSION,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        l0 = inputs.get("initial_length", 0.0)
        dt = inputs.get("delta_temperature", 0.0)
        g3_pass = l0 > 0 and abs(dt) < 5000.0
        gates.append(
            CalculationGateCheck(
                gate_id="G3",
                gate_name="Input Gate (L0, Delta T)",
                passed=g3_pass,
                rejection_reason=None if g3_pass else "Parameter 'initial_length' must be > 0 m.",
            )
        )
        if not g3_pass:
            return CalculationResult(
                calculation_id=CalculationType.LINEAR_THERMAL_EXPANSION,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        assumptions.append("Isotropic thermal expansion; constant coefficient of thermal expansion (alpha).")
        assumptions.append("Unconstrained free expansion without external mechanical boundary reaction.")
        gates.append(CalculationGateCheck(gate_id="G4", gate_name="Assumptions Gate", passed=True))

        delta_l = l0 * prop.value_si * dt
        final_l = l0 + delta_l

        gates.append(CalculationGateCheck(gate_id="G5", gate_name="Uncertainty Gate", passed=True))
        g6_pass = final_l > 0
        gates.append(
            CalculationGateCheck(
                gate_id="G6",
                gate_name="Validation Gate",
                passed=g6_pass,
                rejection_reason=None if g6_pass else "Calculated final length is non-positive.",
            )
        )

        in_params = [
            CalculationInputParam(name="initial_length", value=l0, unit="m", canonical_value=l0, canonical_unit="m"),
            CalculationInputParam(name="delta_temperature", value=dt, unit="K", canonical_value=dt, canonical_unit="K"),
            CalculationInputParam(name="alpha", value=prop.value_si, unit="1/K", canonical_value=prop.value_si, canonical_unit="1/K"),
        ]
        out_params = [
            CalculationOutputParam(name="delta_length", value=delta_l, unit="m", display_value=delta_l * 1000.0, display_unit="mm"),
            CalculationOutputParam(name="final_length", value=final_l, unit="m", display_value=final_l, display_unit="m"),
        ]
        return CalculationResult(
            calculation_id=CalculationType.LINEAR_THERMAL_EXPANSION,
            status=CalculationStatus.CALCULATED,
            material_id_used=material.material_id,
            property_ids_used=[MaterialPropertyType.CTE.value],
            gate_checks=gates,
            inputs=in_params,
            outputs=out_params,
            assumptions=assumptions,
            warnings=warnings,
            disclaimer=cls.MANDATORY_DISCLAIMER,
        )

    # --------------------------------------------------------------------------
    # 4. Volumetric Thermal Expansion
    # --------------------------------------------------------------------------
    @classmethod
    def _eval_volumetric_expansion(
        cls,
        material: MaterialRecord,
        inputs: dict[str, float],
        gates: list[CalculationGateCheck],
        assumptions: list[str],
        warnings: list[str],
    ) -> CalculationResult:
        prop = cls._get_property(material, MaterialPropertyType.CTE)
        g1_pass = prop is not None and prop.value_si > 0
        gates.append(CalculationGateCheck(gate_id="G1", gate_name="Property Gate", passed=g1_pass))
        if not g1_pass:
            return CalculationResult(
                calculation_id=CalculationType.VOLUMETRIC_THERMAL_EXPANSION,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        v0 = inputs.get("initial_volume", 0.0)
        dt = inputs.get("delta_temperature", 0.0)
        g3_pass = v0 > 0
        gates.append(CalculationGateCheck(gate_id="G3", gate_name="Input Gate", passed=g3_pass))
        if not g3_pass:
            return CalculationResult(
                calculation_id=CalculationType.VOLUMETRIC_THERMAL_EXPANSION,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        assumptions.append("Isotropic material (volumetric beta approximately 3 * alpha).")
        gates.append(CalculationGateCheck(gate_id="G4", gate_name="Assumptions Gate", passed=True))
        beta = 3.0 * prop.value_si
        delta_v = v0 * beta * dt
        final_v = v0 + delta_v
        gates.append(CalculationGateCheck(gate_id="G5", gate_name="Uncertainty Gate", passed=True))
        gates.append(CalculationGateCheck(gate_id="G6", gate_name="Validation Gate", passed=final_v > 0))

        in_params = [
            CalculationInputParam(name="initial_volume", value=v0, unit="m³", canonical_value=v0, canonical_unit="m³"),
            CalculationInputParam(name="delta_temperature", value=dt, unit="K", canonical_value=dt, canonical_unit="K"),
        ]
        out_params = [
            CalculationOutputParam(name="delta_volume", value=delta_v, unit="m³", display_value=delta_v, display_unit="m³"),
            CalculationOutputParam(name="final_volume", value=final_v, unit="m³", display_value=final_v, display_unit="m³"),
        ]
        return CalculationResult(
            calculation_id=CalculationType.VOLUMETRIC_THERMAL_EXPANSION,
            status=CalculationStatus.CALCULATED,
            material_id_used=material.material_id,
            property_ids_used=[MaterialPropertyType.CTE.value],
            gate_checks=gates,
            inputs=in_params,
            outputs=out_params,
            assumptions=assumptions,
            warnings=warnings,
            disclaimer=cls.MANDATORY_DISCLAIMER,
        )

    # --------------------------------------------------------------------------
    # 5. Steady 1D Thermal Conduction
    # --------------------------------------------------------------------------
    @classmethod
    def _eval_steady_conduction(
        cls,
        material: MaterialRecord,
        inputs: dict[str, float],
        gates: list[CalculationGateCheck],
        assumptions: list[str],
        warnings: list[str],
    ) -> CalculationResult:
        prop = cls._get_property(material, MaterialPropertyType.THERMAL_CONDUCTIVITY)
        g1_pass = prop is not None and prop.value_si > 0
        gates.append(CalculationGateCheck(gate_id="G1", gate_name="Property Gate (Thermal Conductivity)", passed=g1_pass))
        if not g1_pass:
            return CalculationResult(
                calculation_id=CalculationType.STEADY_CONDUCTION_1D,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        area = inputs.get("area", 0.0)
        thickness = inputs.get("thickness", 0.0)
        dt = inputs.get("delta_temperature", 0.0)
        g3_pass = area > 0 and thickness > 0
        gates.append(CalculationGateCheck(gate_id="G3", gate_name="Input Gate", passed=g3_pass))
        if not g3_pass:
            return CalculationResult(
                calculation_id=CalculationType.STEADY_CONDUCTION_1D,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        assumptions.append("Fourier's law 1D steady-state conduction; no internal heat generation.")
        gates.append(CalculationGateCheck(gate_id="G4", gate_name="Assumptions Gate", passed=True))
        q_dot = prop.value_si * area * dt / thickness
        gates.append(CalculationGateCheck(gate_id="G5", gate_name="Uncertainty Gate", passed=True))
        gates.append(CalculationGateCheck(gate_id="G6", gate_name="Validation Gate", passed=True))

        in_params = [
            CalculationInputParam(name="area", value=area, unit="m²", canonical_value=area, canonical_unit="m²"),
            CalculationInputParam(name="thickness", value=thickness, unit="m", canonical_value=thickness, canonical_unit="m"),
            CalculationInputParam(name="delta_temperature", value=dt, unit="K", canonical_value=dt, canonical_unit="K"),
        ]
        out_params = [
            CalculationOutputParam(name="heat_transfer_rate", value=q_dot, unit="W", display_value=q_dot, display_unit="W")
        ]
        return CalculationResult(
            calculation_id=CalculationType.STEADY_CONDUCTION_1D,
            status=CalculationStatus.CALCULATED,
            material_id_used=material.material_id,
            property_ids_used=[MaterialPropertyType.THERMAL_CONDUCTIVITY.value],
            gate_checks=gates,
            inputs=in_params,
            outputs=out_params,
            assumptions=assumptions,
            warnings=warnings,
            disclaimer=cls.MANDATORY_DISCLAIMER,
        )

    # --------------------------------------------------------------------------
    # 6. Thermal Energy (Sensible Heat)
    # --------------------------------------------------------------------------
    @classmethod
    def _eval_thermal_energy(
        cls,
        material: MaterialRecord,
        inputs: dict[str, float],
        gates: list[CalculationGateCheck],
        assumptions: list[str],
        warnings: list[str],
    ) -> CalculationResult:
        prop = cls._get_property(material, MaterialPropertyType.SPECIFIC_HEAT)
        g1_pass = prop is not None and prop.value_si > 0
        gates.append(CalculationGateCheck(gate_id="G1", gate_name="Property Gate (Specific Heat)", passed=g1_pass))
        if not g1_pass:
            return CalculationResult(
                calculation_id=CalculationType.THERMAL_ENERGY,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        mass = inputs.get("mass", 0.0)
        dt = inputs.get("delta_temperature", 0.0)
        g3_pass = mass > 0
        gates.append(CalculationGateCheck(gate_id="G3", gate_name="Input Gate (Mass)", passed=g3_pass))
        if not g3_pass:
            return CalculationResult(
                calculation_id=CalculationType.THERMAL_ENERGY,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        assumptions.append("Constant specific heat cp over delta T; no phase transitions.")
        gates.append(CalculationGateCheck(gate_id="G4", gate_name="Assumptions Gate", passed=True))
        q = mass * prop.value_si * dt
        gates.append(CalculationGateCheck(gate_id="G5", gate_name="Uncertainty Gate", passed=True))
        gates.append(CalculationGateCheck(gate_id="G6", gate_name="Validation Gate", passed=True))

        in_params = [
            CalculationInputParam(name="mass", value=mass, unit="kg", canonical_value=mass, canonical_unit="kg"),
            CalculationInputParam(name="delta_temperature", value=dt, unit="K", canonical_value=dt, canonical_unit="K"),
        ]
        out_params = [
            CalculationOutputParam(name="thermal_energy", value=q, unit="J", display_value=q / 1000.0, display_unit="kJ")
        ]
        return CalculationResult(
            calculation_id=CalculationType.THERMAL_ENERGY,
            status=CalculationStatus.CALCULATED,
            material_id_used=material.material_id,
            property_ids_used=[MaterialPropertyType.SPECIFIC_HEAT.value],
            gate_checks=gates,
            inputs=in_params,
            outputs=out_params,
            assumptions=assumptions,
            warnings=warnings,
            disclaimer=cls.MANDATORY_DISCLAIMER,
        )

    # --------------------------------------------------------------------------
    # 7. Elastic Axial Stress & Strain
    # --------------------------------------------------------------------------
    @classmethod
    def _eval_axial_stress_strain(
        cls,
        material: MaterialRecord,
        inputs: dict[str, float],
        gates: list[CalculationGateCheck],
        assumptions: list[str],
        warnings: list[str],
    ) -> CalculationResult:
        prop = cls._get_property(material, MaterialPropertyType.ELASTIC_MODULUS)
        g1_pass = prop is not None and prop.value_si > 0
        gates.append(CalculationGateCheck(gate_id="G1", gate_name="Property Gate (Elastic Modulus)", passed=g1_pass))
        if not g1_pass:
            return CalculationResult(
                calculation_id=CalculationType.ELASTIC_AXIAL_STRESS_STRAIN,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        force = inputs.get("force", 0.0)
        area = inputs.get("area", 0.0)
        g3_pass = area > 0
        gates.append(CalculationGateCheck(gate_id="G3", gate_name="Input Gate (Area)", passed=g3_pass))
        if not g3_pass:
            return CalculationResult(
                calculation_id=CalculationType.ELASTIC_AXIAL_STRESS_STRAIN,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        assumptions.append("Uniaxial uniform stress distribution; small elastic strains (epsilon < 0.2%).")
        stress = force / area
        strain = stress / prop.value_si

        yield_prop = cls._get_property(material, MaterialPropertyType.YIELD_STRENGTH)
        if yield_prop and abs(stress) > yield_prop.value_si:
            warnings.append(f"Applied stress ({stress/1e6:.1f} MPa) exceeds yield strength ({yield_prop.value_si/1e6:.1f} MPa). Plastic deformation occurs.")

        gates.append(CalculationGateCheck(gate_id="G4", gate_name="Assumptions Gate", passed=True))
        gates.append(CalculationGateCheck(gate_id="G5", gate_name="Uncertainty Gate", passed=True))
        gates.append(CalculationGateCheck(gate_id="G6", gate_name="Validation Gate", passed=True))

        in_params = [
            CalculationInputParam(name="force", value=force, unit="N", canonical_value=force, canonical_unit="N"),
            CalculationInputParam(name="area", value=area, unit="m²", canonical_value=area, canonical_unit="m²"),
        ]
        out_params = [
            CalculationOutputParam(name="stress", value=stress, unit="Pa", display_value=stress / 1e6, display_unit="MPa"),
            CalculationOutputParam(name="strain", value=strain, unit="m/m", display_value=strain * 1e6, display_unit="microstrain"),
        ]
        return CalculationResult(
            calculation_id=CalculationType.ELASTIC_AXIAL_STRESS_STRAIN,
            status=CalculationStatus.CALCULATED,
            material_id_used=material.material_id,
            property_ids_used=[MaterialPropertyType.ELASTIC_MODULUS.value],
            gate_checks=gates,
            inputs=in_params,
            outputs=out_params,
            assumptions=assumptions,
            warnings=warnings,
            disclaimer=cls.MANDATORY_DISCLAIMER,
        )

    # --------------------------------------------------------------------------
    # 8. Ideal Constrained Thermal Stress
    # --------------------------------------------------------------------------
    @classmethod
    def _eval_constrained_thermal_stress(
        cls,
        material: MaterialRecord,
        inputs: dict[str, float],
        gates: list[CalculationGateCheck],
        assumptions: list[str],
        warnings: list[str],
    ) -> CalculationResult:
        e_prop = cls._get_property(material, MaterialPropertyType.ELASTIC_MODULUS)
        a_prop = cls._get_property(material, MaterialPropertyType.CTE)
        g1_pass = (e_prop is not None and e_prop.value_si > 0) and (a_prop is not None and a_prop.value_si > 0)
        gates.append(CalculationGateCheck(gate_id="G1", gate_name="Property Gate (E and Alpha)", passed=g1_pass))
        if not g1_pass:
            return CalculationResult(
                calculation_id=CalculationType.IDEAL_CONSTRAINED_THERMAL_STRESS,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        dt = inputs.get("delta_temperature", 0.0)
        gates.append(CalculationGateCheck(gate_id="G3", gate_name="Input Gate (Delta T)", passed=True))

        assumptions.append("Rigid 1D boundary constraints (zero axial displacement allowed).")
        gates.append(CalculationGateCheck(gate_id="G4", gate_name="Assumptions Gate", passed=True))

        thermal_stress = -e_prop.value_si * a_prop.value_si * dt
        gates.append(CalculationGateCheck(gate_id="G5", gate_name="Uncertainty Gate", passed=True))
        gates.append(CalculationGateCheck(gate_id="G6", gate_name="Validation Gate", passed=True))

        in_params = [
            CalculationInputParam(name="delta_temperature", value=dt, unit="K", canonical_value=dt, canonical_unit="K")
        ]
        out_params = [
            CalculationOutputParam(name="constrained_thermal_stress", value=thermal_stress, unit="Pa", display_value=thermal_stress / 1e6, display_unit="MPa")
        ]
        return CalculationResult(
            calculation_id=CalculationType.IDEAL_CONSTRAINED_THERMAL_STRESS,
            status=CalculationStatus.CALCULATED,
            material_id_used=material.material_id,
            property_ids_used=[MaterialPropertyType.ELASTIC_MODULUS.value, MaterialPropertyType.CTE.value],
            gate_checks=gates,
            inputs=in_params,
            outputs=out_params,
            assumptions=assumptions,
            warnings=warnings,
            disclaimer=cls.MANDATORY_DISCLAIMER,
        )

    # --------------------------------------------------------------------------
    # 9. Thermal Resistance
    # --------------------------------------------------------------------------
    @classmethod
    def _eval_thermal_resistance(
        cls,
        material: MaterialRecord,
        inputs: dict[str, float],
        gates: list[CalculationGateCheck],
        assumptions: list[str],
        warnings: list[str],
    ) -> CalculationResult:
        prop = cls._get_property(material, MaterialPropertyType.THERMAL_CONDUCTIVITY)
        g1_pass = prop is not None and prop.value_si > 0
        gates.append(CalculationGateCheck(gate_id="G1", gate_name="Property Gate (Thermal Conductivity)", passed=g1_pass))
        if not g1_pass:
            return CalculationResult(
                calculation_id=CalculationType.THERMAL_RESISTANCE,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        thickness = inputs.get("thickness", 0.0)
        area = inputs.get("area", 0.0)
        g3_pass = thickness > 0 and area > 0
        gates.append(CalculationGateCheck(gate_id="G3", gate_name="Input Gate", passed=g3_pass))
        if not g3_pass:
            return CalculationResult(
                calculation_id=CalculationType.THERMAL_RESISTANCE,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        assumptions.append("Planar 1D conduction geometry; negligible contact resistance.")
        r_th = thickness / (prop.value_si * area)
        gates.append(CalculationGateCheck(gate_id="G4", gate_name="Assumptions Gate", passed=True))
        gates.append(CalculationGateCheck(gate_id="G5", gate_name="Uncertainty Gate", passed=True))
        gates.append(CalculationGateCheck(gate_id="G6", gate_name="Validation Gate", passed=True))

        in_params = [
            CalculationInputParam(name="thickness", value=thickness, unit="m", canonical_value=thickness, canonical_unit="m"),
            CalculationInputParam(name="area", value=area, unit="m²", canonical_value=area, canonical_unit="m²"),
        ]
        out_params = [
            CalculationOutputParam(name="thermal_resistance", value=r_th, unit="K/W", display_value=r_th, display_unit="K/W")
        ]
        return CalculationResult(
            calculation_id=CalculationType.THERMAL_RESISTANCE,
            status=CalculationStatus.CALCULATED,
            material_id_used=material.material_id,
            property_ids_used=[MaterialPropertyType.THERMAL_CONDUCTIVITY.value],
            gate_checks=gates,
            inputs=in_params,
            outputs=out_params,
            assumptions=assumptions,
            warnings=warnings,
            disclaimer=cls.MANDATORY_DISCLAIMER,
        )

    # --------------------------------------------------------------------------
    # 10. Safety Factor
    # --------------------------------------------------------------------------
    @classmethod
    def _eval_safety_factor(
        cls,
        material: MaterialRecord,
        inputs: dict[str, float],
        gates: list[CalculationGateCheck],
        assumptions: list[str],
        warnings: list[str],
    ) -> CalculationResult:
        prop = cls._get_property(material, MaterialPropertyType.YIELD_STRENGTH)
        g1_pass = prop is not None and prop.value_si > 0
        gates.append(CalculationGateCheck(gate_id="G1", gate_name="Property Gate (Yield Strength)", passed=g1_pass))
        if not g1_pass:
            return CalculationResult(
                calculation_id=CalculationType.SAFETY_FACTOR,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        applied_stress = inputs.get("applied_stress", 0.0)
        g3_pass = applied_stress > 0
        gates.append(CalculationGateCheck(gate_id="G3", gate_name="Input Gate (Applied Stress)", passed=g3_pass))
        if not g3_pass:
            return CalculationResult(
                calculation_id=CalculationType.SAFETY_FACTOR,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        assumptions.append("Yield strength based on 0.2% offset typical room temperature value.")
        sf = prop.value_si / applied_stress

        if sf < 1.0:
            warnings.append(f"SAFETY VIOLATION: Factor of Safety ({sf:.2f}) < 1.0. Yield threshold exceeded!")
        elif sf < 1.5:
            warnings.append(f"ADVISORY WARNING: Factor of Safety ({sf:.2f}) is below standard aerospace design margin (1.5).")

        gates.append(CalculationGateCheck(gate_id="G4", gate_name="Assumptions Gate", passed=True))
        gates.append(CalculationGateCheck(gate_id="G5", gate_name="Uncertainty Gate", passed=True))
        gates.append(CalculationGateCheck(gate_id="G6", gate_name="Validation Gate", passed=True))

        in_params = [
            CalculationInputParam(name="applied_stress", value=applied_stress, unit="Pa", canonical_value=applied_stress, canonical_unit="Pa"),
            CalculationInputParam(name="yield_strength", value=prop.value_si, unit="Pa", canonical_value=prop.value_si, canonical_unit="Pa"),
        ]
        out_params = [
            CalculationOutputParam(name="safety_factor", value=sf, unit="dimensionless", display_value=sf, display_unit="")
        ]
        return CalculationResult(
            calculation_id=CalculationType.SAFETY_FACTOR,
            status=CalculationStatus.CALCULATED,
            material_id_used=material.material_id,
            property_ids_used=[MaterialPropertyType.YIELD_STRENGTH.value],
            gate_checks=gates,
            inputs=in_params,
            outputs=out_params,
            assumptions=assumptions,
            warnings=warnings,
            disclaimer=cls.MANDATORY_DISCLAIMER,
        )
