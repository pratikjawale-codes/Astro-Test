"""High-throughput Sample Chunk Accumulator and Timing Domain Buffer.

Governing Specification: ASTRA-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 5.2, 5.5).
Requirements:
- REQ-DATA-001: Chunked transfer avoiding Python object-per-sample overhead.
- REQ-TIME-001: Distinct hardware, receive, and monotonic timestamp preservation.
- Cryptographic SHA-256 binary payload verification.
- Chunk inventory generation for durable RunManifestContract.
"""

import hashlib
import logging
import struct
import uuid
from typing import Any, Callable

from astra_test.contracts.measurement import MeasurementRecord, SampleChunkContract, TimebaseDescriptor

logger = logging.getLogger("astra_test.acquisition.chunk_buffer")


class SampleChunkAccumulator:
    """
    Accumulates single-sample MeasurementRecord streams into typed, contiguous
    SampleChunkContract structures per channel.
    Maintains cryptographic payload hashes and builds the chunk inventory
    required for durable RunManifestContract generation.
    """

    def __init__(
        self,
        run_id: str,
        chunk_size: int = 100,
        default_timebase_id: str = "TB_SYSTEM_DEFAULT",
        on_chunk_ready: Callable[[SampleChunkContract], None] | None = None,
    ) -> None:
        self.run_id = run_id
        self.chunk_size = chunk_size
        self.default_timebase_id = default_timebase_id
        self.on_chunk_ready = on_chunk_ready

        # Channel-keyed buffers: channel_id -> list[MeasurementRecord]
        self._buffers: dict[str, list[MeasurementRecord]] = {}
        # Manifest inventory of all committed chunks
        self._chunk_inventory: list[dict[str, Any]] = []
        self._total_chunks_produced: int = 0
        self._total_samples_accumulated: int = 0

    @property
    def total_chunks_produced(self) -> int:
        """Total number of completed chunks emitted."""
        return self._total_chunks_produced

    @property
    def total_samples_accumulated(self) -> int:
        """Total number of individual samples processed."""
        return self._total_samples_accumulated

    def get_chunk_inventory(self) -> list[dict[str, Any]]:
        """Returns deep copy of chunk inventory for RunManifestContract."""
        return [dict(item) for item in self._chunk_inventory]

    def add_sample(self, record: MeasurementRecord) -> SampleChunkContract | None:
        """
        Adds a measurement sample to its channel buffer.
        If the buffer reaches chunk_size, packs and returns a SampleChunkContract.
        """
        cid = record.channel_id
        if cid not in self._buffers:
            self._buffers[cid] = []

        self._buffers[cid].append(record)
        self._total_samples_accumulated += 1

        if len(self._buffers[cid]) >= self.chunk_size:
            return self._flush_channel(cid)
        return None

    def flush(self) -> list[SampleChunkContract]:
        """Flushes all pending channel buffers and returns all produced chunks."""
        emitted: list[SampleChunkContract] = []
        for cid in list(self._buffers.keys()):
            chunk = self._flush_channel(cid)
            if chunk is not None:
                emitted.append(chunk)
        return emitted

    def _flush_channel(self, channel_id: str) -> SampleChunkContract | None:
        """Packs buffered records for a channel into a SampleChunkContract."""
        records = self._buffers.get(channel_id, [])
        if not records:
            return None

        self._buffers[channel_id] = []

        first_rec = records[0]
        last_rec = records[-1]
        sample_count = len(records)
        chunk_uuid = str(uuid.uuid4())

        # Extract homogeneous values and timestamps
        values: list[float] = [r.engineering_value for r in records]
        # Precise timestamps: host receive monotonic or wall clock nanoseconds
        timestamps_ns: list[int] = [
            r.receive_monotonic_ns or int(r.receive_timestamp.timestamp() * 1e9)
            for r in records
        ]
        quality_flags: list[int] = [
            int(r.quality_status) if isinstance(r.quality_status, int) else 0
            for r in records
        ]

        # Compute SHA-256 of packed binary doubles (<f8)
        binary_payload = struct.pack(f"<{sample_count}d", *values)
        payload_sha256 = hashlib.sha256(binary_payload).hexdigest()

        chunk = SampleChunkContract(
            schema_version=2,
            chunk_id=chunk_uuid,
            run_id=self.run_id,
            source_id=first_rec.source_id or "UNKNOWN_SOURCE",
            channel_id=channel_id,
            timebase_id=self.default_timebase_id,
            first_sequence=first_rec.sequence_number,
            sample_count=sample_count,
            dtype="<f8",
            values=values,
            timestamps_ns=timestamps_ns,
            quality_flags=quality_flags,
            canonical_unit=first_rec.canonical_unit or first_rec.engineering_unit,
            payload_sha256=payload_sha256,
        )

        # Record in inventory
        inventory_entry = {
            "chunk_id": chunk_uuid,
            "channel_id": channel_id,
            "first_sequence": first_rec.sequence_number,
            "last_sequence": last_rec.sequence_number,
            "sample_count": sample_count,
            "payload_sha256": payload_sha256,
        }
        self._chunk_inventory.append(inventory_entry)
        self._total_chunks_produced += 1

        if self.on_chunk_ready:
            try:
                self.on_chunk_ready(chunk)
            except Exception as exc:
                logger.error("Error in on_chunk_ready callback for %s: %s", chunk_uuid, exc)

        return chunk
