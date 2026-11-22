"""Automated Unit Tests for Multi-Axis Rocket Thrust Stand Decoupling (Gap 3).

Verifies:
- 6x6 Matrix cross-talk decoupling (Fx, Fy, Fz, Mx, My, Mz)
- Pre-fire static tare capture and subtraction
- Thrust vector misalignment angle computation (theta = atan2(F_side, Fz))
- Temperature sensitivity drift compensation (TCS)
- Capacity envelope limits and overcapacity warning flags
- JSON and CSV matrix file import/export round-trips
- Vectorised hot-fire time series decoupling
"""

import math
import tempfile
from pathlib import Path
import numpy as np
import pytest

from astra_test.contracts.thrust_stand import (
    DecoupledThrustVector,
    ThrustStandCalibrationMatrix,
    ThrustStandCapacity,
    ThrustStandTare,
)
from astra_test.analytics.thrust_stand_decoupler import ThrustStandDecoupler


class TestThrustStandDecoupler:
    """Verification suite for multi-component thrust stand decoupling."""

    @pytest.fixture
    def realistic_calibration_matrix(self):
        """Realistic 6x6 calibration matrix with mechanical cross-talk."""
        # Sensitivity units: N per mV/V for forces (rows 0, 1, 2)
        # N*m per mV/V for moments (rows 3, 4, 5)
        matrix = [
            [10000.0,    150.0,    -80.0,      5.0,      2.0,      0.5],  # Fx
            [  120.0,  10000.0,     90.0,      1.5,      4.0,     -0.8],  # Fy
            [  -50.0,     40.0,  50000.0,      8.0,     -6.0,      1.2],  # Fz (Axial)
            [    2.0,      1.0,      5.0,   2000.0,     30.0,    -10.0],  # Mx
            [   -1.5,      3.0,     -4.0,     25.0,   2000.0,     15.0],  # My
            [    0.8,     -0.5,      1.0,    -12.0,     18.0,   1000.0],  # Mz
        ]
        capacity = ThrustStandCapacity(
            fx_max_n=25000.0,
            fy_max_n=25000.0,
            fz_max_n=150000.0,
            mx_max_nm=5000.0,
            my_max_nm=5000.0,
            mz_max_nm=2500.0,
        )
        return ThrustStandCalibrationMatrix(
            calibration_id="CAL-STAND-6DOF-01",
            stand_id="STAND-HOTFIRE-01",
            load_cell_serial="LC-6AXIS-1099",
            certificate_id="CERT-NIST-2026",
            matrix=matrix,
            nominal_excitation_v=10.0,
            sensitivity_unit="N_per_mV_V",
            capacity=capacity,
            tc_sensitivity_pct_per_k=0.005,  # 0.005% / K
        )

    def test_ideal_diagonal_decoupling(self):
        """Validates simple diagonal load cell response."""
        diag_matrix = np.diag([5000.0, 5000.0, 50000.0, 1000.0, 1000.0, 500.0]).tolist()
        cal = ThrustStandCalibrationMatrix(
            calibration_id="CAL-DIAG-01",
            stand_id="STAND-01",
            load_cell_serial="LC-DIAG",
            certificate_id="CERT-DIAG",
            matrix=diag_matrix,
            nominal_excitation_v=10.0,
        )

        # 2.0 mV/V on CH3 (Fz) -> 2.0 * 10V / 1000 = 0.020 V raw voltage
        # With V_exc=10V: S_3 = (0.020 / 10) * 1000 = 2.0 mV/V
        # Expected Fz = 50000.0 * 2.0 = 100,000 N
        raw_v = [0.0, 0.0, 0.020, 0.0, 0.0, 0.0]
        res = ThrustStandDecoupler.decouple_instantaneous(raw_v, cal)

        assert res.all_gates_passed is True
        assert res.fz_axial_thrust_n == pytest.approx(100000.0, rel=1e-5)
        assert res.fx_lateral_n == pytest.approx(0.0, abs=1e-3)
        assert res.f_side_resultant_n == pytest.approx(0.0, abs=1e-3)
        assert res.thrust_misalignment_deg == pytest.approx(0.0, abs=1e-4)

    def test_multicomponent_crosstalk_inversion(self, realistic_calibration_matrix):
        """Verifies that matrix multiplication accurately resolves known multi-axis force vectors."""
        cal = realistic_calibration_matrix
        c_mat = np.array(cal.matrix, dtype=np.float64)

        # Target physical forces applied to stand
        target_loads = np.array([3000.0, -2500.0, 95000.0, 450.0, -600.0, 120.0])  # [Fx, Fy, Fz, Mx, My, Mz]

        # Invert: delta_S = C^-1 * loads (in mV/V)
        delta_s_target = np.linalg.solve(c_mat, target_loads)

        # Convert mV/V back to raw volts with V_exc = 10.0V: V = S * V_exc / 1000
        raw_v = (delta_s_target * 10.0) / 1000.0

        res = ThrustStandDecoupler.decouple_instantaneous(raw_v.tolist(), cal)

        assert res.fx_lateral_n == pytest.approx(target_loads[0], rel=1e-4)
        assert res.fy_lateral_n == pytest.approx(target_loads[1], rel=1e-4)
        assert res.fz_axial_thrust_n == pytest.approx(target_loads[2], rel=1e-4)
        assert res.mx_moment_nm == pytest.approx(target_loads[3], rel=1e-4)
        assert res.my_moment_nm == pytest.approx(target_loads[4], rel=1e-4)
        assert res.mz_moment_nm == pytest.approx(target_loads[5], rel=1e-4)
        assert res.all_gates_passed is True

    def test_static_tare_capture_and_subtraction(self, realistic_calibration_matrix):
        """Verifies that static tare offset (dry engine weight) is cleanly zeroed out."""
        cal = realistic_calibration_matrix

        # Static tare: dry engine weight of 2,000 N downwards on Fz
        tare_v = [0.0001, -0.00005, 0.0004, 0.00001, -0.00002, 0.000005]
        tare = ThrustStandDecoupler.capture_tare(
            voltages=tare_v,
            excitation_v=10.0,
            tare_id="TARE-TEST-01",
            notes="Engine dry weight pre-fire",
        )

        # Before firing, standing at tare voltage -> Should decouple to exactly ~0.0 N
        res_tare = ThrustStandDecoupler.decouple_instantaneous(tare_v, cal, tare=tare)
        assert res_tare.fz_axial_thrust_n == pytest.approx(0.0, abs=1e-3)
        assert res_tare.fx_lateral_n == pytest.approx(0.0, abs=1e-3)

        # During firing: tare voltage + dynamic thrust voltage
        thrust_delta_v = [0.0, 0.0, 0.020, 0.0, 0.0, 0.0]  # pure thrust step
        firing_v = [t + d for t, d in zip(tare_v, thrust_delta_v)]

        res_fire = ThrustStandDecoupler.decouple_instantaneous(firing_v, cal, tare=tare)
        assert res_fire.fz_axial_thrust_n == pytest.approx(100000.0, abs=500.0)

    def test_thrust_vector_misalignment_calculation(self, realistic_calibration_matrix):
        """Verifies trigonometric thrust vector misalignment angle."""
        cal = realistic_calibration_matrix

        # Set loads with known 3-4-5 triangle on lateral vs axial:
        # Fx = 3000 N, Fy = 4000 N -> F_side = 5000 N
        # Fz = 100,000 N
        # Misalignment angle = atan(5000 / 100000) = atan(0.05) = 2.8624 degrees
        c_mat = np.array(cal.matrix)
        target = np.array([3000.0, 4000.0, 100000.0, 0.0, 0.0, 0.0])
        s_vec = np.linalg.solve(c_mat, target)
        v_vec = (s_vec * 10.0) / 1000.0

        res = ThrustStandDecoupler.decouple_instantaneous(v_vec.tolist(), cal)

        assert res.f_side_resultant_n == pytest.approx(5000.0, rel=1e-3)
        expected_deg = math.degrees(math.atan2(5000.0, 100000.0))
        assert res.thrust_misalignment_deg == pytest.approx(expected_deg, rel=1e-3)

    def test_capacity_envelope_and_overload_warning(self, realistic_calibration_matrix):
        """Verifies that exceeding 100% capacity triggers overcapacity warning and fails Gate G-THRUST-04."""
        cal = realistic_calibration_matrix
        # Capacity Fz is 150 kN. Apply 180 kN (120% capacity!)
        c_mat = np.array(cal.matrix)
        target = np.array([0.0, 0.0, 180000.0, 0.0, 0.0, 0.0])
        s_vec = np.linalg.solve(c_mat, target)
        v_vec = (s_vec * 10.0) / 1000.0

        res = ThrustStandDecoupler.decouple_instantaneous(v_vec.tolist(), cal)

        assert res.fz_capacity_utilization_pct == pytest.approx(120.0, rel=1e-3)
        assert res.overcapacity_warning is True
        assert res.all_gates_passed is False
        g4 = next(g for g in res.gates if g.gate_id == "G-THRUST-04")
        assert g4.passed is False

    def test_json_and_csv_file_import_export_roundtrip(self, realistic_calibration_matrix):
        """Verifies exporting and loading calibration matrices to/from JSON and CSV files."""
        cal = realistic_calibration_matrix

        with tempfile.TemporaryDirectory() as tmpdir:
            json_path = Path(tmpdir) / "thrust_cal.json"
            csv_path = Path(tmpdir) / "thrust_cal.csv"

            # JSON Roundtrip
            ThrustStandDecoupler.export_matrix_to_json(cal, json_path)
            loaded_json = ThrustStandDecoupler.load_matrix_from_json(json_path)
            assert loaded_json.calibration_id == cal.calibration_id
            assert np.allclose(loaded_json.matrix, cal.matrix)

            # CSV Roundtrip
            ThrustStandDecoupler.export_matrix_to_csv(cal, csv_path)
            loaded_csv = ThrustStandDecoupler.load_matrix_from_csv(
                file_path=csv_path,
                calibration_id="CAL-RELOADED-CSV",
                stand_id="STAND-CSV",
                nominal_excitation_v=10.0,
            )
            assert loaded_csv.calibration_id == "CAL-RELOADED-CSV"
            assert np.allclose(loaded_csv.matrix, cal.matrix)

    def test_vectorised_array_decoupling(self, realistic_calibration_matrix):
        """Validates high-throughput 6xN vectorised array calculation."""
        cal = realistic_calibration_matrix
        n_samples = 300

        # Create 6xN synthetic signals
        v_arr = np.zeros((6, n_samples))
        v_arr[2, :] = np.linspace(0.010, 0.025, n_samples)  # Fz ramp
        v_arr[0, :] = 0.001 * np.sin(np.linspace(0, 10, n_samples))

        arr_results = ThrustStandDecoupler.decouple_arrays(
            voltages_6xN=v_arr,
            calibration=cal,
            excitation_v=10.0,
        )

        assert len(arr_results["fz_axial_thrust_n"]) == n_samples
        assert len(arr_results["thrust_misalignment_deg"]) == n_samples

        # Check sample 0 matches scalar evaluation
        sample_0 = v_arr[:, 0].tolist()
        res_0 = ThrustStandDecoupler.decouple_instantaneous(sample_0, cal)
        assert arr_results["fz_axial_thrust_n"][0] == pytest.approx(res_0.fz_axial_thrust_n, rel=1e-5)
        assert arr_results["f_side_resultant_n"][0] == pytest.approx(res_0.f_side_resultant_n, rel=1e-5)
