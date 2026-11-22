"""Seed material catalogue with property-level provenance.

Defines:
- Representative seed engineering materials
- Property-level provenance records with verifiable source citations
- Segregation between verified candidates and review-required candidate records
"""

from datetime import date
from astra_test.contracts.material import (
    EvidenceDomain,
    MaterialFamily,
    MaterialPropertyRecord,
    MaterialPropertyType,
    MaterialRecord,
    ProvenanceQuality,
    StatisticType,
)


def get_seed_materials() -> dict[str, MaterialRecord]:
    """
    Returns the offline seed catalogue of representative engineering materials.
    Every property retains source, condition, temperature and evidence status.
    """
    materials: dict[str, MaterialRecord] = {}

    # ==========================================================================
    # 1. Aluminium Alloy 6061-T6 (UNS A96061)
    # ==========================================================================
    al_props: dict[str, MaterialPropertyRecord] = {
        MaterialPropertyType.DENSITY.value: MaterialPropertyRecord(
            property_id=MaterialPropertyType.DENSITY,
            value_si=2700.0,
            unit_si="kg/m³",
            original_value=2.70,
            original_unit="g/cm³",
            statistic_type=StatisticType.TYPICAL,
            condition="T6 temper; AMS 4025/4027 sheet",
            temperature_k=293.15,
            validity_range_temp_k=(200.0, 450.0),
            source_publisher="MatWeb / Aluminum Association",
            source_title="Aluminum 6061-T6; 6061-T651",
            source_locator="Table 1, Physical Properties",
            source_url="https://asm.matweb.com/search/SpecificMaterial.asp?bassnum=MA6061T6",
            retrieval_date=date(2026, 11, 19),
            quality_status=ProvenanceQuality.VERIFIED,
            uncertainty="TYPICAL_NOT_FOR_DESIGN",
        ),
        MaterialPropertyType.ELASTIC_MODULUS.value: MaterialPropertyRecord(
            property_id=MaterialPropertyType.ELASTIC_MODULUS,
            value_si=68.9e9,
            unit_si="Pa",
            original_value=68.9,
            original_unit="GPa",
            statistic_type=StatisticType.TYPICAL,
            condition="T6 temper; longitudinal",
            temperature_k=293.15,
            validity_range_temp_k=(200.0, 400.0),
            source_publisher="MatWeb / Aluminum Association",
            source_title="Aluminum 6061-T6; 6061-T651",
            source_locator="Mechanical Properties",
            source_url="https://asm.matweb.com/search/SpecificMaterial.asp?bassnum=MA6061T6",
            retrieval_date=date(2026, 11, 19),
            quality_status=ProvenanceQuality.VERIFIED,
            uncertainty="TYPICAL",
        ),
        MaterialPropertyType.YIELD_STRENGTH.value: MaterialPropertyRecord(
            property_id=MaterialPropertyType.YIELD_STRENGTH,
            value_si=276e6,
            unit_si="Pa",
            original_value=276.0,
            original_unit="MPa",
            statistic_type=StatisticType.TYPICAL,
            condition="T6 temper; sheet",
            temperature_k=293.15,
            validity_range_temp_k=(200.0, 350.0),
            source_publisher="MatWeb / Aluminum Association",
            source_title="Aluminum 6061-T6; 6061-T651",
            source_locator="Mechanical Properties",
            source_url="https://asm.matweb.com/search/SpecificMaterial.asp?bassnum=MA6061T6",
            retrieval_date=date(2026, 11, 19),
            quality_status=ProvenanceQuality.VERIFIED,
            uncertainty="TYPICAL_NOT_FOR_DESIGN",
        ),
        MaterialPropertyType.ULTIMATE_STRENGTH.value: MaterialPropertyRecord(
            property_id=MaterialPropertyType.ULTIMATE_STRENGTH,
            value_si=310e6,
            unit_si="Pa",
            original_value=310.0,
            original_unit="MPa",
            statistic_type=StatisticType.TYPICAL,
            condition="T6 temper",
            temperature_k=293.15,
            validity_range_temp_k=(200.0, 350.0),
            source_publisher="MatWeb / Aluminum Association",
            source_title="Aluminum 6061-T6; 6061-T651",
            source_locator="Mechanical Properties",
            source_url="https://asm.matweb.com/search/SpecificMaterial.asp?bassnum=MA6061T6",
            retrieval_date=date(2026, 11, 19),
            quality_status=ProvenanceQuality.VERIFIED,
            uncertainty="TYPICAL",
        ),
        MaterialPropertyType.CTE.value: MaterialPropertyRecord(
            property_id=MaterialPropertyType.CTE,
            value_si=23.6e-6,
            unit_si="1/K",
            original_value=23.6,
            original_unit="µm/m·°C",
            statistic_type=StatisticType.TYPICAL,
            condition="T6 temper; 68-212°F (20-100°C)",
            temperature_k=293.15,
            validity_range_temp_k=(293.15, 373.15),
            source_publisher="MatWeb / Aluminum Association",
            source_title="Aluminum 6061-T6; 6061-T651",
            source_locator="Thermal Properties",
            source_url="https://asm.matweb.com/search/SpecificMaterial.asp?bassnum=MA6061T6",
            retrieval_date=date(2026, 11, 19),
            quality_status=ProvenanceQuality.VERIFIED,
            uncertainty="TYPICAL",
        ),
        MaterialPropertyType.THERMAL_CONDUCTIVITY.value: MaterialPropertyRecord(
            property_id=MaterialPropertyType.THERMAL_CONDUCTIVITY,
            value_si=167.0,
            unit_si="W/(m·K)",
            original_value=167.0,
            original_unit="W/m·K",
            statistic_type=StatisticType.TYPICAL,
            condition="T6 temper; at 77°F (25°C)",
            temperature_k=298.15,
            validity_range_temp_k=(250.0, 400.0),
            source_publisher="MatWeb / Aluminum Association",
            source_title="Aluminum 6061-T6; 6061-T651",
            source_locator="Thermal Properties",
            source_url="https://asm.matweb.com/search/SpecificMaterial.asp?bassnum=MA6061T6",
            retrieval_date=date(2026, 11, 19),
            quality_status=ProvenanceQuality.VERIFIED,
            uncertainty="TYPICAL",
        ),
        MaterialPropertyType.SPECIFIC_HEAT.value: MaterialPropertyRecord(
            property_id=MaterialPropertyType.SPECIFIC_HEAT,
            value_si=896.0,
            unit_si="J/(kg·K)",
            original_value=0.896,
            original_unit="J/g·°C",
            statistic_type=StatisticType.TYPICAL,
            condition="T6 temper",
            temperature_k=293.15,
            validity_range_temp_k=(250.0, 450.0),
            source_publisher="MatWeb / Aluminum Association",
            source_title="Aluminum 6061-T6; 6061-T651",
            source_locator="Thermal Properties",
            source_url="https://asm.matweb.com/search/SpecificMaterial.asp?bassnum=MA6061T6",
            retrieval_date=date(2026, 11, 19),
            quality_status=ProvenanceQuality.VERIFIED,
            uncertainty="TYPICAL",
        ),
    }

    materials["MAT-AL-6061-T6"] = MaterialRecord(
        material_id="MAT-AL-6061-T6",
        designation="Aluminium alloy 6061-T6",
        uns_number="A96061",
        family=MaterialFamily.ALUMINIUM_ALLOY,
        condition="T6 temper",
        evidence_domain=EvidenceDomain.GENERIC_REFERENCE_CANDIDATE,
        properties=al_props,
        notes="Representative candidate record from MatWeb/ASM; not certified design allowables.",
    )

    # ==========================================================================
    # 2. Stainless Steel 304 / 1.4301 (UNS S30400)
    # ==========================================================================
    ss_props: dict[str, MaterialPropertyRecord] = {
        MaterialPropertyType.DENSITY.value: MaterialPropertyRecord(
            property_id=MaterialPropertyType.DENSITY,
            value_si=8000.0,
            unit_si="kg/m³",
            original_value=8000.0,
            original_unit="kg/m³",
            statistic_type=StatisticType.TYPICAL,
            condition="Solution annealed; EN 10088-2 / ASTM A240",
            temperature_k=293.15,
            validity_range_temp_k=(70.0, 800.0),
            source_publisher="thyssenkrupp Materials (UK)",
            source_title="Stainless Steel 304 – 1.4301 Data Sheet",
            source_locator="Physical Properties Table",
            source_url="https://www.thyssenkrupp-materials.co.uk/stainless-steel-304-14301.html",
            retrieval_date=date(2026, 11, 19),
            quality_status=ProvenanceQuality.VERIFIED,
            uncertainty="NOMINAL",
        ),
        MaterialPropertyType.ELASTIC_MODULUS.value: MaterialPropertyRecord(
            property_id=MaterialPropertyType.ELASTIC_MODULUS,
            value_si=193e9,
            unit_si="Pa",
            original_value=193.0,
            original_unit="GPa",
            statistic_type=StatisticType.TYPICAL,
            condition="Annealed",
            temperature_k=293.15,
            validity_range_temp_k=(200.0, 500.0),
            source_publisher="thyssenkrupp Materials (UK)",
            source_title="Stainless Steel 304 – 1.4301 Data Sheet",
            source_locator="Mechanical Properties Table",
            source_url="https://www.thyssenkrupp-materials.co.uk/stainless-steel-304-14301.html",
            retrieval_date=date(2026, 11, 19),
            quality_status=ProvenanceQuality.VERIFIED,
            uncertainty="TYPICAL",
        ),
        MaterialPropertyType.YIELD_STRENGTH.value: MaterialPropertyRecord(
            property_id=MaterialPropertyType.YIELD_STRENGTH,
            value_si=210e6,
            unit_si="Pa",
            original_value=210.0,
            original_unit="MPa",
            statistic_type=StatisticType.MINIMUM,
            condition="Proof stress Rp0.2 min",
            temperature_k=293.15,
            validity_range_temp_k=(200.0, 500.0),
            source_publisher="thyssenkrupp Materials (UK)",
            source_title="Stainless Steel 304 – 1.4301 Data Sheet",
            source_locator="Mechanical Properties Table",
            source_url="https://www.thyssenkrupp-materials.co.uk/stainless-steel-304-14301.html",
            retrieval_date=date(2026, 11, 19),
            quality_status=ProvenanceQuality.VERIFIED,
            uncertainty="SPECIFIED_MINIMUM",
        ),
        MaterialPropertyType.CTE.value: MaterialPropertyRecord(
            property_id=MaterialPropertyType.CTE,
            value_si=17.2e-6,
            unit_si="1/K",
            original_value=17.2e-6,
            original_unit="1/K",
            statistic_type=StatisticType.TYPICAL,
            condition="20-100°C",
            temperature_k=293.15,
            validity_range_temp_k=(293.15, 373.15),
            source_publisher="thyssenkrupp Materials (UK)",
            source_title="Stainless Steel 304 – 1.4301 Data Sheet",
            source_locator="Physical Properties Table",
            source_url="https://www.thyssenkrupp-materials.co.uk/stainless-steel-304-14301.html",
            retrieval_date=date(2026, 11, 19),
            quality_status=ProvenanceQuality.VERIFIED,
            uncertainty="TYPICAL",
        ),
        MaterialPropertyType.THERMAL_CONDUCTIVITY.value: MaterialPropertyRecord(
            property_id=MaterialPropertyType.THERMAL_CONDUCTIVITY,
            value_si=16.2,
            unit_si="W/(m·K)",
            original_value=16.2,
            original_unit="W/(m·K)",
            statistic_type=StatisticType.TYPICAL,
            condition="At 20°C",
            temperature_k=293.15,
            validity_range_temp_k=(200.0, 500.0),
            source_publisher="thyssenkrupp Materials (UK)",
            source_title="Stainless Steel 304 – 1.4301 Data Sheet",
            source_locator="Physical Properties Table",
            source_url="https://www.thyssenkrupp-materials.co.uk/stainless-steel-304-14301.html",
            retrieval_date=date(2026, 11, 19),
            quality_status=ProvenanceQuality.VERIFIED,
            uncertainty="TYPICAL",
        ),
    }

    materials["MAT-SS-304"] = MaterialRecord(
        material_id="MAT-SS-304",
        designation="Stainless steel 304 / 1.4301",
        uns_number="S30400",
        family=MaterialFamily.STAINLESS_STEEL,
        condition="Solution Annealed",
        evidence_domain=EvidenceDomain.GENERIC_REFERENCE_CANDIDATE,
        properties=ss_props,
        notes="Specific heat Cp not published in thyssenkrupp sheet; retained as missing. 304 and 304L are distinct.",
    )

    # ==========================================================================
    # 3. Copper C11000 ETP (UNS C11000)
    # ==========================================================================
    cu_props: dict[str, MaterialPropertyRecord] = {
        MaterialPropertyType.DENSITY.value: MaterialPropertyRecord(
            property_id=MaterialPropertyType.DENSITY,
            value_si=8910.0,
            unit_si="kg/m³",
            original_value=0.323,
            original_unit="lb/in³",
            statistic_type=StatisticType.TYPICAL,
            condition="Specific Gravity 8.91 at 68°F (20°C)",
            temperature_k=293.15,
            validity_range_temp_k=(70.0, 500.0),
            source_publisher="Copper Development Association (CDA)",
            source_title="C11000 Electrolytic Tough Pitch Copper",
            source_locator="Physical Properties",
            source_url="https://alloys.copper.org/alloy/C11000",
            retrieval_date=date(2026, 11, 19),
            quality_status=ProvenanceQuality.VERIFIED,
            uncertainty="TYPICAL",
        ),
        MaterialPropertyType.THERMAL_CONDUCTIVITY.value: MaterialPropertyRecord(
            property_id=MaterialPropertyType.THERMAL_CONDUCTIVITY,
            value_si=391.0,
            unit_si="W/(m·K)",
            original_value=226.0,
            original_unit="Btu/(h·ft·°F)",
            statistic_type=StatisticType.TYPICAL,
            condition="At 68°F (20°C)",
            temperature_k=293.15,
            validity_range_temp_k=(100.0, 450.0),
            source_publisher="Copper Development Association (CDA)",
            source_title="C11000 Electrolytic Tough Pitch Copper",
            source_locator="Thermal Properties",
            source_url="https://alloys.copper.org/alloy/C11000",
            retrieval_date=date(2026, 11, 19),
            quality_status=ProvenanceQuality.VERIFIED,
            uncertainty="TYPICAL",
        ),
        MaterialPropertyType.SPECIFIC_HEAT.value: MaterialPropertyRecord(
            property_id=MaterialPropertyType.SPECIFIC_HEAT,
            value_si=385.0,
            unit_si="J/(kg·K)",
            original_value=0.092,
            original_unit="Btu/(lb·°F)",
            statistic_type=StatisticType.TYPICAL,
            condition="At 68°F (20°C)",
            temperature_k=293.15,
            validity_range_temp_k=(100.0, 450.0),
            source_publisher="Copper Development Association (CDA)",
            source_title="C11000 Electrolytic Tough Pitch Copper",
            source_locator="Thermal Properties",
            source_url="https://alloys.copper.org/alloy/C11000",
            retrieval_date=date(2026, 11, 19),
            quality_status=ProvenanceQuality.VERIFIED,
            uncertainty="TYPICAL",
        ),
        MaterialPropertyType.ELASTIC_MODULUS.value: MaterialPropertyRecord(
            property_id=MaterialPropertyType.ELASTIC_MODULUS,
            value_si=117e9,
            unit_si="Pa",
            original_value=17000.0,
            original_unit="ksi",
            statistic_type=StatisticType.TYPICAL,
            condition="Tensile modulus",
            temperature_k=293.15,
            validity_range_temp_k=(200.0, 400.0),
            source_publisher="Copper Development Association (CDA)",
            source_title="C11000 Electrolytic Tough Pitch Copper",
            source_locator="Mechanical Properties",
            source_url="https://alloys.copper.org/alloy/C11000",
            retrieval_date=date(2026, 11, 19),
            quality_status=ProvenanceQuality.VERIFIED,
            uncertainty="TYPICAL",
        ),
        MaterialPropertyType.CTE.value: MaterialPropertyRecord(
            property_id=MaterialPropertyType.CTE,
            value_si=17.0e-6,
            unit_si="1/K",
            original_value=9.4e-6,
            original_unit="1/°F",
            statistic_type=StatisticType.TYPICAL,
            condition="68-212°F (20-100°C)",
            temperature_k=293.15,
            validity_range_temp_k=(293.15, 373.15),
            source_publisher="Copper Development Association (CDA)",
            source_title="C11000 Electrolytic Tough Pitch Copper",
            source_locator="Thermal Properties",
            source_url="https://alloys.copper.org/alloy/C11000",
            retrieval_date=date(2026, 11, 19),
            quality_status=ProvenanceQuality.VERIFIED,
            uncertainty="TYPICAL",
        ),
    }

    materials["MAT-CU-C11000"] = MaterialRecord(
        material_id="MAT-CU-C11000",
        designation="Copper C11000 ETP",
        uns_number="C11000",
        family=MaterialFamily.COPPER_ALLOY,
        condition="Wrought, Annealed",
        evidence_domain=EvidenceDomain.GENERIC_REFERENCE_CANDIDATE,
        properties=cu_props,
        notes="Wrought baseline. Do not infer additive-manufactured (AM) copper properties from wrought data.",
    )

    # ==========================================================================
    # 4. Carbon Steel AISI 1020 (UNS G10200) — Low-Confidence / Review-Required
    # ==========================================================================
    cs_props: dict[str, MaterialPropertyRecord] = {
        MaterialPropertyType.DENSITY.value: MaterialPropertyRecord(
            property_id=MaterialPropertyType.DENSITY,
            value_si=7870.0,
            unit_si="kg/m³",
            original_value=7.87,
            original_unit="g/cm³",
            statistic_type=StatisticType.TYPICAL,
            condition="Annealed / Hot-rolled",
            temperature_k=293.15,
            validity_range_temp_k=(250.0, 500.0),
            source_publisher="eFunda (Secondary Source)",
            source_title="Properties of Carbon Steel AISI 1020",
            source_locator="General Properties Table",
            source_url="https://www.efunda.com/materials/alloys/carbon_steels/show_carbon.cfm?ID=AISI_1020",
            retrieval_date=date(2026, 11, 19),
            quality_status=ProvenanceQuality.SECONDARY,
            uncertainty="SECONDARY_REVIEW_REQUIRED",
        ),
        MaterialPropertyType.YIELD_STRENGTH.value: MaterialPropertyRecord(
            property_id=MaterialPropertyType.YIELD_STRENGTH,
            value_si=205e6,
            unit_si="Pa",
            original_value=205.0,
            original_unit="MPa",
            statistic_type=StatisticType.TYPICAL,
            condition="Annealed condition",
            temperature_k=293.15,
            validity_range_temp_k=(250.0, 450.0),
            source_publisher="eFunda (Secondary Source)",
            source_title="Properties of Carbon Steel AISI 1020",
            source_locator="Mechanical Properties Table",
            source_url="https://www.efunda.com/materials/alloys/carbon_steels/show_carbon.cfm?ID=AISI_1020",
            retrieval_date=date(2026, 11, 19),
            quality_status=ProvenanceQuality.SECONDARY,
            uncertainty="LOW_CONFIDENCE",
        ),
    }

    materials["MAT-CS-1020"] = MaterialRecord(
        material_id="MAT-CS-1020",
        designation="Carbon steel AISI 1020",
        uns_number="G10200",
        family=MaterialFamily.CARBON_STEEL,
        condition="Annealed",
        evidence_domain=EvidenceDomain.GENERIC_REFERENCE_CANDIDATE,
        properties=cs_props,
        notes="LOW-CONFIDENCE / REVIEW-REQUIRED: Seeded from secondary source. Blocked from critical design use.",
    )

    # ==========================================================================
    # 5. Astrobase Public Statements (Grade Unknown)
    # ==========================================================================
    materials["ASTRO-CHAMBER-COPPER"] = MaterialRecord(
        material_id="ASTRO-CHAMBER-COPPER",
        designation="Astrobase Regenerative Chamber Liner (Grade Unknown)",
        family=MaterialFamily.COPPER_ALLOY,
        condition="Printed Copper Lattice",
        evidence_domain=EvidenceDomain.ASTROBASE_PUBLIC_EVIDENCE,
        properties={},  # Strictly empty: exact alloy, AM feedstock, and properties are unconfirmed
        notes="Public career posting mentions regenerative-cooled copper liner and printed copper lattice. Exact alloy unknown.",
    )

    materials["ASTRO-VEHICLE-STAINLESS"] = MaterialRecord(
        material_id="ASTRO-VEHICLE-STAINLESS",
        designation="Astrobase Vehicle Structure (Grade Unknown)",
        family=MaterialFamily.STAINLESS_STEEL,
        condition="Welded / Formed",
        evidence_domain=EvidenceDomain.ASTROBASE_PUBLIC_EVIDENCE,
        properties={},  # Strictly empty: exact grade (304, 316, etc.) unconfirmed
        notes="Public company statements describe vehicle structure as stainless steel. Exact grade and temper unknown.",
    )

    return materials


def get_material_record(material_id: str) -> MaterialRecord | None:
    """Retrieves a material record by exact ID or fuzzy key (e.g. 'AL-6061-T6')."""
    materials = get_seed_materials()
    if material_id in materials:
        return materials[material_id]
    for k, v in materials.items():
        if material_id.upper() in k.upper():
            return v
    return None
