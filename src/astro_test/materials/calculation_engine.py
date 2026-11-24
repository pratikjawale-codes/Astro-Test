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
from astro_test.contracts.calculation import (
    CalculationGateCheck,
    CalculationInputParam,
    CalculationOutputParam,
    CalculationResult,
    CalculationStatus,
    CalculationType,
)
from astro_test.contracts.material import (
    EvidenceDomain,
    MaterialPropertyRecord,
    MaterialPropertyType,
    MaterialRecord,
)


class EngineeringCalculationEngine:
    """
    Evaluates preliminary physical engineering equations with G0-G6 verification gates.
    Enforces that unverified, missing, out-of-domain, or out-of-validity-range properties
    safely block calculation or trigger appropriate non-certified statuses.
    """

    MANDATORY_DISCLAIMER = (
        "PRELIMINARY ENGINEERING ESTIMATE ONLY — NOT CERTIFIED FOR FLIGHT HARDWARE, "
        "SAFETY INTERLOCK, OR DESIGN SIGN-OFF"
    )

    @classmethod
    def _validate_finite_inputs(cls, inputs: dict[str, float]) -> tuple[bool, str | None]:
        """Verifies that all input parameters are finite real numbers (no NaN or Inf)."""
        for k, v in inputs.items():
            if not isinstance(v, (int, float)) or math.isnan(v) or math.isinf(v):
                return False, f"Input parameter '{k}' is non-finite ({v}). Finite real numbers required."
        return True, None

    @classmethod
    def _check_temperature_validity(
        cls,
        prop: MaterialPropertyRecord,
        *temperatures: float,
    ) -> tuple[bool, str | None]:
        """
        Verifies that all applicable operating temperatures and boundary endpoints
        fall strictly within the qualified validity interval [T_min, T_max].
        """
        if not prop.validity_range_temp_k:
            return True, None

        t_min, t_max = prop.validity_range_temp_k
        for t in temperatures:
            if not isinstance(t, (int, float)) or math.isnan(t) or math.isinf(t):
                return False, f"Temperature value ({t}) is non-finite."
            if t < t_min or t > t_max:
                return False, (
                    f"Operating temperature ({t:.2f} K) is outside the qualified "
                    f"validity range [{t_min:.2f} K, {t_max:.2f} K] for property '{prop.property_id.value}'."
                )
        return True, None

    @classmethod
    def _evaluate_uncertainty(
        cls,
        prop: MaterialPropertyRecord,
        warnings: list[str],
    ) -> tuple[CalculationGateCheck, float | None]:
        """
        Evaluates property uncertainty model.
        Only calculates and returns a numerical relative uncertainty when the property record
        contains a verified, sourced numerical uncertainty model (e.g. '±5%', '±0.02', '3.5%').
        For qualitative labels (e.g. 'TYPICAL', 'NOMINAL', 'UNKNOWN', 'LOW_CONFIDENCE'),
        the qualitative descriptor is preserved, G5 is marked not passed (unverified numerical bounds),
        and no numerical uncertainty estimate is emitted.
        """
        unc_raw = (prop.uncertainty or "").strip()
        if not unc_raw or unc_raw.upper() == "UNKNOWN":
            return (
                CalculationGateCheck(
                    gate_id="G5",
                    gate_name="Uncertainty Gate",
                    passed=False,
                    rejection_reason=f"Property '{prop.property_id.value}' uncertainty model is UNKNOWN.",
                ),
                None,
            )

        # Check for sourced numerical uncertainty expression (e.g., '±5%', '+/- 2.5%', '0.05', '5%')
        import re
        match_pct = re.search(r"[±\+\-\s]*([0-9]+(?:\.[0-9]+)?)\s*%", unc_raw)
        match_num = re.search(r"^[±\+\-\s]*([0-9]+(?:\.[0-9]+)?)$", unc_raw)

        if match_pct:
            pct_val = float(match_pct.group(1))
            rel_unc = pct_val / 100.0
            gate = CalculationGateCheck(
                gate_id="G5",
                gate_name="Uncertainty Gate",
                passed=True,
                rejection_reason=f"Sourced numeric uncertainty model evaluated: ±{pct_val:.2f}%",
            )
            return gate, rel_unc
        elif match_num and "." in unc_raw:  # e.g., '0.05'
            rel_unc = float(match_num.group(1))
            gate = CalculationGateCheck(
                gate_id="G5",
                gate_name="Uncertainty Gate",
                passed=True,
                rejection_reason=f"Sourced numeric uncertainty model evaluated: ±{rel_unc*100:.2f}%",
            )
            return gate, rel_unc

        # Qualitative uncertainty label without sourced numerical interval
        warnings.append(
            f"Property '{prop.property_id.value}' has qualitative uncertainty '{unc_raw}'; "
            "numerical uncertainty estimate omitted due to absence of sourced variance data."
        )
        gate = CalculationGateCheck(
            gate_id="G5",
            gate_name="Uncertainty Gate",
            passed=False,
            rejection_reason=(
                f"Property '{prop.property_id.value}' uncertainty is qualitative ({unc_raw}). "
                "No sourced numerical uncertainty interval; numeric bounds omitted."
            ),
        )
        return gate, None

    @classmethod
    def execute(
        cls,
        calc_type: CalculationType | str,
        material: MaterialRecord,
        inputs: dict[str, float],
        sensor_id: str | None = None,
        calibration_service: Any = None,
    ) -> CalculationResult:
        """
        Executes the specified calculation against the provided material record and inputs.
        Evaluates G0-G6 gates and optional G7 (SEN-04 Metrology Calibration) gate.
        Returns a complete CalculationResult.
        """
        if isinstance(calc_type, str):
            calc_type = CalculationType(calc_type)

        gates: list[CalculationGateCheck] = []
        assumptions: list[str] = []
        warnings: list[str] = []

        # Gate G7: Metrology / Calibration Verification (SEN-04)
        if sensor_id and calibration_service is not None:
            cal_ok, cal_reason = calibration_service.gate_calculation(sensor_id, calc_type.value)
            gates.append(
                CalculationGateCheck(
                    gate_id="G7",
                    gate_name="Metrology & Calibration Gate (SEN-04)",
                    passed=cal_ok,
                    rejection_reason=None if cal_ok else cal_reason,
                )
            )
            if not cal_ok:
                return CalculationResult(
                    calculation_id=calc_type,
                    status=CalculationStatus.BLOCKED,
                    material_id_used=material.material_id if material else None,
                    gate_checks=gates,
                    warnings=warnings + [cal_reason],
                    disclaimer=cls.MANDATORY_DISCLAIMER,
                )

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

        # Early Input Finiteness Validation (Gate G3 upfront check)
        finite_ok, finite_err = cls._validate_finite_inputs(inputs)
        if not finite_ok:
            gates.append(
                CalculationGateCheck(
                    gate_id="G3",
                    gate_name="Input Gate (Finiteness)",
                    passed=False,
                    rejection_reason=finite_err,
                )
            )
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
        elif calc_type == CalculationType.THIN_WALL_PRESSURE_VESSEL_STRESS:
            return cls._eval_thin_wall_vessel_stress(material, inputs, gates, assumptions, warnings)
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
        if not g1_pass or prop is None:
            return CalculationResult(
                calculation_id=CalculationType.MASS_FROM_DENSITY_VOLUME,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        volume = inputs.get("volume", 0.0)
        g3_pass = volume > 0 and not math.isnan(volume) and not math.isinf(volume)
        gates.append(
            CalculationGateCheck(
                gate_id="G3",
                gate_name="Input Gate (Volume)",
                passed=g3_pass,
                rejection_reason=None if g3_pass else "Input parameter 'volume' must be a finite real number > 0 m³.",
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

        g5_check, rel_unc = cls._evaluate_uncertainty(prop, warnings)
        gates.append(g5_check)

        mass = prop.value_si * volume
        g6_pass = mass > 0 and not math.isnan(mass) and not math.isinf(mass)
        gates.append(
            CalculationGateCheck(
                gate_id="G6",
                gate_name="Validation Gate",
                passed=g6_pass,
                rejection_reason=None if g6_pass else "Calculated mass is non-physical.",
            )
        )

        in_params = [
            CalculationInputParam(
                name="volume", value=volume, unit="m³", canonical_value=volume, canonical_unit="m³"
            ),
            CalculationInputParam(
                name="density", value=prop.value_si, unit="kg/m³", canonical_value=prop.value_si, canonical_unit="kg/m³"
            ),
        ]
        out_params = [
            CalculationOutputParam(
                name="mass",
                value=mass,
                unit="kg",
                display_value=mass,
                display_unit="kg",
                uncertainty_estimate=mass * rel_unc if (g5_check.passed and rel_unc is not None) else None,
            )
        ]
        status = CalculationStatus.CALCULATED if (g5_check.passed and g6_pass) else CalculationStatus.CALCULATED_WITH_ASSUMPTIONS
        return CalculationResult(
            calculation_id=CalculationType.MASS_FROM_DENSITY_VOLUME,
            status=status,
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
                gate_name="Property Gate (CTE)",
                passed=g1_pass,
                rejection_reason=None if g1_pass else "Material property 'cte' is missing or non-positive.",
            )
        )
        if not g1_pass or prop is None:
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
        ref_t = inputs.get("temperature_k", prop.temperature_k or 293.15)
        operating_t = ref_t + dt

        g3_pass = l0 > 0 and not math.isnan(l0) and not math.isnan(dt)
        gates.append(
            CalculationGateCheck(
                gate_id="G3",
                gate_name="Input Gate (L0, Delta T)",
                passed=g3_pass,
                rejection_reason=None if g3_pass else "Parameter 'initial_length' must be finite and > 0 m.",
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

        # Temperature Validity Range Verification (Endpoints and Interval)
        t_ok, t_err = cls._check_temperature_validity(prop, ref_t, ref_t + dt, operating_t)
        gates.append(
            CalculationGateCheck(
                gate_id="G4",
                gate_name="Temperature Domain Gate",
                passed=t_ok,
                rejection_reason=t_err,
            )
        )
        if not t_ok:
            return CalculationResult(
                calculation_id=CalculationType.LINEAR_THERMAL_EXPANSION,
                status=CalculationStatus.OUTSIDE_VALIDITY_RANGE,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings + [t_err or ""],
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        assumptions.append("Isotropic thermal expansion; constant coefficient of thermal expansion (alpha).")
        assumptions.append("Unconstrained free expansion without external mechanical boundary reaction.")

        g5_check, rel_unc = cls._evaluate_uncertainty(prop, warnings)
        gates.append(g5_check)

        delta_l = l0 * prop.value_si * dt
        final_l = l0 + delta_l

        g6_pass = final_l > 0 and not math.isnan(delta_l) and not math.isinf(delta_l)
        gates.append(
            CalculationGateCheck(
                gate_id="G6",
                gate_name="Validation Gate",
                passed=g6_pass,
                rejection_reason=None if g6_pass else "Calculated final length is non-positive or non-finite.",
            )
        )

        in_params = [
            CalculationInputParam(name="initial_length", value=l0, unit="m", canonical_value=l0, canonical_unit="m"),
            CalculationInputParam(name="delta_temperature", value=dt, unit="K", canonical_value=dt, canonical_unit="K"),
            CalculationInputParam(name="cte", value=prop.value_si, unit="1/K", canonical_value=prop.value_si, canonical_unit="1/K"),
        ]
        out_params = [
            CalculationOutputParam(
                name="delta_length",
                value=delta_l,
                unit="m",
                display_value=delta_l * 1000.0,
                display_unit="mm",
                uncertainty_estimate=abs(delta_l * rel_unc) if (g5_check.passed and rel_unc is not None) else None,
            ),
            CalculationOutputParam(name="final_length", value=final_l, unit="m", display_value=final_l, display_unit="m"),
        ]
        status = CalculationStatus.CALCULATED if (g5_check.passed and g6_pass) else CalculationStatus.CALCULATED_WITH_ASSUMPTIONS
        return CalculationResult(
            calculation_id=CalculationType.LINEAR_THERMAL_EXPANSION,
            status=status,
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
        gates.append(CalculationGateCheck(gate_id="G1", gate_name="Property Gate (CTE)", passed=g1_pass))
        if not g1_pass or prop is None:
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
        ref_t = inputs.get("temperature_k", prop.temperature_k or 293.15)
        operating_t = ref_t + dt

        g3_pass = v0 > 0 and not math.isnan(v0) and not math.isnan(dt)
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

        t_ok, t_err = cls._check_temperature_validity(prop, ref_t, ref_t + dt, operating_t)
        gates.append(CalculationGateCheck(gate_id="G4", gate_name="Temperature Domain Gate", passed=t_ok, rejection_reason=t_err))
        if not t_ok:
            return CalculationResult(
                calculation_id=CalculationType.VOLUMETRIC_THERMAL_EXPANSION,
                status=CalculationStatus.OUTSIDE_VALIDITY_RANGE,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings + [t_err or ""],
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        assumptions.append("Isotropic material (volumetric beta approximately 3 * alpha).")
        g5_check, rel_unc = cls._evaluate_uncertainty(prop, warnings)
        gates.append(g5_check)

        beta = 3.0 * prop.value_si
        delta_v = v0 * beta * dt
        final_v = v0 + delta_v
        g6_pass = final_v > 0 and not math.isnan(delta_v)
        gates.append(CalculationGateCheck(gate_id="G6", gate_name="Validation Gate", passed=g6_pass))

        in_params = [
            CalculationInputParam(name="initial_volume", value=v0, unit="m³", canonical_value=v0, canonical_unit="m³"),
            CalculationInputParam(name="delta_temperature", value=dt, unit="K", canonical_value=dt, canonical_unit="K"),
        ]
        out_params = [
            CalculationOutputParam(
                name="delta_volume",
                value=delta_v,
                unit="m³",
                display_value=delta_v,
                display_unit="m³",
                uncertainty_estimate=abs(delta_v * rel_unc) if (g5_check.passed and rel_unc is not None) else None,
            ),
            CalculationOutputParam(name="final_volume", value=final_v, unit="m³", display_value=final_v, display_unit="m³"),
        ]
        status = CalculationStatus.CALCULATED if (g5_check.passed and g6_pass) else CalculationStatus.CALCULATED_WITH_ASSUMPTIONS
        return CalculationResult(
            calculation_id=CalculationType.VOLUMETRIC_THERMAL_EXPANSION,
            status=status,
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
        if not g1_pass or prop is None:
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
        ref_t = inputs.get("temperature_k", prop.temperature_k or 293.15)
        operating_t = ref_t + dt / 2.0  # Mean conduction temperature

        g3_pass = area > 0 and thickness > 0 and not math.isnan(area) and not math.isnan(thickness) and not math.isnan(dt)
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

        t_ok, t_err = cls._check_temperature_validity(prop, ref_t, ref_t + dt, operating_t)
        gates.append(CalculationGateCheck(gate_id="G4", gate_name="Temperature Domain Gate", passed=t_ok, rejection_reason=t_err))
        if not t_ok:
            return CalculationResult(
                calculation_id=CalculationType.STEADY_CONDUCTION_1D,
                status=CalculationStatus.OUTSIDE_VALIDITY_RANGE,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings + [t_err or ""],
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        assumptions.append("Fourier's law 1D steady-state conduction; no internal heat generation.")
        g5_check, rel_unc = cls._evaluate_uncertainty(prop, warnings)
        gates.append(g5_check)

        q_dot = prop.value_si * area * dt / thickness
        g6_pass = not math.isnan(q_dot) and not math.isinf(q_dot)
        gates.append(CalculationGateCheck(gate_id="G6", gate_name="Validation Gate", passed=g6_pass))

        in_params = [
            CalculationInputParam(name="area", value=area, unit="m²", canonical_value=area, canonical_unit="m²"),
            CalculationInputParam(name="thickness", value=thickness, unit="m", canonical_value=thickness, canonical_unit="m"),
            CalculationInputParam(name="delta_temperature", value=dt, unit="K", canonical_value=dt, canonical_unit="K"),
        ]
        out_params = [
            CalculationOutputParam(
                name="heat_transfer_rate",
                value=q_dot,
                unit="W",
                display_value=q_dot,
                display_unit="W",
                uncertainty_estimate=abs(q_dot * rel_unc) if (g5_check.passed and rel_unc is not None) else None,
            )
        ]
        status = CalculationStatus.CALCULATED if (g5_check.passed and g6_pass) else CalculationStatus.CALCULATED_WITH_ASSUMPTIONS
        return CalculationResult(
            calculation_id=CalculationType.STEADY_CONDUCTION_1D,
            status=status,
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
        if not g1_pass or prop is None:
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
        ref_t = inputs.get("temperature_k", prop.temperature_k or 293.15)
        operating_t = ref_t + dt

        g3_pass = mass > 0 and not math.isnan(mass) and not math.isnan(dt)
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

        t_ok, t_err = cls._check_temperature_validity(prop, ref_t, ref_t + dt, operating_t)
        gates.append(CalculationGateCheck(gate_id="G4", gate_name="Temperature Domain Gate", passed=t_ok, rejection_reason=t_err))
        if not t_ok:
            return CalculationResult(
                calculation_id=CalculationType.THERMAL_ENERGY,
                status=CalculationStatus.OUTSIDE_VALIDITY_RANGE,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings + [t_err or ""],
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        assumptions.append("Constant specific heat cp over delta T; no phase transitions.")
        g5_check, rel_unc = cls._evaluate_uncertainty(prop, warnings)
        gates.append(g5_check)

        q = mass * prop.value_si * dt
        g6_pass = not math.isnan(q) and not math.isinf(q)
        gates.append(CalculationGateCheck(gate_id="G6", gate_name="Validation Gate", passed=g6_pass))

        in_params = [
            CalculationInputParam(name="mass", value=mass, unit="kg", canonical_value=mass, canonical_unit="kg"),
            CalculationInputParam(name="delta_temperature", value=dt, unit="K", canonical_value=dt, canonical_unit="K"),
        ]
        out_params = [
            CalculationOutputParam(
                name="thermal_energy",
                value=q,
                unit="J",
                display_value=q / 1000.0,
                display_unit="kJ",
                uncertainty_estimate=abs(q * rel_unc) if (g5_check.passed and rel_unc is not None) else None,
            )
        ]
        status = CalculationStatus.CALCULATED if (g5_check.passed and g6_pass) else CalculationStatus.CALCULATED_WITH_ASSUMPTIONS
        return CalculationResult(
            calculation_id=CalculationType.THERMAL_ENERGY,
            status=status,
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
        if not g1_pass or prop is None:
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
        g3_pass = area > 0 and not math.isnan(force) and not math.isnan(area) and not math.isinf(force) and not math.isinf(area)
        gates.append(
            CalculationGateCheck(
                gate_id="G3",
                gate_name="Input Gate (Force, Area)",
                passed=g3_pass,
                rejection_reason=None if g3_pass else "Parameters 'force' and 'area' must be finite numbers; area must be > 0 m².",
            )
        )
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
        gates.append(CalculationGateCheck(gate_id="G4", gate_name="Assumptions Gate", passed=True))

        g5_check, rel_unc = cls._evaluate_uncertainty(prop, warnings)
        gates.append(g5_check)

        stress = force / area
        strain = stress / prop.value_si

        yield_prop = cls._get_property(material, MaterialPropertyType.YIELD_STRENGTH)
        if yield_prop and abs(stress) > yield_prop.value_si:
            warnings.append(f"Applied stress ({stress/1e6:.1f} MPa) exceeds yield strength ({yield_prop.value_si/1e6:.1f} MPa). Plastic deformation occurs.")

        g6_pass = not math.isnan(stress) and not math.isnan(strain) and not math.isinf(stress)
        gates.append(
            CalculationGateCheck(
                gate_id="G6",
                gate_name="Validation Gate",
                passed=g6_pass,
                rejection_reason=None if g6_pass else "Calculated stress or strain is non-finite.",
            )
        )

        in_params = [
            CalculationInputParam(name="force", value=force, unit="N", canonical_value=force, canonical_unit="N"),
            CalculationInputParam(name="area", value=area, unit="m²", canonical_value=area, canonical_unit="m²"),
        ]
        out_params = [
            CalculationOutputParam(
                name="stress",
                value=stress,
                unit="Pa",
                display_value=stress / 1e6,
                display_unit="MPa",
                uncertainty_estimate=abs(stress * rel_unc) if (g5_check.passed and rel_unc is not None) else None,
            ),
            CalculationOutputParam(name="strain", value=strain, unit="m/m", display_value=strain * 1e6, display_unit="microstrain"),
        ]
        status = CalculationStatus.CALCULATED if (g5_check.passed and g6_pass) else CalculationStatus.CALCULATED_WITH_ASSUMPTIONS
        return CalculationResult(
            calculation_id=CalculationType.ELASTIC_AXIAL_STRESS_STRAIN,
            status=status,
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
        gates.append(CalculationGateCheck(gate_id="G1", gate_name="Property Gate (E and CTE)", passed=g1_pass))
        if not g1_pass or e_prop is None or a_prop is None:
            return CalculationResult(
                calculation_id=CalculationType.IDEAL_CONSTRAINED_THERMAL_STRESS,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        dt = inputs.get("delta_temperature", 0.0)
        ref_t = inputs.get("temperature_k", a_prop.temperature_k or 293.15)
        operating_t = ref_t + dt

        g3_pass = not math.isnan(dt) and not math.isinf(dt)
        gates.append(CalculationGateCheck(gate_id="G3", gate_name="Input Gate (Delta T)", passed=g3_pass))
        if not g3_pass:
            return CalculationResult(
                calculation_id=CalculationType.IDEAL_CONSTRAINED_THERMAL_STRESS,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        t_ok_a, t_err_a = cls._check_temperature_validity(a_prop, ref_t, operating_t)
        t_ok_e, t_err_e = cls._check_temperature_validity(e_prop, ref_t, operating_t)
        t_ok = t_ok_a and t_ok_e
        t_err = t_err_a or t_err_e
        gates.append(CalculationGateCheck(gate_id="G4", gate_name="Temperature Domain Gate", passed=t_ok, rejection_reason=t_err))
        if not t_ok:
            return CalculationResult(
                calculation_id=CalculationType.IDEAL_CONSTRAINED_THERMAL_STRESS,
                status=CalculationStatus.OUTSIDE_VALIDITY_RANGE,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings + [t_err or ""],
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        assumptions.append("Rigid 1D boundary constraints (zero axial displacement allowed).")

        g5_check, rel_unc = cls._evaluate_uncertainty(a_prop, warnings)
        gates.append(g5_check)

        thermal_stress = -e_prop.value_si * a_prop.value_si * dt
        g6_pass = not math.isnan(thermal_stress) and not math.isinf(thermal_stress)
        gates.append(CalculationGateCheck(gate_id="G6", gate_name="Validation Gate", passed=g6_pass))

        in_params = [
            CalculationInputParam(name="delta_temperature", value=dt, unit="K", canonical_value=dt, canonical_unit="K")
        ]
        out_params = [
            CalculationOutputParam(
                name="constrained_thermal_stress",
                value=thermal_stress,
                unit="Pa",
                display_value=thermal_stress / 1e6,
                display_unit="MPa",
                uncertainty_estimate=abs(thermal_stress * rel_unc) if (g5_check.passed and rel_unc is not None) else None,
            )
        ]
        status = CalculationStatus.CALCULATED if (g5_check.passed and g6_pass) else CalculationStatus.CALCULATED_WITH_ASSUMPTIONS
        return CalculationResult(
            calculation_id=CalculationType.IDEAL_CONSTRAINED_THERMAL_STRESS,
            status=status,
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
        if not g1_pass or prop is None:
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
        g3_pass = thickness > 0 and area > 0 and not math.isnan(thickness) and not math.isnan(area)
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
        gates.append(CalculationGateCheck(gate_id="G4", gate_name="Assumptions Gate", passed=True))

        g5_check, rel_unc = cls._evaluate_uncertainty(prop, warnings)
        gates.append(g5_check)

        r_th = thickness / (prop.value_si * area)
        g6_pass = r_th > 0 and not math.isnan(r_th)
        gates.append(CalculationGateCheck(gate_id="G6", gate_name="Validation Gate", passed=g6_pass))

        in_params = [
            CalculationInputParam(name="thickness", value=thickness, unit="m", canonical_value=thickness, canonical_unit="m"),
            CalculationInputParam(name="area", value=area, unit="m²", canonical_value=area, canonical_unit="m²"),
        ]
        out_params = [
            CalculationOutputParam(
                name="thermal_resistance",
                value=r_th,
                unit="K/W",
                display_value=r_th,
                display_unit="K/W",
                uncertainty_estimate=abs(r_th * rel_unc) if (g5_check.passed and rel_unc is not None) else None,
            )
        ]
        status = CalculationStatus.CALCULATED if (g5_check.passed and g6_pass) else CalculationStatus.CALCULATED_WITH_ASSUMPTIONS
        return CalculationResult(
            calculation_id=CalculationType.THERMAL_RESISTANCE,
            status=status,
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
        if not g1_pass or prop is None:
            return CalculationResult(
                calculation_id=CalculationType.SAFETY_FACTOR,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        applied_stress = inputs.get("applied_stress", 0.0)
        g3_pass = applied_stress > 0 and not math.isnan(applied_stress) and not math.isinf(applied_stress)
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
        gates.append(CalculationGateCheck(gate_id="G4", gate_name="Assumptions Gate", passed=True))

        g5_check, rel_unc = cls._evaluate_uncertainty(prop, warnings)
        gates.append(g5_check)

        sf = prop.value_si / applied_stress
        if sf < 1.0:
            warnings.append(f"SAFETY VIOLATION: Factor of Safety ({sf:.2f}) < 1.0. Yield threshold exceeded!")
        elif sf < 1.5:
            warnings.append(f"ADVISORY WARNING: Factor of Safety ({sf:.2f}) is below standard aerospace design margin (1.5).")

        g6_pass = sf > 0 and not math.isnan(sf)
        gates.append(CalculationGateCheck(gate_id="G6", gate_name="Validation Gate", passed=g6_pass))

        in_params = [
            CalculationInputParam(name="applied_stress", value=applied_stress, unit="Pa", canonical_value=applied_stress, canonical_unit="Pa"),
            CalculationInputParam(name="yield_strength", value=prop.value_si, unit="Pa", canonical_value=prop.value_si, canonical_unit="Pa"),
        ]
        out_params = [
            CalculationOutputParam(
                name="safety_factor",
                value=sf,
                unit="dimensionless",
                display_value=sf,
                display_unit="",
                uncertainty_estimate=abs(sf * rel_unc) if (g5_check.passed and rel_unc is not None) else None,
            )
        ]
        status = CalculationStatus.CALCULATED if (g5_check.passed and g6_pass) else CalculationStatus.CALCULATED_WITH_ASSUMPTIONS
        return CalculationResult(
            calculation_id=CalculationType.SAFETY_FACTOR,
            status=status,
            material_id_used=material.material_id,
            property_ids_used=[MaterialPropertyType.YIELD_STRENGTH.value],
            gate_checks=gates,
            inputs=in_params,
            outputs=out_params,
            assumptions=assumptions,
            warnings=warnings,
            disclaimer=cls.MANDATORY_DISCLAIMER,
        )

    # --------------------------------------------------------------------------
    # 11. Thin-Wall Cylindrical Pressure Vessel Stress (REQ-ENG-001)
    # --------------------------------------------------------------------------
    @classmethod
    def _eval_thin_wall_vessel_stress(
        cls,
        material: MaterialRecord,
        inputs: dict[str, float],
        gates: list[CalculationGateCheck],
        assumptions: list[str],
        warnings: list[str],
    ) -> CalculationResult:
        """
        Evaluates thin-wall cylinder hoop and axial stresses with G1-G6 verification gates (REQ-ENG-001).
        Enforces thin-wall validity gate (t / R <= 0.1), computes hoop stress sigma_h = P*R/t,
        axial stress sigma_a = P*R/(2t), von Mises equivalent stress sigma_vm = (sqrt(3)/2)*sigma_h,
        and evaluates safety margin against certified material yield strength.
        """
        yield_prop = cls._get_property(material, MaterialPropertyType.YIELD_STRENGTH)
        g1_property_pass = yield_prop is not None and yield_prop.value_si > 0
        gates.append(
            CalculationGateCheck(
                gate_id="G1_PROP",
                gate_name="Property Gate (Yield Strength)",
                passed=g1_property_pass,
                rejection_reason=None if g1_property_pass else "Material yield strength is required to evaluate pressure vessel safety margin.",
            )
        )
        if not g1_property_pass or yield_prop is None:
            return CalculationResult(
                calculation_id=CalculationType.THIN_WALL_PRESSURE_VESSEL_STRESS,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        pressure = inputs.get("internal_pressure", inputs.get("pressure_pa", inputs.get("pressure", 0.0)))
        radius = inputs.get("radius", inputs.get("radius_m", 0.0))
        thickness = inputs.get("wall_thickness", inputs.get("thickness", inputs.get("thickness_m", 0.0)))

        g3_pass = (
            pressure >= 0.0
            and radius > 0.0
            and thickness > 0.0
            and not math.isnan(pressure)
            and not math.isnan(radius)
            and not math.isnan(thickness)
            and not math.isinf(pressure)
            and not math.isinf(radius)
            and not math.isinf(thickness)
        )
        gates.append(
            CalculationGateCheck(
                gate_id="G3",
                gate_name="Input Gate (Pressure, Radius, Thickness)",
                passed=g3_pass,
                rejection_reason=None if g3_pass else "Inputs must be finite: internal_pressure >= 0 Pa, radius > 0 m, wall_thickness > 0 m.",
            )
        )
        if not g3_pass:
            return CalculationResult(
                calculation_id=CalculationType.THIN_WALL_PRESSURE_VESSEL_STRESS,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        # Gate G1: Model Validity Gate: t / R <= 0.1
        t_over_r = thickness / radius
        thin_wall_valid = t_over_r <= 0.10001
        gates.append(
            CalculationGateCheck(
                gate_id="G1",
                gate_name="Model Validity Gate (Thin-Wall t/R <= 0.1)",
                passed=thin_wall_valid,
                rejection_reason=None if thin_wall_valid else (
                    f"Wall thickness to radius ratio (t/R = {t_over_r:.4f}) exceeds 0.1. "
                    "Thin-wall assumption is invalid; thick-wall Lamé equations are required."
                ),
            )
        )
        if not thin_wall_valid:
            warnings.append(f"Model validity violated: t/R = {t_over_r:.4f} > 0.1 (thick wall regime).")
            return CalculationResult(
                calculation_id=CalculationType.THIN_WALL_PRESSURE_VESSEL_STRESS,
                status=CalculationStatus.BLOCKED,
                material_id_used=material.material_id,
                gate_checks=gates,
                warnings=warnings,
                disclaimer=cls.MANDATORY_DISCLAIMER,
            )

        assumptions.append("Thin-wall cylindrical pressure vessel assumption: uniform radial stress distribution (t/R <= 0.1).")
        assumptions.append("Hoop stress sigma_h = P*R/t; Longitudinal axial stress sigma_a = P*R/(2t).")
        assumptions.append("Von Mises equivalent stress sigma_vm = sqrt(sigma_h^2 - sigma_h*sigma_a + sigma_a^2) = (sqrt(3)/2)*sigma_h.")
        gates.append(CalculationGateCheck(gate_id="G4", gate_name="Assumptions Gate", passed=True))

        g5_check, rel_unc = cls._evaluate_uncertainty(yield_prop, warnings)
        gates.append(g5_check)

        hoop_stress = (pressure * radius) / thickness
        axial_stress = (pressure * radius) / (2.0 * thickness)
        von_mises_stress = (math.sqrt(3.0) / 2.0) * hoop_stress
        safety_factor = yield_prop.value_si / max(von_mises_stress, 1e-9)

        if von_mises_stress > yield_prop.value_si:
            warnings.append(
                f"SAFETY VIOLATION: Equivalent von Mises stress ({von_mises_stress/1e6:.1f} MPa) "
                f"exceeds yield strength ({yield_prop.value_si/1e6:.1f} MPa). Plastic deformation will occur!"
            )
        elif safety_factor < 1.5:
            warnings.append(f"ADVISORY WARNING: Pressure vessel safety factor ({safety_factor:.2f}) < 1.5 aerospace margin.")

        g6_pass = not math.isnan(hoop_stress) and not math.isinf(hoop_stress)
        gates.append(CalculationGateCheck(gate_id="G6", gate_name="Validation Gate", passed=g6_pass))

        in_params = [
            CalculationInputParam(name="internal_pressure", value=pressure, unit="Pa", canonical_value=pressure, canonical_unit="Pa"),
            CalculationInputParam(name="radius", value=radius, unit="m", canonical_value=radius, canonical_unit="m"),
            CalculationInputParam(name="wall_thickness", value=thickness, unit="m", canonical_value=thickness, canonical_unit="m"),
        ]
        out_params = [
            CalculationOutputParam(
                name="hoop_stress",
                value=hoop_stress,
                unit="Pa",
                display_value=hoop_stress / 1e6,
                display_unit="MPa",
                uncertainty_estimate=abs(hoop_stress * rel_unc) if (g5_check.passed and rel_unc is not None) else None,
            ),
            CalculationOutputParam(
                name="axial_stress",
                value=axial_stress,
                unit="Pa",
                display_value=axial_stress / 1e6,
                display_unit="MPa",
                uncertainty_estimate=abs(axial_stress * rel_unc) if (g5_check.passed and rel_unc is not None) else None,
            ),
            CalculationOutputParam(
                name="von_mises_stress",
                value=von_mises_stress,
                unit="Pa",
                display_value=von_mises_stress / 1e6,
                display_unit="MPa",
                uncertainty_estimate=abs(von_mises_stress * rel_unc) if (g5_check.passed and rel_unc is not None) else None,
            ),
            CalculationOutputParam(
                name="safety_factor",
                value=safety_factor,
                unit="dimensionless",
                display_value=safety_factor,
                display_unit="",
                uncertainty_estimate=abs(safety_factor * rel_unc) if (g5_check.passed and rel_unc is not None) else None,
            ),
        ]

        status = CalculationStatus.CALCULATED if (g5_check.passed and g6_pass) else CalculationStatus.CALCULATED_WITH_ASSUMPTIONS
        return CalculationResult(
            calculation_id=CalculationType.THIN_WALL_PRESSURE_VESSEL_STRESS,
            status=status,
            material_id_used=material.material_id,
            property_ids_used=[MaterialPropertyType.YIELD_STRENGTH.value],
            gate_checks=gates,
            inputs=in_params,
            outputs=out_params,
            assumptions=assumptions,
            warnings=warnings,
            disclaimer=cls.MANDATORY_DISCLAIMER,
        )
