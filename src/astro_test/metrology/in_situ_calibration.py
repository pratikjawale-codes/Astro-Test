"""Automated In-Situ Metrology, Sensor Recalibration Assistant & Audit Ledger.

Reference Practices (Prototype; not certified or accredited):
- Informed by ISO/IEC 17025:2017 Section 7.6 and GUM uncertainty practices
- ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 9.2)
- Requirements: SEN-01, SEN-02, SEN-03, SEN-04, REQ-VAL-002, REQ-ENG-001, REQ-DATA-001

Provides:
- In-situ pre-ignition Zero-Tare calculation (offset drift correction preserving sensitivity)
- Multi-point least-squares polynomial curve fitting with goodness-of-fit threshold checks
- Interactive 2-point span calibration & Wheatstone bridge shunt verification
- Cryptographically hashed Calibration Audit Ledger (JSONL persistence & illustrative calibration record export)
"""

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import logging
from pathlib import Path
from typing import Any, Sequence


from astro_test.metrology.calibration_wizard import (
    CalibrationWizardEngine,
    MultiPointPolynomialResult,
    ShuntCalibrationResult,
    TwoPointCalibrationResult,
)

logger = logging.getLogger("astro_test.metrology.in_situ_calibration")


class CalibrationType(str, Enum):
    """Categorization of in-situ metrological adjustments."""
    ZERO_TARE = "ZERO_TARE"
    TWO_POINT_SPAN = "TWO_POINT_SPAN"
    MULTI_POINT_POLYNOMIAL = "MULTI_POINT_POLYNOMIAL"
    SHUNT_VERIFICATION = "SHUNT_VERIFICATION"


@dataclass
class ZeroTareResult:
    """Outcome of an in-situ zero-tare offset adjustment."""

    sensor_id: str
    channel_id: str | None
    measured_zero_voltage_v: float
    target_zero_engineering_val: float
    previous_coefficients: list[float]
    new_coefficients: list[float]
    delta_offset: float
    full_scale_span: float
    drift_pct_fs: float
    is_warning: bool
    warning_message: str | None
    status: str  # NOMINAL or WARNING_EXCESSIVE_DRIFT


@dataclass
class CalibrationAuditRecord:
    """Cryptographically-sealed immutable calibration audit trail record."""

    audit_id: str
    timestamp_utc: str
    operator_id: str
    sensor_id: str
    channel_id: str | None
    calibration_type: str
    previous_coefficients: list[float]
    new_coefficients: list[float]
    zero_offset_shift: float
    raw_voltage_sample: float | None
    target_engineering_value: float | None
    r_squared: float | None
    rmse_pct_fs: float | None
    max_residual_pct_fs: float | None
    iso_17025_compliant: bool
    certificate_id: str
    notes: str
    sha256_hash: str = ""

    def __post_init__(self) -> None:
        if not self.sha256_hash:
            self.sha256_hash = self.compute_sha256()

    def compute_sha256(self) -> str:
        """Computes deterministic SHA-256 digest over normalized audit fields."""
        payload = (
            f"{self.audit_id}|{self.timestamp_utc}|{self.operator_id}|{self.sensor_id}|"
            f"{self.calibration_type}|{self.new_coefficients}|{self.certificate_id}|"
            f"{self.zero_offset_shift:.6f}"
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        """Serializes record to standard dict."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CalibrationAuditRecord":
        """Reconstructs record from dictionary representation."""
        return cls(**data)


class CalibrationAuditLedger:
    """
    Append-only persistent metrology audit trail ledger.
    Stores calibration events to JSONL and produces illustrative calibration records.
    """

    def __init__(self, ledger_path: Path | str | None = None) -> None:
        if ledger_path is None:
            self.ledger_path = Path("data/calibration_audit_trail.jsonl")
        else:
            self.ledger_path = Path(ledger_path)

    def append_record(self, record: CalibrationAuditRecord) -> str:
        """
        Appends an immutable audit record to the persistent JSONL ledger.
        Ensures directory exists and flushes write immediately.
        """
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record.to_dict()) + "\n"
        with open(self.ledger_path, "a", encoding="utf-8") as f:
            f.write(line)
            f.flush()
        logger.info(
            "Metrology audit record committed: id=%s sensor=%s type=%s sha256=%s",
            record.audit_id,
            record.sensor_id,
            record.calibration_type,
            record.sha256_hash[:12],
        )
        return record.sha256_hash

    def get_records(
        self,
        sensor_id: str | None = None,
        calibration_type: str | None = None,
        limit: int = 500,
    ) -> list[CalibrationAuditRecord]:
        """Retrieves and filters calibration audit records from disk."""
        if not self.ledger_path.exists():
            return []

        results: list[CalibrationAuditRecord] = []
        try:
            with open(self.ledger_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                        rec = CalibrationAuditRecord.from_dict(data)
                        if sensor_id and rec.sensor_id != sensor_id:
                            continue
                        if calibration_type and rec.calibration_type != calibration_type:
                            continue
                        results.append(rec)
                    except Exception as err:
                        logger.warning("Corrupt audit line skipped: %s", err)
        except Exception as exc:
            logger.error("Failed to read calibration audit ledger: %s", exc)

        # Most recent first
        results.reverse()
        return results[:limit]

    def export_audit_json(self, output_path: Path | str) -> Path:
        """Exports all audit records to a formatted JSON array file."""
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        records = [r.to_dict() for r in self.get_records(limit=100_000)]
        records.reverse()  # Chronological order for export
        with open(out_p, "w", encoding="utf-8") as f:
            json.dump({"exported_at_utc": datetime.now(timezone.utc).isoformat(), "records": records}, f, indent=2)
        return out_p

    def generate_iso_17025_certificate_markdown(self, record: CalibrationAuditRecord) -> str:
        """
        Generates a calibration record (illustrative; not an accredited laboratory certificate) in Markdown.
        """
        degree = len(record.new_coefficients) - 1
        poly_terms = []
        for i, c in enumerate(record.new_coefficients):
            if i == 0:
                poly_terms.append(f"{c:+.6f}")
            elif i == 1:
                poly_terms.append(f"{c:+.6f}·V")
            else:
                poly_terms.append(f"{c:+.6f}·V^{i}")
        poly_str = " ".join(poly_terms)

        r2_str = f"{record.r_squared:.6f}" if record.r_squared is not None else "N/A (Offset adjustment)"
        rmse_str = f"{record.rmse_pct_fs:.4f}% FS" if record.rmse_pct_fs is not None else "N/A"
        max_res_str = f"{record.max_residual_pct_fs:.4f}% FS" if record.max_residual_pct_fs is not None else "N/A"
        comp_badge = "✅ GATES PASSED (ILLUSTRATIVE)" if record.iso_17025_compliant else "⚠️ THRESHOLD EXCEEDED"

        return f"""# IN-SITU CALIBRATION RECORD (ILLUSTRATIVE — NOT CERTIFIED)
**Record / Reference Number:** `{record.certificate_id}`  
**Audit Record ID:** `{record.audit_id}`  
**Issue Timestamp (UTC):** `{record.timestamp_utc}`  

---

### 1. Transducer Identification & Context
- **Sensor Identifier:** `{record.sensor_id}`
- **Channel Reference:** `{record.channel_id or 'PRIMARY'}`
- **Calibration Operation:** `{record.calibration_type}`
- **Operator:** `{record.operator_id}`

---

### 2. Metrological Polynomial Coefficients
**Transfer Function Model:**
$$y = \\sum_{{i=0}}^{{{degree}}} c_i \\cdot V^i$$

```text
{poly_str}
```

- **Order:** Degree {degree}
- **Previous Coefficients:** `{record.previous_coefficients}`
- **Calibrated Coefficients:** `{record.new_coefficients}`
- **Zero-Tare Offset Shift (Δc₀):** `{record.zero_offset_shift:+.6f}`

---

### 3. Statistical Metrology & Quality Gates (Informed by ISO/IEC 17025 & GUM)
| Parameter | Evaluated Value | Configured Gate Limit | Gate Status |
| :--- | :--- | :--- | :--- |
| **Coefficient of Determination ($R^2$)** | `{r2_str}` | $\\ge 0.999900$ | {comp_badge} |
| **Root-Mean-Square Error (RMSE)** | `{rmse_str}` | $\\le 0.0500\\%\\text{{ FS}}$ | {comp_badge} |
| **Maximum Residual Error** | `{max_res_str}` | $\\le 0.1000\\%\\text{{ FS}}$ | {comp_badge} |

---

### 4. Cryptographic Provenance (Local Audit Log)
- **SHA-256 Digest:** `{record.sha256_hash}`
- **Ledger Storage:** Append-Only Journal (`data/calibration_audit_trail.jsonl`)
- **Notes / Environmental Conditions:** {record.notes or "Pre-ignition zero tare performed at ambient atmospheric conditions."}

```text
RECORDED BY:
[ {record.operator_id} ]
Status: Illustrative local calibration record (not an accredited sign-off)
```
"""


class InSituCalibrationEngine:
    """
    Core algorithmic engine for in-situ sensor recalibration, zero-taring, and audit commitment.
    """

    @staticmethod
    def zero_tare(
        sensor_id: str,
        measured_voltage_v: float,
        current_coefficients: Sequence[float],
        target_zero_val: float = 0.0,
        full_scale_span: float = 1000.0,
        drift_warning_threshold_pct: float = 5.0,
        channel_id: str | None = None,
    ) -> ZeroTareResult:
        """
        Calculates pre-test in-situ zero-tare calibration adjustment.
        
        Evaluates current physical value at measured zero voltage:
            y_raw = sum(c_i * (V_zero)^i)
        Applies exact offset correction:
            delta_c0 = target_zero_val - y_raw
            c0_new = c0_old + delta_c0
        Preserves all higher-order sensitivity and non-linearity terms (c1, c2, ...).
        """
        if not current_coefficients:
            current_coefficients = [0.0, 1.0]

        coeffs = [float(c) for c in current_coefficients]

        # Evaluate current transfer function at measured zero voltage
        y_raw = sum(c * (measured_voltage_v ** i) for i, c in enumerate(coeffs))

        # Required offset delta
        delta = float(target_zero_val - y_raw)

        new_coeffs = list(coeffs)
        new_coeffs[0] += delta

        span = float(full_scale_span) if full_scale_span > 1e-9 else 1.0
        drift_pct = (abs(delta) / span) * 100.0

        is_warning = drift_pct > drift_warning_threshold_pct
        status = "WARNING_EXCESSIVE_DRIFT" if is_warning else "NOMINAL"
        warn_msg = (
            f"Zero drift ({drift_pct:.2f}% FS) exceeds allowable threshold ({drift_warning_threshold_pct:.2f}% FS). "
            "Inspect transducer diaphragm preload or wiring integrity."
            if is_warning
            else None
        )

        return ZeroTareResult(
            sensor_id=sensor_id,
            channel_id=channel_id,
            measured_zero_voltage_v=float(measured_voltage_v),
            target_zero_engineering_val=float(target_zero_val),
            previous_coefficients=coeffs,
            new_coefficients=new_coeffs,
            delta_offset=delta,
            full_scale_span=span,
            drift_pct_fs=drift_pct,
            is_warning=is_warning,
            warning_message=warn_msg,
            status=status,
        )

    @staticmethod
    def multi_point_polynomial(
        voltages: Sequence[float],
        engineering_values: Sequence[float],
        degree: int = 2,
        r_squared_threshold: float = 0.9999,
        max_residual_pct_threshold: float = 0.10,
        max_rmse_pct_threshold: float = 0.05,
    ) -> MultiPointPolynomialResult:
        """
        Executes multi-point polynomial curve fitting with threshold gates informed by ISO/IEC 17025 and GUM practices.
        """
        return CalibrationWizardEngine.calculate_multi_point_polynomial(
            voltages=voltages,
            engineering_values=engineering_values,
            degree=degree,
            r_squared_threshold=r_squared_threshold,
            max_residual_pct_threshold=max_residual_pct_threshold,
            max_rmse_pct_threshold=max_rmse_pct_threshold,
        )

    @staticmethod
    def two_point_linear(
        v_zero: float,
        y_zero: float,
        v_span: float,
        y_span: float,
        unit: str = "bar",
    ) -> TwoPointCalibrationResult:
        """Executes 2-point span calibration."""
        return CalibrationWizardEngine.calculate_two_point_linear(
            v_zero=v_zero,
            y_zero=y_zero,
            v_span=v_span,
            y_span=y_span,
            unit=unit,
        )

    @staticmethod
    def verify_shunt(
        nominal_bridge_ohms: float = 350.0,
        gauge_factor: float = 2.0,
        shunt_resistance_ohms: float = 100_000.0,
        bridge_excitation_v: float = 5.0,
        pre_shunt_voltage_v: float = 0.0,
        shunt_active_voltage_v: float | None = None,
        tolerance_pct: float = 0.1,
    ) -> ShuntCalibrationResult:
        """Executes Wheatstone bridge shunt calibration verification."""
        return CalibrationWizardEngine.verify_shunt_calibration(
            nominal_bridge_ohms=nominal_bridge_ohms,
            gauge_factor=gauge_factor,
            shunt_resistance_ohms=shunt_resistance_ohms,
            bridge_excitation_v=bridge_excitation_v,
            pre_shunt_voltage_v=pre_shunt_voltage_v,
            shunt_active_voltage_v=shunt_active_voltage_v,
            tolerance_pct=tolerance_pct,
        )

    @classmethod
    def commit_recalibration(
        cls,
        audit_record: CalibrationAuditRecord,
        ledger: CalibrationAuditLedger | None = None,
        repository: Any | None = None,
    ) -> str:
        """
        Commits an approved recalibration event:
        1. Appends record to immutable JSONL audit ledger.
        2. If repository is provided, updates SQLite calibration_records and sensors table.
        """
        if ledger is None:
            ledger = CalibrationAuditLedger()

        sha256 = ledger.append_record(audit_record)

        if repository is not None:
            try:
                poly_json = json.dumps({
                    "coefficients": audit_record.new_coefficients,
                    "offset": audit_record.new_coefficients[0] if audit_record.new_coefficients else 0.0,
                    "gain": audit_record.new_coefficients[1] if len(audit_record.new_coefficients) > 1 else 1.0,
                })
                now_str = datetime.now(timezone.utc).date().isoformat()
                # 1 year validity from calibration date
                valid_until_year = datetime.now(timezone.utc).year + 1
                valid_until = f"{valid_until_year}-12-31"

                unc_str = (
                    f"RMSE_{audit_record.rmse_pct_fs:.3f}%_FS"
                    if audit_record.rmse_pct_fs is not None
                    else "U95_0.10%"
                )

                repository.register_calibration_record(
                    calibration_id=audit_record.certificate_id,
                    sensor_id=audit_record.sensor_id,
                    version_tag=audit_record.certificate_id,
                    polynomial_coefficients_json=poly_json,
                    uncertainty_estimate=unc_str,
                    valid_from=now_str,
                    valid_until=valid_until,
                    source_document=f"IN_SITU_{audit_record.calibration_type}",
                )

                # Update sensors reference
                with repository.db.transaction() as cur:
                    cur.execute(
                        "UPDATE sensors SET calibration_reference = ?, calibration_due_date = ? WHERE sensor_id = ?",
                        (audit_record.certificate_id, valid_until, audit_record.sensor_id),
                    )
                logger.info(
                    "Repository updated for sensor %s with certificate %s",
                    audit_record.sensor_id,
                    audit_record.certificate_id,
                )
            except Exception as exc:
                logger.warning("Repository update for calibration failed: %s", exc)

        return sha256
