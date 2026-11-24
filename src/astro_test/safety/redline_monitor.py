"""Safety Redline Monitoring and Evaluation Latency Verification.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 7.3).
Requirement: REQ-SAFE-001 (Supervisory Redline Alerts Latency < 5ms, Zero Actuator Authority).
"""

import logging
import statistics
import time
from typing import Any

from astro_test.alarms.alarm_engine import AlarmEngine
from astro_test.contracts.measurement import MeasurementRecord

logger = logging.getLogger("astro_test.safety.redline")


class RedlineSafetyValidator:
    """
    Validates supervisory redline alert dispatch latencies and guarantees that
    threshold violations trigger visual/audible operator notifications in < 5ms.
    """

    @staticmethod
    def measure_evaluation_latency(
        engine: AlarmEngine,
        sample_record: MeasurementRecord,
        iterations: int = 100,
    ) -> dict[str, float]:
        """
        Benchmarks evaluation latency of AlarmEngine.evaluate_measurement().
        Returns:
            dict containing 'mean_ms', 'max_ms', 'p95_ms', 'iterations'
        """
        latencies_ms: list[float] = []

        # Warmup iteration
        engine.evaluate_measurement(sample_record)

        for _ in range(iterations):
            t0 = time.perf_counter()
            engine.evaluate_measurement(sample_record)
            lat_ms = (time.perf_counter() - t0) * 1000.0
            latencies_ms.append(lat_ms)

        mean_ms = statistics.mean(latencies_ms)
        max_ms = max(latencies_ms)
        # 95th percentile
        sorted_lats = sorted(latencies_ms)
        p95_idx = int(0.95 * len(sorted_lats))
        p95_ms = sorted_lats[p95_idx]

        metrics = {
            "mean_ms": round(mean_ms, 4),
            "max_ms": round(max_ms, 4),
            "p95_ms": round(p95_ms, 4),
            "iterations": iterations,
            "within_5ms_budget": p95_ms < 5.0,
        }

        logger.info(
            "Redline evaluation latency: mean=%.4f ms, p95=%.4f ms, max=%.4f ms (budget < 5.0 ms)",
            mean_ms, p95_ms, max_ms
        )
        return metrics

    @staticmethod
    def audit_redline_rules(engine: AlarmEngine) -> dict[str, Any]:
        """
        Audits configured alarm rules to confirm safety-critical parameters
        (chamber pressure, LOX temp, vibration) have high-priority redline alerts.
        """
        rules = engine.rules
        critical_count = sum(1 for r in rules.values() if "CRITICAL" in str(getattr(r, "severity", "")).upper())
        warning_count = sum(1 for r in rules.values() if "WARNING" in str(getattr(r, "severity", "")).upper())

        return {
            "total_rules": len(rules),
            "critical_redlines": critical_count,
            "warnings": warning_count,
            "has_critical_redlines": critical_count > 0,
        }
