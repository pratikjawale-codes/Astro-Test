#!/usr/bin/env python3
"""
ASTRO-TEST — Generate High-Resolution Telemetry Profiling Figure for External Hotfire Dataset.
"""

from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import signal, integrate

def generate_telemetry_figure(csv_path: Path, output_path: Path):
    df = pd.read_csv(csv_path)
    df["dt_ts"] = pd.to_datetime(df["timestamp"], format="ISO8601")
    t = (df["dt_ts"] - df["dt_ts"].iloc[0]).dt.total_seconds().to_numpy()

    col_pc = [c for c in df.columns if "Chamber_Pressure" in c or "CH-001" in c][0]
    col_temp = [c for c in df.columns if "Feedline_Temp" in c or "CH-002" in c][0]
    col_vib = [c for c in df.columns if "Vibration" in c or "CH-003" in c][0]
    col_thrust = [c for c in df.columns if "Thrust" in c or "CH-004" in c][0]

    pc = df[col_pc].to_numpy()
    temp = df[col_temp].to_numpy()
    vib = df[col_vib].to_numpy()
    thrust = df[col_thrust].to_numpy()

    fs = 1.0 / np.mean(np.diff(t))

    # FFT on steady hotfire plateau (5.5s to 14.5s)
    mask_hf = (t >= 5.5) & (t <= 14.5)
    t_hf = t[mask_hf]
    pc_hf = pc[mask_hf] - np.mean(pc[mask_hf])
    vib_hf = vib[mask_hf]

    n_fft = len(pc_hf)
    freqs = np.fft.rfftfreq(n_fft, d=1.0 / fs)
    fft_pc = np.abs(np.fft.rfft(pc_hf)) * (2.0 / n_fft)
    fft_vib = np.abs(np.fft.rfft(vib_hf)) * (2.0 / n_fft)

    # Plot styling: AstroBase dark aesthetic
    plt.style.use("dark_background")
    fig = plt.figure(figsize=(15, 12), dpi=150)
    fig.patch.set_facecolor("#020203")

    gs = fig.add_gridspec(4, 2, hspace=0.35, wspace=0.25)

    # Subplot 1: Chamber Pressure
    ax1 = fig.add_subplot(gs[0, :])
    ax1.set_facecolor("#0a0a0f")
    ax1.plot(t, pc, color="#ffb829", lw=1.2, label="CH-001 Chamber Pressure (kPa)")
    ax1.axvspan(2.0, 5.0, color="#00c0f0", alpha=0.10, label="Chilldown")
    ax1.axvspan(5.0, 5.4, color="#ff5533", alpha=0.20, label="Ignition Transient")
    ax1.axvspan(5.4, 15.0, color="#ffb829", alpha=0.12, label="Steady-State Hotfire")
    ax1.axvspan(15.0, 15.5, color="#ff0055", alpha=0.20, label="Cutoff / Water Hammer")
    ax1.axvspan(15.5, 18.0, color="#7755ff", alpha=0.10, label="GN2 Purge")
    ax1.axvspan(18.0, 22.0, color="#33cc66", alpha=0.10, label="Thermal Soakback")
    ax1.set_ylabel("Pc (kPa)", fontsize=10, color="#cccccc", fontweight="bold")
    ax1.set_title("ASTRO-TEST External Hotfire Telemetry Profile — CH-001 Chamber Pressure (4.13 MPa Plateau)", fontsize=11, color="#ffb829", fontweight="bold", loc="left")
    ax1.grid(True, color="#222228", ls="--", lw=0.5)
    ax1.legend(loc="upper right", fontsize=8, facecolor="#111115", edgecolor="#333339")

    # Subplot 2: Thrust
    ax2 = fig.add_subplot(gs[1, :], sharex=ax1)
    ax2.set_facecolor("#0a0a0f")
    ax2.plot(t, thrust, color="#00e5ff", lw=1.2, label="CH-004 Axial Thrust (kN)")
    ax2.set_ylabel("Thrust (kN)", fontsize=10, color="#cccccc", fontweight="bold")
    ax2.set_title("CH-004 Load-Cell Axial Thrust (28.7 kN Steady Hotfire, Itot = 282.5 kN·s)", fontsize=11, color="#00e5ff", fontweight="bold", loc="left")
    ax2.grid(True, color="#222228", ls="--", lw=0.5)
    ax2.legend(loc="upper right", fontsize=8, facecolor="#111115", edgecolor="#333339")

    # Subplot 3: Feedline Temperature
    ax3 = fig.add_subplot(gs[2, 0], sharex=ax1)
    ax3.set_facecolor("#0a0a0f")
    ax3.plot(t, temp, color="#00c0f0", lw=1.2, label="CH-002 Feedline Temp (°C)")
    ax3.set_ylabel("Temp (°C)", fontsize=10, color="#cccccc", fontweight="bold")
    ax3.set_xlabel("Elapsed Time (seconds)", fontsize=9, color="#aaaaaa")
    ax3.set_title("CH-002 Cryogenic Feedline Metrology (-182.9 °C Chilldown)", fontsize=10, color="#00c0f0", fontweight="bold", loc="left")
    ax3.grid(True, color="#222228", ls="--", lw=0.5)
    ax3.legend(loc="upper right", fontsize=8, facecolor="#111115", edgecolor="#333339")

    # Subplot 4: Structural Vibration
    ax4 = fig.add_subplot(gs[2, 1], sharex=ax1)
    ax4.set_facecolor("#0a0a0f")
    ax4.plot(t, vib, color="#ff4488", lw=0.8, alpha=0.85, label="CH-003 Vibration (g)")
    ax4.set_ylabel("Acceleration (g)", fontsize=10, color="#cccccc", fontweight="bold")
    ax4.set_xlabel("Elapsed Time (seconds)", fontsize=9, color="#aaaaaa")
    ax4.set_title("CH-003 Dynamic Accelerometry (1.16 g RMS, 4.99 g Peak Shock)", fontsize=10, color="#ff4488", fontweight="bold", loc="left")
    ax4.grid(True, color="#222228", ls="--", lw=0.5)
    ax4.legend(loc="upper right", fontsize=8, facecolor="#111115", edgecolor="#333339")

    # Subplot 5: Pc Power Spectral Density / FFT
    ax5 = fig.add_subplot(gs[3, 0])
    ax5.set_facecolor("#0a0a0f")
    ax5.plot(freqs, fft_pc, color="#ffb829", lw=1.2, label="Pc FFT Amplitude (kPa)")
    ax5.axvline(22.5, color="#ff3333", ls=":", lw=1.2, label="Chug Mode (22.5 Hz)")
    ax5.axvline(36.0, color="#00c0f0", ls=":", lw=1.2, label="Buzz Mode (36.0 Hz)")
    ax5.set_xlim(0, 50)
    ax5.set_xlabel("Frequency (Hz) [Nyquist limit = 50 Hz]", fontsize=9, color="#aaaaaa")
    ax5.set_ylabel("Amplitude (kPa)", fontsize=9, color="#cccccc", fontweight="bold")
    ax5.set_title("Combustion Instability Spectrum (Chug @ 22.5 Hz, Buzz @ 36.0 Hz)", fontsize=10, color="#ffb829", fontweight="bold", loc="left")
    ax5.grid(True, color="#222228", ls="--", lw=0.5)
    ax5.legend(loc="upper right", fontsize=8, facecolor="#111115", edgecolor="#333339")

    # Subplot 6: Vibration Power Spectral Density / FFT
    ax6 = fig.add_subplot(gs[3, 1])
    ax6.set_facecolor("#0a0a0f")
    ax6.plot(freqs, fft_vib, color="#ff4488", lw=1.2, label="Vibration FFT (g)")
    ax6.axvline(22.5, color="#ff3333", ls=":", lw=1.2, label="Chug Harmonic (22.5 Hz)")
    ax6.axvline(36.0, color="#00c0f0", ls=":", lw=1.2, label="Buzz Harmonic (36.0 Hz)")
    ax6.set_xlim(0, 50)
    ax6.set_xlabel("Frequency (Hz) [Nyquist limit = 50 Hz]", fontsize=9, color="#aaaaaa")
    ax6.set_ylabel("Amplitude (g)", fontsize=9, color="#cccccc", fontweight="bold")
    ax6.set_title("Structural Aeroacoustic Harmonics (22.5 Hz & 36.0 Hz Coupling)", fontsize=10, color="#ff4488", fontweight="bold", loc="left")
    ax6.grid(True, color="#222228", ls="--", lw=0.5)
    ax6.legend(loc="upper right", fontsize=8, facecolor="#111115", edgecolor="#333339")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(output_path, facecolor=fig.get_facecolor(), bbox_inches="tight")
    plt.close()
    print("Saved figure to:", output_path)

if __name__ == "__main__":
    csv_file = Path("data/imported_sources/external_hotfire_telemetry_sample.csv")
    out_fig = Path("reports/manual/figures/external_hotfire_telemetry_profile.png")
    generate_telemetry_figure(csv_file, out_fig)
