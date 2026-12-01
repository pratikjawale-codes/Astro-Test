"""Unit and integration tests for multi-protocol clock synchronisation (Stage 2 #11)."""

from __future__ import annotations

import json
import socket
import struct
import threading
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication

from astro_test.acquisition.adapters.nidaqmx_adapter import NIDaqmxAdapter
from astro_test.acquisition.adapters.nidaqmx_backend import PhysicalDaqmxBackend
from astro_test.acquisition.adapters.nidaqmx_source import NIDaqmxSource
from astro_test.acquisition.clock_sync import (
    ClockSyncProtocol,
    ClockSyncService,
    ClockSyncStatus,
    GpsNmeaPpsDecoder,
    IrigBDecoder,
    NtpSyncClient,
    datetime_to_ntp_timestamp,
    encode_irig_b_frame,
    format_nmea_sentence,
    parse_ntp_response_packet,
)
from astro_test.contracts.measurement import SequenceOrigin
from astro_test.ui.telemetry_coordinator import TelemetryCoordinator
from astro_test.ui.views.acquisition_setup_view import AcquisitionSetupView
from astro_test.ui.views.operations_view import OperationsOverviewView


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    return app if app is not None else QApplication([])


def test_ntp_live_udp_roundtrip_and_unreachable_fallback():
    """Verify RFC 5905 UDP NTP measurement against a local loopback server with synthetic +25 ms skew."""
    server_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    server_sock.bind(("127.0.0.1", 0))
    server_sock.settimeout(2.0)
    port = server_sock.getsockname()[1]

    stop_flag = threading.Event()
    skew = timedelta(milliseconds=25)

    def _serve_ntp() -> None:
        while not stop_flag.is_set():
            try:
                data, addr = server_sock.recvfrom(1024)
            except TimeoutError:
                continue
            except OSError:
                break
            rx_dt = datetime.now(timezone.utc) + skew
            t2_sec, t2_frac = datetime_to_ntp_timestamp(rx_dt)
            tx_dt = datetime.now(timezone.utc) + skew
            t3_sec, t3_frac = datetime_to_ntp_timestamp(tx_dt)

            resp = bytearray(48)
            resp[0] = (0 << 6) | (4 << 3) | 4  # LI=0, VN=4, Mode=4 (Server)
            resp[1] = 2  # Stratum 2
            resp[2] = 6
            struct.pack_into("!b", resp, 3, -20)
            resp[12:16] = b"GPS\x00"
            # Copy client transmit timestamp (bytes 40..47) -> Originate timestamp (24..31)
            resp[24:32] = data[40:48]
            struct.pack_into("!IIII", resp, 32, t2_sec, t2_frac, t3_sec, t3_frac)
            server_sock.sendto(bytes(resp), addr)

    srv_thread = threading.Thread(target=_serve_ntp, daemon=True)
    srv_thread.start()
    try:
        snap = NtpSyncClient(server="127.0.0.1", port=port, timeout_s=1.0).measure(samples=3)
    finally:
        stop_flag.set()
        server_sock.close()
        srv_thread.join(timeout=1.0)

    assert snap.protocol == ClockSyncProtocol.NTP
    assert snap.is_synchronized is True
    assert snap.status == ClockSyncStatus.LOCKED
    assert snap.stratum_or_quality == "Stratum 2"
    assert abs(snap.offset_ns - 25_000_000.0) < 10_000_000.0
    assert snap.mean_delay_ns >= 0.0

    # Kiss-o'-Death / Stratum 0 must be rejected
    kod = bytearray(48)
    kod[0] = (3 << 6) | (4 << 3) | 4
    kod[1] = 0
    with pytest.raises(ValueError, match="unsynchronized|Kiss-o'-Death"):
        parse_ntp_response_packet(bytes(kod), t1_unix_ns=0, t4_unix_ns=1000)

    # Closed port reports UNAVAILABLE instead of silent fake LOCKED
    unreachable = NtpSyncClient(server="127.0.0.1", port=port, timeout_s=0.1).measure(samples=1)
    assert unreachable.is_synchronized is False
    assert unreachable.status == ClockSyncStatus.UNAVAILABLE


def test_gps_nmea_pps_parsing_tcp_stream_and_void_fix():
    """Verify NMEA-0183 checksum validation, UTC offset, live TCP feed, and void fix holdover."""
    now_utc = datetime.now(timezone.utc)
    hhmmss = now_utc.strftime("%H%M%S.00")
    ddmmyy = now_utc.strftime("%d%m%y")
    zda = format_nmea_sentence(f"GPZDA,{hhmmss},{now_utc.day:02d},{now_utc.month:02d},{now_utc.year},00,00")
    rmc = format_nmea_sentence(f"GPRMC,{hhmmss},A,2836.0000,N,07712.0000,E,0.0,0.0,{ddmmyy},,,A")
    gga = format_nmea_sentence(f"GPGGA,{hhmmss},2836.0000,N,07712.0000,E,2,11,0.8,215.0,M,0.0,M,,")

    dec = GpsNmeaPpsDecoder(endpoint="COM4", pps_terminal="PFI0")
    snap = dec.evaluate_sentences([zda, rmc, gga], host_capture_utc=now_utc, pps_residual_ns=42.0)
    assert snap.protocol == ClockSyncProtocol.GPS_NMEA_PPS
    assert snap.status == ClockSyncStatus.LOCKED
    assert snap.is_synchronized is True
    assert snap.is_hardware_synced is True
    assert snap.clock_id == "GPS:COM4+PFI0"
    assert abs(snap.offset_ns - 42.0) < 1e-6
    assert "11 sats + 1PPS" in snap.stratum_or_quality

    # Void fix ('V') must drop out of synchronized lock
    rmc_void = format_nmea_sentence(f"GPRMC,{hhmmss},V,0000.0000,N,00000.0000,E,0.0,0.0,{ddmmyy},,,N")
    gga_void = format_nmea_sentence(f"GPGGA,{hhmmss},0000.0000,N,00000.0000,E,0,02,99.9,0.0,M,0.0,M,,")
    hold = dec.evaluate_sentences([zda, rmc_void, gga_void], host_capture_utc=now_utc)
    assert hold.is_synchronized is False
    assert hold.status == ClockSyncStatus.HOLDOVER

    # Bad checksum is ignored -> UNAVAILABLE
    bad = dec.evaluate_sentences([zda[:-2] + "FF"], host_capture_utc=now_utc)
    assert bad.is_synchronized is False
    assert bad.status == ClockSyncStatus.UNAVAILABLE

    # Live TCP stream probe
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    tcp_port = srv.getsockname()[1]

    def _tcp_gps() -> None:
        conn, _ = srv.accept()
        with conn:
            conn.sendall(f"{zda}\r\n{rmc}\r\n{gga}\r\n".encode("ascii"))
            try:
                conn.shutdown(socket.SHUT_WR)
            except OSError:
                pass

    th = threading.Thread(target=_tcp_gps, daemon=True)
    th.start()
    try:
        tcp_snap = GpsNmeaPpsDecoder(endpoint=f"127.0.0.1:{tcp_port}").probe_tcp_endpoint("127.0.0.1", tcp_port, timeout_s=1.0)
    finally:
        srv.close()
        th.join(timeout=1.0)
    assert tcp_snap.is_synchronized is True
    assert "11 sats" in tcp_snap.stratum_or_quality


def test_irig_b_ieee1344_frame_roundtrip_and_fault_handling():
    """Verify 100-bit IRIG-B IEEE 1344 BCD + Time Quality encoding and decoding."""
    target_dt = datetime(2026, 7, 19, 14, 37, 52, tzinfo=timezone.utc)
    bits = encode_irig_b_frame(target_dt, time_quality=1)

    decoder = IrigBDecoder(terminal="PFI0")
    decoded = decoder.decode_frame(bits, reference_year=2026)
    assert decoded["utc_dt"] == target_dt
    assert decoded["day_of_year"] == target_dt.timetuple().tm_yday
    assert decoded["time_quality"] == 1

    snap = decoder.evaluate_frame(bits, host_capture_utc=target_dt - timedelta(milliseconds=3))
    assert snap.protocol == ClockSyncProtocol.IRIG_B
    assert snap.status == ClockSyncStatus.LOCKED
    assert snap.is_synchronized is True
    assert snap.is_hardware_synced is True
    assert snap.stratum_or_quality == "IEEE-1344 TQ=1"
    assert abs(snap.offset_ns - 3_000_000.0) < 1e-3

    # TQ=15 (unlocked/fault) or broken position identifier -> FAULT
    fault_bits = encode_irig_b_frame(target_dt, time_quality=15)
    assert decoder.evaluate_frame(fault_bits).status == ClockSyncStatus.FAULT
    broken_marker = list(bits)
    broken_marker[19] = 0
    assert decoder.evaluate_frame(broken_marker).status == ClockSyncStatus.FAULT


def test_nidaqmx_physical_backend_reference_clock_and_hw_timestamps(monkeypatch):
    """Verify PhysicalDaqmxBackend configures RefClk + IO_DEVICE first_samp_timestamp_val when available."""
    import sys
    import types

    hw_epoch = datetime(2026, 11, 30, 12, 0, 0, 125000, tzinfo=timezone.utc)
    created_tasks: list[Any] = []

    class FakeTiming:
        def __init__(self) -> None:
            self.cfg_calls: list[dict] = []
            self.ref_clk_src: str | None = None
            self.ref_clk_rate: float | None = None
            self.first_samp_timestamp_enable: bool = False
            self.first_samp_timestamp_timescale: Any = None
            self.first_samp_timestamp_val: datetime = hw_epoch

        def cfg_samp_clk_timing(self, **kwargs) -> None:
            self.cfg_calls.append(kwargs)

    class FakeAIChannels:
        def add_ai_voltage_chan(self, *args, **kwargs):
            return SimpleNamespace()

    class FakeTask:
        def __init__(self, name: str = "") -> None:
            self.name = name
            self.ai_channels = FakeAIChannels()
            self.timing = FakeTiming()
            self.closed = False
            created_tasks.append(self)

        def start(self) -> None:
            pass

        def read(self, number_of_samples_per_channel: int = 10, timeout: float = 1.0):
            return [[1.1, 1.2, 1.3]]

        def stop(self) -> None:
            pass

        def close(self) -> None:
            self.closed = True

    fake_chassis = SimpleNamespace(
        name="cDAQ1",
        product_type="cDAQ-9189",
        bus_type=SimpleNamespace(name="TCPIP"),
        is_simulated=False,
        chassis_module_devices=[],
        ai_physical_chans=[SimpleNamespace(name="cDAQ1Mod1/ai0")],
        ai_max_multi_chan_rate=50000.0,
        dev_serial_num=123456,
        num_timestamp_engines=1,
        time_trig_supported=True,
        ai_num_sync_pulse_srcs=1,
    )

    fake_nidaqmx = types.ModuleType("nidaqmx")
    fake_system = types.ModuleType("nidaqmx.system")
    fake_consts = types.ModuleType("nidaqmx.constants")

    fake_consts.TerminalConfiguration = SimpleNamespace(
        DIFF=1, RSE=2, NRSE=3, PSEUDO_DIFF=4, DEFAULT=5
    )
    fake_consts.StrainGageBridgeType = SimpleNamespace(
        FULL_BRIDGE_I=1, FULL_BRIDGE_II=2, FULL_BRIDGE_III=3,
        HALF_BRIDGE_I=4, HALF_BRIDGE_II=5, QUARTER_BRIDGE_I=6, QUARTER_BRIDGE_II=7,
    )
    fake_consts.RTDType = SimpleNamespace(
        PT_3851=1, PT_3750=2, PT_3911=3, PT_3916=4, PT_3920=5, PT_3928=6, CUSTOM=7,
    )
    fake_consts.ResistanceConfiguration = SimpleNamespace(TWO_WIRE=2, THREE_WIRE=3, FOUR_WIRE=4)
    fake_consts.CJCSource = SimpleNamespace(BUILT_IN=1, CONSTANT_USER_VALUE=2, SCANNABLE_CHANNEL=3)
    fake_consts.VoltageUnits = SimpleNamespace(VOLTS=1)
    fake_consts.TemperatureUnits = SimpleNamespace(DEG_C=1)
    fake_consts.StrainUnits = SimpleNamespace(STRAIN=1)
    fake_consts.ExcitationSource = SimpleNamespace(INTERNAL=1)
    fake_consts.AccelUnits = SimpleNamespace(G=1)
    fake_consts.AccelSensitivityUnits = SimpleNamespace(MILLIVOLTS_PER_G=1)
    fake_consts.Coupling = SimpleNamespace(AC=1, DC=2)
    fake_consts.AcquisitionType = SimpleNamespace(CONTINUOUS=1)
    fake_consts.Timescale = SimpleNamespace(USE_HOST=1, USE_IO_DEVICE=2)

    class FakeSystem:
        @staticmethod
        def local():
            return SimpleNamespace(driver_version="25.0.0", devices=[fake_chassis])

    fake_system.System = FakeSystem
    fake_system.Device = lambda _dev_id: fake_chassis
    fake_nidaqmx.Task = FakeTask
    fake_nidaqmx.system = fake_system
    fake_nidaqmx.constants = fake_consts

    monkeypatch.setitem(sys.modules, "nidaqmx", fake_nidaqmx)
    monkeypatch.setitem(sys.modules, "nidaqmx.system", fake_system)
    monkeypatch.setitem(sys.modules, "nidaqmx.constants", fake_consts)

    backend = PhysicalDaqmxBackend()
    assert backend.is_driver_available() is True

    adapter = NIDaqmxAdapter(backend=backend)
    src = NIDaqmxSource(
        adapter=adapter,
        device_id="cDAQ1",
        sample_rate_hz=1000.0,
        samples_per_chunk=3,
        sample_clock_source="/cDAQ1/PFI0",
        reference_clock_source="/cDAQ1/PFI1",
        reference_clock_rate_hz=10_000_000.0,
    )
    assert src.connect() is True
    task = created_tasks[-1]
    assert task.timing.cfg_calls[0]["source"] == "/cDAQ1/PFI0"
    assert task.timing.ref_clk_src == "/cDAQ1/PFI1"
    assert task.timing.ref_clk_rate == 10_000_000.0
    assert task.timing.first_samp_timestamp_enable is True
    assert task.timing.first_samp_timestamp_timescale == fake_consts.Timescale.USE_IO_DEVICE

    emitted = []
    src.start_stream(emitted.append)
    deadline = time.time() + 1.5
    while len(emitted) < 3 and time.time() < deadline:
        time.sleep(0.01)
    src.stop_stream()
    src.disconnect()

    assert len(emitted) >= 3
    assert emitted[0].source_timestamp == hw_epoch
    assert emitted[0].source_timestamp_raw == hw_epoch.isoformat()
    assert emitted[0].clock_id == "NI-HW-802.1AS:cDAQ1"
    assert emitted[0].sequence_origin == SequenceOrigin.DEVICE

    # Device reporting 0 hardware timestamp engines must report FREE_RUNNING (no fake lock)
    fake_chassis.num_timestamp_engines = 0
    sync_svc = ClockSyncService()
    adapter.connect("cDAQ1")
    honest_snap = sync_svc.apply_ptp_hardware_sync(adapter=adapter)
    assert honest_snap.status == ClockSyncStatus.FREE_RUNNING
    assert honest_snap.is_hardware_synced is False
    assert honest_snap.stratum_or_quality == "NO_HW_TS_ENGINE"


def test_coordinator_operations_and_acq_setup_reflect_real_clock_sync(tmp_path):
    """Verify OperationsView does not hardcode 802.1AS LOCKED and persists clock sync provenance in run."""
    _ensure_qapp()
    db_file = tmp_path / "clock_sync_ui.db"
    coord = TelemetryCoordinator(db_path=db_file)
    try:
        ops = OperationsOverviewView()
        acq = AcquisitionSetupView()
        acq.set_coordinator(coord)
        coord.clock_sync_updated.connect(ops.update_clock_sync_status)
        ops.update_clock_sync_status(coord.get_clock_sync_snapshot())

        # Default host clock must honestly show HOST LOCAL (FREE-RUNNING), NOT fake IEEE 802.1AS LOCKED
        assert "HOST LOCAL" in ops.lbl_tsn_health.text()
        assert "FREE_RUNNING" in ops.lbl_tsn_health.text()
        assert "802.1AS" not in ops.lbl_tsn_health.text()

        # Apply IRIG-B lock via coordinator clock_sync_service -> updates both OperationsView and AcquisitionSetupView
        target_dt = datetime.now(timezone.utc)
        irig_bits = encode_irig_b_frame(target_dt, time_quality=0)
        snap = coord.clock_sync_service.apply_irig_b_frame(irig_bits, terminal="PFI0")
        assert snap.status == ClockSyncStatus.LOCKED
        assert "IRIG-B" in ops.lbl_tsn_health.text()
        assert "LOCKED" in ops.lbl_tsn_health.text()
        assert "IRIG-B:PFI0" in acq.lbl_clock_sync_status.text()
        assert "[HW-SYNC]" in acq.lbl_clock_sync_status.text()

        # Starting a run records clock_sync provenance in config_snapshot_json
        run_id = coord.start_new_run(run_name="IRIG Sync Provenance Run", operator="QA Engineer")
        coord.stop_run()
        run_rec = coord.repository.get_run(run_id)
        snapshot_meta = json.loads(run_rec.config_snapshot_json)
        assert snapshot_meta["clock_sync"]["protocol"] == "IRIG_B"
        assert snapshot_meta["clock_sync"]["clock_id"] == "IRIG-B:PFI0"
        assert snapshot_meta["clock_sync"]["is_hardware_synced"] is True

        # Clicking SYNC button in AcquisitionSetupView under HOST_LOCAL switches back honestly
        idx_host = acq.combo_clock_protocol.findData(ClockSyncProtocol.HOST_LOCAL.value)
        acq.combo_clock_protocol.setCurrentIndex(idx_host)
        acq.btn_sync_clock.click()
        assert "HOST:LOCAL_SYSTEM" in acq.lbl_clock_sync_status.text()
        assert "HOST LOCAL" in ops.lbl_tsn_health.text()
    finally:
        coord.close()


def test_pps_terminal_without_measured_residual_does_not_claim_locked_or_40ns_jitter():
    """Verify setting a PPS terminal name alone never fabricates LOCKED, hardware-sync, or 40 ns jitter."""
    now_utc = datetime.now(timezone.utc)
    hhmmss = now_utc.strftime("%H%M%S.00")
    ddmmyy = now_utc.strftime("%d%m%y")
    zda = format_nmea_sentence(f"GPZDA,{hhmmss},{now_utc.day:02d},{now_utc.month:02d},{now_utc.year},00,00")
    rmc = format_nmea_sentence(f"GPRMC,{hhmmss},A,2836.0000,N,07712.0000,E,0.0,0.0,{ddmmyy},,,A")
    gga = format_nmea_sentence(f"GPGGA,{hhmmss},2836.0000,N,07712.0000,E,2,11,0.8,215.0,M,0.0,M,,")

    # 1. PPS terminal configured, but NO measured 1PPS edge residual provided
    dec = GpsNmeaPpsDecoder(endpoint="COM4", pps_terminal="PFI0")
    unmeasured = dec.evaluate_sentences([zda, rmc, gga], host_capture_utc=now_utc)
    assert unmeasured.status == ClockSyncStatus.SYNCHRONIZED
    assert unmeasured.is_hardware_synced is False
    assert unmeasured.jitter_ns == 0.0
    assert "1PPS unmeasured" in unmeasured.stratum_or_quality
    assert "no 1PPS residual measured" in unmeasured.detail

    # 2. Measured 1PPS residual + measured jitter -> LOCKED + hardware-synced with real jitter
    measured = dec.evaluate_sentences(
        [zda, rmc, gga],
        host_capture_utc=now_utc,
        pps_residual_ns=125.0,
        pps_jitter_ns=18.5,
    )
    assert measured.status == ClockSyncStatus.LOCKED
    assert measured.is_hardware_synced is True
    assert measured.jitter_ns == pytest.approx(18.5)
    assert "aligned to measured 1PPS on PFI0" in measured.detail

    # 3. Unattached IRIG-B with NI reference clock configured must not claim hardware sync while UNAVAILABLE
    svc = ClockSyncService()
    svc.ni_reference_clock_source = "PXI_Clk10"
    irig_wait = svc.probe_active_sync(ClockSyncProtocol.IRIG_B)
    assert irig_wait.status == ClockSyncStatus.UNAVAILABLE
    assert irig_wait.is_hardware_synced is False
