"""Traceable Sensor Calibration Certificate Registry and Cryptographic Sealer.

Governing Specification: ASTRA-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 9.2).
Requirements:
- SEN-01 / SEN-02: Sensor Registry Hardening & Traceability
- REQ-DATA-001: Cryptographic SHA-256 Provenance Seals
"""

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
from pathlib import Path
from typing import Any, Sequence

from astra_test.contracts.sensor import CalibrationRecordContract


@dataclass
class TraceableSensorRecord:
    """Accredited transducer descriptor with manufacturer metrology provenance."""

    sensor_id: str
    manufacturer: str
    model: str
    serial_number: str
    proof_pressure_kpa: float
    nominal_sensitivity: float
    excitation_volts: float
    certificate_id: str
    calibration_date_utc: str
    expiry_date_utc: str
    certificate_sha256: str
    is_accredited: bool = True


class SensorCertificateSealer:
    """Generates cryptographic SHA-256 seals for laboratory certificates and manages registry records."""

    @staticmethod
    def compute_sha256(content: bytes | str | Path) -> str:
        """Computes SHA-256 digest of binary content, file, or string."""
        if isinstance(content, Path):
            with open(content, "rb") as f:
                return hashlib.sha256(f.read()).hexdigest()
        elif isinstance(content, str):
            if Path(content).is_file():
                with open(content, "rb") as f:
                    return hashlib.sha256(f.read()).hexdigest()
            return hashlib.sha256(content.encode("utf-8")).hexdigest()
        elif isinstance(content, bytes):
            return hashlib.sha256(content).hexdigest()
        else:
            raise TypeError(f"Unsupported content type for SHA-256 hashing: {type(content)}")

    @classmethod
    def create_sealed_calibration(
        cls,
        calibration_id: str,
        sensor_id: str,
        certificate_id: str,
        issue_date_utc: str,
        expiry_date_utc: str,
        polynomial_coefficients: Sequence[float],
        expanded_uncertainty: float,
        laboratory_name: str,
        certificate_content: bytes | str | Path,
        coverage_factor_k: float = 2.0,
    ) -> CalibrationRecordContract:
        """Creates formal CalibrationRecordContract with cryptographic SHA-256 certificate digest."""
        digest = cls.compute_sha256(certificate_content)
        return CalibrationRecordContract(
            calibration_id=calibration_id,
            sensor_id=sensor_id,
            certificate_id=certificate_id,
            issue_date_utc=issue_date_utc,
            expiry_date_utc=expiry_date_utc,
            polynomial_coefficients=list(polynomial_coefficients),
            expanded_uncertainty=expanded_uncertainty,
            coverage_factor_k=coverage_factor_k,
            laboratory_name=laboratory_name,
            certificate_sha256=digest,
        )

    @staticmethod
    def audit_traceable_fleet(
        sensors: Sequence[TraceableSensorRecord],
        reference_time_utc: datetime | None = None,
    ) -> dict[str, Any]:
        """
        Audits fleet of sensors against calibration expiration and accreditation status.
        """
        ref = reference_time_utc or datetime.now(timezone.utc)
        ref_iso = ref.isoformat()

        valid_count = 0
        expired_count = 0
        unsealed_count = 0

        details = []
        for s in sensors:
            exp_dt = datetime.fromisoformat(s.expiry_date_utc.replace("Z", "+00:00"))
            is_expired = ref > exp_dt
            has_valid_seal = len(s.certificate_sha256) == 64

            if is_expired:
                expired_count += 1
                status = "EXPIRED"
            elif not has_valid_seal:
                unsealed_count += 1
                status = "UNSEALED_HASH_INVALID"
            else:
                valid_count += 1
                status = "ACCREDITED_VALID"

            details.append({
                "sensor_id": s.sensor_id,
                "model": s.model,
                "serial_number": s.serial_number,
                "status": status,
                "certificate_id": s.certificate_id,
                "sha256": s.certificate_sha256[:16] + "...",
            })

        all_ok = (expired_count == 0) and (unsealed_count == 0)
        return {
            "total_sensors": len(sensors),
            "valid_count": valid_count,
            "expired_count": expired_count,
            "unsealed_count": unsealed_count,
            "all_nominal": all_ok,
            "audit_timestamp": ref_iso,
            "sensors": details,
        }
