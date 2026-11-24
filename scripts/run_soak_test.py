"""Standalone Endurance Soak Test & Heap Profiler for ASTRO-TEST Workstations."""

import argparse
import sys
import time

from astro_test.testing.soak_harness import EnduranceSoakHarness, SoakTestConfig


def main() -> int:
    parser = argparse.ArgumentParser(description="ASTRO-TEST Continuous Endurance Soak & Jitter Harness")
    parser.add_argument("--channels", type=int, default=16, help="Number of telemetry channels (default: 16)")
    parser.add_argument("--rate", type=float, default=500.0, help="Sample rate in Hz (default: 500.0)")
    parser.add_argument("--seconds", type=float, default=10.0, help="Test duration in seconds (default: 10.0)")
    parser.add_argument("--hours", type=float, default=0.0, help="Test duration in hours (overrides --seconds)")
    parser.add_argument("--realtime", action="store_true", help="Pace batches in real-time wall clock")
    parser.add_argument("--max-rss", type=float, default=250.0, help="Maximum allowed RSS in MB (default: 250.0)")

    args = parser.parse_args()

    duration = args.hours * 3600.0 if args.hours > 0.0 else args.seconds
    accelerated = not args.realtime

    print("=" * 70)
    print(" ASTRO-TEST: Continuous Endurance Soak & Heap Profiler")
    print(f" Channels: {args.channels} | Rate: {args.rate:.1f} Hz | Duration: {duration:.1f}s")
    print(f" Execution Mode: {'Accelerated Throughput' if accelerated else 'Real-Time Wall Clock'}")
    print("=" * 70)

    cfg = SoakTestConfig(
        channel_count=args.channels,
        sample_rate_hz=args.rate,
        duration_seconds=duration,
        accelerated=accelerated,
        max_memory_mb=args.max_rss,
    )

    last_pct = -1

    def progress_callback(elapsed: float, total: float) -> None:
        nonlocal last_pct
        pct = int(min(100.0, (elapsed / total) * 100.0))
        if pct != last_pct and pct % 10 == 0:
            last_pct = pct
            print(f" Progress: {pct:3d}% ({elapsed:.1f}s / {total:.1f}s)")

    harness = EnduranceSoakHarness(cfg)
    t0 = time.perf_counter()
    result = harness.run(progress_callback=progress_callback)
    wall_sec = time.perf_counter() - t0

    print("\n" + "=" * 70)
    print(" SOAK TEST VERIFICATION REPORT")
    print("=" * 70)
    print(f" Wall Clock Time:        {wall_sec:.2f} s")
    print(f" Total Samples Processed: {result.total_samples_processed:,}")
    print(f" Dropped Samples:         {result.dropped_samples} (Requirement: 0)")
    print(f" Peak Host RSS Memory:   {result.peak_rss_mb:.2f} MB (Budget: <= {cfg.max_memory_mb} MB)")
    print(f" Heap Net Growth:        {result.heap_growth_mb:.3f} MB")
    print(f" Mean Timestamp Jitter:  {result.mean_jitter_ms * 1000.0:.3f} µs")
    print(f" Jitter Std Deviation:   {result.std_dev_jitter_ms * 1000.0:.3f} µs (Budget: <= 100.0 µs)")
    print(f" Unhandled Exceptions:   {result.unhandled_exceptions_count}")
    print("-" * 70)
    print(f" OVERALL VERIFICATION:   {'PASSED (100% READY)' if result.passed else 'FAILED'}")
    print("=" * 70)

    return 0 if result.passed else 1


if __name__ == "__main__":
    sys.exit(main())
