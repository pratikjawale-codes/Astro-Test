"""Mathematical waveform generators for the four illustrative synthetic channels."""

import math
import numpy as np
from abc import ABC, abstractmethod


class BaseChannelGenerator(ABC):
    """Abstract base generator for a synthetic telemetry channel."""

    def __init__(self, channel_id: str, seed: int = 42) -> None:
        self.channel_id = channel_id
        self.rng = np.random.default_rng(seed)

    @abstractmethod
    def generate_nominal(self, t: float) -> tuple[float, float]:
        """
        Generates nominal (engineering_value, raw_value) for simulation time t (seconds).
        """
        pass


class PressureGenerator(BaseChannelGenerator):
    """
    CH-001: Chamber Pressure (Synthetic).
    Nominal: ~5000 kPa baseline + 12 Hz acoustic oscillation + Gaussian noise.
    Linear Calibration: Eng = 1000.0 * Volts (0-10V -> 0-10000 kPa).
    """

    def __init__(self, channel_id: str = "CH-001", seed: int = 42) -> None:
        super().__init__(channel_id, seed)
        self.baseline_kpa = 5000.0
        self.acoustic_freq_hz = 12.0
        self.acoustic_amplitude_kpa = 150.0
        self.noise_std_kpa = 25.0
        self.cal_scale = 1000.0  # kPa per Volt

    def generate_nominal(self, t: float) -> tuple[float, float]:
        acoustic = self.acoustic_amplitude_kpa * math.sin(2.0 * math.pi * self.acoustic_freq_hz * t)
        noise = float(self.rng.normal(0.0, self.noise_std_kpa))
        eng_val = self.baseline_kpa + acoustic + noise
        raw_val = eng_val / self.cal_scale
        return eng_val, raw_val


class TemperatureGenerator(BaseChannelGenerator):
    """
    CH-002: Feedline Temperature (Synthetic).
    Nominal: Cryogenic propellant line (~ -160 °C) with subtle chilldown ramp + noise.
    Linear Calibration: Eng = 50.0 * Volts - 200.0 (0-10V -> -200 to +300 °C).
    """

    def __init__(self, channel_id: str = "CH-002", seed: int = 42) -> None:
        super().__init__(channel_id, seed)
        self.base_temp_c = -160.0
        self.chilldown_slope = -0.5  # -0.5 °C per second
        self.noise_std_c = 0.3
        self.cal_scale = 50.0
        self.cal_offset = -200.0

    def generate_nominal(self, t: float) -> tuple[float, float]:
        ramp = self.chilldown_slope * min(t, 60.0)
        noise = float(self.rng.normal(0.0, self.noise_std_c))
        eng_val = self.base_temp_c + ramp + noise
        raw_val = (eng_val - self.cal_offset) / self.cal_scale
        return eng_val, raw_val


class VibrationGenerator(BaseChannelGenerator):
    """
    CH-003: Turbopump Vibration / Acceleration (Synthetic).
    Nominal: Dynamic multi-tone oscillation (60 Hz fundamental + 120 Hz harmonic) + broadband noise.
    Linear Calibration: Eng = 100.0 * Volts - 500.0 (0-10V -> -500 to +500 m/s²).
    """

    def __init__(self, channel_id: str = "CH-003", seed: int = 42) -> None:
        super().__init__(channel_id, seed)
        self.f1_hz = 60.0
        self.a1 = 80.0  # m/s²
        self.f2_hz = 120.0
        self.a2 = 35.0  # m/s²
        self.noise_std = 15.0
        self.cal_scale = 100.0
        self.cal_offset = -500.0

    def generate_nominal(self, t: float) -> tuple[float, float]:
        tone1 = self.a1 * math.sin(2.0 * math.pi * self.f1_hz * t)
        tone2 = self.a2 * math.sin(2.0 * math.pi * self.f2_hz * t + 0.5)
        noise = float(self.rng.normal(0.0, self.noise_std))
        eng_val = tone1 + tone2 + noise
        raw_val = (eng_val - self.cal_offset) / self.cal_scale
        return eng_val, raw_val


class FlowGenerator(BaseChannelGenerator):
    """
    CH-004: Propellant Flow Rate (Synthetic).
    Nominal: ~150 L/min baseline with minor fluid turbulence oscillations (3.5 Hz) + noise.
    Linear Calibration: Eng = 50.0 * Volts (0-10V -> 0-500 L/min).
    """

    def __init__(self, channel_id: str = "CH-004", seed: int = 42) -> None:
        super().__init__(channel_id, seed)
        self.baseline_flow = 150.0
        self.ripple_freq_hz = 3.5
        self.ripple_amplitude = 8.0
        self.noise_std = 2.0
        self.cal_scale = 50.0

    def generate_nominal(self, t: float) -> tuple[float, float]:
        ripple = self.ripple_amplitude * math.sin(2.0 * math.pi * self.ripple_freq_hz * t)
        noise = float(self.rng.normal(0.0, self.noise_std))
        eng_val = self.baseline_flow + ripple + noise
        raw_val = eng_val / self.cal_scale
        return eng_val, raw_val
