"""Material property contracts, provenance schemas and evidence domains for ASTRO-TEST.

Defines:
- Material property records with full provenance
- Temperature-dependent curve fit records
- Material families and evidence domains
- Statistical qualifications and quality statuses
"""

from datetime import date
from enum import Enum
from pydantic import BaseModel, ConfigDict, Field


class EvidenceDomain(str, Enum):
    """Two separate evidence domains."""
    ASTROBASE_PUBLIC_EVIDENCE = "ASTROBASE_PUBLIC_EVIDENCE"
    GENERIC_REFERENCE_CANDIDATE = "GENERIC_REFERENCE_CANDIDATE"
    HYPOTHETICAL = "HYPOTHETICAL"


class MaterialFamily(str, Enum):
    """Generic material family categories."""
    ALUMINIUM_ALLOY = "ALUMINIUM_ALLOY"
    CARBON_STEEL = "CARBON_STEEL"
    ALLOY_STEEL = "ALLOY_STEEL"
    STAINLESS_STEEL = "STAINLESS_STEEL"
    COPPER_ALLOY = "COPPER_ALLOY"
    NICKEL_ALLOY = "NICKEL_ALLOY"
    TITANIUM_ALLOY = "TITANIUM_ALLOY"
    REFRACTORY_METAL = "REFRACTORY_METAL"
    PROPELLANT_FLUID = "PROPELLANT_FLUID"
    POLYMER = "POLYMER"
    CERAMIC = "CERAMIC"
    COMPOSITE = "COMPOSITE"


class StatisticType(str, Enum):
    """Statistical qualification. Never collapse to single scalar without qualifying."""
    MINIMUM = "MINIMUM"
    TYPICAL = "TYPICAL"
    NOMINAL = "NOMINAL"
    RANGE = "RANGE"
    MEASURED = "MEASURED"
    ESTIMATED = "ESTIMATED"
    FITTED_CURVE = "FITTED_CURVE"


class ProvenanceQuality(str, Enum):
    """Quality and confidence status for material properties."""
    VERIFIED = "VERIFIED"
    REVIEWED = "REVIEWED"
    SECONDARY = "SECONDARY"
    ESTIMATED = "ESTIMATED"
    INCOMPLETE = "INCOMPLETE"
    SUPERSEDED = "SUPERSEDED"


class MaterialPropertyType(str, Enum):
    """Stable property identifiers."""
    DENSITY = "density"
    ELASTIC_MODULUS = "elastic_modulus"
    YIELD_STRENGTH = "yield_strength"
    ULTIMATE_STRENGTH = "ultimate_strength"
    POISSON_RATIO = "poisson_ratio"
    CTE = "cte"  # Coefficient of Thermal Expansion
    THERMAL_CONDUCTIVITY = "thermal_conductivity"
    SPECIFIC_HEAT = "specific_heat"
    ELECTRICAL_CONDUCTIVITY = "electrical_conductivity"
    MELTING_POINT = "melting_point"
    BOILING_POINT = "boiling_point"
    THERMAL_DIFFUSIVITY = "thermal_diffusivity"
    EMISSIVITY = "emissivity"
    FRACTURE_TOUGHNESS = "fracture_toughness"


class MaterialPropertyRecord(BaseModel):
    """
    Property-level provenance record.
    Every numerical property preserves its exact source, test condition,
    temperature validity, original units, and confidence level.
    """
    model_config = ConfigDict(frozen=True)

    property_id: MaterialPropertyType = Field(..., description="Stable property identifier")
    value_si: float = Field(..., description="Canonical SI numerical value")
    unit_si: str = Field(..., description="Canonical SI unit string (e.g. 'kg/m³', 'Pa', 'W/(m·K)')")
    original_value: float = Field(..., description="Original reported numerical value from source")
    original_unit: str = Field(..., description="Original reported unit expression (e.g. 'lb/in³', 'ksi')")
    statistic_type: StatisticType = Field(..., description="Minimum, typical, nominal, range, etc.")

    # Metrology & Physical Conditions
    condition: str = Field(..., description="Grade, temper, heat treatment, product form, orientation, etc.")
    temperature_k: float = Field(default=293.15, description="Test/applicability temperature in Kelvin")
    validity_range_temp_k: tuple[float, float] | None = Field(
        default=None,
        description="Applicability temperature interval [T_min, T_max] in K"
    )

    # Source Provenance & Traceability
    source_publisher: str = Field(..., description="Publisher or standards organization (e.g. 'MatWeb', 'NIST', 'CDA')")
    source_title: str = Field(..., description="Document, datasheet, or publication title")
    source_locator: str = Field(..., description="Page, table, figure, or section locator")
    source_url: str | None = Field(default=None, description="Authoritative reference URL if public")
    retrieval_date: date | None = Field(default=None, description="Date record was accessed/verified")
    quality_status: ProvenanceQuality = Field(..., description="VERIFIED, REVIEWED, SECONDARY, etc.")
    uncertainty: str = Field(default="UNKNOWN", description="Reported uncertainty or UNKNOWN (not zero)")


class MaterialCurveRecord(BaseModel):
    """
    Temperature-dependent curve fits (e.g. NIST 316 cryogenic polynomials).
    Preserves coefficients, equations, and validity ranges without extrapolation.
    """
    model_config = ConfigDict(frozen=True)

    curve_id: str = Field(..., description="Unique curve fit identifier")
    property_id: MaterialPropertyType = Field(..., description="Target physical property")
    equation_type: str = Field(default="POLYNOMIAL", description="POLYNOMIAL, PIECEWISE_LOG, EXPONENTIAL")
    coefficients: list[float] = Field(..., description="Fitted curve coefficients [a0, a1, a2, ...]")
    temp_min_k: float = Field(..., description="Lower validity boundary in Kelvin (no extrapolation)")
    temp_max_k: float = Field(..., description="Upper validity boundary in Kelvin (no extrapolation)")
    fit_error_percent: float | None = Field(default=None, description="Stated fit error percentage")
    source_reference: str = Field(..., description="Source citation (e.g. 'NIST Cryogenic Materials Group')")


class MaterialRecord(BaseModel):
    """
    Complete material record with property-level provenance.
    Never merges unlike records or fabricates design allowables.
    """
    model_config = ConfigDict(frozen=True)

    material_id: str = Field(..., description="Unique material identifier, e.g. 'MAT-AL-6061-T6'")
    designation: str = Field(..., description="Official standard or commercial designation (e.g. 'Aluminium 6061-T6')")
    uns_number: str | None = Field(default=None, description="UNS designation (e.g. 'A96061')")
    family: MaterialFamily = Field(..., description="Generic material category")
    condition: str = Field(..., description="Standard condition/temper (e.g. 'T6 sheet', 'Annealed')")
    evidence_domain: EvidenceDomain = Field(..., description="ASTROBASE_PUBLIC_EVIDENCE or GENERIC_REFERENCE_CANDIDATE")
    properties: dict[str, MaterialPropertyRecord] = Field(
        default_factory=dict,
        description="Keyed by MaterialPropertyType.value"
    )
    curves: dict[str, MaterialCurveRecord] = Field(
        default_factory=dict,
        description="Keyed by MaterialPropertyType.value"
    )
    is_hypothetical: bool = Field(default=False, description="True if hypothetical candidate comparison")
    notes: str = Field(default="", description="Engineering caveats and usage boundaries")

    def get_property(self, prop_type: MaterialPropertyType) -> MaterialPropertyRecord | None:
        """Safe property getter."""
        return self.properties.get(prop_type.value)
