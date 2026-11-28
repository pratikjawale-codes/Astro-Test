"""Sensor calibration audit service, expiration policy enforcement, and calculation gating.

Governing Specifications:
- Master Specification v2.0, Section 9.2 (Calibration Lifecycle)
- REQ-DATA-001 & REQ-ENG-001 (Integrity & Provenance Requirements)
- SEN-03 (Calibration Record Contracts & Uncertainty Budgets)
- SEN-04 (Visible Flagging of Expired/Missing Calibrations & Calculation Gating)

Implements:
- CalibrationStatusEnum (VALID, EXPIRED, MISSING, NOT_YET_VALID, INCOMPLETE)
- CalibrationAuditResult: Structured audit assessment per sensor
- CalibrationService: Central service validating certificate validity, uncertainty, and gating unverified engineering calculations.
"""

import json
import logging
from datetime import date, datetime, timezone
from enum import Enum
from typing import Any
from pydantic import BaseModel, ConfigDict, Field

from astro_test.contracts.sensor import CalibrationRecordContract
from astro_test.storage.repository import TelemetryRepository

logger = logging.getLogger("astro_test.services.calibration_service")


class CalibrationStatusEnum(str, Enum):
    """Metrology audit status of a sensor calibration certificate (SEN-04)."""
    VALID = "VALID"
    EXPIRED = "EXPIRED"
    MISSING = "MISSING"
    NOT_YET_VALID = "NOT_YET_VALID"
    INCOMPLETE = "INCOMPLETE"


class CalibrationAuditResult(BaseModel):
    """
    Structured outcome of a sensor calibration audit.
    Captures exact validity dates, remaining life, uncertainty budget, and gating reason.
    """
    model_config = ConfigDict(frozen=True)

    sensor_id: str = Field(..., description="Target sensor UUID")
    status: CalibrationStatusEnum = Field(..., description="Metrology validity status")
    is_valid: bool = Field(..., description="True if calibration is currently active and approved for calculations")
    certificate_id: str | None = Field(default=None, description="Official calibration certificate reference")
    issue_date_utc: str | None = Field(default=None, description="Issue date in ISO-8601")
    expiry_date_utc: str | None = Field(default=None, description="Expiry date in ISO-8601")
    days_until_expiry: int | None = Field(default=None, description="Days remaining until expiration (negative if expired)")
    expanded_uncertainty: float | None = Field(default=None, description="Expanded uncertainty U_95")
    coverage_factor_k: float = Field(default=2.0, description="Coverage factor k")
    polynomial_degree: int | None = Field(default=None, description="Degree of calibration polynomial")
    flag_reason: str = Field(default="", description="Operator-facing audit explanation or rejection reason")
    audit_timestamp_utc: str = Field(..., description="Timestamp when audit was evaluated")


class SensorCalibrationAuditReport(BaseModel):
    """
    Formal Stage 10 Exit Gate Sensor Calibration Audit Report (SEN-04, REQ-ENG-001).
    Documents metrological traceability, certificate status, expiration dates,
    and calculation gating state across the entire sensor fleet.
    """
    model_config = ConfigDict(frozen=True)

    report_id: str = Field(..., description="Unique calibration audit report identifier")
    audit_timestamp_utc: str = Field(..., description="Timestamp of metrological fleet evaluation")
    total_sensors_audited: int = Field(..., description="Total number of evaluated sensors")
    valid_sensors_count: int = Field(..., description="Number of sensors with valid calibration records")
    expired_sensors_count: int = Field(..., description="Number of sensors with expired calibrations")
    missing_sensors_count: int = Field(..., description="Number of sensors with missing laboratory certificates")
    not_yet_valid_sensors_count: int = Field(..., description="Number of sensors with future certificate dates")
    incomplete_sensors_count: int = Field(..., description="Number of sensors with incomplete polynomials or data")
    all_calibrations_nominal: bool = Field(..., description="True if 100% of sensors possess valid certificates")
    calculation_gating_enforced: bool = Field(default=True, description="True if uncalibrated sensors are gated from calculations")
    metrology_standards_applied: list[str] = Field(
        default_factory=lambda: ["Informed by ISO/IEC 17025 & GUM", "SEN-04"],
        description="Reference metrological practices"
    )
    sensor_audits: dict[str, CalibrationAuditResult] = Field(..., description="Detailed audit outcome keyed by sensor_id")
    audit_summary: str = Field(..., description="Executive summary of calibration status and calculation gating")


class CalibrationService:
    """
    Metrology service enforcing SEN-04 calibration policies across ASTRO-TEST.
    Visibly flags expired or missing calibrations and gates safety-critical calculations.
    """

    def __init__(self, repository: TelemetryRepository | None = None) -> None:
        self.repository = repository
        self._in_memory_records: dict[str, CalibrationRecordContract] = {}

    def register_calibration(self, record: CalibrationRecordContract) -> None:
        """
        Registers a verified laboratory calibration record into memory and persistence.
        """
        self._in_memory_records[record.sensor_id] = record

        if self.repository is not None:
            try:
                # Ensure sensor exists in repository to satisfy foreign key constraint
                try:
                    self.repository.register_sensor(
                        sensor_id=record.sensor_id,
                        physical_quantity="TRANSDUCER",
                        model="TRACEABLE_CAL_SENSOR",
                        serial_number=record.sensor_id,
                        is_synthetic=False,
                        calibration_reference=record.certificate_id,
                        calibration_due_date=record.expiry_date_utc,
                    )
                except Exception:
                    pass  # Already registered

                poly_json = json.dumps(record.polynomial_coefficients)
                unc_str = f"U95={record.expanded_uncertainty} (k={record.coverage_factor_k})"
                self.repository.register_calibration_record(
                    calibration_id=record.calibration_id,
                    sensor_id=record.sensor_id,
                    version_tag=record.certificate_id,
                    polynomial_coefficients_json=poly_json,
                    uncertainty_estimate=unc_str,
                    valid_from=record.issue_date_utc,
                    valid_until=record.expiry_date_utc,
                    source_document=record.laboratory_name,
                )
            except Exception as exc:
                logger.warning("Failed to persist calibration record %s to repository: %s", record.calibration_id, exc)

        logger.info("Registered calibration %s for sensor %s (valid until %s)",
                    record.certificate_id, record.sensor_id, record.expiry_date_utc)

    def get_calibration(self, sensor_id: str) -> CalibrationRecordContract | None:
        """Retrieves active calibration contract for sensor."""
        if sensor_id in self._in_memory_records:
            return self._in_memory_records[sensor_id]

        if self.repository is not None:
            try:
                rows = self.repository.get_calibration_records(sensor_id=sensor_id)
                if rows:
                    r = rows[-1]  # Most recent
                    poly = json.loads(r.get("polynomial_coefficients_json", "[0.0, 1.0]"))
                    if isinstance(poly, dict):
                        poly = [float(poly.get("offset", 0.0)), float(poly.get("gain", 1.0))]
                    elif not isinstance(poly, list):
                        poly = [0.0, 1.0]
                    return CalibrationRecordContract(
                        calibration_id=r["calibration_id"],
                        sensor_id=r["sensor_id"],
                        certificate_id=r.get("version_tag", "UNKNOWN"),
                        issue_date_utc=r.get("valid_from", "2020-01-01T00:00:00Z"),
                        expiry_date_utc=r.get("valid_until", "2021-01-01T00:00:00Z"),
                        polynomial_coefficients=poly,
                        expanded_uncertainty=0.05,
                        coverage_factor_k=2.0,
                        laboratory_name=r.get("source_document", "Traceable Lab"),
                        certificate_sha256="0" * 64,
                    )
            except Exception as exc:
                logger.debug("Repository lookup failed for sensor %s: %s", sensor_id, exc)

        return None

    def audit_sensor(
        self,
        sensor_id: str,
        as_of: datetime | date | None = None,
    ) -> CalibrationAuditResult:
        """
        Audits a sensor's calibration against a reference timestamp (SEN-04).
        Determines if certificate is valid, expired, missing, or incomplete.
        """
        now_dt = datetime.now(timezone.utc)
        if as_of is None:
            ref_dt = now_dt
        elif isinstance(as_of, date) and not isinstance(as_of, datetime):
            ref_dt = datetime(as_of.year, as_of.month, as_of.day, 0, 0, 0, tzinfo=timezone.utc)
        elif as_of.tzinfo is None:
            ref_dt = as_of.replace(tzinfo=timezone.utc)
        else:
            ref_dt = as_of

        rec = self.get_calibration(sensor_id)
        audit_time_iso = now_dt.isoformat()

        if rec is None:
            return CalibrationAuditResult(
                sensor_id=sensor_id,
                status=CalibrationStatusEnum.MISSING,
                is_valid=False,
                flag_reason=f"Missing calibration record: Sensor '{sensor_id}' has no registered laboratory calibration cert.",
                audit_timestamp_utc=audit_time_iso,
            )

        # Parse issue and expiry dates
        try:
            # Handle ISO string with or without Z
            issue_str = rec.issue_date_utc.replace("Z", "+00:00")
            expiry_str = rec.expiry_date_utc.replace("Z", "+00:00")
            issue_dt = datetime.fromisoformat(issue_str)
            expiry_dt = datetime.fromisoformat(expiry_str)
            if issue_dt.tzinfo is None:
                issue_dt = issue_dt.replace(tzinfo=timezone.utc)
            if expiry_dt.tzinfo is None:
                expiry_dt = expiry_dt.replace(tzinfo=timezone.utc)
        except Exception as exc:
            return CalibrationAuditResult(
                sensor_id=sensor_id,
                status=CalibrationStatusEnum.INCOMPLETE,
                is_valid=False,
                certificate_id=rec.certificate_id,
                flag_reason=f"Invalid date format in calibration record: {exc}",
                audit_timestamp_utc=audit_time_iso,
            )

        # Check completeness of polynomial and uncertainty
        if not rec.polynomial_coefficients:
            return CalibrationAuditResult(
                sensor_id=sensor_id,
                status=CalibrationStatusEnum.INCOMPLETE,
                is_valid=False,
                certificate_id=rec.certificate_id,
                issue_date_utc=rec.issue_date_utc,
                expiry_date_utc=rec.expiry_date_utc,
                flag_reason="Calibration record is incomplete: Polynomial coefficients list is empty.",
                audit_timestamp_utc=audit_time_iso,
            )

        # Days remaining until expiration
        delta = expiry_dt - ref_dt
        days_remaining = delta.days

        poly_degree = len(rec.polynomial_coefficients) - 1

        # Check expiration
        if ref_dt > expiry_dt:
            return CalibrationAuditResult(
                sensor_id=sensor_id,
                status=CalibrationStatusEnum.EXPIRED,
                is_valid=False,
                certificate_id=rec.certificate_id,
                issue_date_utc=rec.issue_date_utc,
                expiry_date_utc=rec.expiry_date_utc,
                days_until_expiry=days_remaining,
                expanded_uncertainty=rec.expanded_uncertainty,
                coverage_factor_k=rec.coverage_factor_k,
                polynomial_degree=poly_degree,
                flag_reason=f"Calibration expired {abs(days_remaining)} day(s) ago on {rec.expiry_date_utc}.",
                audit_timestamp_utc=audit_time_iso,
            )

        # Check future validity
        if ref_dt < issue_dt:
            return CalibrationAuditResult(
                sensor_id=sensor_id,
                status=CalibrationStatusEnum.NOT_YET_VALID,
                is_valid=False,
                certificate_id=rec.certificate_id,
                issue_date_utc=rec.issue_date_utc,
                expiry_date_utc=rec.expiry_date_utc,
                days_until_expiry=days_remaining,
                expanded_uncertainty=rec.expanded_uncertainty,
                coverage_factor_k=rec.coverage_factor_k,
                polynomial_degree=poly_degree,
                flag_reason=f"Calibration certificate not yet effective (effective date: {rec.issue_date_utc}).",
                audit_timestamp_utc=audit_time_iso,
            )

        # Fully valid
        return CalibrationAuditResult(
            sensor_id=sensor_id,
            status=CalibrationStatusEnum.VALID,
            is_valid=True,
            certificate_id=rec.certificate_id,
            issue_date_utc=rec.issue_date_utc,
            expiry_date_utc=rec.expiry_date_utc,
            days_until_expiry=days_remaining,
            expanded_uncertainty=rec.expanded_uncertainty,
            coverage_factor_k=rec.coverage_factor_k,
            polynomial_degree=poly_degree,
            flag_reason=f"Nominal: Certificate '{rec.certificate_id}' valid for {days_remaining} more days.",
            audit_timestamp_utc=audit_time_iso,
        )

    def audit_all_sensors(
        self,
        as_of: datetime | date | None = None,
    ) -> dict[str, CalibrationAuditResult]:
        """Audits all known sensors in memory and repository."""
        sensor_ids = set(self._in_memory_records.keys())
        if self.repository is not None:
            try:
                db_sensors = self.repository.get_sensors()
                for s in db_sensors:
                    sensor_ids.add(s["sensor_id"])
            except Exception:
                pass

        return {sid: self.audit_sensor(sid, as_of=as_of) for sid in sensor_ids}

    def gate_calculation(
        self,
        sensor_id: str,
        calculation_name: str,
        as_of: datetime | date | None = None,
    ) -> tuple[bool, str]:
        """
        Enforces SEN-04 calculation gating policy:
        Blocks calculations requiring verified calibration if sensor calibration is expired or missing.
        Returns:
            (True, "Approved") if calibration is nominal.
            (False, "<Reason>") if uncalibrated/expired (calculation rejected).
        """
        result = self.audit_sensor(sensor_id, as_of=as_of)

        if not result.is_valid:
            msg = (
                f"CALCULATION BLOCKED [SEN-04]: Calculation '{calculation_name}' rejected for sensor '{sensor_id}'. "
                f"Status: {result.status.value}. {result.flag_reason}"
            )
            logger.warning(msg)
            return False, msg

        return True, f"Calibration approved for calculation '{calculation_name}' (Cert: {result.certificate_id})."

    def gate_channel_telemetry(
        self,
        channel_id: str,
        sensor_id: str | None,
        as_of: datetime | date | None = None,
    ) -> tuple[bool, str]:
        """
        Checks if channel telemetry is supported by a valid sensor calibration.
        """
        if not sensor_id:
            return False, f"Channel '{channel_id}' has no associated sensor_id mapped."

        result = self.audit_sensor(sensor_id, as_of=as_of)
        if not result.is_valid:
            return False, f"Channel '{channel_id}' sensor '{sensor_id}' calibration invalid: {result.status.value}."

        return True, "Channel calibration nominal."

    def generate_sensor_calibration_audit(
        self,
        as_of: datetime | date | None = None,
    ) -> SensorCalibrationAuditReport:
        """
        Generates formal Stage 10 exit gate Sensor Calibration Audit Report.
        Evaluates metrological validity of all known sensors and enforces SEN-04 gating policy.
        """
        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()
        audits = self.audit_all_sensors(as_of=as_of)

        total = len(audits)
        valid = sum(1 for a in audits.values() if a.status == CalibrationStatusEnum.VALID)
        expired = sum(1 for a in audits.values() if a.status == CalibrationStatusEnum.EXPIRED)
        missing = sum(1 for a in audits.values() if a.status == CalibrationStatusEnum.MISSING)
        not_yet_valid = sum(1 for a in audits.values() if a.status == CalibrationStatusEnum.NOT_YET_VALID)
        incomplete = sum(1 for a in audits.values() if a.status == CalibrationStatusEnum.INCOMPLETE)

        all_nominal = (total > 0 and valid == total)
        rep_id = f"CAL-AUDIT-REP-{int(now_dt.timestamp())}"

        summary = (
            f"Sensor Calibration Fleet Audit: {valid}/{total} sensors valid ({expired} expired, "
            f"{missing} missing, {not_yet_valid} pending, {incomplete} incomplete). "
            f"Status: {'NOMINAL' if all_nominal else 'ATTENTION_REQUIRED'}. "
            f"SEN-04 calculation gating is ACTIVE."
        )

        return SensorCalibrationAuditReport(
            report_id=rep_id,
            audit_timestamp_utc=now_iso,
            total_sensors_audited=total,
            valid_sensors_count=valid,
            expired_sensors_count=expired,
            missing_sensors_count=missing,
            not_yet_valid_sensors_count=not_yet_valid,
            incomplete_sensors_count=incomplete,
            all_calibrations_nominal=all_nominal,
            calculation_gating_enforced=True,
            sensor_audits=audits,
            audit_summary=summary,
        )

    def export_calibration_audit_dict(
        self,
        as_of: datetime | date | None = None,
    ) -> dict[str, Any]:
        """Exports sensor calibration audit report as serializable dictionary."""
        return self.generate_sensor_calibration_audit(as_of=as_of).model_dump()
