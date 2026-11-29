"""Run Manifest Service generating auditable cryptographic manifests for completed runs.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 6.1).
Requirement: REQ-DATA-002 (Durable Run Manifest).
"""

import logging
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import uuid

from astro_test.contracts.run import RunManifestContract
from astro_test.storage.repository import TelemetryRepository

logger = logging.getLogger("astro_test.storage.manifest")


def get_git_commit_hash() -> str:
    """Attempts to retrieve the current git commit hash, or returns UNKNOWN."""
    try:
        res = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if res.returncode == 0:
            return res.stdout.strip()
    except (subprocess.SubprocessError, OSError) as exc:
        logger.warning("Failed to resolve git commit hash: %s", exc, exc_info=True)
    return "UNKNOWN"


class ManifestService:
    """
    Constructs, hashes, persists, and exports cryptographic RunManifestContract instances.
    Guarantees every acquisition run produces an immutable audit manifest.
    """

    def __init__(
        self,
        repository: TelemetryRepository,
        manifest_dir: Path | str = "data/manifests",
    ) -> None:
        self.repository = repository
        self.manifest_dir = Path(manifest_dir)
        self.manifest_dir.mkdir(parents=True, exist_ok=True)

    def create_manifest(
        self,
        run_id: str,
        run_status: str | None = None,
        chunk_inventory: list[dict[str, Any]] | None = None,
        dropped_count: int = 0,
        export_file: bool = True,
    ) -> RunManifestContract:
        """
        Builds, persists to SQLite, and optionally exports to disk an immutable
        cryptographic RunManifestContract for the specified test run.
        """
        run = self.repository.get_run(run_id)
        if not run:
            raise ValueError(f"Run {run_id} not found in database; cannot generate manifest")

        channels = self.repository.get_channels(run_id)
        stats = self.repository.get_run_measurement_stats(run_id)

        now_iso = datetime.now(timezone.utc).isoformat()
        start_iso = run.start_time.isoformat() if run.start_time else (stats.get("first_timestamp") or now_iso)
        stop_iso = run.end_time.isoformat() if run.end_time else (stats.get("last_timestamp") or now_iso)

        status_str = run_status or run.status.value

        # Snapshot active channels
        ch_snapshots = [
            {
                "channel_id": ch.channel_id,
                "label": ch.label,
                "quantity": ch.quantity,
                "engineering_unit": ch.engineering_unit,
                "canonical_unit": ch.canonical_unit,
                "sample_rate_hz": ch.expected_rate_hz,
                "sensor_id": ch.sensor_id,
            }
            for ch in channels
        ]

        # Extract source devices from channels
        devices = []
        seen_devices = set()
        for ch in channels:
            dev_id = getattr(ch, "device_id", "DEV_SIM_01")
            if dev_id not in seen_devices:
                seen_devices.add(dev_id)
                devices.append({
                    "device_id": dev_id,
                    "adapter": getattr(ch, "source_adapter", "SIMULATOR"),
                    "hardware_channel": getattr(ch, "physical_channel_name", "ai0"),
                })

        # Calculate exact counts
        total_persisted = stats.get("total_samples", 0)
        total_acquired = total_persisted + dropped_count

        manifest_id = f"MAN-{run_id}-{uuid.uuid4().hex[:8]}"
        git_hash = get_git_commit_hash()

        manifest = RunManifestContract(
            manifest_version="2.0.0",
            manifest_id=manifest_id,
            run_id=run_id,
            project_id="ASTRO_TEST_PROJECT",
            run_status=status_str,
            start_time_utc=start_iso,
            stop_time_utc=stop_iso,
            software_version=run.software_version or "0.2.0",
            git_commit_hash=git_hash,
            devices=devices,
            channels=ch_snapshots,
            sensors=[],
            total_samples_acquired=total_acquired,
            total_samples_persisted=total_persisted,
            dropped_sample_count=dropped_count,
            chunk_inventory=chunk_inventory or [],
        ).with_computed_hash()

        # 1. Persist to SQLite
        self.repository.save_run_manifest(manifest)

        # 2. Export JSON to disk if requested
        if export_file:
            out_path = self.manifest_dir / f"{run_id}_manifest.json"
            out_path.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
            logger.info("Exported manifest JSON to: %s", out_path)

        return manifest
