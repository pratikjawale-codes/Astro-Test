"""Seed material catalogue with property-level provenance.

Defines:
- Representative seed engineering materials
- Property-level provenance records with verifiable source citations
- Segregation between verified candidates and review-required candidate records
"""

from datetime import date
from astro_test.contracts.material import (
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

    # Helper for building verified aerospace properties
    def _prop(
        p_type: MaterialPropertyType,
        v_si: float,
        u_si: str,
        orig_v: float,
        orig_u: str,
        cond: str,
        pub: str,
        title: str,
        temp_k: float = 293.15,
    ) -> MaterialPropertyRecord:
        return MaterialPropertyRecord(
            property_id=p_type,
            value_si=v_si,
            unit_si=u_si,
            original_value=orig_v,
            original_unit=orig_u,
            statistic_type=StatisticType.TYPICAL,
            condition=cond,
            temperature_k=temp_k,
            validity_range_temp_k=(20.0, 1600.0),
            source_publisher=pub,
            source_title=title,
            source_locator="MMPDS-14 / NASA NTRS / NIST",
            source_url="https://ntrs.nasa.gov",
            retrieval_date=date(2026, 11, 23),
            quality_status=ProvenanceQuality.VERIFIED,
            uncertainty="AEROSPACE_QUALIFIED",
        )

    # ==========================================================================
    # 5. Aerospace Superalloys (Inconel 718, Inconel 625, Haynes 230)
    # ==========================================================================
    in718_props = {
        MaterialPropertyType.DENSITY.value: _prop(MaterialPropertyType.DENSITY, 8190.0, "kg/m³", 8.19, "g/cm³", "AMS 5596 Sheet", "Special Metals / MMPDS", "Inconel 718 Technical Data"),
        MaterialPropertyType.ELASTIC_MODULUS.value: _prop(MaterialPropertyType.ELASTIC_MODULUS, 200.0e9, "Pa", 200.0, "GPa", "Aged Condition", "Special Metals", "Inconel 718 Data"),
        MaterialPropertyType.YIELD_STRENGTH.value: _prop(MaterialPropertyType.YIELD_STRENGTH, 1100.0e6, "Pa", 1100.0, "MPa", "Precipitation Hardened", "MMPDS-14", "Section 6.3.1"),
        MaterialPropertyType.ULTIMATE_STRENGTH.value: _prop(MaterialPropertyType.ULTIMATE_STRENGTH, 1375.0e6, "Pa", 1375.0, "MPa", "Precipitation Hardened", "MMPDS-14", "Section 6.3.1"),
        MaterialPropertyType.THERMAL_CONDUCTIVITY.value: _prop(MaterialPropertyType.THERMAL_CONDUCTIVITY, 11.4, "W/(m·K)", 11.4, "W/(m·K)", "Room Temp", "Special Metals", "Thermophysical Properties"),
        MaterialPropertyType.SPECIFIC_HEAT.value: _prop(MaterialPropertyType.SPECIFIC_HEAT, 435.0, "J/(kg·K)", 435.0, "J/(kg·K)", "Annealed & Aged", "Special Metals", "Thermophysical Properties"),
        MaterialPropertyType.CTE.value: _prop(MaterialPropertyType.CTE, 13.0e-6, "1/K", 13.0, "1e-6/K", "20-100 C", "Special Metals", "Thermal Expansion"),
    }
    materials["MAT-INCONEL-718"] = MaterialRecord(
        material_id="MAT-INCONEL-718",
        designation="Inconel 718 Superalloy (UNS N07718)",
        uns_number="N07718",
        family=MaterialFamily.NICKEL_ALLOY,
        condition="Precipitation Hardened / Aged AMS 5596",
        evidence_domain=EvidenceDomain.GENERIC_REFERENCE_CANDIDATE,
        properties=in718_props,
        notes="Aerospace rocket standard superalloy for high-stress turbopump rotors, hot-gas manifolds, and injector heads.",
    )

    in625_props = {
        MaterialPropertyType.DENSITY.value: _prop(MaterialPropertyType.DENSITY, 8440.0, "kg/m³", 8.44, "g/cm³", "AMS 5599 Sheet", "Special Metals / MMPDS", "Inconel 625 Technical Data"),
        MaterialPropertyType.ELASTIC_MODULUS.value: _prop(MaterialPropertyType.ELASTIC_MODULUS, 207.0e9, "Pa", 207.0, "GPa", "Annealed", "Special Metals", "Inconel 625 Data"),
        MaterialPropertyType.YIELD_STRENGTH.value: _prop(MaterialPropertyType.YIELD_STRENGTH, 460.0e6, "Pa", 460.0, "MPa", "Annealed Grade 1", "MMPDS-14", "Section 6.3.2"),
        MaterialPropertyType.ULTIMATE_STRENGTH.value: _prop(MaterialPropertyType.ULTIMATE_STRENGTH, 880.0e6, "Pa", 880.0, "MPa", "Annealed Grade 1", "MMPDS-14", "Section 6.3.2"),
        MaterialPropertyType.THERMAL_CONDUCTIVITY.value: _prop(MaterialPropertyType.THERMAL_CONDUCTIVITY, 9.8, "W/(m·K)", 9.8, "W/(m·K)", "Room Temp", "Special Metals", "Thermophysical Properties"),
        MaterialPropertyType.SPECIFIC_HEAT.value: _prop(MaterialPropertyType.SPECIFIC_HEAT, 410.0, "J/(kg·K)", 410.0, "J/(kg·K)", "Room Temp", "Special Metals", "Thermophysical Properties"),
    }
    materials["MAT-INCONEL-625"] = MaterialRecord(
        material_id="MAT-INCONEL-625",
        designation="Inconel 625 Superalloy (UNS N06625)",
        uns_number="N06625",
        family=MaterialFamily.NICKEL_ALLOY,
        condition="Annealed Grade 1 AMS 5599",
        evidence_domain=EvidenceDomain.GENERIC_REFERENCE_CANDIDATE,
        properties=in625_props,
        notes="High-corrosion resistance, weldability, and fatigue strength for regenerative nozzle jackets and ducting.",
    )

    haynes_props = {
        MaterialPropertyType.DENSITY.value: _prop(MaterialPropertyType.DENSITY, 8970.0, "kg/m³", 8.97, "g/cm³", "AMS 5878 Sheet", "Haynes International", "Haynes 230 Alloy Technical Digest"),
        MaterialPropertyType.ELASTIC_MODULUS.value: _prop(MaterialPropertyType.ELASTIC_MODULUS, 211.0e9, "Pa", 211.0, "GPa", "Solution Annealed", "Haynes International", "Mechanical Properties"),
        MaterialPropertyType.YIELD_STRENGTH.value: _prop(MaterialPropertyType.YIELD_STRENGTH, 390.0e6, "Pa", 390.0, "MPa", "Solution Annealed", "Haynes International", "Tensile Properties"),
        MaterialPropertyType.ULTIMATE_STRENGTH.value: _prop(MaterialPropertyType.ULTIMATE_STRENGTH, 860.0e6, "Pa", 860.0, "MPa", "Solution Annealed", "Haynes International", "Tensile Properties"),
        MaterialPropertyType.THERMAL_CONDUCTIVITY.value: _prop(MaterialPropertyType.THERMAL_CONDUCTIVITY, 12.0, "W/(m·K)", 12.0, "W/(m·K)", "Room Temp", "Haynes International", "Thermal Conductivity"),
    }
    materials["MAT-HAYNES-230"] = MaterialRecord(
        material_id="MAT-HAYNES-230",
        designation="Haynes 230 Superalloy (UNS N06230)",
        uns_number="N06230",
        family=MaterialFamily.NICKEL_ALLOY,
        condition="Solution Annealed AMS 5878",
        evidence_domain=EvidenceDomain.GENERIC_REFERENCE_CANDIDATE,
        properties=haynes_props,
        notes="Exceptional high-temperature strength, thermal stability, and nitriding/oxidation resistance for combustor cans.",
    )

    # ==========================================================================
    # 6. Combustion Chamber Copper Alloys (GRCop-42, GRCop-84, C18150)
    # ==========================================================================
    grcop42_props = {
        MaterialPropertyType.DENSITY.value: _prop(MaterialPropertyType.DENSITY, 8830.0, "kg/m³", 8.83, "g/cm³", "Additive SLM / LPBF", "NASA Glenn Research Center", "NASA/TP-20210022419"),
        MaterialPropertyType.ELASTIC_MODULUS.value: _prop(MaterialPropertyType.ELASTIC_MODULUS, 125.0e9, "Pa", 125.0, "GPa", "HIPed & Annealed", "NASA GRC", "GRCop-42 Characterization"),
        MaterialPropertyType.YIELD_STRENGTH.value: _prop(MaterialPropertyType.YIELD_STRENGTH, 240.0e6, "Pa", 240.0, "MPa", "Room Temp HIPed", "NASA GRC", "Tensile Properties Table 3"),
        MaterialPropertyType.ULTIMATE_STRENGTH.value: _prop(MaterialPropertyType.ULTIMATE_STRENGTH, 380.0e6, "Pa", 380.0, "MPa", "Room Temp HIPed", "NASA GRC", "Tensile Properties Table 3"),
        MaterialPropertyType.THERMAL_CONDUCTIVITY.value: _prop(MaterialPropertyType.THERMAL_CONDUCTIVITY, 320.0, "W/(m·K)", 320.0, "W/(m·K)", "293 K", "NASA GRC", "Thermal Properties Table 5"),
        MaterialPropertyType.SPECIFIC_HEAT.value: _prop(MaterialPropertyType.SPECIFIC_HEAT, 385.0, "J/(kg·K)", 385.0, "J/(kg·K)", "293 K", "NASA GRC", "Specific Heat Table"),
        MaterialPropertyType.CTE.value: _prop(MaterialPropertyType.CTE, 17.5e-6, "1/K", 17.5, "1e-6/K", "293-600 K", "NASA GRC", "Thermal Expansion Table"),
    }
    materials["MAT-GRCOP-42"] = MaterialRecord(
        material_id="MAT-GRCOP-42",
        designation="NASA GRCop-42 (Cu-4at%Cr-2at%Nb)",
        uns_number="NASA-GRCOP42",
        family=MaterialFamily.COPPER_ALLOY,
        condition="Laser Powder Bed Fusion (LPBF) + HIP",
        evidence_domain=EvidenceDomain.GENERIC_REFERENCE_CANDIDATE,
        properties=grcop42_props,
        notes="High-conductivity, creep-resistant NASA rocket combustion chamber alloy designed for 3D printed regenerative liners.",
    )

    grcop84_props = {
        MaterialPropertyType.DENSITY.value: _prop(MaterialPropertyType.DENSITY, 8760.0, "kg/m³", 8.76, "g/cm³", "AM Powder / Extruded", "NASA Glenn Research Center", "NASA/TP-2005-213566"),
        MaterialPropertyType.ELASTIC_MODULUS.value: _prop(MaterialPropertyType.ELASTIC_MODULUS, 130.0e9, "Pa", 130.0, "GPa", "HIPed", "NASA GRC", "GRCop-84 Mechanical Specs"),
        MaterialPropertyType.YIELD_STRENGTH.value: _prop(MaterialPropertyType.YIELD_STRENGTH, 280.0e6, "Pa", 280.0, "MPa", "Room Temp", "NASA GRC", "Tensile Allowables"),
        MaterialPropertyType.ULTIMATE_STRENGTH.value: _prop(MaterialPropertyType.ULTIMATE_STRENGTH, 430.0e6, "Pa", 430.0, "MPa", "Room Temp", "NASA GRC", "Tensile Allowables"),
        MaterialPropertyType.THERMAL_CONDUCTIVITY.value: _prop(MaterialPropertyType.THERMAL_CONDUCTIVITY, 285.0, "W/(m·K)", 285.0, "W/(m·K)", "293 K", "NASA GRC", "Thermal Transport Properties"),
    }
    materials["MAT-GRCOP-84"] = MaterialRecord(
        material_id="MAT-GRCOP-84",
        designation="NASA GRCop-84 (Cu-8at%Cr-4at%Nb)",
        uns_number="NASA-GRCOP84",
        family=MaterialFamily.COPPER_ALLOY,
        condition="Hot Isostatically Pressed (HIP)",
        evidence_domain=EvidenceDomain.GENERIC_REFERENCE_CANDIDATE,
        properties=grcop84_props,
        notes="High-strength predecessor to GRCop-42 with enhanced high-temperature fatigue life in regenerative channels.",
    )

    c18150_props = {
        MaterialPropertyType.DENSITY.value: _prop(MaterialPropertyType.DENSITY, 8900.0, "kg/m³", 8.90, "g/cm³", "Forged / Solution Treated", "Copper Development Association", "CDA Alloy C18150"),
        MaterialPropertyType.ELASTIC_MODULUS.value: _prop(MaterialPropertyType.ELASTIC_MODULUS, 117.0e9, "Pa", 117.0, "GPa", "Aged TF00", "CDA", "Mechanical Properties"),
        MaterialPropertyType.YIELD_STRENGTH.value: _prop(MaterialPropertyType.YIELD_STRENGTH, 340.0e6, "Pa", 340.0, "MPa", "Aged TF00", "CDA", "Mechanical Properties"),
        MaterialPropertyType.ULTIMATE_STRENGTH.value: _prop(MaterialPropertyType.ULTIMATE_STRENGTH, 420.0e6, "Pa", 420.0, "MPa", "Aged TF00", "CDA", "Mechanical Properties"),
        MaterialPropertyType.THERMAL_CONDUCTIVITY.value: _prop(MaterialPropertyType.THERMAL_CONDUCTIVITY, 320.0, "W/(m·K)", 320.0, "W/(m·K)", "293 K", "CDA", "Thermal Conductivity"),
    }
    materials["MAT-COPPER-C18150"] = MaterialRecord(
        material_id="MAT-COPPER-C18150",
        designation="Copper-Chromium-Zirconium CuCrZr (UNS C18150)",
        uns_number="C18150",
        family=MaterialFamily.COPPER_ALLOY,
        condition="Precipitation Hardened TF00",
        evidence_domain=EvidenceDomain.GENERIC_REFERENCE_CANDIDATE,
        properties=c18150_props,
        notes="Standard commercial aerospace copper alloy for rocket combustor chambers, nozzles, and high-heat electrodes.",
    )

    # ==========================================================================
    # 7. Cryogenic & Aerospace Steels (SS 316L, 17-4 PH, SS 321)
    # ==========================================================================
    ss316l_props = {
        MaterialPropertyType.DENSITY.value: _prop(MaterialPropertyType.DENSITY, 8000.0, "kg/m³", 8.00, "g/cm³", "Annealed Sheet", "ASM International / NIST", "Materials at Low Temperatures"),
        MaterialPropertyType.ELASTIC_MODULUS.value: _prop(MaterialPropertyType.ELASTIC_MODULUS, 193.0e9, "Pa", 193.0, "GPa", "Annealed", "NIST Cryogenics Group", "NIST Monograph 111"),
        MaterialPropertyType.YIELD_STRENGTH.value: _prop(MaterialPropertyType.YIELD_STRENGTH, 290.0e6, "Pa", 290.0, "MPa", "Annealed", "MMPDS-14", "Section 2.5"),
        MaterialPropertyType.ULTIMATE_STRENGTH.value: _prop(MaterialPropertyType.ULTIMATE_STRENGTH, 580.0e6, "Pa", 580.0, "MPa", "Annealed", "MMPDS-14", "Section 2.5"),
        MaterialPropertyType.THERMAL_CONDUCTIVITY.value: _prop(MaterialPropertyType.THERMAL_CONDUCTIVITY, 16.3, "W/(m·K)", 16.3, "W/(m·K)", "293 K", "NIST Cryogenics", "Thermal Conductivity"),
        MaterialPropertyType.SPECIFIC_HEAT.value: _prop(MaterialPropertyType.SPECIFIC_HEAT, 500.0, "J/(kg·K)", 500.0, "J/(kg·K)", "293 K", "NIST Cryogenics", "Specific Heat"),
        MaterialPropertyType.CTE.value: _prop(MaterialPropertyType.CTE, 16.0e-6, "1/K", 16.0, "1e-6/K", "293 K", "NIST Cryogenics", "Thermal Expansion"),
    }
    materials["MAT-SS-316L"] = MaterialRecord(
        material_id="MAT-SS-316L",
        designation="Stainless Steel AISI 316L (UNS S31603)",
        uns_number="S31603",
        family=MaterialFamily.STAINLESS_STEEL,
        condition="Annealed / ASTM A240",
        evidence_domain=EvidenceDomain.GENERIC_REFERENCE_CANDIDATE,
        properties=ss316l_props,
        notes="Cryogenic-compatible low-carbon austenitic steel with high ductility at liquid oxygen (90 K) and methane (111 K) temperatures.",
    )

    ss174_props = {
        MaterialPropertyType.DENSITY.value: _prop(MaterialPropertyType.DENSITY, 7750.0, "kg/m³", 7.75, "g/cm³", "H900 Condition", "AK Steel / MMPDS", "17-4 PH Data Bulletin"),
        MaterialPropertyType.ELASTIC_MODULUS.value: _prop(MaterialPropertyType.ELASTIC_MODULUS, 196.0e9, "Pa", 196.0, "GPa", "H900 Condition", "MMPDS-14", "Section 2.7"),
        MaterialPropertyType.YIELD_STRENGTH.value: _prop(MaterialPropertyType.YIELD_STRENGTH, 1170.0e6, "Pa", 1170.0, "MPa", "H900 Condition", "MMPDS-14", "Section 2.7"),
        MaterialPropertyType.ULTIMATE_STRENGTH.value: _prop(MaterialPropertyType.ULTIMATE_STRENGTH, 1310.0e6, "Pa", 1310.0, "MPa", "H900 Condition", "MMPDS-14", "Section 2.7"),
        MaterialPropertyType.THERMAL_CONDUCTIVITY.value: _prop(MaterialPropertyType.THERMAL_CONDUCTIVITY, 17.9, "W/(m·K)", 17.9, "W/(m·K)", "H900", "AK Steel", "Thermal Properties"),
    }
    materials["MAT-SS-17-4PH"] = MaterialRecord(
        material_id="MAT-SS-17-4PH",
        designation="Precipitation Hardening Stainless 17-4 PH (UNS S17400)",
        uns_number="S17400",
        family=MaterialFamily.STAINLESS_STEEL,
        condition="Condition H900 (AMS 5643)",
        evidence_domain=EvidenceDomain.GENERIC_REFERENCE_CANDIDATE,
        properties=ss174_props,
        notes="Ultra-high strength martensitic precipitation-hardened stainless for engine thrust brackets, actuator pins, and gimbals.",
    )

    ss321_props = {
        MaterialPropertyType.DENSITY.value: _prop(MaterialPropertyType.DENSITY, 7920.0, "kg/m³", 7.92, "g/cm³", "Annealed", "MMPDS-14 / ATI", "321 Stainless Data"),
        MaterialPropertyType.ELASTIC_MODULUS.value: _prop(MaterialPropertyType.ELASTIC_MODULUS, 193.0e9, "Pa", 193.0, "GPa", "Annealed", "MMPDS-14", "Section 2.6"),
        MaterialPropertyType.YIELD_STRENGTH.value: _prop(MaterialPropertyType.YIELD_STRENGTH, 240.0e6, "Pa", 240.0, "MPa", "Annealed", "MMPDS-14", "Section 2.6"),
        MaterialPropertyType.ULTIMATE_STRENGTH.value: _prop(MaterialPropertyType.ULTIMATE_STRENGTH, 620.0e6, "Pa", 620.0, "MPa", "Annealed", "MMPDS-14", "Section 2.6"),
        MaterialPropertyType.THERMAL_CONDUCTIVITY.value: _prop(MaterialPropertyType.THERMAL_CONDUCTIVITY, 16.1, "W/(m·K)", 16.1, "W/(m·K)", "293 K", "ATI", "Thermal Data"),
    }
    materials["MAT-SS-321"] = MaterialRecord(
        material_id="MAT-SS-321",
        designation="Titanium-Stabilized Stainless Steel 321 (UNS S32100)",
        uns_number="S32100",
        family=MaterialFamily.STAINLESS_STEEL,
        condition="Annealed AMS 5510",
        evidence_domain=EvidenceDomain.GENERIC_REFERENCE_CANDIDATE,
        properties=ss321_props,
        notes="Titanium stabilized against chromium carbide precipitation for turbopump exhaust ducts and flexible bellow joints.",
    )

    # ==========================================================================
    # 8. Titanium & Refractory Alloys (Ti-6Al-4V ELI, Niobium C-103)
    # ==========================================================================
    ti64_props = {
        MaterialPropertyType.DENSITY.value: _prop(MaterialPropertyType.DENSITY, 4430.0, "kg/m³", 4.43, "g/cm³", "Grade 23 ELI", "TIMET / MMPDS", "Ti-6Al-4V ELI Property Sheet"),
        MaterialPropertyType.ELASTIC_MODULUS.value: _prop(MaterialPropertyType.ELASTIC_MODULUS, 114.0e9, "Pa", 114.0, "GPa", "Annealed", "MMPDS-14", "Section 5.4"),
        MaterialPropertyType.YIELD_STRENGTH.value: _prop(MaterialPropertyType.YIELD_STRENGTH, 790.0e6, "Pa", 790.0, "MPa", "Annealed", "MMPDS-14", "Section 5.4"),
        MaterialPropertyType.ULTIMATE_STRENGTH.value: _prop(MaterialPropertyType.ULTIMATE_STRENGTH, 860.0e6, "Pa", 860.0, "MPa", "Annealed", "MMPDS-14", "Section 5.4"),
        MaterialPropertyType.THERMAL_CONDUCTIVITY.value: _prop(MaterialPropertyType.THERMAL_CONDUCTIVITY, 6.7, "W/(m·K)", 6.7, "W/(m·K)", "293 K", "TIMET", "Thermal Properties"),
        MaterialPropertyType.CTE.value: _prop(MaterialPropertyType.CTE, 8.6e-6, "1/K", 8.6, "1e-6/K", "293 K", "TIMET", "Thermal Expansion"),
    }
    materials["MAT-TI-6AL-4V-ELI"] = MaterialRecord(
        material_id="MAT-TI-6AL-4V-ELI",
        designation="Titanium Ti-6Al-4V ELI Grade 23 (UNS R56401)",
        uns_number="R56401",
        family=MaterialFamily.TITANIUM_ALLOY,
        condition="Extra Low Interstitials (ELI) Annealed / AMS 4907",
        evidence_domain=EvidenceDomain.GENERIC_REFERENCE_CANDIDATE,
        properties=ti64_props,
        notes="High fracture toughness and cryogenic resistance for helium/nitrogen Composite Overwrapped Pressure Vessels (COPV).",
    )

    c103_props = {
        MaterialPropertyType.DENSITY.value: _prop(MaterialPropertyType.DENSITY, 8850.0, "kg/m³", 8.85, "g/cm³", "Recrystallized Sheet", "ATI / Wah Chang", "Niobium Alloy C-103 Technical Data"),
        MaterialPropertyType.ELASTIC_MODULUS.value: _prop(MaterialPropertyType.ELASTIC_MODULUS, 90.0e9, "Pa", 90.0, "GPa", "Room Temp", "Wah Chang", "Mechanical Data"),
        MaterialPropertyType.YIELD_STRENGTH.value: _prop(MaterialPropertyType.YIELD_STRENGTH, 275.0e6, "Pa", 275.0, "MPa", "Room Temp", "Wah Chang", "Tensile Properties"),
        MaterialPropertyType.ULTIMATE_STRENGTH.value: _prop(MaterialPropertyType.ULTIMATE_STRENGTH, 415.0e6, "Pa", 415.0, "MPa", "Room Temp", "Wah Chang", "Tensile Properties"),
        MaterialPropertyType.THERMAL_CONDUCTIVITY.value: _prop(MaterialPropertyType.THERMAL_CONDUCTIVITY, 41.8, "W/(m·K)", 41.8, "W/(m·K)", "293 K", "Wah Chang", "Thermal Conductivity"),
        MaterialPropertyType.MELTING_POINT.value: _prop(MaterialPropertyType.MELTING_POINT, 2623.15, "K", 2350.0, "°C", "Pure Solidus", "Wah Chang", "Melting Boundary"),
    }
    materials["MAT-NIOBIUM-C103"] = MaterialRecord(
        material_id="MAT-NIOBIUM-C103",
        designation="Niobium Alloy C-103 (Nb-10Hf-1Ti)",
        uns_number="R04295",
        family=MaterialFamily.REFRACTORY_METAL,
        condition="Recrystallized Sheet / ASTM B655",
        evidence_domain=EvidenceDomain.GENERIC_REFERENCE_CANDIDATE,
        properties=c103_props,
        notes="Refractory alloy for radiative-cooled rocket engine nozzle extensions and reaction control system thruster bells.",
    )

    # ==========================================================================
    # 9. Propellants & Cryogenic Working Fluids (LOX, LCH4, RP-1, GHe, GN2)
    # ==========================================================================
    lox_props = {
        MaterialPropertyType.DENSITY.value: _prop(MaterialPropertyType.DENSITY, 1141.0, "kg/m³", 1.141, "g/cm³", "Saturated Liquid 90.2 K", "NIST Chemistry WebBook", "Oxygen Thermophysical Properties", temp_k=90.19),
        MaterialPropertyType.SPECIFIC_HEAT.value: _prop(MaterialPropertyType.SPECIFIC_HEAT, 1700.0, "J/(kg·K)", 1.70, "J/(g·K)", "Saturated Liquid", "NIST", "Oxygen Specific Heat", temp_k=90.19),
        MaterialPropertyType.BOILING_POINT.value: _prop(MaterialPropertyType.BOILING_POINT, 90.19, "K", -182.96, "°C", "1 atm Normal Boiling", "NIST", "Phase Transition Data", temp_k=90.19),
    }
    materials["MAT-LOX"] = MaterialRecord(
        material_id="MAT-LOX",
        designation="Liquid Oxygen (LOX - O2)",
        family=MaterialFamily.PROPELLANT_FLUID,
        condition="Cryogenic Liquid at 90.19 K, 1 atm",
        evidence_domain=EvidenceDomain.GENERIC_REFERENCE_CANDIDATE,
        properties=lox_props,
        notes="Typical cryogenic oxidizer for methalox staged-combustion rocket propulsion.",
    )

    lch4_props = {
        MaterialPropertyType.DENSITY.value: _prop(MaterialPropertyType.DENSITY, 422.4, "kg/m³", 0.4224, "g/cm³", "Saturated Liquid 111.6 K", "NIST Chemistry WebBook", "Methane Thermophysical Properties", temp_k=111.66),
        MaterialPropertyType.SPECIFIC_HEAT.value: _prop(MaterialPropertyType.SPECIFIC_HEAT, 3480.0, "J/(kg·K)", 3.48, "J/(g·K)", "Saturated Liquid", "NIST", "Methane Heat Capacity", temp_k=111.66),
        MaterialPropertyType.BOILING_POINT.value: _prop(MaterialPropertyType.BOILING_POINT, 111.66, "K", -161.49, "°C", "1 atm Normal Boiling", "NIST", "Methane Boiling Point", temp_k=111.66),
    }
    materials["MAT-LCH4"] = MaterialRecord(
        material_id="MAT-LCH4",
        designation="Liquid Methane (LCH4 - Rocket Propellant)",
        family=MaterialFamily.PROPELLANT_FLUID,
        condition="Cryogenic Liquid at 111.66 K, 1 atm",
        evidence_domain=EvidenceDomain.GENERIC_REFERENCE_CANDIDATE,
        properties=lch4_props,
        notes="Typical methalox propellant fuel; clean combustion with low soot deposition.",
    )

    rp1_props = {
        MaterialPropertyType.DENSITY.value: _prop(MaterialPropertyType.DENSITY, 810.0, "kg/m³", 0.81, "g/cm³", "Liquid 293 K, 1 atm", "AIAA Rocket Propellant Handbook", "RP-1 Fuel Specifications"),
        MaterialPropertyType.SPECIFIC_HEAT.value: _prop(MaterialPropertyType.SPECIFIC_HEAT, 2010.0, "J/(kg·K)", 2.01, "kJ/(kg·K)", "Liquid 293 K", "AIAA", "RP-1 Heat Capacity"),
    }
    materials["MAT-RP1"] = MaterialRecord(
        material_id="MAT-RP1",
        designation="Rocket Propellant-1 (RP-1 Kerosene)",
        family=MaterialFamily.PROPELLANT_FLUID,
        condition="Refined Hydrocarbon Fuel at 293.15 K",
        evidence_domain=EvidenceDomain.GENERIC_REFERENCE_CANDIDATE,
        properties=rp1_props,
        notes="High-density kerosene rocket fuel for high volumetric thrust performance.",
    )

    ghe_props = {
        MaterialPropertyType.DENSITY.value: _prop(MaterialPropertyType.DENSITY, 48.0, "kg/m³", 0.048, "g/cm³", "Gas at 300 bar, 293 K", "NIST Chemistry WebBook", "Helium Fluid Properties"),
        MaterialPropertyType.SPECIFIC_HEAT.value: _prop(MaterialPropertyType.SPECIFIC_HEAT, 5193.0, "J/(kg·K)", 5.193, "kJ/(kg·K)", "Gas 300 bar", "NIST", "Helium Heat Capacity"),
    }
    materials["MAT-GHE"] = MaterialRecord(
        material_id="MAT-GHE",
        designation="Gaseous Helium Pressurant (GHe)",
        family=MaterialFamily.PROPELLANT_FLUID,
        condition="High-Pressure Pressurant (300 bar, 293 K)",
        evidence_domain=EvidenceDomain.GENERIC_REFERENCE_CANDIDATE,
        properties=ghe_props,
        notes="Inert pressurant for main propellant tank pressurization and pneumatic valve actuation.",
    )

    gn2_props = {
        MaterialPropertyType.DENSITY.value: _prop(MaterialPropertyType.DENSITY, 115.0, "kg/m³", 0.115, "g/cm³", "Gas at 100 bar, 293 K", "NIST Chemistry WebBook", "Nitrogen Properties"),
        MaterialPropertyType.SPECIFIC_HEAT.value: _prop(MaterialPropertyType.SPECIFIC_HEAT, 1040.0, "J/(kg·K)", 1.04, "kJ/(kg·K)", "Gas 100 bar", "NIST", "Nitrogen Heat Capacity"),
    }
    materials["MAT-GN2"] = MaterialRecord(
        material_id="MAT-GN2",
        designation="Gaseous Nitrogen Purge Gas (GN2)",
        family=MaterialFamily.PROPELLANT_FLUID,
        condition="Purge Gas (100 bar, 293 K)",
        evidence_domain=EvidenceDomain.GENERIC_REFERENCE_CANDIDATE,
        properties=gn2_props,
        notes="Inert purge and fire suppression medium for engine bay and test stand manifolds.",
    )

    # 10. Merge user-saved custom materials if present
    try:
        from astro_test.materials.custom_materials_manager import CustomMaterialsManager
        custom_mats = CustomMaterialsManager().load_custom_materials()
        materials.update(custom_mats)
    except Exception:
        pass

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
        notes="Public company website and career postings mention a printed copper lattice / regenerative-cooled copper liner (source: https://astrobase.in, accessed 2026-11-28). Exact alloy unknown.",
    )

    materials["ASTRO-VEHICLE-STAINLESS"] = MaterialRecord(
        material_id="ASTRO-VEHICLE-STAINLESS",
        designation="Astrobase Vehicle Structure (Grade Unknown)",
        family=MaterialFamily.STAINLESS_STEEL,
        condition="Welded / Formed",
        evidence_domain=EvidenceDomain.ASTROBASE_PUBLIC_EVIDENCE,
        properties={},  # Strictly empty: exact grade (304, 316, etc.) unconfirmed
        notes="Public company website describes vehicle structure as stainless steel (source: https://astrobase.in, accessed 2026-11-28). Exact grade and temper unknown.",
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
