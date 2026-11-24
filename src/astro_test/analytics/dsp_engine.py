"""Digital Signal Processing (DSP) Engine and Recipe Pipeline.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Sections 10 & 11).
Requirements:
- REQ-DSP-001: Deterministic DSP transforms with golden vector validation,
  filter delay estimation, and immutable recipe lineage.
- GAP-07: Calculated Channels & Runtime Math Engine.
- Safety Invariant: Hardware interaction is strictly passive and read-only.
  All transforms produce derived records without mutating raw measurement data.
"""

import ast
import hashlib
import logging
import math
import uuid
from datetime import datetime, timezone
from typing import Any, Sequence

import numpy as np
from scipy import integrate as sp_integrate
from scipy import signal as sp_signal

from astro_test.contracts.dsp import (
    BaselineRemovalMethod,
    DifferentiationMethod,
    DifferentiationRecipeConfig,
    DSPRecipeNodeContract,
    FilterPassType,
    FilterRecipeConfig,
    FilterType,
    IntegrationMethod,
    IntegrationRecipeConfig,
    PhaseMode,
)
from astro_test.contracts.measurement import DerivedMeasurementRecord, MeasurementRecord

logger = logging.getLogger("astro_test.analytics.dsp_engine")


class DSPEngine:
    """
    Deterministic engineering signal processing engine.
    Executes filters, numerical integration, differentiation, and math recipes
    with complete lineage, parameter snapshots, and zero modification of raw data.
    """

    VERSION = "1.0.0"

    # -------------------------------------------------------------------------
    # 1. Digital Filter Transforms
    # -------------------------------------------------------------------------
    @classmethod
    def apply_filter(
        cls,
        values: np.ndarray,
        fs: float,
        config: FilterRecipeConfig,
    ) -> tuple[np.ndarray, float, float]:
        """
        Applies a digital filter to the input signal array.
        Returns:
            (filtered_values, delay_samples, delay_seconds)
        """
        if fs <= 0.0:
            raise ValueError(f"Sampling rate must be positive, got {fs} Hz.")
        if len(values) == 0:
            return np.array([], dtype=np.float64), 0.0, 0.0

        nyquist = fs / 2.0
        cutoff = config.cutoff_hz
        if cutoff <= 0.0 or cutoff >= nyquist:
            raise ValueError(
                f"Cutoff frequency ({cutoff} Hz) must be strictly between 0 and Nyquist ({nyquist} Hz)."
            )

        y = np.ascontiguousarray(values, dtype=np.float64)

        # 1A. Moving Average Filter
        if config.filter_type == FilterType.MOVING_AVERAGE:
            window_size = max(1, int(config.order))
            if window_size == 1:
                return y.copy(), 0.0, 0.0
            kernel = np.ones(window_size) / window_size
            if config.phase_mode == PhaseMode.ZERO_PHASE:
                # Forward-backward convolution via filtfilt equivalent
                b = kernel
                a = np.array([1.0])
                padlen = min(len(y) - 1, 3 * window_size)
                filtered = sp_signal.filtfilt(b, a, y, padlen=padlen)
                delay_samples = 0.0
                delay_seconds = 0.0
            else:
                filtered = sp_signal.lfilter(kernel, [1.0], y)
                delay_samples = (window_size - 1) / 2.0
                delay_seconds = delay_samples / fs
            return filtered, delay_samples, delay_seconds

        # 1B. Savitzky-Golay Filter
        if config.filter_type == FilterType.SAVITZKY_GOLAY:
            window_length = max(3, int(config.order))
            if window_length % 2 == 0:
                window_length += 1
            if window_length > len(y):
                window_length = len(y) if len(y) % 2 == 1 else len(y) - 1
            window_length = max(3, window_length)
            polyorder = min(2, window_length - 1)
            filtered = sp_signal.savgol_filter(y, window_length=window_length, polyorder=polyorder)
            # Savitzky-Golay FIR smoother is symmetric (zero group delay)
            return filtered, 0.0, 0.0

        # Map pass type to scipy btype string
        pass_map = {
            FilterPassType.LOWPASS: "lowpass",
            FilterPassType.HIGHPASS: "highpass",
            FilterPassType.BANDPASS: "bandpass",
            FilterPassType.BANDSTOP: "bandstop",
        }
        btype = pass_map[config.pass_type]

        # Determine cutoff band
        if config.pass_type in (FilterPassType.BANDPASS, FilterPassType.BANDSTOP):
            if config.cutoff_high_hz is None or config.cutoff_high_hz <= cutoff:
                raise ValueError(
                    f"cutoff_high_hz ({config.cutoff_high_hz}) must be greater than cutoff_hz ({cutoff}) for bandpass/stop."
                )
            if config.cutoff_high_hz >= nyquist:
                raise ValueError(
                    f"cutoff_high_hz ({config.cutoff_high_hz} Hz) must be less than Nyquist ({nyquist} Hz)."
                )
            wn: float | tuple[float, float] = (cutoff, config.cutoff_high_hz)
        else:
            wn = cutoff

        # 1C. FIR Window Filter
        if config.filter_type == FilterType.FIR_WINDOW:
            numtaps = max(3, config.order * 4 + 1)
            if numtaps % 2 == 0:
                numtaps += 1
            pass_zero = btype in ("lowpass", "bandstop")
            b = sp_signal.firwin(numtaps, wn, pass_zero=pass_zero, fs=fs)
            a = np.array([1.0])

            if config.phase_mode == PhaseMode.ZERO_PHASE:
                padlen = min(len(y) - 1, 3 * numtaps)
                filtered = sp_signal.filtfilt(b, a, y, padlen=padlen)
                delay_samples = 0.0
                delay_seconds = 0.0
            else:
                filtered = sp_signal.lfilter(b, a, y)
                delay_samples = (numtaps - 1) / 2.0
                delay_seconds = delay_samples / fs
            return filtered, delay_samples, delay_seconds

        # 1D. IIR Filters (Butterworth, Bessel, Chebyshev Type I)
        ftype_map = {
            FilterType.BUTTERWORTH_IIR: "butter",
            FilterType.BESSEL_IIR: "bessel",
            FilterType.CHEBYSHEV1_IIR: "cheby1",
        }
        ftype = ftype_map.get(config.filter_type, "butter")

        # Second-order sections (SOS) for numerical stability
        if ftype == "cheby1":
            sos = sp_signal.iirfilter(
                N=config.order,
                Wn=wn,
                rp=config.rp_db,
                btype=btype,
                ftype=ftype,
                output="sos",
                fs=fs,
            )
        else:
            sos = sp_signal.iirfilter(
                N=config.order,
                Wn=wn,
                btype=btype,
                ftype=ftype,
                output="sos",
                fs=fs,
            )

        if config.phase_mode == PhaseMode.ZERO_PHASE:
            padlen = min(len(y) - 1, 3 * (2 * config.order))
            filtered = sp_signal.sosfiltfilt(sos, y, padlen=padlen)
            delay_samples = 0.0
            delay_seconds = 0.0
        else:
            filtered = sp_signal.sosfilt(sos, y)
            # Estimate average passband group delay
            delay_samples, delay_seconds = cls._estimate_iir_group_delay(sos, fs, cutoff)

        return filtered, delay_samples, delay_seconds

    @classmethod
    def _estimate_iir_group_delay(
        cls,
        sos: np.ndarray,
        fs: float,
        cutoff_hz: float,
    ) -> tuple[float, float]:
        """Estimates the average passband group delay of an IIR SOS filter in samples and seconds."""
        try:
            # Evaluate group delay at frequencies in the passband
            w_points = np.linspace(0.01 * cutoff_hz, 0.8 * cutoff_hz, 50)
            w_rad, gd = sp_signal.group_delay(sp_signal.sos2tf(sos), w=w_points, fs=fs)
            avg_gd_samples = float(np.median(gd))
            avg_gd_samples = max(0.0, avg_gd_samples)
            avg_gd_seconds = avg_gd_samples / fs
            return avg_gd_samples, avg_gd_seconds
        except Exception:
            # Fallback theoretical approximation
            return float(sos.shape[0]), float(sos.shape[0]) / fs

    # -------------------------------------------------------------------------
    # 2. Numerical Integration Transforms
    # -------------------------------------------------------------------------
    @classmethod
    def apply_integration(
        cls,
        values: np.ndarray,
        timestamps_s: np.ndarray,
        config: IntegrationRecipeConfig,
    ) -> np.ndarray:
        """
        Applies numerical integration with baseline removal.
        Supports TRAPEZOIDAL, CUMULATIVE_TRAPEZOID, and SIMPSON algorithms.
        """
        if len(values) == 0:
            return np.array([], dtype=np.float64)
        if len(values) != len(timestamps_s):
            raise ValueError(
                f"Array length mismatch: values ({len(values)}) != timestamps ({len(timestamps_s)})."
            )

        y = np.ascontiguousarray(values, dtype=np.float64).copy()
        t = np.ascontiguousarray(timestamps_s, dtype=np.float64)

        # Baseline drift removal
        if config.baseline_removal == BaselineRemovalMethod.MEAN_DETREND:
            y = y - np.mean(y)
        elif config.baseline_removal == BaselineRemovalMethod.LINEAR_DETREND:
            y = sp_signal.detrend(y, type="linear")
        elif config.baseline_removal == BaselineRemovalMethod.HIGHPASS_FILTER:
            # Low-frequency cutoff 0.2 Hz or adaptive
            dt_est = float(np.median(np.diff(t))) if len(t) > 1 else 0.01
            fs = 1.0 / max(dt_est, 1e-6)
            cutoff = min(0.5, 0.1 * (fs / 2.0))
            if cutoff > 0 and cutoff < fs / 2.0:
                sos = sp_signal.butter(2, cutoff, btype="highpass", output="sos", fs=fs)
                y = sp_signal.sosfiltfilt(sos, y)

        if len(y) == 1:
            return np.array([config.initial_condition], dtype=np.float64)

        if config.method in (IntegrationMethod.CUMULATIVE_TRAPEZOID, IntegrationMethod.TRAPEZOIDAL):
            cum_int = sp_integrate.cumulative_trapezoid(y, t, initial=0.0)
            return cum_int + config.initial_condition

        elif config.method == IntegrationMethod.SIMPSON:
            # Cumulative Simpson: 3-point parabolic steps with trapezoid at odd remainder
            n = len(y)
            out = np.zeros(n, dtype=np.float64)
            for i in range(1, n):
                if i % 2 == 0:
                    # Even index: full Simpson over [0..i]
                    out[i] = sp_integrate.simpson(y[: i + 1], x=t[: i + 1])
                else:
                    # Odd index: Simpson over [0..i-1] plus trapezoid for last step
                    prev = out[i - 1] if i > 1 else 0.0
                    dt = t[i] - t[i - 1]
                    out[i] = prev + 0.5 * (y[i] + y[i - 1]) * dt
            return out + config.initial_condition

        raise NotImplementedError(f"Integration method '{config.method}' not implemented.")

    # -------------------------------------------------------------------------
    # 3. Numerical Differentiation Transforms
    # -------------------------------------------------------------------------
    @classmethod
    def apply_differentiation(
        cls,
        values: np.ndarray,
        timestamps_s: np.ndarray,
        config: DifferentiationRecipeConfig,
    ) -> np.ndarray:
        """
        Applies numerical differentiation.
        Supports CENTRAL_DIFFERENCE, FORWARD_DIFFERENCE, and SAVITZKY_GOLAY_SMOOTHED.
        """
        if len(values) == 0:
            return np.array([], dtype=np.float64)
        if len(values) != len(timestamps_s):
            raise ValueError(
                f"Array length mismatch: values ({len(values)}) != timestamps ({len(timestamps_s)})."
            )

        y = np.ascontiguousarray(values, dtype=np.float64)
        t = np.ascontiguousarray(timestamps_s, dtype=np.float64)
        n = len(y)

        if n < 2:
            return np.zeros(n, dtype=np.float64)

        if config.method == DifferentiationMethod.CENTRAL_DIFFERENCE:
            # Interior 2nd-order central difference; forward/backward at boundaries
            return np.gradient(y, t)

        elif config.method == DifferentiationMethod.FORWARD_DIFFERENCE:
            out = np.zeros(n, dtype=np.float64)
            dt = np.diff(t)
            dt = np.where(dt == 0.0, 1e-9, dt)
            out[:-1] = np.diff(y) / dt
            out[-1] = out[-2]  # Replicate final slope
            return out

        elif config.method == DifferentiationMethod.SAVITZKY_GOLAY_SMOOTHED:
            window = max(3, config.sg_window_length)
            if window % 2 == 0:
                window += 1
            if window > n:
                window = n if n % 2 == 1 else n - 1
            window = max(3, window)
            polyorder = min(config.sg_polyorder, window - 1)
            polyorder = max(1, polyorder)
            dt_est = float(np.median(np.diff(t))) if n > 1 else 1.0
            dt_est = max(dt_est, 1e-9)
            return sp_signal.savgol_filter(
                y, window_length=window, polyorder=polyorder, deriv=1, delta=dt_est
            )

        raise NotImplementedError(f"Differentiation method '{config.method}' not implemented.")

    # -------------------------------------------------------------------------
    # 4. Pure Recipe Execution Pipeline (Immutable Raw Data)
    # -------------------------------------------------------------------------
    @classmethod
    def execute_recipe(
        cls,
        records: Sequence[MeasurementRecord],
        config: FilterRecipeConfig | IntegrationRecipeConfig | DifferentiationRecipeConfig,
        output_channel_id: str | None = None,
        recipe_id: str | None = None,
    ) -> tuple[list[DerivedMeasurementRecord], DSPRecipeNodeContract]:
        """
        Executes a DSP recipe over a sequence of measurement records.
        Strictly preserves raw measurements without modification.
        Produces derived records stamped with parameter snapshot and cryptographic SHA-256 lineage.
        """
        if not records:
            raise ValueError("Cannot execute DSP recipe on empty record set.")

        source_channel = records[0].channel_id
        run_id = records[0].run_id
        target_channel = output_channel_id or f"{source_channel}_DERIVED"
        rec_id = recipe_id or str(uuid.uuid4())

        # Extract values and timestamps
        y_in = np.array([r.engineering_value for r in records], dtype=np.float64)
        t0 = records[0].source_timestamp
        t_sec = np.array(
            [(r.source_timestamp - t0).total_seconds() for r in records],
            dtype=np.float64,
        )

        # Cryptographic input hash (IEEE 754 float64 binary buffer)
        input_sha256 = hashlib.sha256(y_in.tobytes()).hexdigest()

        # Compute nominal sampling rate
        dt_est = float(np.median(np.diff(t_sec))) if len(t_sec) > 1 else 0.01
        fs_est = 1.0 / max(dt_est, 1e-6)

        delay_samples = 0.0
        delay_seconds = 0.0
        phase_mode = PhaseMode.ZERO_PHASE
        input_unit = records[0].engineering_unit
        output_unit = input_unit

        if isinstance(config, FilterRecipeConfig):
            algorithm_name = f"FILTER_{config.filter_type.value}"
            fs = config.sampling_rate_hz or fs_est
            y_out, delay_samples, delay_seconds = cls.apply_filter(y_in, fs, config)
            phase_mode = config.phase_mode
            output_unit = input_unit

        elif isinstance(config, IntegrationRecipeConfig):
            algorithm_name = f"INTEGRATION_{config.method.value}"
            y_out = cls.apply_integration(y_in, t_sec, config)
            input_unit = config.input_unit
            output_unit = config.output_unit
            delay_samples = 0.0
            delay_seconds = 0.0

        elif isinstance(config, DifferentiationRecipeConfig):
            algorithm_name = f"DIFFERENTIATION_{config.method.value}"
            y_out = cls.apply_differentiation(y_in, t_sec, config)
            input_unit = config.input_unit
            output_unit = config.output_unit
            delay_samples = 0.0
            delay_seconds = 0.0

        else:
            raise TypeError(f"Unsupported recipe configuration type: {type(config)}")

        # Cryptographic output hash
        output_sha256 = hashlib.sha256(y_out.tobytes()).hexdigest()

        # Build immutable DSP Recipe Node Contract
        node = DSPRecipeNodeContract(
            recipe_id=rec_id,
            algorithm_name=algorithm_name,
            algorithm_version=cls.VERSION,
            input_channel_id=source_channel,
            output_channel_id=target_channel,
            parameters=config.model_dump(),
            input_unit=input_unit,
            output_unit=output_unit,
            filter_delay_samples=delay_samples,
            filter_delay_seconds=delay_seconds,
            phase_mode=phase_mode,
            software_version="0.1.0",
            execution_timestamp_utc=datetime.now(timezone.utc).isoformat(),
            input_sha256=input_sha256,
            output_sha256=output_sha256,
            sample_count=len(y_out),
        )

        # Generate DerivedMeasurementRecord stream
        derived_records = [
            DerivedMeasurementRecord(
                run_id=run_id,
                channel_id=target_channel,
                sequence_number=records[i].sequence_number,
                timestamp=records[i].source_timestamp,
                derived_value=float(y_out[i]),
                derived_unit=output_unit,
                transform_id=rec_id,
                processing_version=cls.VERSION,
                parent_measurement_id=records[i].measurement_id,
                uncertainty_estimate=None,
            )
            for i in range(len(records))
        ]

        logger.info(
            "Executed DSP recipe %s (%s) on %d records: delay=%.3f ms, in_hash=%s, out_hash=%s",
            rec_id,
            algorithm_name,
            len(records),
            delay_seconds * 1000.0,
            input_sha256[:8],
            output_sha256[:8],
        )
        return derived_records, node

    # -------------------------------------------------------------------------
    # 5. Calculated Channels Math Engine (GAP-07)
    # -------------------------------------------------------------------------
    @classmethod
    def evaluate_calculated_channel(
        cls,
        expression: str,
        channel_data: dict[str, np.ndarray],
        output_unit: str = "V",
    ) -> np.ndarray:
        """
        Safely evaluates an algebraic expression across channel arrays (GAP-07).
        Uses AST validation to strictly prevent code injection, eval(), or dangerous operations.
        Allowed functions: sin, cos, tan, exp, log, sqrt, abs, mean, max, min.
        """
        allowed_operators = (
            ast.Add,
            ast.Sub,
            ast.Mult,
            ast.Div,
            ast.Pow,
            ast.USub,
            ast.UAdd,
        )
        allowed_functions = {
            "sin": np.sin,
            "cos": np.cos,
            "tan": np.tan,
            "exp": np.exp,
            "log": np.log,
            "sqrt": np.sqrt,
            "abs": np.abs,
            "mean": np.mean,
            "max": np.maximum,
            "min": np.minimum,
        }

        parsed = ast.parse(expression, mode="eval")

        def _eval_node(node: ast.AST) -> Any:
            if isinstance(node, ast.Expression):
                return _eval_node(node.body)
            elif isinstance(node, ast.Constant):
                if isinstance(node.value, (int, float)):
                    return float(node.value)
                raise ValueError(f"Unsupported constant value: {node.value}")
            elif isinstance(node, ast.Name):
                var_name = node.id
                if var_name in channel_data:
                    return channel_data[var_name]
                raise KeyError(f"Channel or variable '{var_name}' not provided in channel data.")
            elif isinstance(node, ast.UnaryOp):
                operand = _eval_node(node.operand)
                if isinstance(node.op, ast.USub):
                    return -operand
                elif isinstance(node.op, ast.UAdd):
                    return +operand
                raise ValueError(f"Unsupported unary operator: {type(node.op)}")
            elif isinstance(node, ast.BinOp):
                left = _eval_node(node.left)
                right = _eval_node(node.right)
                if isinstance(node.op, ast.Add):
                    return left + right
                elif isinstance(node.op, ast.Sub):
                    return left - right
                elif isinstance(node.op, ast.Mult):
                    return left * right
                elif isinstance(node.op, ast.Div):
                    return left / right
                elif isinstance(node.op, ast.Pow):
                    return left**right
                raise ValueError(f"Unsupported binary operator: {type(node.op)}")
            elif isinstance(node, ast.Call):
                if not isinstance(node.func, ast.Name):
                    raise ValueError("Arbitrary function references not permitted.")
                func_name = node.func.id
                if func_name not in allowed_functions:
                    raise ValueError(f"Function '{func_name}' is not in the safe whitelist.")
                args = [_eval_node(arg) for arg in node.args]
                return allowed_functions[func_name](*args)
            else:
                raise ValueError(f"Disallowed AST expression syntax: {type(node)}")

        result = _eval_node(parsed)
        if isinstance(result, (int, float)):
            # Broadcast scalar to length of first channel array
            first_arr = next(iter(channel_data.values()))
            result = np.full_like(first_arr, result, dtype=np.float64)
        return np.ascontiguousarray(result, dtype=np.float64)
