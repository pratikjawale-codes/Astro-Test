"""Unit tests for acquisition sources and ingestion pipeline (Stage 3)."""

import csv
import time
from datetime import datetime, timezone
from pathlib import Path
import pytest

from astra_test.acquisition.base_source import SourceStatus
from astra_test.acquisition.simulator_source import SimulatorSource
from astra_test.acquisition.csv_replay_source import CsvReplaySource
from astra_test.acquisition.ingestion_pipeline import IngestionPipeline
from astra_test.contracts.measurement import MeasurementRecord
from astra_test.simulator.deterministic_simulator import DeterministicSimulator


def test_simulator_source_lifecycle():
    """Verify SimulatorSource connection and streaming lifecycle."""
    sim = DeterministicSimulator(seed=42)
    source = SimulatorSource(simulator=sim, sample_rate_hz=50.0)

    assert source.status == SourceStatus.DISCONNECTED
    assert source.connect() is True
    assert source.status == SourceStatus.CONNECTED

    collected: list[MeasurementRecord] = []
    source.start_stream(callback=lambda r: collected.append(r))
    assert source.is_streaming is True

    # Allow stream worker to run for 100ms
    time.sleep(0.15)

    source.stop_stream()
    assert source.status == SourceStatus.CONNECTED
    assert len(collected) > 0
    assert source.samples_emitted == len(collected)

    source.disconnect()
    assert source.status == SourceStatus.DISCONNECTED


def test_csv_replay_source(tmp_path: Path):
    """Verify CsvReplaySource accurately reads, parses, and streams recorded data."""
    csv_file = tmp_path / "test_run.csv"
    now_iso = datetime.now(timezone.utc).isoformat()

    # Create test CSV fixture
    with open(csv_file, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "run_id", "channel_id", "sensor_id", "sequence_number",
            "source_timestamp", "receive_timestamp", "raw_value", "raw_unit",
            "engineering_value", "engineering_unit", "quality_status"
        ])
        for seq in range(10):
            writer.writerow([
                "RUN-CSV-01", "CH-001", "PT-01", seq,
                now_iso, now_iso, 5.0, "V", 5000.0 + seq, "kPa", 0
            ])

    replay_source = CsvReplaySource(csv_path=csv_file, playback_speed=0)  # Fast replay
    assert replay_source.connect() is True

    replayed: list[MeasurementRecord] = []
    replay_source.start_stream(callback=lambda r: replayed.append(r))

    time.sleep(0.1)
    replay_source.stop_stream()

    assert len(replayed) == 10
    assert replayed[0].run_id == "RUN-CSV-01"
    assert replayed[9].sequence_number == 9
    assert replayed[9].engineering_value == 5009.0


def test_ingestion_pipeline_end_to_end():
    """Verify IngestionPipeline delivers validated records into the thread-safe queue."""
    sim = DeterministicSimulator(seed=42)
    source = SimulatorSource(simulator=sim, sample_rate_hz=100.0)
    pipeline = IngestionPipeline(source=source, max_queue_size=1000)

    assert pipeline.start() is True
    time.sleep(0.15)  # Collect ~60 samples
    pipeline.stop()

    drained = pipeline.drain_records(max_records=500)
    assert len(drained) > 0
    assert pipeline.validator.total_ingested == len(drained)

    # Verify all records in queue are valid MeasurementRecords
    for rec in drained:
        assert isinstance(rec, MeasurementRecord)
        assert rec.run_id != ""
        assert rec.raw_value is not None
        assert rec.engineering_value is not None
