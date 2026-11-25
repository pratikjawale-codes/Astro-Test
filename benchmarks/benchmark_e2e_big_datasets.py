"""End-to-End Stress, Performance, and Memory Benchmark for ASTRO-TEST.

Evaluates:
1. Ingestion & Unpivoting Throughput on multi-hundred-thousand point external datasets
2. Dynamic Decimation Performance (LTTB vs Min-Max)
3. Dynamic Vectorized Unit Conversion
4. SQLite WAL Persistence Throughput
5. Replay Scrubber Search & Scrubbing Latency
6. Memory Overhead and Resource Stability
"""

import gc
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
import ctypes
from ctypes import wintypes

import numpy as np

# Ensure src in sys.path
root_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root_dir / "src"))

from astro_test.analytics.envelope_decimator import (
    DecimationStrategy,
    MinMaxEnvelopeDecimator,
    decimate_arrays,
    decimate_lttb,
)
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.interchange.csv_importer import CsvImporter, CsvFormatProfile
from astro_test.services.unit_service import unit_service
from astro_test.storage.connection import DatabaseManager
from astro_test.storage.repository import TelemetryRepository
from astro_test.ui.widgets.mission_playback_hud import MissionPlaybackHUDWidget


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def get_process_memory_mb() -> float:
    """Returns current process RSS memory in megabytes using Windows PSAPI."""
    try:
        pmc = PROCESS_MEMORY_COUNTERS()
        pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
        handle = ctypes.windll.kernel32.GetCurrentProcess()
        ctypes.windll.psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(PROCESS_MEMORY_COUNTERS),
            wintypes.DWORD,
        ]
        ctypes.windll.psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        if ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(pmc), pmc.cb):
            return float(pmc.WorkingSetSize) / (1024.0 * 1024.0)
    except Exception:
        pass
    return 0.0


def benchmark_ingestion(file_path: Path, delimiter: str | None = None) -> dict:
    """Benchmarks CSV parsing, format detection, and unpivoting."""
    mem_before = get_process_memory_mb()
    t_start = time.perf_counter()

    fmt_profile = CsvImporter.detect_format(file_path, override_delimiter=delimiter)
    records, configs, loss_report = CsvImporter.unpivot_wide_csv(
        file_path=file_path,
        profile=fmt_profile,
        run_id="BENCH-RUN-01",
    )

    t_elapsed = time.perf_counter() - t_start
    mem_after = get_process_memory_mb()

    total_records = len(records)
    records_per_sec = total_records / t_elapsed if t_elapsed > 0 else 0.0

    return {
        "file": file_path.name,
        "size_mb": file_path.stat().st_size / (1024 * 1024),
        "total_records": total_records,
        "channels_count": len(configs),
        "elapsed_sec": t_elapsed,
        "records_per_sec": records_per_sec,
        "mem_delta_mb": mem_after - mem_before,
        "is_lossless": loss_report.is_lossless,
        "warnings_count": len(loss_report.validation_warnings),
    }


def benchmark_decimation(point_counts=(50_000, 200_000, 500_000), target_points=2000):
    """Benchmarks LTTB and Min-Max decimation speeds across massive arrays."""
    results = []
    for n in point_counts:
        t = np.linspace(0.0, 100.0, n)
        y = 5000.0 + 200.0 * np.sin(0.1 * t) + np.random.normal(0, 10.0, n)
        # Inject realistic sharp peaks
        y[n // 4] += 1500.0
        y[3 * n // 4] -= 1500.0

        # 1. Min-Max
        t0 = time.perf_counter()
        t_mm, y_mm, _ = decimate_arrays(t, y, target_points=target_points, strategy=DecimationStrategy.MIN_MAX)
        t_mm_elapsed = (time.perf_counter() - t0) * 1000.0  # ms

        # 2. LTTB
        t0 = time.perf_counter()
        t_lt, y_lt, _ = decimate_lttb(t, y, target_points=target_points)
        t_lt_elapsed = (time.perf_counter() - t0) * 1000.0  # ms

        results.append({
            "input_points": n,
            "target_points": target_points,
            "min_max_ms": t_mm_elapsed,
            "lttb_ms": t_lt_elapsed,
            "min_max_pts_per_sec": (n / (t_mm_elapsed / 1000.0)),
            "lttb_pts_per_sec": (n / (t_lt_elapsed / 1000.0)),
        })
    return results


def benchmark_sqlite_wal_insertion(record_count=100_000, batch_size=5_000, tmp_dir=Path("data")):
    """Benchmarks SQLite WAL batched write speed and latency."""
    db_file = tmp_dir / "bench_persistence_test.db"
    if db_file.exists():
        try:
            os.remove(db_file)
        except OSError:
            pass

    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)

    t0_dt = datetime(2026, 11, 25, 12, 0, 0, tzinfo=timezone.utc)
    batches = []
    for b in range(record_count // batch_size):
        batch = [
            MeasurementRecord(
                run_id="BENCH-DB-01",
                channel_id="CH-001",
                sensor_id="PT-SYNTH-01",
                sequence_number=b * batch_size + i,
                source_timestamp=t0_dt,
                receive_timestamp=t0_dt,
                raw_value=5.0,
                raw_unit="V",
                engineering_value=5000.0 + i * 0.1,
                engineering_unit="kPa",
                quality_status=0,
            )
            for i in range(batch_size)
        ]
        batches.append(batch)

    t_start = time.perf_counter()
    for batch in batches:
        repo.insert_raw_measurements_batch(batch)
    t_elapsed = time.perf_counter() - t_start

    mgr.close()
    if db_file.exists():
        try:
            os.remove(db_file)
            for ext in ("-wal", "-shm"):
                p = Path(f"{db_file}{ext}")
                if p.exists():
                    os.remove(p)
        except OSError:
            pass

    return {
        "record_count": record_count,
        "elapsed_sec": t_elapsed,
        "inserts_per_sec": record_count / t_elapsed if t_elapsed > 0 else 0,
    }


def benchmark_hud_scrubbing_latency(points_per_channel=250_000, seek_iterations=500):
    """Benchmarks vectorized binary search seek latency for the Mission Playback HUD."""
    t = np.linspace(0.0, 100.0, points_per_channel)
    p = 5000.0 + 100.0 * np.sin(t)
    v = p / 1000.0

    channel_arrays = {
        "CH-001": (t, p, v),
        "CH-002": (t, -180.0 + t * 0.1, v),
        "CH-003": (t, 10.0 + np.sin(t * 10), v),
        "CH-004": (t, 45.0 + np.cos(t), v),
    }

    random_seeks = np.random.uniform(0.0, 100.0, seek_iterations)

    t_start = time.perf_counter()
    for t_s in random_seeks:
        # Vectorized lookup across all 4 channels
        for cid, (t_arr, y_arr, v_arr) in channel_arrays.items():
            idx = np.searchsorted(t_arr, t_s)
            val = y_arr[idx]
            volt = v_arr[idx]
    t_total = time.perf_counter() - t_start

    us_per_seek = (t_total / seek_iterations) * 1_000_000.0
    return {
        "total_points_loaded": points_per_channel * 4,
        "seek_iterations": seek_iterations,
        "us_per_seek_4channels": us_per_seek,
        "seeks_per_sec": seek_iterations / t_total if t_total > 0 else 0,
    }


def main():
    print("=" * 80)
    print("ASTRO-TEST // PHASE 3: END-TO-END BIG DATASET VERIFICATION & STRESS BENCHMARK")
    print("=" * 80)

    base_mem = get_process_memory_mb()
    print(f"Initial Process RSS Memory: {base_mem:.2f} MB\n")

    # 1. Ingestion Benchmark on External Big CSVs
    print("--- 1. INGESTION & UNPIVOTING THROUGHPUT ON EXTERNAL DATASETS ---")
    ext_dir = Path("sample_data/external")
    test_files = [
        ("high_frequency_acoustic_screech_teststand.csv", None),
        ("aerospace_nu_super_guppy_flight_telemetry.csv", None),
        ("nasa_cmapss_propulsion_turbomachinery.csv", ","),
    ]

    total_records_ingested = 0
    for fname, delim in test_files:
        fpath = ext_dir / fname
        if not fpath.exists():
            print(f"Skipping {fname}: file not found.")
            continue

        res = benchmark_ingestion(fpath, delimiter=delim)
        total_records_ingested += res["total_records"]
        print(f"[{res['file']}]")
        print(f"  File Size:          {res['size_mb']:.2f} MB")
        print(f"  Channels:           {res['channels_count']} channels")
        print(f"  Total Records:      {res['total_records']:,} samples")
        print(f"  Elapsed Time:       {res['elapsed_sec']:.3f} s")
        print(f"  Throughput:         {res['records_per_sec']:,.0f} records/s")
        print(f"  Memory Delta:       {res['mem_delta_mb']:+.2f} MB")
        print(f"  Lossless Status:    {res['is_lossless']} (Warnings: {res['warnings_count']})")
        print()

    # 2. Dynamic Decimation Benchmark (LTTB vs Min-Max)
    print("--- 2. DYNAMIC DECIMATION PERFORMANCE (LOD DOWNSAMPLER) ---")
    dec_results = benchmark_decimation(point_counts=(50_000, 200_000, 500_000), target_points=2000)
    for r in dec_results:
        print(f"Input: {r['input_points']:,} pts -> Target: {r['target_points']:,} pts")
        print(f"  Min-Max: {r['min_max_ms']:.2f} ms ({r['min_max_pts_per_sec']:,.0f} pts/s)")
        print(f"  LTTB:    {r['lttb_ms']:.2f} ms ({r['lttb_pts_per_sec']:,.0f} pts/s)")
    print()

    # 3. Vectorized Unit Conversion
    print("--- 3. DYNAMIC VECTORIZED UNIT CONVERSION SPEED ---")
    val_arr = np.linspace(100.0, 10000.0, 500_000)
    t0 = time.perf_counter()
    res_psi = unit_service.convert_numpy_array(val_arr, "kPa", "psi")
    t_conv = (time.perf_counter() - t0) * 1000.0
    pts_per_s = len(val_arr) / (t_conv / 1000.0)
    print(f"Converted 500,000 values (kPa -> psi): {t_conv:.2f} ms ({pts_per_s:,.0f} conversions/s)\n")

    # 4. SQLite WAL Persistence Throughput
    print("--- 4. SQLITE WAL BATCHED INSERTION THROUGHPUT ---")
    wal_res = benchmark_sqlite_wal_insertion(record_count=100_000, batch_size=5_000)
    print(f"Inserted: {wal_res['record_count']:,} records in {wal_res['elapsed_sec']:.2f} s")
    print(f"Write Throughput: {wal_res['inserts_per_sec']:,.0f} records/s\n")

    # 5. Playback HUD Scrubbing Latency
    print("--- 5. MISSION PLAYBACK HUD SEEK & BINARY SEARCH LATENCY ---")
    hud_res = benchmark_hud_scrubbing_latency(points_per_channel=250_000, seek_iterations=1000)
    print(f"Total Points Loaded (4 Channels): {hud_res['total_points_loaded']:,} pts")
    print(f"Latency per 4-channel seek:       {hud_res['us_per_seek_4channels']:.2f} us")
    print(f"Max Seek Frequency:               {hud_res['seeks_per_sec']:,.0f} seeks/s\n")

    # 6. Memory Profile & Garbage Collection
    gc.collect()
    final_mem = get_process_memory_mb()
    print("--- 6. MEMORY FOOTPRINT & RESOURCE STABILITY ---")
    print(f"Peak Process RSS Memory:  {final_mem:.2f} MB")
    print(f"Net Memory Retention:    {final_mem - base_mem:+.2f} MB after processing > 1M records.")
    print("=" * 80)


if __name__ == "__main__":
    main()
