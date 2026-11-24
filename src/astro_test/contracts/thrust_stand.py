"""Data Contracts for Multi-Axis Rocket Thrust Stand Decoupling (Gap 3).

Governing Specifications:
- AIAA S-080 / NASA-STD-5001 (Rocket Propulsion Test Stand Instrumentation)
- NIST Multi-Component Load Cell Calibration Standards (ASTM E74 / ISO 376)
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Metrology & Telemetry
"""

from datetime import datetime, timezone
from typing import Optional
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, field_validator


class ThrustStandCapacity(BaseModel):
    """Rated full-scale force and moment capacities of the multi-axis thrust stand."""
    fx_max_n: float = Field(..., gt=0.0, description="Rated lateral X force capacity [N]")
    fy_max_n: float = Field(..., gt=0.0, description="Rated lateral Y force capacity [N]")
    fz_max_n: float = Field(..., gt=0.0, description="Rated axial Z thrust capacity [N]")
    mx_max_nm: float = Field(..., gt=0.0, description="Rated roll/pitch X moment capacity [N*m]")
    my_max_nm: float = Field(..., gt=0.0, description="Rated pitch/yaw Y moment capacity [N*m]")
    mz_max_nm: float = Field(..., gt=0.0, description="Rated torsional Z moment capacity [N*m]")

    model_config = ConfigDict(frozen=True)


class ThrustStandCalibrationMatrix(BaseModel):
    """
    Traceable 6x6 decoupling calibration matrix for multi-axis thrust stands.
    Converts 6 raw bridge voltage signals [V1..V6] (or mV/V) into 3 forces [Fx, Fy, Fz]
    and 3 moments [Mx, My, Mz].
    """
    calibration_id: str = Field(..., description="Unique calibration record ID")
    stand_id: str = Field(..., description="Target test stand identifier (e.g. STAND-HOTFIRE-01)")
    load_cell_serial: str = Field(..., description="Multi-axis transducer serial number")
    certificate_id: str = Field(..., description="Traceable calibration certificate ID")
    matrix: list[list[float]] = Field(..., description="6x6 decoupling matrix elements C_ij")
    nominal_excitation_v: float = Field(default=10.0, gt=0.0, description="Nominal bridge excitation voltage [V]")
    sensitivity_unit: str = Field(default="N_per_mV_V", description="Calibration matrix sensitivity unit convention")
    capacity: Optional[ThrustStandCapacity] = Field(None, description="Rated load cell capacities")
    tc_sensitivity_pct_per_k: float = Field(default=0.0, description="Temperature coefficient of sensitivity [%/K]")
    tc_zero_pct_fs_per_k: float = Field(default=0.0, description="Temperature coefficient of zero [%FS/K]")
    calibration_date_utc: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="Date of calibration certification"
    )

    @field_validator("matrix")
    @classmethod
    def validate_matrix_shape(cls, v: list[list[float]]) -> list[list[float]]:
        if len(v) != 6:
            raise ValueError(f"Decoupling matrix must have exactly 6 rows, got {len(v)}.")
        for i, row in enumerate(v):
            if len(row) != 6:
                raise ValueError(f"Row {i} must have exactly 6 columns, got {len(row)}.")
            for val in row:
                if not np.isfinite(val):
                    raise ValueError(f"Matrix contains non-finite element in row {i}.")
        # Verify invertibility / non-singularity
        mat_arr = np.array(v, dtype=np.float64)
        det = np.linalg.det(mat_arr)
        if abs(det) < 1e-15:
            raise ValueError(f"Decoupling matrix is singular or near-singular (det={det:.3e}).")
        return v

    model_config = ConfigDict(frozen=True)


class ThrustStandTare(BaseModel):
    """Static pre-fire tare baseline offsets for zeroing dry engine weight and piping preloads."""
    tare_id: str = Field(..., description="Unique tare snapshot ID")
    raw_tare_voltages_v: list[float] = Field(..., description="6-element baseline voltage vector [V]")
    excitation_voltage_v: float = Field(default=10.0, gt=0.0, description="Excitation voltage during tare acquisition")
    timestamp_utc: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="Tare capture timestamp"
    )
    notes: Optional[str] = Field(None, description="Operator context (e.g. 'Dry engine mounted, lines preloaded')")

    @field_validator("raw_tare_voltages_v")
    @classmethod
    def validate_tare_length(cls, v: list[float]) -> list[float]:
        if len(v) != 6:
            raise ValueError(f"Tare vector must have exactly 6 elements, got {len(v)}.")
        if not all(np.isfinite(x) for x in v):
            raise ValueError("Tare vector contains non-finite values.")
        return v

    model_config = ConfigDict(frozen=True)


class ThrustGateCheck(BaseModel):
    """Physical validity check for thrust stand decoupling."""
    gate_id: str = Field(..., description="Gate identifier e.g. G-THRUST-01")
    gate_name: str = Field(..., description="Human-readable gate name")
    passed: bool = Field(..., description="True if gate condition was satisfied")
    detail: str = Field(..., description="Evaluation description or rejection reason")

    model_config = ConfigDict(frozen=True)


class DecoupledThrustVector(BaseModel):
    """Resolved 6-component decoupled forces, moments, and thrust alignment geometry."""
    # 3 Orthogonal Forces [N]
    fx_lateral_n: float = Field(..., description="Lateral force along X-axis [N]")
    fy_lateral_n: float = Field(..., description="Lateral force along Y-axis [N]")
    fz_axial_thrust_n: float = Field(..., description="Primary axial thrust along Z-axis [N]")

    # 3 Orthogonal Moments [N*m]
    mx_moment_nm: float = Field(..., description="Roll/Pitch moment about X-axis [N*m]")
    my_moment_nm: float = Field(..., description="Pitch/Yaw moment about Y-axis [N*m]")
    mz_moment_nm: float = Field(..., description="Torsional moment about Z-axis [N*m]")

    # Resolved Geometric Resultants
    f_side_resultant_n: float = Field(..., ge=0.0, description="Total lateral side force magnitude sqrt(Fx^2 + Fy^2) [N]")
    m_lateral_resultant_nm: float = Field(..., ge=0.0, description="Total lateral moment magnitude sqrt(Mx^2 + My^2) [N*m]")
    thrust_misalignment_deg: float = Field(
        ...,
        ge=0.0,
        description="Thrust vector misalignment angle relative to axial Z-axis [degrees]"
    )

    # Capacity Utilization [% of rated capacity]
    fz_capacity_utilization_pct: Optional[float] = Field(None, description="Fz / Fz_max * 100 [%]")
    f_side_capacity_utilization_pct: Optional[float] = Field(None, description="F_side / F_side_max * 100 [%]")
    overcapacity_warning: bool = Field(default=False, description="True if any channel exceeds 100% rated capacity")

    # Audit & Gates
    gates: list[ThrustGateCheck] = Field(default_factory=list, description="Verification gate audit results")
    all_gates_passed: bool = Field(..., description="True if all validity gates passed")

    model_config = ConfigDict(frozen=True)
