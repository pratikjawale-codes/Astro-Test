# ASTRA-TEST — Software Bill of Materials (SBOM) & License Inventory

**Document ID:** SBOM-ASTRA-001  
**Version:** 1.0.0-RELEASE  
**Date:** 22 November 2026  
**Governing Specification:** `ASTRA_TEST_Development_Ready_Master_Specification_v2.0.pdf` (Section 15, Section 18, `REQ-SEC-001`)  
**Format Standard:** CycloneDX v1.5 JSON (`docs/sbom_cyclonedx.json`) & Markdown Human-Readable Summary  
**Compliance Review:** Permissive & LGPL-compatible; zero viral copyleft / GPL-v3 non-permissive contamination.  

---

## 1. Executive Summary & Legal Compliance

ASTRA-TEST is packaged as a Python-first desktop engineering platform. In accordance with `REQ-SEC-001`, all direct and transitive third-party dependencies are inventoried, version-pinned, and audited for license compliance.

### Compliance Invariants
* **Zero GPL-v3 Viral Contamination:** All runtime libraries use permissive licenses (MIT, BSD-3-Clause, Apache-2.0, Python Software Foundation License) or dynamic linking-compliant LGPL (PySide6 / Qt 6.12 under LGPLv3 dynamic shared object linkage).
* **Offline Deployment Reproducibility:** No dependency attempts unauthenticated network egress or cloud telemetry calls during acquisition, processing, or UI dispatch.
* **Hermetic Python Packaging:** Built via `hatchling` into standalone wheel (`dist/astra_test-0.1.0-py3-none-any.whl`).

---

## 2. Core Runtime Dependency Inventory

| Package Name | Installed Version | License | Primary Purpose / Domain | Compliance Classification |
| :--- | :---: | :---: | :--- | :---: |
| **pyside6** | 6.12.0 | LGPLv3 / Commercial | Desktop GUI framework & Qt bindings | Permitted (Dynamic Linkage) |
| **pyqtgraph** | 0.14.0 | MIT | Real-time high-throughput telemetry stripcharts | Permitted (Permissive) |
| **pydantic** | 2.14.3 | MIT | Typed data contracts & schema validation | Permitted (Permissive) |
| **pydantic-core**| 2.50.4 | MIT | High-performance Rust-backed contract parser | Permitted (Permissive) |
| **numpy** | 2.5.5 | BSD-3-Clause | Numerical arrays and sliding-window statistics | Permitted (Permissive) |
| **scipy** | 1.18.1 | BSD-3-Clause | Signal processing (Butterworth filters, Welch PSD, moments) | Permitted (Permissive) |
| **pandas** | 3.1.1 | BSD-3-Clause | Time-series data manipulation and frame indexing | Permitted (Permissive) |
| **scikit-learn** | 1.9.1 | BSD-3-Clause | Exploratory advisory Isolation Forest anomaly detector | Permitted (Permissive) |
| **reportlab** | 5.1.0 | BSD-3-Clause | Deterministic PDF technical report generator | Permitted (Permissive) |
| **matplotlib** | 3.11.2 | PSF / BSD | Supplementary engineering graphics and colormaps | Permitted (Permissive) |
| **pint** | 0.26.2 | BSD-3-Clause | Dimensional analysis & engineering unit conversion | Permitted (Permissive) |
| **pyarrow** | 19.0.1 | Apache-2.0 | Apache Parquet columnar file interchange | Permitted (Permissive) |
| **asammdf** | 8.8.33 | LGPLv3 | ASAM MDF4 automotive/aerospace file interchange | Permitted (Dynamic Linkage) |
| **nidaqmx** | 1.7.0 | MIT | National Instruments DAQmx read-only hardware driver | Permitted (Permissive) |

---

## 3. Transitive & Build-Time Dependencies

The complete dependency tree includes 65 packages tracked in `docs/sbom_cyclonedx.json`, including:
* `annotated-types`, `attrs`, `canmatrix`, `certifi`, `chardet`, `charset-normalizer`, `click`, `cloudpickle`, `colorama`, `contourpy`, `cycler`, `deflate`, `deprecation`, `flexcache`, `flexparser`, `fonttools`, `hightime`, `idna`, `iniconfig`, `isal`, `joblib`, `kiwisolver`, `lxml`, `lz4`, `narwhals`, `nitypes`, `numexpr`, `packaging`, `pillow`, `platformdirs`, `pluggy`, `pygments`, `pyparsing`, `pytest`, `pytest-qt`, `python-dateutil`, `python-decouple`, `requests`, `shiboken6`, `threadpoolctl`, `typing-extensions`, `typing-inspection`, `tzdata`, `tzlocal`, `urllib3`, `zstd`.

All transitive dependencies have been verified to carry permissive licenses (MIT, Apache 2.0, BSD, PSF) or LGPL dynamic linkage.

---

## 4. Machine-Readable SBOM

The authoritative machine-readable Software Bill of Materials is maintained at:
`docs/sbom_cyclonedx.json` (conforming to CycloneDX Specification v1.5).
