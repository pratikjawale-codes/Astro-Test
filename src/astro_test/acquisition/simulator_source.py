"""Simulator acquisition source adapter."""

import logging
import threading
import time
from typing import Callable

from astro_test.acquisition.base_source import BaseAcquisitionSource, SourceStatus
from astro_test.contracts.hardware import AcquisitionState, AdapterDiagnostics
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.simulator.deterministic_simulator import DeterministicSimulator

logger = logging.getLogger("astro_test.acquisition.simulator")


class SimulatorSource(BaseAcquisitionSource):
    """
    Acquisition adapter that drives the deterministic synthetic simulator.
    Can stream on a dedicated background thread with accurate pacing.
    """

    def __init__(
        self,
        simulator: DeterministicSimulator | None = None,
        sample_rate_hz: float = 50.0,
        source_id: str = "SIM_SOURCE_01",
    ) -> None:
        super().__init__(source_id=source_id, source_name="Deterministic Synthetic Simulator")
        self.simulator = simulator or DeterministicSimulator()
        self.sample_rate_hz = sample_rate_hz
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._callback: Callable[[MeasurementRecord], None] | None = None
        self._lock = threading.Lock()

    def connect(self) -> bool:
        with self._lock:
            if self._status in (SourceStatus.CONNECTED, SourceStatus.STREAMING):
                return True
            self._status = SourceStatus.CONNECTING
            logger.info("Connecting to SimulatorSource '%s'...", self.source_id)
            self.simulator.reset()
            self._samples_emitted = 0
            self._status = SourceStatus.CONNECTED
            logger.info("SimulatorSource connected successfully.")
            return True

    def disconnect(self) -> None:
        self.stop_stream()
        with self._lock:
            self._status = SourceStatus.DISCONNECTED
            logger.info("SimulatorSource '%s' disconnected.", self.source_id)

    def start_stream(self, callback: Callable[[MeasurementRecord], None]) -> None:
        with self._lock:
            if self._status != SourceStatus.CONNECTED:
                if not self.connect():
                    raise RuntimeError("Failed to connect simulator before streaming.")

            self._callback = callback
            self._stop_event.clear()
            self._status = SourceStatus.STREAMING
            self._thread = threading.Thread(
                target=self._stream_worker,
                name=f"SimWorker-{self.source_id}",
                daemon=True,
            )
            self._thread.start()
            logger.info("SimulatorSource streaming started at %.1f Hz.", self.sample_rate_hz)

    @property
    def diagnostics(self) -> AdapterDiagnostics:
        """Operational diagnostics and health status for SimulatorSource."""
        state_map = {
            SourceStatus.DISCONNECTED: AcquisitionState.DISCONNECTED,
            SourceStatus.CONNECTING: AcquisitionState.CONFIG_VALIDATED,
            SourceStatus.CONNECTED: AcquisitionState.ARMED,
            SourceStatus.STREAMING: AcquisitionState.ACQUIRING,
            SourceStatus.PAUSED: AcquisitionState.ARMED,
            SourceStatus.ERROR: AcquisitionState.ERROR,
            SourceStatus.COMPLETED: AcquisitionState.CLOSED,
        }
        return AdapterDiagnostics(
            adapter_id=self.source_id,
            device_identity_verified=True,
            connection_state=state_map.get(self._status, AcquisitionState.DISCONNECTED),
            read_only_capability_confirmed=True,
            driver_version="SIMULATOR_2.0",
            firmware_version=None,
            buffer_overrun_count=0,
            clock_sync_status="SYNCHRONIZED_UTC",
            eligible_for_physical_acquisition=False,
        )

    def stop_stream(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        # Flush any remaining delayed samples in the buffer so none are lost on stop
        if self.simulator.has_pending_delayed:
            drained = self.simulator.drain_delayed_samples()
            for rec in drained:
                if self._callback:
                    self._callback(rec)
                    self._samples_emitted += 1
        with self._lock:
            if self._status == SourceStatus.STREAMING:
                self._status = SourceStatus.CONNECTED
            logger.info("SimulatorSource streaming stopped. Total emitted: %d", self._samples_emitted)

    def _stream_worker(self) -> None:
        interval_s = 1.0 / self.sample_rate_hz
        sim_time_s = 0.0

        try:
            while not self._stop_event.is_set():
                loop_start = time.perf_counter()

                records = self.simulator.generate_step(t=sim_time_s)
                for record in records:
                    if self._callback and not self._stop_event.is_set():
                        self._callback(record)
                        self._samples_emitted += 1

                sim_time_s += interval_s
                elapsed = time.perf_counter() - loop_start
                sleep_time = interval_s - elapsed
                if sleep_time > 0:
                    time.sleep(sleep_time)
        except Exception as exc:
            logger.exception("Unexpected error in simulator worker thread: %s", exc)
            with self._lock:
                self._status = SourceStatus.ERROR
