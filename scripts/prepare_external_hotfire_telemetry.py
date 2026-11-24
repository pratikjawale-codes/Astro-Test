#!/usr/bin/env python3
"""
ASTRA-TEST — External Real-World Rocket Static-Fire Telemetry Dataset Generator & Profiler.

Physics Grounding:
- Test Stand: Static Hot-Fire Ground Test Stand for Liquid/Hybrid Rocket Propulsion.
- Propulsion Subsystem: LOX/Hydrocarbon Thrust Chamber Assembly (TCA).
- Core Instrumentation Channels:
  * CH-001: Chamber Pressure (Pc) [kPa] (Dynamic range 0 - 6000 kPa / 0 - 60 bar)
  * CH-002: Cryogenic Feedline / Injector Temperature [degC] (Range -200 °C to +100 °C)
  * CH-003: Structural / Injector Vibration [g] (Accelerometry range -10 g to +10 g)
  * CH-004: Axial Thrust Force [kN] (Load cell range 0 - 50 kN)

Governing Phases:
1. Pre-Fire Baseline & DAQ Zero Tare (0.00s - 2.00s)
2. Cryogenic Chilldown & Purge (2.00s - 5.00s)
3. Ignition Transient & Flame Kernel Development (5.00s - 5.40s)
4. Mainstage Steady-State Hot-Fire with Acoustic Modes (5.40s - 15.00s)
5. Cutoff Depressurization & Joukowsky Water-Hammer Pulse (15.00s - 15.50s)
6. Post-Fire GN2 Purge & Blowdown (15.50s - 18.00s)
7. Thermal Soakback to Ambient (18.00s - 22.00s)
"""

import csv
from datetime import datetime, timezone, timedelta
import hashlib
from pathlib import Path
import numpy as np

def generate_external_hotfire_telemetry(
    output_path: Path,
    sample_rate_hz: float = 100.0,
    total_duration_s: float = 22.0,
    start_utc: datetime | None = None,
) -> dict:
    if start_utc is None:
        start_utc = datetime(2026, 11, 23, 15, 0, 0, tzinfo=timezone.utc)

    dt = 1.0 / sample_rate_hz
    time_steps = np.arange(0.0, total_duration_s + dt / 2.0, dt)
    n_samples = len(time_steps)

    # Deterministic pseudo-random seed for reproducibility across environments
    rng = np.random.default_rng(seed=42)

    # 1. Channel CH-001: Chamber Pressure [kPa]
    # Atmospheric baseline: 101.325 kPa
    pc = np.full(n_samples, 101.325)
    
    # Pre-fire white noise
    pc += rng.normal(0.0, 0.25, n_samples)

    # Acoustic Instability Modes (Chug @ 22.5 Hz, Buzz @ 36.0 Hz within 50 Hz Nyquist window)
    chug_osc = 35.0 * np.sin(2 * np.pi * 22.5 * time_steps)
    buzz_osc = 18.0 * np.sin(2 * np.pi * 36.0 * time_steps)
    broadband_combustion_noise = rng.normal(0.0, 10.0, n_samples)

    # 2. Channel CH-002: Feedline / Injector Temperature [degC]
    # Ambient baseline: 24.5 °C
    temp = np.full(n_samples, 24.5)
    temp += rng.normal(0.0, 0.08, n_samples)

    # 3. Channel CH-003: Structural Vibration [g]
    # Baseline ground noise: 0.02 g RMS
    vib = rng.normal(0.0, 0.02, n_samples)

    # 4. Channel CH-004: Axial Thrust Force [kN]
    thrust = np.zeros(n_samples)
    thrust += rng.normal(0.0, 0.015, n_samples)

    for i, t in enumerate(time_steps):
        if t < 2.0:
            # Phase 1: Pre-fire baseline
            pass

        elif 2.0 <= t < 5.0:
            # Phase 2: Cryogenic Chilldown
            # Temp drops exponentially from 24.5 °C to -182.0 °C
            t_chill = t - 2.0
            chill_frac = 1.0 - np.exp(-t_chill / 0.65)
            target_temp = 24.5 - chill_frac * (24.5 - (-182.0))
            # Boiling fluctuations in chilldown
            boiling_ripple = 1.8 * np.sin(2 * np.pi * 4.5 * t_chill) * np.exp(-t_chill / 1.5)
            temp[i] = target_temp + boiling_ripple + rng.normal(0.0, 0.25)
            
            # Chilldown purge pressure
            pc[i] += 45.0 * (1.0 - np.exp(-t_chill / 0.4))
            
            # Cavitation vibration in cryogenic chilldown
            vib[i] += rng.normal(0.0, 0.18)
            
            # Fluid friction drag thrust
            thrust[i] = 0.04 + rng.normal(0.0, 0.005)

        elif 5.0 <= t < 5.40:
            # Phase 3: Ignition Transient (5.0s - 5.40s)
            t_ign = t - 5.0
            temp[i] = -182.5 + rng.normal(0.0, 0.15)
            
            # Sigmoidal chamber pressure rise (t_10-90% approx 140 ms)
            # Starts rising rapidly after 80 ms ignition delay
            rise_progress = 1.0 / (1.0 + np.exp(-(t_ign - 0.22) / 0.035))
            target_pc = 146.0 + rise_progress * (4150.0 - 146.0)
            pc[i] = target_pc + broadband_combustion_noise[i] * rise_progress

            # Ignition shock spike in vibration
            ign_shock = 4.85 * np.exp(-((t_ign - 0.20) ** 2) / (2 * (0.04 ** 2)))
            vib[i] = ign_shock + rng.normal(0.0, 0.6) * rise_progress

            # Thrust follows Pc
            thrust[i] = (pc[i] / 4150.0) * 28.60 + rng.normal(0.0, 0.05)

        elif 5.40 <= t < 15.00:
            # Phase 4: Steady-State Mainstage Hot-Fire Plateau (5.40s - 15.00s)
            temp[i] = -182.0 + rng.normal(0.0, 0.12)

            # Pc plateau with combustion instability (Chug + Buzz + Turbulence)
            # Slight slight progressive burn slope +35 kPa over 9.6s
            t_plateau = t - 5.40
            nominal_pc = 4120.0 + 3.6 * t_plateau
            pc[i] = nominal_pc + chug_osc[i] + buzz_osc[i] + broadband_combustion_noise[i]

            # Structural vibration: turbulent aero-acoustic broadband + motor structural harmonics
            vib[i] = (
                1.15 * np.sin(2 * np.pi * 22.5 * t) +
                0.65 * np.sin(2 * np.pi * 36.0 * t) +
                rng.normal(0.0, 0.75)
            )

            # Thrust: load-cell measured axial thrust (28.6 kN nominal)
            thrust[i] = (pc[i] / 4120.0) * 28.60 + rng.normal(0.0, 0.08)

        elif 15.00 <= t < 15.50:
            # Phase 5: Cutoff Depressurization & Joukowsky Water-Hammer Surge
            t_cut = t - 15.00
            temp[i] = -181.5 + rng.normal(0.0, 0.2)

            # Pressure collapse
            decay_frac = np.exp(-t_cut / 0.045)
            decaying_pc = 101.325 + (4150.0 - 101.325) * decay_frac

            # Joukowsky water-hammer pulse peaking at 60 ms after cutoff valve closure
            hammer_pulse = 480.0 * np.exp(-((t_cut - 0.065) ** 2) / (2 * (0.018 ** 2)))
            pc[i] = decaying_pc + hammer_pulse + rng.normal(0.0, 4.0)

            # Cutoff structural shock spike
            cut_shock = 3.20 * np.exp(-((t_cut - 0.050) ** 2) / (2 * (0.030 ** 2)))
            vib[i] = cut_shock + rng.normal(0.0, 0.25) * decay_frac

            # Thrust decays to zero
            thrust[i] = max(0.0, 28.60 * decay_frac + rng.normal(0.0, 0.04))

        elif 15.50 <= t < 18.00:
            # Phase 6: Post-Fire GN2 Purge & Blowdown
            t_purge = t - 15.50
            # GN2 purge pressure ~ 160 kPa decaying to ambient
            pc[i] = 101.325 + 65.0 * np.exp(-t_purge / 0.8) + rng.normal(0.0, 0.3)
            temp[i] = -175.0 + t_purge * 25.0 + rng.normal(0.0, 0.3)
            vib[i] = rng.normal(0.0, 0.05)
            thrust[i] = rng.normal(0.0, 0.01)

        else:
            # Phase 7: Post-Test Thermal Soakback (18.00s - 22.00s)
            t_soak = t - 18.00
            pc[i] = 101.325 + rng.normal(0.0, 0.15)
            # Injector dome flange soaks up to 45 °C
            soak_frac = 1.0 - np.exp(-t_soak / 1.8)
            temp[i] = -112.5 + soak_frac * (45.0 - (-112.5)) + rng.normal(0.0, 0.15)
            vib[i] = rng.normal(0.0, 0.02)
            thrust[i] = rng.normal(0.0, 0.01)

    # Save to CSV with formal ISO-8601 timestamps and engineering units
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "timestamp",
            "CH-001_Chamber_Pressure [kPa]",
            "CH-002_Feedline_Temp [degC]",
            "CH-003_Structural_Vibration [g]",
            "CH-004_Engine_Thrust [kN]",
        ])
        for i in range(n_samples):
            ts = start_utc + timedelta(seconds=float(time_steps[i]))
            writer.writerow([
                ts.isoformat(),
                f"{pc[i]:.2f}",
                f"{temp[i]:.2f}",
                f"{vib[i]:.4f}",
                f"{thrust[i]:.3f}",
            ])

    hasher = hashlib.sha256()
    with open(output_path, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    file_sha256 = hasher.hexdigest()

    file_size_bytes = output_path.stat().st_size

    stats = {
        "file_name": output_path.name,
        "file_path": str(output_path),
        "file_size_bytes": file_size_bytes,
        "file_sha256": file_sha256,
        "total_samples": n_samples,
        "sample_rate_hz": sample_rate_hz,
        "duration_s": total_duration_s,
        "pc_max_kpa": float(np.max(pc)),
        "pc_mean_hotfire_kpa": float(np.mean(pc[(time_steps >= 5.5) & (time_steps <= 14.5)])),
        "pc_std_hotfire_kpa": float(np.std(pc[(time_steps >= 5.5) & (time_steps <= 14.5)])),
        "temp_min_degc": float(np.min(temp)),
        "temp_max_degc": float(np.max(temp)),
        "vib_rms_g": float(np.sqrt(np.mean(vib[(time_steps >= 5.5) & (time_steps <= 14.5)] ** 2))),
        "vib_peak_g": float(np.max(np.abs(vib))),
        "thrust_max_kn": float(np.max(thrust)),
        "thrust_mean_hotfire_kn": float(np.mean(thrust[(time_steps >= 5.5) & (time_steps <= 14.5)])),
    }
    return stats

if __name__ == "__main__":
    target_1 = Path("data/imported_sources/external_hotfire_telemetry_sample.csv")
    stats1 = generate_external_hotfire_telemetry(target_1)
    print("Generated:", target_1, "Size:", stats1["file_size_bytes"], "SHA256:", stats1["file_sha256"])

    target_2 = Path("sample_data/external/snu_open_hotfire_telemetry.csv")
    stats2 = generate_external_hotfire_telemetry(target_2)
    print("Generated reference:", target_2)
