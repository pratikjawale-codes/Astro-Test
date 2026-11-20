"""Project-owned UnitService isolating Pint dimensional unit conversions.

Defines:
- Abstraction layer over Pint unit registry
- Canonical SI conversions and dimensional validations
- Explicit temperature semantic distinctions (absolute vs interval)
- Explicit pressure reference validation
"""

import math
from typing import Any
import pint

from astra_test.contracts.unit import (
    CANONICAL_SI_UNITS,
    CanonicalQuantity,
    PressureReference,
    TemperatureSemantic,
    UnitConversionResult,
)


class DimensionalityError(ValueError):
    """Raised when unit conversion fails due to incompatible physical dimensions."""
    pass


class InvalidUnitError(ValueError):
    """Raised when an unrecognized or malformed unit string is encountered."""
    pass


class NonFiniteValueError(ValueError):
    """Raised when NaN or Infinity is passed into conversion."""
    pass


class SemanticUnitError(ValueError):
    """Raised when temperature semantics or pressure reference kinds are missing or ambiguous."""
    pass


class UnitService:
    """
    Project-owned unit conversion and dimensional validation service.
    Wraps Pint behind an abstraction boundary so domain code never depends directly on Pint API.
    """

    # Custom alias and symbol normalization map
    _SYMBOL_MAP = {
        "°C": "degC",
        "°F": "degF",
        "Δ°C": "delta_degC",
        "delta_C": "delta_degC",
        "ΔK": "delta_degC",  # 1 delta K == 1 delta degC in Pint
        "delta_K": "delta_degC",
        "L/min": "liter / minute",
        "l/min": "liter / minute",
        "m/s²": "meter / second**2",
        "m/s^2": "meter / second**2",
        "m²": "meter**2",
        "m^2": "meter**2",
        "m³": "meter**3",
        "m^3": "meter**3",
        "µε": "1e-6",
        "microstrain": "1e-6",
        "ppm": "1e-6",
        "percent": "0.01",
        "%": "0.01",
    }

    def __init__(self) -> None:
        self._ureg = pint.UnitRegistry()
        # Ensure standard definitions
        if hasattr(self._ureg, "formatter"):
            self._ureg.formatter.default_format = "~"
        else:
            self._ureg.default_format = "~"

    def normalize_unit_str(self, unit_str: str, quantity: CanonicalQuantity | None = None) -> str:
        """Translates engineering and unicode symbols to Pint-compatible expressions."""
        clean = unit_str.strip()
        # Handle special case of 'g' for acceleration vs gram for mass
        if clean == "g" and quantity == CanonicalQuantity.ACCELERATION:
            return "standard_gravity"
        return self._SYMBOL_MAP.get(clean, clean)

    def parse_unit(self, unit_str: str, quantity: CanonicalQuantity | None = None) -> Any:
        """Parses and validates a unit string, returning Pint Unit object."""
        norm = self.normalize_unit_str(unit_str, quantity=quantity)
        try:
            return self._ureg.Unit(norm)
        except (pint.errors.UndefinedUnitError, pint.errors.PintError, Exception) as exc:
            raise InvalidUnitError(f"Unknown or invalid unit expression: '{unit_str}' ({exc})") from exc

    def validate_dimension(self, unit_str: str, expected_quantity: CanonicalQuantity) -> bool:
        """Verifies that unit_str has dimensions matching expected_quantity."""
        canonical_str = CANONICAL_SI_UNITS[expected_quantity]
        u_canonical = self.parse_unit(canonical_str, quantity=expected_quantity)
        u_test = self.parse_unit(unit_str, quantity=expected_quantity)

        try:
            # Create dummy quantities and check dimensional compatibility
            q_can = self._ureg.Quantity(1.0, u_canonical)
            q_test = self._ureg.Quantity(1.0, u_test)
            q_test.to(q_can.units)
            return True
        except (pint.errors.DimensionalityError, Exception) as exc:
            raise DimensionalityError(
                f"Unit '{unit_str}' is dimensionally incompatible with quantity '{expected_quantity.value}' "
                f"(expected canonical SI: '{canonical_str}')"
            ) from exc

    def validate_pressure_reference(self, reference: Any) -> PressureReference:
        """Enforces explicit pressure reference kind."""
        if reference is None:
            raise SemanticUnitError(
                "Pressure measurements must explicitly specify PressureReference (ABSOLUTE, GAUGE, or DIFFERENTIAL)."
            )
        if isinstance(reference, str):
            try:
                return PressureReference(reference.upper())
            except ValueError:
                pass
        if isinstance(reference, PressureReference):
            return reference
        raise SemanticUnitError(f"Invalid pressure reference: {reference}. Must be ABSOLUTE, GAUGE, or DIFFERENTIAL.")

    def to_canonical(
        self,
        value: float,
        from_unit: str,
        quantity: CanonicalQuantity,
        pressure_reference: PressureReference | str | None = None,
        temperature_semantic: TemperatureSemantic | str = TemperatureSemantic.ABSOLUTE,
    ) -> UnitConversionResult:
        """
        Converts any valid input value and unit to canonical SI storage units.
        Enforces SI Brochure, temperature semantic distinctions, and pressure reference checks.
        """
        if not math.isfinite(value):
            raise NonFiniteValueError(f"Cannot convert non-finite value: {value}")

        pref = None
        if quantity == CanonicalQuantity.PRESSURE:
            pref = self.validate_pressure_reference(pressure_reference)

        t_sem = None
        if quantity in (CanonicalQuantity.TEMPERATURE, CanonicalQuantity.TEMPERATURE_DIFFERENCE):
            t_sem = (
                TemperatureSemantic(temperature_semantic)
                if isinstance(temperature_semantic, str)
                else temperature_semantic
            )

        # Handle temperature difference separately from absolute temperature
        if quantity == CanonicalQuantity.TEMPERATURE_DIFFERENCE or t_sem == TemperatureSemantic.INTERVAL:
            canonical_val = self.convert_delta_temperature(value, from_unit, target_unit="K")
            return UnitConversionResult(
                original_value=value,
                original_unit=from_unit,
                canonical_value=canonical_val,
                canonical_unit="K",
                quantity=CanonicalQuantity.TEMPERATURE_DIFFERENCE,
                pressure_reference=None,
                temperature_semantic=TemperatureSemantic.INTERVAL,
            )

        # Standard conversion to canonical unit
        canonical_unit_str = CANONICAL_SI_UNITS[quantity]
        norm_from = self.normalize_unit_str(from_unit, quantity=quantity)
        norm_target = self.normalize_unit_str(canonical_unit_str, quantity=quantity)

        try:
            q_input = self._ureg.Quantity(value, norm_from)
            q_canonical = q_input.to(norm_target)
            canonical_val = float(q_canonical.magnitude)
        except pint.errors.DimensionalityError as exc:
            raise DimensionalityError(
                f"Cannot convert '{from_unit}' to canonical SI unit '{canonical_unit_str}' for quantity '{quantity.value}': {exc}"
            ) from exc
        except Exception as exc:
            raise InvalidUnitError(f"Conversion failed for '{from_unit}': {exc}") from exc

        return UnitConversionResult(
            original_value=value,
            original_unit=from_unit,
            canonical_value=canonical_val,
            canonical_unit=canonical_unit_str,
            quantity=quantity,
            pressure_reference=pref,
            temperature_semantic=t_sem,
        )

    def from_canonical(
        self,
        canonical_value: float,
        target_display_unit: str,
        quantity: CanonicalQuantity,
        temperature_semantic: TemperatureSemantic | str = TemperatureSemantic.ABSOLUTE,
    ) -> float:
        """Converts from stored canonical SI value to a target display unit (presentation only)."""
        if not math.isfinite(canonical_value):
            raise NonFiniteValueError(f"Cannot convert non-finite canonical value: {canonical_value}")

        t_sem = (
            TemperatureSemantic(temperature_semantic)
            if isinstance(temperature_semantic, str)
            else temperature_semantic
        )

        if quantity == CanonicalQuantity.TEMPERATURE_DIFFERENCE or t_sem == TemperatureSemantic.INTERVAL:
            return self.convert_delta_temperature(canonical_value, from_unit="K", target_unit=target_display_unit)

        canonical_unit_str = CANONICAL_SI_UNITS[quantity]
        norm_canonical = self.normalize_unit_str(canonical_unit_str, quantity=quantity)
        norm_target = self.normalize_unit_str(target_display_unit, quantity=quantity)

        try:
            q_canonical = self._ureg.Quantity(canonical_value, norm_canonical)
            q_display = q_canonical.to(norm_target)
            return float(q_display.magnitude)
        except pint.errors.DimensionalityError as exc:
            raise DimensionalityError(
                f"Target display unit '{target_display_unit}' incompatible with canonical SI '{canonical_unit_str}': {exc}"
            ) from exc
        except Exception as exc:
            raise InvalidUnitError(f"Conversion to display unit failed for '{target_display_unit}': {exc}") from exc

    def convert_display(
        self,
        value: float,
        from_unit: str,
        to_unit: str,
        quantity: CanonicalQuantity | None = None,
    ) -> float:
        """Direct conversion between two compatible units."""
        if not math.isfinite(value):
            raise NonFiniteValueError(f"Cannot convert non-finite value: {value}")

        norm_from = self.normalize_unit_str(from_unit, quantity=quantity)
        norm_to = self.normalize_unit_str(to_unit, quantity=quantity)

        try:
            q = self._ureg.Quantity(value, norm_from)
            return float(q.to(norm_to).magnitude)
        except Exception as exc:
            raise DimensionalityError(f"Cannot convert '{from_unit}' to '{to_unit}': {exc}") from exc

    def convert_delta_temperature(self, delta_val: float, from_unit: str, target_unit: str = "K") -> float:
        """
        Converts temperature differences (intervals) without offset shifts.
        1 delta K == 1 delta °C == 1.8 delta °F.
        """
        if not math.isfinite(delta_val):
            raise NonFiniteValueError(f"Cannot convert non-finite delta value: {delta_val}")

        clean_from = from_unit.strip().replace("Δ", "").replace("delta_", "").replace("°", "")
        clean_target = target_unit.strip().replace("Δ", "").replace("delta_", "").replace("°", "")

        # Normalize to delta K / delta C
        if clean_from in ("C", "K", "c", "k", "degC", "kelvin"):
            delta_k = delta_val
        elif clean_from in ("F", "f", "degF", "R", "rankine"):
            delta_k = delta_val / 1.8
        else:
            raise InvalidUnitError(f"Unrecognized temperature unit for delta conversion: '{from_unit}'")

        # Convert from delta K to target unit
        if clean_target in ("C", "K", "c", "k", "degC", "kelvin"):
            return delta_k
        elif clean_target in ("F", "f", "degF", "R", "rankine"):
            return delta_k * 1.8
        else:
            raise InvalidUnitError(f"Unrecognized target temperature unit for delta conversion: '{target_unit}'")


# Global module singleton instance
unit_service = UnitService()
