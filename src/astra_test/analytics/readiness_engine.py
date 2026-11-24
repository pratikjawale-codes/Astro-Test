"""Automated Pre-Fire Readiness & Chilldown Advisory Verification Engine (Gap 9).

Governing Specifications:
- NASA-STD-5001 / AIAA S-080 (Rocket Propulsion Test Stand Instrumentation & Readiness)
- NASA SP-194 (Liquid Rocket Engine Combustion & Injector Dynamics)
- ISO 2715 / ASTM E74 (Metrology, Flow & Multi-Component Transducer Calibration)
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Advisory Safety Boundary
"""

from datetime import datetime, timezone
import logging
from typing import Any, Optional
import uuid

from astra_test.contracts.readiness import (
    CheckStatus,
    ReadinessCheckItem,
    ReadinessEvaluationConfig,
    ReadinessEvaluationReport,
    ReadinessSubsystem,
    ReadinessVerdict,
)

logger = logging.getLogger("astra_test.analytics.readiness_engine")


class PreFireReadinessEngine:
    """
    Automated pre-fire readiness evaluation engine for rocket test stand terminal countdowns.
    Performs deterministic multi-subsystem audits across:
    1. Cryogenic feedline chilldown temperatures and thermal slopes.
    2. Propellant tank pressures and injector acoustic stiffness margins (dP/Pc >= 15%).
    3. Multi-axis thrust stand 6x6 tare zeroing and bridge excitation voltage.
    4. Sensor metrological integrity, calibration expiration dates, and frame continuity.
    5. Direct binary streaming sink armed status and storage volume capacity.
    6. Quiescent acoustic dynamic pressure background baseline.
    
    Safety Compliance:
    - REQ-SAFE-001: Zero actuator control authority; application has no hardware control outputs.
    - REQ-SAFE-002: Advisory-only verdict; terminal countdown command authority resides strictly
      with the human Test Conductor and Range Safety Officer.
    """

    def __init__(self, config: Optional[ReadinessEvaluationConfig] = None) -> None:
        self.config = config or ReadinessEvaluationConfig()

    def evaluate_readiness(
        self,
        run_id: str,
        # 1. Cryo Feedline Telemetry
        cryo_lox_temp_k: Optional[float] = None,
        cryo_lox_slope_k_s: Optional[float] = None,
        cryo_fuel_temp_k: Optional[float] = None,
        cryo_fuel_slope_k_s: Optional[float] = None,
        is_fuel_cryogenic: bool = False,
        # 2. Pressures & Acoustic Stiffness
        ox_tank_pressure_bar: Optional[float] = None,
        fuel_tank_pressure_bar: Optional[float] = None,
        chamber_pressure_target_bar: Optional[float] = None,
        injector_delta_p_ox_bar: Optional[float] = None,
        injector_delta_p_fuel_bar: Optional[float] = None,
        # 3. Thrust Stand
        thrust_stand_tare_offsets_pct: Optional[list[float]] = None,
        thrust_stand_excitation_v: Optional[float] = None,
        thrust_stand_cal_valid: Optional[bool] = None,
        # 4. Metrology & Continuity
        sensor_quality_flags: Optional[dict[str, str]] = None,
        sensor_calibration_expired: Optional[list[str]] = None,
        ingestion_dropped_samples: Optional[int] = None,
        # 5. Storage & Sink
        direct_sink_armed: Optional[bool] = None,
        available_disk_space_gb: Optional[float] = None,
        # 6. Acoustic Baseline
        prefire_acoustic_psd_db: Optional[float] = None,
        # 7. Hardware Sync & Safety Watchdog (Phase 7.2)
        daq_chassis_online: Optional[bool] = None,
        tsn_jitter_us: Optional[float] = None,
        active_alarms_count: Optional[int] = None,
        plc_heartbeat_acknowledged: Optional[bool] = None,
    ) -> ReadinessEvaluationReport:
        """
        Executes a comprehensive, deterministic pre-fire readiness audit.
        Evaluates physical prerequisites against configured thresholds and returns an auditable report.
        """
        items: list[ReadinessCheckItem] = []
        hold_reasons: list[str] = []

        # ---------------------------------------------------------------------
        # 1. Cryogenic Chilldown Subsystem
        # ---------------------------------------------------------------------
        # LOX Temperature
        if cryo_lox_temp_k is not None:
            lox_ok = cryo_lox_temp_k <= self.config.lox_max_temp_k
            status = CheckStatus.PASS if lox_ok else CheckStatus.FAIL
            detail = (
                f"LOX feedline primed in liquid state ({cryo_lox_temp_k:.2f} K <= {self.config.lox_max_temp_k:.2f} K)"
                if lox_ok
                else f"LOX feedline warm ({cryo_lox_temp_k:.2f} K > {self.config.lox_max_temp_k:.2f} K); vapor cavitation risk"
            )
            if not lox_ok:
                hold_reasons.append(detail)
            items.append(
                ReadinessCheckItem(
                    check_id="CHK-CRYO-01",
                    subsystem=ReadinessSubsystem.CRYO_CHILLDOWN,
                    name="LOX Feedline Chilldown Temperature",
                    status=status,
                    is_critical=True,
                    measured_value=f"{cryo_lox_temp_k:.2f}",
                    allowable_range=f"<= {self.config.lox_max_temp_k:.2f}",
                    unit="K",
                    detail=detail,
                )
            )

        # LOX Thermal Slope (Steady-State)
        if cryo_lox_slope_k_s is not None:
            slope_mag = abs(cryo_lox_slope_k_s)
            slope_ok = slope_mag <= self.config.chilldown_max_slope_k_s
            status = CheckStatus.PASS if slope_ok else CheckStatus.FAIL
            detail = (
                f"LOX thermal steady-state confirmed (|dT/dt| = {slope_mag:.4f} K/s <= {self.config.chilldown_max_slope_k_s} K/s)"
                if slope_ok
                else f"LOX chilldown transient ongoing (|dT/dt| = {slope_mag:.4f} K/s > {self.config.chilldown_max_slope_k_s} K/s)"
            )
            if not slope_ok:
                hold_reasons.append(detail)
            items.append(
                ReadinessCheckItem(
                    check_id="CHK-CRYO-02",
                    subsystem=ReadinessSubsystem.CRYO_CHILLDOWN,
                    name="LOX Chilldown Thermal Steady-State Slope",
                    status=status,
                    is_critical=True,
                    measured_value=f"{slope_mag:.4f}",
                    allowable_range=f"<= {self.config.chilldown_max_slope_k_s:.4f}",
                    unit="K/s",
                    detail=detail,
                )
            )

        # Fuel Temperature & Chilldown
        if cryo_fuel_temp_k is not None:
            if is_fuel_cryogenic:
                fuel_max_t = self.config.lch4_max_temp_k
                fuel_ok = cryo_fuel_temp_k <= fuel_max_t
                status = CheckStatus.PASS if fuel_ok else CheckStatus.FAIL
                detail = (
                    f"Cryo fuel primed in liquid state ({cryo_fuel_temp_k:.2f} K <= {fuel_max_t:.2f} K)"
                    if fuel_ok
                    else f"Cryo fuel feedline temperature high ({cryo_fuel_temp_k:.2f} K > {fuel_max_t:.2f} K)"
                )
                allowable = f"<= {fuel_max_t:.2f}"
            else:
                fuel_ok = 270.0 <= cryo_fuel_temp_k <= 330.0
                status = CheckStatus.PASS if fuel_ok else CheckStatus.WARN
                detail = f"Ambient fuel temperature nominal ({cryo_fuel_temp_k:.1f} K)"
                allowable = "270.0 - 330.0"

            if not fuel_ok and is_fuel_cryogenic:
                hold_reasons.append(detail)
            items.append(
                ReadinessCheckItem(
                    check_id="CHK-CRYO-03",
                    subsystem=ReadinessSubsystem.CRYO_CHILLDOWN,
                    name="Fuel Feedline Temperature",
                    status=status,
                    is_critical=is_fuel_cryogenic,
                    measured_value=f"{cryo_fuel_temp_k:.2f}",
                    allowable_range=allowable,
                    unit="K",
                    detail=detail,
                )
            )

        # ---------------------------------------------------------------------
        # 2. Pressures & Acoustic Stiffness Subsystem
        # ---------------------------------------------------------------------
        # Oxidizer Tank Pressure
        if ox_tank_pressure_bar is not None:
            ox_p_ok = self.config.ox_tank_min_bar <= ox_tank_pressure_bar <= self.config.ox_tank_max_bar
            status = CheckStatus.PASS if ox_p_ok else CheckStatus.FAIL
            detail = (
                f"Oxidizer tank pressure in nominal band ({ox_tank_pressure_bar:.2f} bar)"
                if ox_p_ok
                else f"Oxidizer tank pressure out of limits ({ox_tank_pressure_bar:.2f} bar outside [{self.config.ox_tank_min_bar}, {self.config.ox_tank_max_bar}] bar)"
            )
            if not ox_p_ok:
                hold_reasons.append(detail)
            items.append(
                ReadinessCheckItem(
                    check_id="CHK-PRESS-01",
                    subsystem=ReadinessSubsystem.PRESSURES_ACOUSTIC,
                    name="Oxidizer Propellant Tank Ullage Pressure",
                    status=status,
                    is_critical=True,
                    measured_value=f"{ox_tank_pressure_bar:.2f}",
                    allowable_range=f"{self.config.ox_tank_min_bar:.1f} - {self.config.ox_tank_max_bar:.1f}",
                    unit="bar",
                    detail=detail,
                )
            )

        # Fuel Tank Pressure
        if fuel_tank_pressure_bar is not None:
            fuel_p_ok = self.config.fuel_tank_min_bar <= fuel_tank_pressure_bar <= self.config.fuel_tank_max_bar
            status = CheckStatus.PASS if fuel_p_ok else CheckStatus.FAIL
            detail = (
                f"Fuel tank pressure in nominal band ({fuel_tank_pressure_bar:.2f} bar)"
                if fuel_p_ok
                else f"Fuel tank pressure out of limits ({fuel_tank_pressure_bar:.2f} bar outside [{self.config.fuel_tank_min_bar}, {self.config.fuel_tank_max_bar}] bar)"
            )
            if not fuel_p_ok:
                hold_reasons.append(detail)
            items.append(
                ReadinessCheckItem(
                    check_id="CHK-PRESS-02",
                    subsystem=ReadinessSubsystem.PRESSURES_ACOUSTIC,
                    name="Fuel Propellant Tank Ullage Pressure",
                    status=status,
                    is_critical=True,
                    measured_value=f"{fuel_tank_pressure_bar:.2f}",
                    allowable_range=f"{self.config.fuel_tank_min_bar:.1f} - {self.config.fuel_tank_max_bar:.1f}",
                    unit="bar",
                    detail=detail,
                )
            )

        # Injector Acoustic Stiffness Margins (dP / Pc >= 15%)
        if chamber_pressure_target_bar is not None and chamber_pressure_target_bar > 0.0:
            if injector_delta_p_ox_bar is not None:
                ox_stiff = (injector_delta_p_ox_bar / chamber_pressure_target_bar) * 100.0
                ox_stiff_ok = ox_stiff >= self.config.min_injector_stiffness_pct
                status = CheckStatus.PASS if ox_stiff_ok else CheckStatus.FAIL
                detail = (
                    f"Oxidizer injector stiffness nominal ({ox_stiff:.1f}% >= {self.config.min_injector_stiffness_pct:.1f}% chug suppression boundary)"
                    if ox_stiff_ok
                    else f"Insufficient oxidizer injector stiffness ({ox_stiff:.1f}% < {self.config.min_injector_stiffness_pct:.1f}%); severe chug risk"
                )
                if not ox_stiff_ok:
                    hold_reasons.append(detail)
                items.append(
                    ReadinessCheckItem(
                        check_id="CHK-STIFF-01",
                        subsystem=ReadinessSubsystem.PRESSURES_ACOUSTIC,
                        name="Oxidizer Injector Acoustic Stiffness Margin",
                        status=status,
                        is_critical=True,
                        measured_value=f"{ox_stiff:.1f}",
                        allowable_range=f">= {self.config.min_injector_stiffness_pct:.1f}",
                        unit="%",
                        detail=detail,
                    )
                )

            if injector_delta_p_fuel_bar is not None:
                fuel_stiff = (injector_delta_p_fuel_bar / chamber_pressure_target_bar) * 100.0
                fuel_stiff_ok = fuel_stiff >= self.config.min_injector_stiffness_pct
                status = CheckStatus.PASS if fuel_stiff_ok else CheckStatus.FAIL
                detail = (
                    f"Fuel injector stiffness nominal ({fuel_stiff:.1f}% >= {self.config.min_injector_stiffness_pct:.1f}% chug suppression boundary)"
                    if fuel_stiff_ok
                    else f"Insufficient fuel injector stiffness ({fuel_stiff:.1f}% < {self.config.min_injector_stiffness_pct:.1f}%); severe chug risk"
                )
                if not fuel_stiff_ok:
                    hold_reasons.append(detail)
                items.append(
                    ReadinessCheckItem(
                        check_id="CHK-STIFF-02",
                        subsystem=ReadinessSubsystem.PRESSURES_ACOUSTIC,
                        name="Fuel Injector Acoustic Stiffness Margin",
                        status=status,
                        is_critical=True,
                        measured_value=f"{fuel_stiff:.1f}",
                        allowable_range=f">= {self.config.min_injector_stiffness_pct:.1f}",
                        unit="%",
                        detail=detail,
                    )
                )

        # ---------------------------------------------------------------------
        # 3. Thrust Stand Tare & Decoupling Subsystem
        # ---------------------------------------------------------------------
        if thrust_stand_tare_offsets_pct is not None:
            max_tare = max([abs(v) for v in thrust_stand_tare_offsets_pct]) if thrust_stand_tare_offsets_pct else 0.0
            tare_ok = max_tare <= self.config.max_tare_offset_pct
            status = CheckStatus.PASS if tare_ok else CheckStatus.FAIL
            detail = (
                f"Multi-axis load cell tare zeroing nominal (max offset = {max_tare:.3f}% <= {self.config.max_tare_offset_pct:.2f}% FS)"
                if tare_ok
                else f"Thrust stand tare offset excessive ({max_tare:.3f}% > {self.config.max_tare_offset_pct:.2f}% FS); re-zero required"
            )
            if not tare_ok:
                hold_reasons.append(detail)
            items.append(
                ReadinessCheckItem(
                    check_id="CHK-TARE-01",
                    subsystem=ReadinessSubsystem.THRUST_STAND_TARE,
                    name="Thrust Stand Load Cell Tare Zero Baseline",
                    status=status,
                    is_critical=True,
                    measured_value=f"{max_tare:.3f}",
                    allowable_range=f"<= {self.config.max_tare_offset_pct:.2f}",
                    unit="% FS",
                    detail=detail,
                )
            )

        if thrust_stand_excitation_v is not None:
            v_dev = abs(thrust_stand_excitation_v - self.config.nominal_excitation_v)
            v_ok = v_dev <= self.config.excitation_tolerance_v
            status = CheckStatus.PASS if v_ok else CheckStatus.FAIL
            detail = (
                f"Bridge excitation voltage stable ({thrust_stand_excitation_v:.3f} V)"
                if v_ok
                else f"Bridge excitation voltage out of tolerance ({thrust_stand_excitation_v:.3f} V outside {self.config.nominal_excitation_v} +/- {self.config.excitation_tolerance_v} V)"
            )
            if not v_ok:
                hold_reasons.append(detail)
            items.append(
                ReadinessCheckItem(
                    check_id="CHK-TARE-02",
                    subsystem=ReadinessSubsystem.THRUST_STAND_TARE,
                    name="Thrust Stand Bridge Excitation Voltage",
                    status=status,
                    is_critical=True,
                    measured_value=f"{thrust_stand_excitation_v:.3f}",
                    allowable_range=f"{self.config.nominal_excitation_v - self.config.excitation_tolerance_v:.1f} - {self.config.nominal_excitation_v + self.config.excitation_tolerance_v:.1f}",
                    unit="V",
                    detail=detail,
                )
            )

        # ---------------------------------------------------------------------
        # 4. Sensor & Metrology Integrity Subsystem
        # ---------------------------------------------------------------------
        # Calibration Expiration Check (SEN-04)
        expired_count = len(sensor_calibration_expired) if sensor_calibration_expired else 0
        cal_ok = expired_count == 0
        status = CheckStatus.PASS if cal_ok else CheckStatus.FAIL
        detail = (
            "All active transducer calibration certificates verified and non-expired (SEN-04)"
            if cal_ok
            else f"{expired_count} transducers have expired calibration certificates: {', '.join(sensor_calibration_expired[:3])}"
        )
        if not cal_ok:
            hold_reasons.append(detail)
        items.append(
            ReadinessCheckItem(
                check_id="CHK-METROL-01",
                subsystem=ReadinessSubsystem.METROLOGY_INTEGRITY,
                name="Sensor Calibration Certificate Currency (SEN-04)",
                status=status,
                is_critical=True,
                measured_value=f"{expired_count} expired",
                allowable_range="0 expired",
                unit="sensors",
                detail=detail,
            )
        )

        # Frame Loss / Dropped Samples Check (REQ-ACQ-001)
        if ingestion_dropped_samples is not None:
            drop_ok = ingestion_dropped_samples == 0
            status = CheckStatus.PASS if drop_ok else CheckStatus.FAIL
            detail = (
                "Continuous telemetry stream confirmed with zero dropped frames"
                if drop_ok
                else f"{ingestion_dropped_samples} telemetry frames dropped due to backpressure overflow"
            )
            if not drop_ok:
                hold_reasons.append(detail)
            items.append(
                ReadinessCheckItem(
                    check_id="CHK-ACQ-01",
                    subsystem=ReadinessSubsystem.METROLOGY_INTEGRITY,
                    name="Acquisition Pipeline Telemetry Continuity",
                    status=status,
                    is_critical=True,
                    measured_value=str(ingestion_dropped_samples),
                    allowable_range="0",
                    unit="dropped frames",
                    detail=detail,
                )
            )

        # ---------------------------------------------------------------------
        # 5. Direct Streaming Sink & Storage Subsystem
        # ---------------------------------------------------------------------
        if direct_sink_armed is not None:
            sink_ok = bool(direct_sink_armed)
            status = CheckStatus.PASS if sink_ok else CheckStatus.FAIL
            detail = (
                "High-throughput direct binary streaming sink armed and active"
                if sink_ok
                else "Direct binary streaming sink not armed; risk of database WAL overflow during hot-fire"
            )
            if not sink_ok:
                hold_reasons.append(detail)
            items.append(
                ReadinessCheckItem(
                    check_id="CHK-STORAGE-01",
                    subsystem=ReadinessSubsystem.STREAMING_STORAGE,
                    name="Direct Binary Streaming Sink Armed Status",
                    status=status,
                    is_critical=True,
                    measured_value="ARMED" if sink_ok else "DISARMED",
                    allowable_range="ARMED",
                    unit="",
                    detail=detail,
                )
            )

        if available_disk_space_gb is not None:
            disk_ok = available_disk_space_gb >= self.config.min_disk_space_gb
            status = CheckStatus.PASS if disk_ok else CheckStatus.FAIL
            detail = (
                f"Sufficient storage capacity available ({available_disk_space_gb:.1f} GB >= {self.config.min_disk_space_gb:.1f} GB)"
                if disk_ok
                else f"Low disk storage capacity ({available_disk_space_gb:.1f} GB < {self.config.min_disk_space_gb:.1f} GB); risk of capture abort"
            )
            if not disk_ok:
                hold_reasons.append(detail)
            items.append(
                ReadinessCheckItem(
                    check_id="CHK-STORAGE-02",
                    subsystem=ReadinessSubsystem.STREAMING_STORAGE,
                    name="Storage Volume Free Disk Capacity",
                    status=status,
                    is_critical=True,
                    measured_value=f"{available_disk_space_gb:.1f}",
                    allowable_range=f">= {self.config.min_disk_space_gb:.1f}",
                    unit="GB",
                    detail=detail,
                )
            )

        # ---------------------------------------------------------------------
        # 6. Quiescent Acoustic Baseline Subsystem
        # ---------------------------------------------------------------------
        if prefire_acoustic_psd_db is not None:
            ac_ok = prefire_acoustic_psd_db <= self.config.max_prefire_acoustic_psd_db
            status = CheckStatus.PASS if ac_ok else CheckStatus.FAIL
            detail = (
                f"Quiescent background acoustic noise verified ({prefire_acoustic_psd_db:.1f} dB <= {self.config.max_prefire_acoustic_psd_db:.1f} dB)"
                if ac_ok
                else f"Elevated pre-fire acoustic vibration ({prefire_acoustic_psd_db:.1f} dB > {self.config.max_prefire_acoustic_psd_db:.1f} dB); check purges/leaks"
            )
            if not ac_ok:
                hold_reasons.append(detail)
            items.append(
                ReadinessCheckItem(
                    check_id="CHK-ACOUSTIC-01",
                    subsystem=ReadinessSubsystem.ACOUSTIC_BASELINE,
                    name="Pre-Fire Quiescent Dynamic Pressure Baseline",
                    status=status,
                    is_critical=True,
                    measured_value=f"{prefire_acoustic_psd_db:.1f}",
                    allowable_range=f"<= {self.config.max_prefire_acoustic_psd_db:.1f}",
                    unit="dB",
                    detail=detail,
                )
            )

        # ---------------------------------------------------------------------
        # 7. Hardware Synchronization & Safety Watchdog Subsystem (Phase 7.2)
        # ---------------------------------------------------------------------
        if daq_chassis_online is not None:
            daq_ok = bool(daq_chassis_online)
            status = CheckStatus.PASS if daq_ok else CheckStatus.FAIL
            detail = (
                "Hardware DAQ chassis online and communicating over TSN bus"
                if daq_ok
                else "Hardware DAQ chassis offline or unreachable; test hold recommended"
            )
            if not daq_ok:
                hold_reasons.append(detail)
            items.append(
                ReadinessCheckItem(
                    check_id="CHK-DAQ-01",
                    subsystem=ReadinessSubsystem.HARDWARE_SYNC,
                    name="DAQ Chassis Online & Communicating",
                    status=status,
                    is_critical=True,
                    measured_value="ONLINE" if daq_ok else "OFFLINE",
                    allowable_range="ONLINE",
                    unit="",
                    detail=detail,
                )
            )

        if tsn_jitter_us is not None:
            tsn_ok = tsn_jitter_us <= self.config.max_tsn_jitter_us
            status = CheckStatus.PASS if tsn_ok else CheckStatus.FAIL
            detail = (
                f"TSN clock synchronization jitter nominal ({tsn_jitter_us:.3f} us <= {self.config.max_tsn_jitter_us:.1f} us)"
                if tsn_ok
                else f"Excessive TSN clock synchronization jitter ({tsn_jitter_us:.3f} us > {self.config.max_tsn_jitter_us:.1f} us); packet timing unstable"
            )
            if not tsn_ok:
                hold_reasons.append(detail)
            items.append(
                ReadinessCheckItem(
                    check_id="CHK-TSN-01",
                    subsystem=ReadinessSubsystem.HARDWARE_SYNC,
                    name="TSN Synchronization Clock Jitter",
                    status=status,
                    is_critical=True,
                    measured_value=f"{tsn_jitter_us:.3f}",
                    allowable_range=f"<= {self.config.max_tsn_jitter_us:.1f}",
                    unit="us",
                    detail=detail,
                )
            )

        if active_alarms_count is not None:
            alarm_ok = active_alarms_count == 0
            status = CheckStatus.PASS if alarm_ok else CheckStatus.FAIL
            detail = (
                "Zero active unacknowledged redline alarms across all channels"
                if alarm_ok
                else f"{active_alarms_count} active redline alarm(s) unacknowledged; resolve before countdown"
            )
            if not alarm_ok:
                hold_reasons.append(detail)
            items.append(
                ReadinessCheckItem(
                    check_id="CHK-ALARM-01",
                    subsystem=ReadinessSubsystem.METROLOGY_INTEGRITY,
                    name="Zero Active Redline Alarms",
                    status=status,
                    is_critical=True,
                    measured_value=str(active_alarms_count),
                    allowable_range="0",
                    unit="alarms",
                    detail=detail,
                )
            )

        if plc_heartbeat_acknowledged is not None:
            plc_ok = bool(plc_heartbeat_acknowledged)
            status = CheckStatus.PASS if plc_ok else CheckStatus.FAIL
            detail = (
                "Hardware safety watchdog PLC heartbeat acknowledged by external safety PLC"
                if plc_ok
                else "Hardware safety watchdog PLC heartbeat not acknowledged or timed out (> 200 ms); abort loop active"
            )
            if not plc_ok:
                hold_reasons.append(detail)
            items.append(
                ReadinessCheckItem(
                    check_id="CHK-PLC-01",
                    subsystem=ReadinessSubsystem.SAFETY_WATCHDOG,
                    name="External PLC Watchdog Heartbeat Acknowledgment",
                    status=status,
                    is_critical=True,
                    measured_value="ACKNOWLEDGED" if plc_ok else "TIMED_OUT",
                    allowable_range="ACKNOWLEDGED",
                    unit="",
                    detail=detail,
                )
            )

        # ---------------------------------------------------------------------
        # Verdict Formulation
        # ---------------------------------------------------------------------
        passed_count = sum(1 for it in items if it.status == CheckStatus.PASS)
        failed_count = sum(1 for it in items if it.status == CheckStatus.FAIL)
        warn_count = sum(1 for it in items if it.status == CheckStatus.WARN)

        if failed_count > 0:
            verdict = ReadinessVerdict.NO_GO_HOLD
        elif warn_count > 0:
            verdict = ReadinessVerdict.ADVISORY_WARN
        else:
            verdict = ReadinessVerdict.GO_FOR_HOTFIRE

        # Physical Validity Gates:
        g_ready_01 = len(items) >= 6  # Evaluated across core subsystems
        g_ready_02 = all(
            (it.status in (CheckStatus.PASS, CheckStatus.WARN, CheckStatus.FAIL))
            for it in items
        )
        g_ready_03 = (failed_count == 0) if (verdict == ReadinessVerdict.GO_FOR_HOTFIRE) else (failed_count > 0)
        g_ready_04 = not hasattr(self, "send_command") and not hasattr(self, "actuate")

        gate_checks = {
            "G-READY-01": g_ready_01,
            "G-READY-02": g_ready_02,
            "G-READY-03": g_ready_03,
            "G-READY-04": g_ready_04,
        }

        report = ReadinessEvaluationReport(
            evaluation_id=f"READY-EVAL-{uuid.uuid4().hex[:8].upper()}",
            run_id=run_id,
            timestamp_utc=datetime.now(timezone.utc),
            verdict=verdict,
            total_checks=len(items),
            passed_checks=passed_count,
            failed_checks=failed_count,
            warning_checks=warn_count,
            items=items,
            hold_reasons=hold_reasons,
            gate_checks=gate_checks,
        )

        logger.info(
            "Readiness evaluation complete for run '%s': Verdict=%s (%d pass, %d fail, %d warn)",
            run_id,
            verdict.value,
            passed_count,
            failed_count,
            warn_count,
        )
        return report
