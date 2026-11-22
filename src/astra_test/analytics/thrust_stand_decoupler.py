"""Multi-Axis Rocket Thrust Stand Decoupling & Alignment Engine (Gap 3).

Governing Specifications:
- AIAA S-080: Space Systems — Metallic Pressure Vessels, Pressurized Structures, and Test Stands
- ASTM E74 / ISO 376: Calibration of Force-Measuring Instruments
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Metrology & Telemetry
"""

import csv
import json
import math
from pathlib import Path
from typing import Optional, Sequence
import numpy as np

from astra_test.contracts.thrust_stand import (
    DecoupledThrustVector,
    ThrustGateCheck,
    ThrustStandCalibrationMatrix,
    ThrustStandCapacity,
    ThrustStandTare,
)


class ThrustStandDecoupler:
    """
    Decouples multi-component load cell strain gauge bridge voltages into true
    orthogonal forces (Fx, Fy, Fz) and moments (Mx, My, Mz) using a 6x6 calibration matrix.
    Handles static tare removal, temperature drift compensation, and thrust vector misalignment.
    """

    REFERENCE_TEMP_C: float = 20.0  # Standard reference temperature for load cell calibration [°C]

    # -------------------------------------------------------------------------
    # 1. Calibration File I/O (JSON & CSV)
    # -------------------------------------------------------------------------
    @classmethod
    def load_matrix_from_json(cls, file_or_path: str | Path) -> ThrustStandCalibrationMatrix:
        """Loads and validates a 6x6 calibration matrix from a JSON file or JSON string."""
        path = Path(file_or_path)
        if path.is_file():
            with open(path, "r", encoding="utf-8") as fp:
                data = json.load(fp)
        else:
            data = json.loads(str(file_or_path))

        return ThrustStandCalibrationMatrix.model_validate(data)

    @classmethod
    def load_matrix_from_csv(
        cls,
        file_path: str | Path,
        calibration_id: str,
        stand_id: str = "STAND-01",
        load_cell_serial: str = "LC-6DOF-GENERIC",
        certificate_id: str = "CERT-TRACEABLE",
        nominal_excitation_v: float = 10.0,
        sensitivity_unit: str = "N_per_mV_V",
        capacity: Optional[ThrustStandCapacity] = None,
        tc_sensitivity_pct_per_k: float = 0.0,
        tc_zero_pct_fs_per_k: float = 0.0,
    ) -> ThrustStandCalibrationMatrix:
        """Loads a 6x6 calibration matrix from a clean CSV table."""
        path = Path(file_path)
        if not path.is_file():
            raise FileNotFoundError(f"Calibration matrix CSV not found: {path}")

        matrix_rows: list[list[float]] = []
        with open(path, "r", encoding="utf-8") as fp:
            reader = csv.reader(fp)
            for row in reader:
                cleaned = [cell.strip() for cell in row if cell.strip()]
                if not cleaned:
                    continue
                # Case A: row has a label in cleaned[0] (e.g. 'Fx') followed by 6 numbers in cleaned[1:7]
                if len(cleaned) >= 7:
                    try:
                        row_floats = [float(cell) for cell in cleaned[1:7]]
                        matrix_rows.append(row_floats)
                        continue
                    except ValueError:
                        pass  # Header row like ['Axis', 'V1_CH1', ...]

                # Case B: row has 6 numbers directly (cleaned[0:6])
                if len(cleaned) >= 6:
                    try:
                        row_floats = [float(cell) for cell in cleaned[:6]]
                        matrix_rows.append(row_floats)
                        continue
                    except ValueError:
                        pass  # Header row

        if len(matrix_rows) != 6:
            raise ValueError(f"CSV matrix must yield exactly 6 rows, found {len(matrix_rows)}.")

        return ThrustStandCalibrationMatrix(
            calibration_id=calibration_id,
            stand_id=stand_id,
            load_cell_serial=load_cell_serial,
            certificate_id=certificate_id,
            matrix=matrix_rows,
            nominal_excitation_v=nominal_excitation_v,
            sensitivity_unit=sensitivity_unit,
            capacity=capacity,
            tc_sensitivity_pct_per_k=tc_sensitivity_pct_per_k,
            tc_zero_pct_fs_per_k=tc_zero_pct_fs_per_k,
        )

    @classmethod
    def export_matrix_to_json(cls, matrix: ThrustStandCalibrationMatrix, file_path: str | Path) -> None:
        """Exports a ThrustStandCalibrationMatrix to a JSON file."""
        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fp:
            json.dump(matrix.model_dump(), fp, indent=2)

    @classmethod
    def export_matrix_to_csv(cls, matrix: ThrustStandCalibrationMatrix, file_path: str | Path) -> None:
        """Exports a 6x6 matrix to standard CSV with standard column/row headers."""
        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        headers = ["Axis", "V1_CH1", "V2_CH2", "V3_CH3", "V4_CH4", "V5_CH5", "V6_CH6"]
        axis_names = ["Fx", "Fy", "Fz", "Mx", "My", "Mz"]
        with open(path, "w", newline="", encoding="utf-8") as fp:
            writer = csv.writer(fp)
            writer.writerow(headers)
            for name, row in zip(axis_names, matrix.matrix):
                writer.writerow([name] + [f"{val:.8e}" for val in row])

    # -------------------------------------------------------------------------
    # 2. Tare Capture
    # -------------------------------------------------------------------------
    @classmethod
    def capture_tare(
        cls,
        voltages: Sequence[float],
        excitation_v: float = 10.0,
        tare_id: str = "TARE-PREFIRE-01",
        notes: Optional[str] = None,
    ) -> ThrustStandTare:
        """Captures a baseline static tare voltage vector."""
        if len(voltages) != 6:
            raise ValueError(f"Tare vector must have exactly 6 values, got {len(voltages)}.")
        return ThrustStandTare(
            tare_id=tare_id,
            raw_tare_voltages_v=[float(x) for x in voltages],
            excitation_voltage_v=float(excitation_v),
            notes=notes,
        )

    # -------------------------------------------------------------------------
    # 3. Decoupling Computations
    # -------------------------------------------------------------------------
    @classmethod
    def decouple_instantaneous(
        cls,
        voltages: Sequence[float],
        calibration: ThrustStandCalibrationMatrix,
        tare: Optional[ThrustStandTare] = None,
        excitation_v: Optional[float] = None,
        temp_ambient_c: Optional[float] = None,
    ) -> DecoupledThrustVector:
        """
        Decouples an instantaneous 6-component bridge voltage sample into forces and moments.
        """
        gates: list[ThrustGateCheck] = []

        # Gate G-THRUST-01: Input Length & Finiteness
        n_vals = len(voltages) if voltages is not None else 0
        finite_v = (n_vals == 6) and all(isinstance(x, (int, float)) and np.isfinite(x) for x in voltages)
        gates.append(
            ThrustGateCheck(
                gate_id="G-THRUST-01",
                gate_name="Input Voltage Finiteness & Count",
                passed=finite_v,
                detail=f"6 finite voltages provided" if finite_v else f"Invalid voltage vector (len={n_vals}).",
            )
        )

        # Gate G-THRUST-02: Excitation Voltage Positivity
        exc = excitation_v or calibration.nominal_excitation_v
        exc_ok = not math.isnan(exc) and not math.isinf(exc) and exc > 0.0
        gates.append(
            ThrustGateCheck(
                gate_id="G-THRUST-02",
                gate_name="Excitation Voltage Positivity",
                passed=exc_ok,
                detail=f"V_exc={exc:.2f} V" if exc_ok else "Excitation voltage non-positive or non-finite.",
            )
        )

        # Gate G-THRUST-03: Matrix Condition Number
        c_mat = np.array(calibration.matrix, dtype=np.float64)
        cond = float(np.linalg.cond(c_mat))
        cond_ok = cond < 1e8
        gates.append(
            ThrustGateCheck(
                gate_id="G-THRUST-03",
                gate_name="Matrix Invertibility & Condition Number",
                passed=cond_ok,
                detail=f"Condition number={cond:.2e} (< 1e8)" if cond_ok else f"Matrix poorly conditioned (cond={cond:.2e}).",
            )
        )

        if not (finite_v and exc_ok and cond_ok):
            return DecoupledThrustVector(
                fx_lateral_n=0.0,
                fy_lateral_n=0.0,
                fz_axial_thrust_n=0.0,
                mx_moment_nm=0.0,
                my_moment_nm=0.0,
                mz_moment_nm=0.0,
                f_side_resultant_n=0.0,
                m_lateral_resultant_nm=0.0,
                thrust_misalignment_deg=0.0,
                overcapacity_warning=False,
                gates=gates,
                all_gates_passed=False,
            )

        # Convert raw voltages to normalized signal [mV/V]
        # S_i = (V_i / V_exc) * 1000
        v_arr = np.array(voltages, dtype=np.float64)
        s_arr = (v_arr / exc) * 1000.0  # in mV/V

        # Subtract tare offset if present
        if tare is not None:
            tare_exc = tare.excitation_voltage_v or exc
            s_tare = (np.array(tare.raw_tare_voltages_v, dtype=np.float64) / tare_exc) * 1000.0
            delta_s = s_arr - s_tare
        else:
            delta_s = s_arr

        # Apply Temperature Coefficient of Sensitivity (TCS) compensation if temperature given
        if temp_ambient_c is not None and calibration.tc_sensitivity_pct_per_k != 0.0:
            delta_t_k = temp_ambient_c - cls.REFERENCE_TEMP_C
            temp_scale = 1.0 + (calibration.tc_sensitivity_pct_per_k / 100.0) * delta_t_k
            effective_mat = c_mat / max(temp_scale, 0.5)
        else:
            effective_mat = c_mat

        # Decouple: [Fx, Fy, Fz, Mx, My, Mz] = C * delta_S
        loads = effective_mat @ delta_s
        fx, fy, fz, mx, my, mz = (float(loads[i]) for i in range(6))

        # Resultants
        f_side = float(math.sqrt(fx**2 + fy**2))
        m_lat = float(math.sqrt(mx**2 + my**2))

        # Thrust vector misalignment angle theta = atan2(F_side, |Fz|) in degrees
        theta_rad = math.atan2(f_side, max(abs(fz), 1e-6))
        theta_deg = float(math.degrees(theta_rad))

        # Capacity checks
        overcapacity = False
        fz_util = None
        f_side_util = None

        if calibration.capacity is not None:
            cap = calibration.capacity
            fz_util = (abs(fz) / cap.fz_max_n) * 100.0
            f_side_max = math.sqrt(cap.fx_max_n**2 + cap.fy_max_n**2)
            f_side_util = (f_side / f_side_max) * 100.0

            overcapacity = bool(
                abs(fx) > cap.fx_max_n
                or abs(fy) > cap.fy_max_n
                or abs(fz) > cap.fz_max_n
                or abs(mx) > cap.mx_max_nm
                or abs(my) > cap.my_max_nm
                or abs(mz) > cap.mz_max_nm
            )

        # Gate G-THRUST-04: Full-Scale Safety Limit
        gates.append(
            ThrustGateCheck(
                gate_id="G-THRUST-04",
                gate_name="Load Cell Capacity Envelope",
                passed=not overcapacity,
                detail="All forces and moments within rated capacity"
                if not overcapacity
                else "Force/moment exceeds 100% rated capacity! (Overload Warning)",
            )
        )

        all_passed = all(g.passed for g in gates)

        return DecoupledThrustVector(
            fx_lateral_n=fx,
            fy_lateral_n=fy,
            fz_axial_thrust_n=fz,
            mx_moment_nm=mx,
            my_moment_nm=my,
            mz_moment_nm=mz,
            f_side_resultant_n=f_side,
            m_lateral_resultant_nm=m_lat,
            thrust_misalignment_deg=theta_deg,
            fz_capacity_utilization_pct=fz_util,
            f_side_capacity_utilization_pct=f_side_util,
            overcapacity_warning=overcapacity,
            gates=gates,
            all_gates_passed=all_passed,
        )

    @classmethod
    def decouple_arrays(
        cls,
        voltages_6xN: np.ndarray,
        calibration: ThrustStandCalibrationMatrix,
        tare: Optional[ThrustStandTare] = None,
        excitation_v: float = 10.0,
        temp_ambient_c: Optional[float] = None,
    ) -> dict[str, np.ndarray]:
        """
        Vectorized high-throughput decoupling for an entire hot-fire run.
        Expects voltages_6xN shape (6, N).
        """
        if voltages_6xN.shape[0] != 6:
            raise ValueError(f"Array must have shape (6, N), got {voltages_6xN.shape}.")

        c_mat = np.array(calibration.matrix, dtype=np.float64)
        s_arr = (voltages_6xN / excitation_v) * 1000.0  # in mV/V

        if tare is not None:
            tare_exc = tare.excitation_voltage_v or excitation_v
            s_tare = (np.array(tare.raw_tare_voltages_v, dtype=np.float64)[:, None] / tare_exc) * 1000.0
            delta_s = s_arr - s_tare
        else:
            delta_s = s_arr

        if temp_ambient_c is not None and calibration.tc_sensitivity_pct_per_k != 0.0:
            delta_t_k = temp_ambient_c - cls.REFERENCE_TEMP_C
            temp_scale = 1.0 + (calibration.tc_sensitivity_pct_per_k / 100.0) * delta_t_k
            effective_mat = c_mat / max(temp_scale, 0.5)
        else:
            effective_mat = c_mat

        # Decouple: loads shape is (6, N)
        loads = effective_mat @ delta_s

        fx = loads[0]
        fy = loads[1]
        fz = loads[2]
        mx = loads[3]
        my = loads[4]
        mz = loads[5]

        f_side = np.sqrt(fx**2 + fy**2)
        m_lat = np.sqrt(mx**2 + my**2)
        theta_deg = np.degrees(np.arctan2(f_side, np.maximum(np.abs(fz), 1e-6)))

        return {
            "fx_lateral_n": fx,
            "fy_lateral_n": fy,
            "fz_axial_thrust_n": fz,
            "mx_moment_nm": mx,
            "my_moment_nm": my,
            "mz_moment_nm": mz,
            "f_side_resultant_n": f_side,
            "m_lateral_resultant_nm": m_lat,
            "thrust_misalignment_deg": theta_deg,
        }
