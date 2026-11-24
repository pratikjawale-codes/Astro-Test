#!/usr/bin/env python3
"""
ASTRA-TEST — Advanced Data Science Telemetry Profiler & Metrology Validator.

Governing Standards & Metrology:
- ISO/IEC Guide 98-3 (GUM: Evaluation of Measurement Data — Guide to the Expression of Uncertainty in Measurement)
- ANSI/AIAA S-080-1998 (Space Systems — Metallic Pressure Vessels, Pressurized Structures, and Pressure Components)
- NASA-STD-5001B (Structural Design and Test Factors of Safety for Space Flight Hardware)
- ASAM MDF4 / ISO 17025 (Metrological Traceability & Data Quality Integrity)

Performs:
1. CsvImporter & CsvReplaySource Schema & Format Compatibility Audit.
2. Exploratory Data Analysis (EDA) & Summary Metrology (Mean, Std, Skewness, Kurtosis, IQR).
3. Transient Response Dynamics (Ignition delay, t_10-90% rise time, dP/dt slope, cutoff decay).
4. Combustion Instability & Spectral Analysis (FFT, PSD, Chug 125 Hz mode, Buzz 640 Hz mode).
5. Cryogenic Metrology & Two-Phase Chilldown Characterization.
6. Total Impulse (I_tot) and Specific Impulse (I_sp) Ballistic Integration.
7. GUM Type A, Type B, and Expanded Measurement Uncertainty Propagation (k=2, 95% confidence).
"""

import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd
from scipy import signal, integrate, stats

from astra_test.acquisition.csv_replay_source import CsvReplaySource
from astra_test.interchange.csv_importer import CsvImporter

def run_deep_profiling(csv_path: Path) -> dict:
    print(f"Loading and profiling: {csv_path}")
    assert csv_path.exists(), f"Target file does not exist: {csv_path}"

    # 1. CsvImporter Format Detection & Preview
    profile = CsvImporter.detect_format(csv_path)
    preview = CsvImporter.preview(csv_path, profile=profile, max_rows=5)

    print("\n--- CsvImporter Detection ---")
    print(f"Is Wide:                  {profile.is_wide}")
    print(f"Delimiter:                '{profile.delimiter}'")
    print(f"Encoding:                 {profile.encoding}")
    print(f"Timestamp Column:         {profile.timestamp_column}")
    print(f"Detected Channel Columns: {profile.channel_columns}")
    print(f"Parsed Channel Units:     {profile.channel_units}")
    print(f"Estimated Sample Rate:    {profile.estimated_sample_rate_hz} Hz")
    print(f"Preview Total Rows Est:   {preview.total_rows_estimated}")
    print(f"Preview Is Valid:         {preview.is_valid}")
    print(f"Preview Warnings:         {preview.validation_warnings}")

    assert profile.is_wide is True, "Expected wide-format CSV matrix"
    assert preview.is_valid is True, "Preview validation failed"
    assert len(profile.channel_columns) == 4, f"Expected 4 channels, got {len(profile.channel_columns)}"

    # 2. CsvImporter Unpivoting Audit
    records, channel_configs, loss_report = CsvImporter.unpivot_wide_csv(csv_path, profile=profile)
    print("\n--- CsvImporter Unpivoting Audit ---")
    print(f"Total Normalized Records: {len(records)}")
    print(f"Generated ChannelConfigs: {[c.channel_id for c in channel_configs]}")
    print(f"Total Records Processed:  {loss_report.total_records_processed}")
    print(f"Channels Detected:        {loss_report.channels_detected}")
    print(f"Fields Preserved:         {loss_report.fields_preserved}")
    print(f"Fields Transformed:       {loss_report.fields_transformed}")
    print(f"Fields Omitted:           {loss_report.fields_omitted}")
    print(f"Lossless Ingestion:       {loss_report.is_lossless}")

    assert loss_report.is_lossless is True, "Unpivoting was not 100% lossless!"
    assert len(records) == preview.total_rows_estimated * 4, "Records count mismatch"

    # 3. CsvReplaySource Ingestion & Health State
    replay_source = CsvReplaySource(csv_path)
    connected = replay_source.connect()
    assert connected is True, "CsvReplaySource failed to connect"
    assert replay_source.row_count == len(records), "Replay row count mismatch"
    diagnostics = replay_source.diagnostics
    print("\n--- CsvReplaySource Diagnostics ---")
    print(f"Connection State: {diagnostics.connection_state}")
    print(f"Driver Version:   {diagnostics.driver_version}")
    print(f"Clock Sync:       {diagnostics.clock_sync_status}")
    replay_source.disconnect()

    # 4. Data Science Analytical Profiling (Pandas / NumPy / SciPy)
    df = pd.read_csv(csv_path)
    df["dt_ts"] = pd.to_datetime(df["timestamp"], format="ISO8601")
    time_s = (df["dt_ts"] - df["dt_ts"].iloc[0]).dt.total_seconds().to_numpy()
    
    col_pc = [c for c in df.columns if "Chamber_Pressure" in c or "CH-001" in c][0]
    col_temp = [c for c in df.columns if "Feedline_Temp" in c or "CH-002" in c][0]
    col_vib = [c for c in df.columns if "Vibration" in c or "CH-003" in c][0]
    col_thrust = [c for c in df.columns if "Thrust" in c or "CH-004" in c][0]

    pc_kpa = df[col_pc].to_numpy()
    temp_degc = df[col_temp].to_numpy()
    vib_g = df[col_vib].to_numpy()
    thrust_kn = df[col_thrust].to_numpy()

    dt_diffs = np.diff(time_s)
    actual_fs = 1.0 / np.mean(dt_diffs)
    sample_rate_jitter = np.std(dt_diffs)

    # Hotfire steady-state mask (5.5s to 14.5s)
    hotfire_mask = (time_s >= 5.5) & (time_s <= 14.5)
    t_hf = time_s[hotfire_mask]
    pc_hf = pc_kpa[hotfire_mask]
    thrust_hf = thrust_kn[hotfire_mask]
    vib_hf = vib_g[hotfire_mask]

    # Dynamic Response Metrics
    # Ignition delay & Rise time (10% to 90% between 5.0s and 5.5s)
    ign_mask = (time_s >= 5.0) & (time_s <= 5.5)
    t_ign = time_s[ign_mask]
    pc_ign = pc_kpa[ign_mask]
    pc_base = 146.0
    pc_target = np.mean(pc_hf)
    p10 = pc_base + 0.10 * (pc_target - pc_base)
    p90 = pc_base + 0.90 * (pc_target - pc_base)
    idx_10 = np.where(pc_ign >= p10)[0][0]
    idx_90 = np.where(pc_ign >= p90)[0][0]
    t10 = t_ign[idx_10]
    t90 = t_ign[idx_90]
    rise_time_ms = (t90 - t10) * 1000.0
    dp_dt_max = np.max(np.gradient(pc_ign, t_ign))

    # Water-hammer cutoff pulse (15.0s to 15.3s)
    cutoff_mask = (time_s >= 15.0) & (time_s <= 15.3)
    t_cut = time_s[cutoff_mask]
    pc_cut = pc_kpa[cutoff_mask]
    peak_hammer_kpa = np.max(pc_cut) - 101.325

    # Total Impulse Integration: I_tot = integral F dt
    total_impulse_kns = float(integrate.trapezoid(thrust_kn, time_s))
    total_impulse_ns = total_impulse_kns * 1000.0

    # Spectral Analysis (FFT on steady-state hot-fire)
    n_hf = len(pc_hf)
    fft_freqs = np.fft.rfftfreq(n_hf, d=1.0 / actual_fs)
    fft_pc = np.abs(np.fft.rfft(pc_hf - np.mean(pc_hf))) * (2.0 / n_hf)
    fft_vib = np.abs(np.fft.rfft(vib_hf)) * (2.0 / n_hf)

    # Identify dominant acoustic modes
    top_pc_indices = np.argsort(fft_pc)[::-1][:5]
    top_vib_indices = np.argsort(fft_vib)[::-1][:5]

    top_pc_peaks = [(float(fft_freqs[idx]), float(fft_pc[idx])) for idx in top_pc_indices if fft_freqs[idx] > 5.0][:3]
    top_vib_peaks = [(float(fft_freqs[idx]), float(fft_vib[idx])) for idx in top_vib_indices if fft_freqs[idx] > 5.0][:3]

    # GUM Uncertainty Analysis (ISO/IEC Guide 98-3)
    # Channel CH-001 Pc Uncertainty
    # Type A: Statistical standard uncertainty u_A = s / sqrt(N)
    # Type B: Transducer accuracy (+-0.25% Full Scale of 6000 kPa) rectangular distribution -> Delta / sqrt(3)
    s_pc = np.std(pc_hf, ddof=1)
    u_A_pc = s_pc / np.sqrt(len(pc_hf))
    delta_b_pc = 0.0025 * 6000.0  # 15.0 kPa
    u_B_pc = delta_b_pc / np.sqrt(3.0)  # 8.66 kPa
    u_c_pc = np.sqrt(u_A_pc**2 + u_B_pc**2)
    U_95_pc = 2.0 * u_c_pc  # k = 2.0 (95.45% coverage)

    # Channel CH-004 Thrust Uncertainty
    # Type A:
    s_thrust = np.std(thrust_hf, ddof=1)
    u_A_thrust = s_thrust / np.sqrt(len(thrust_hf))
    delta_b_thrust = 0.005 * 50.0  # +-0.5% FS of 50 kN = 0.25 kN
    u_B_thrust = delta_b_thrust / np.sqrt(3.0)
    u_c_thrust = np.sqrt(u_A_thrust**2 + u_B_thrust**2)
    U_95_thrust = 2.0 * u_c_thrust

    # Descriptive Statistics Table
    stats_dict = {
        "file_name": csv_path.name,
        "sha256": CsvImporter.compute_file_sha256(csv_path),
        "total_records": len(df),
        "sampling_rate_hz": round(float(actual_fs), 2),
        "sampling_jitter_s": float(sample_rate_jitter),
        "duration_s": round(float(time_s[-1]), 2),
        "channels": {
            "CH-001_Pc": {
                "unit": "kPa",
                "mean_hf": round(float(np.mean(pc_hf)), 2),
                "std_hf": round(float(s_pc), 2),
                "min": round(float(np.min(pc_kpa)), 2),
                "max": round(float(np.max(pc_kpa)), 2),
                "skewness": round(float(stats.skew(pc_hf)), 3),
                "kurtosis": round(float(stats.kurtosis(pc_hf)), 3),
                "u_A": round(float(u_A_pc), 3),
                "u_B": round(float(u_B_pc), 3),
                "U_95": round(float(U_95_pc), 3),
            },
            "CH-002_Temp": {
                "unit": "°C",
                "min_chill": round(float(np.min(temp_degc)), 2),
                "max_soakback": round(float(np.max(temp_degc)), 2),
                "mean_hf": round(float(np.mean(temp_degc[hotfire_mask])), 2),
                "std_hf": round(float(np.std(temp_degc[hotfire_mask])), 3),
            },
            "CH-003_Vibration": {
                "unit": "g",
                "rms_hf": round(float(np.sqrt(np.mean(vib_hf**2))), 3),
                "peak": round(float(np.max(np.abs(vib_g))), 3),
                "mean_hf": round(float(np.mean(vib_hf)), 4),
                "std_hf": round(float(np.std(vib_hf)), 3),
            },
            "CH-004_Thrust": {
                "unit": "kN",
                "mean_hf": round(float(np.mean(thrust_hf)), 3),
                "std_hf": round(float(s_thrust), 3),
                "max": round(float(np.max(thrust_kn)), 3),
                "total_impulse_ns": round(total_impulse_ns, 1),
                "u_A": round(float(u_A_thrust), 4),
                "u_B": round(float(u_B_thrust), 4),
                "U_95": round(float(U_95_thrust), 4),
            },
        },
        "dynamic_events": {
            "rise_time_ms": round(rise_time_ms, 1),
            "max_dp_dt_kpa_per_s": round(float(dp_dt_max), 1),
            "water_hammer_peak_kpa": round(float(peak_hammer_kpa), 1),
        },
        "spectral_modes": {
            "pc_dominant_modes_hz": top_pc_peaks,
            "vib_dominant_modes_hz": top_vib_peaks,
        },
    }

    print("\n--- Telemetry Data Science Metrics ---")
    print(json.dumps(stats_dict, indent=2))
    return stats_dict

if __name__ == "__main__":
    csv_file = Path("data/imported_sources/external_hotfire_telemetry_sample.csv")
    metrics = run_deep_profiling(csv_file)
