"""Acquisition package for ASTRO-TEST."""

from .base_source import BaseAcquisitionSource, SourceStatus
from .clock_sync import ClockSyncProtocol, ClockSyncService, ClockSyncSnapshot, ClockSyncStatus
from .simulator_source import SimulatorSource
from .csv_replay_source import CsvReplaySource
from .chunk_buffer import SampleChunkAccumulator
from .ingestion_pipeline import IngestionPipeline
from .adapters import NIDaqmxAdapter, NIDaqmxSource

__all__ = [
    "BaseAcquisitionSource",
    "SourceStatus",
    "ClockSyncProtocol",
    "ClockSyncService",
    "ClockSyncSnapshot",
    "ClockSyncStatus",
    "SimulatorSource",
    "CsvReplaySource",
    "SampleChunkAccumulator",
    "IngestionPipeline",
    "NIDaqmxAdapter",
    "NIDaqmxSource",
]
