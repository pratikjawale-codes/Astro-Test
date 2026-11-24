"""Windows OS Real-Time Hardening, Process Priority & Sleep Prevention for ASTRO-TEST.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 6.3).
Requirement: REQ-OS-001 (Host Hardening, Process Priority & Sleep Prevention).
"""

import ctypes
from ctypes import wintypes
import logging
import os
import platform
import subprocess
import sys
from typing import Any

logger = logging.getLogger("astro_test.system.os_hardening")

# Win32 Execution State Flags (SetThreadExecutionState)
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002
ES_USER_PRESENT = 0x00000004
ES_AWAYMODE_REQUIRED = 0x00000040
ES_CONTINUOUS = 0x80000000

# Win32 Process Priority Classes (SetPriorityClass)
IDLE_PRIORITY_CLASS = 0x00000040
NORMAL_PRIORITY_CLASS = 0x00000020
HIGH_PRIORITY_CLASS = 0x00000080
REALTIME_PRIORITY_CLASS = 0x00000100
ABOVE_NORMAL_PRIORITY_CLASS = 0x00008000
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000

_IS_WINDOWS = sys.platform == "win32"

if _IS_WINDOWS:
    class PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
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
            ("PrivateUsage", ctypes.c_size_t),
        ]

    try:
        _kernel32 = ctypes.windll.kernel32
        _kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        _kernel32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        _kernel32.SetPriorityClass.restype = wintypes.BOOL
        _kernel32.GetPriorityClass.argtypes = [wintypes.HANDLE]
        _kernel32.GetPriorityClass.restype = wintypes.DWORD
        _kernel32.SetThreadExecutionState.argtypes = [wintypes.DWORD]
        _kernel32.SetThreadExecutionState.restype = wintypes.DWORD

        _psapi = ctypes.windll.psapi
        _psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(PROCESS_MEMORY_COUNTERS_EX),
            wintypes.DWORD,
        ]
        _psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        _WIN32_AVAILABLE = True
    except Exception as exc:
        logger.warning("Failed to initialize Win32 API functions: %s", exc)
        _WIN32_AVAILABLE = False
else:
    _WIN32_AVAILABLE = False


def prevent_system_sleep(enable: bool = True) -> bool:
    """
    Inhibits Windows host sleep, hibernate, and away-mode standby during active test operations.
    When enable=True: Sets ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_AWAYMODE_REQUIRED.
    When enable=False: Resets to ES_CONTINUOUS.
    Returns True if successfully set or on non-Windows fallback.
    """
    if not _IS_WINDOWS or not _WIN32_AVAILABLE:
        return True

    try:
        if enable:
            flags = ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_AWAYMODE_REQUIRED
            res = _kernel32.SetThreadExecutionState(flags)
            if res == 0:
                logger.error("SetThreadExecutionState failed with code 0")
                return False
            logger.info("Host sleep prevention ACTIVATED (flags=0x%08X, prev=0x%08X)", flags, res)
            return True
        else:
            flags = ES_CONTINUOUS
            res = _kernel32.SetThreadExecutionState(flags)
            logger.info("Host sleep prevention RESTORED (flags=0x%08X, prev=0x%08X)", flags, res)
            return True
    except Exception as exc:
        logger.error("Error setting thread execution state: %s", exc)
        return False


def set_realtime_priority(level: str = "HIGH") -> bool:
    """
    Sets application process priority class.
    Allowed levels: 'HIGH', 'ABOVE_NORMAL', 'NORMAL'.
    Returns True on success.
    """
    if not _IS_WINDOWS or not _WIN32_AVAILABLE:
        return True

    level_map = {
        "HIGH": HIGH_PRIORITY_CLASS,
        "ABOVE_NORMAL": ABOVE_NORMAL_PRIORITY_CLASS,
        "NORMAL": NORMAL_PRIORITY_CLASS,
    }
    p_class = level_map.get(level.upper(), NORMAL_PRIORITY_CLASS)

    try:
        h_proc = _kernel32.GetCurrentProcess()
        res = _kernel32.SetPriorityClass(h_proc, p_class)
        if res:
            logger.info("Process priority set to %s (class=0x%08X)", level, p_class)
            return True
        else:
            err = _kernel32.GetLastError()
            logger.warning("Failed to set process priority to %s: Win32 error %d", level, err)
            return False
    except Exception as exc:
        logger.error("Error setting process priority: %s", exc)
        return False


def get_current_priority_class() -> int | None:
    """Returns the current Win32 process priority class or None on non-Windows."""
    if not _IS_WINDOWS or not _WIN32_AVAILABLE:
        return None
    try:
        h_proc = _kernel32.GetCurrentProcess()
        return int(_kernel32.GetPriorityClass(h_proc))
    except Exception:
        return None


def get_process_memory_mb() -> tuple[float, float]:
    """
    Returns (working_set_mb, private_usage_mb) representing RSS and private heap.
    Falls back to resource module or zero on non-Windows.
    """
    if _IS_WINDOWS and _WIN32_AVAILABLE:
        try:
            h_proc = _kernel32.GetCurrentProcess()
            pmc = PROCESS_MEMORY_COUNTERS_EX()
            pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS_EX)
            if _psapi.GetProcessMemoryInfo(h_proc, ctypes.byref(pmc), pmc.cb):
                rss_mb = pmc.WorkingSetSize / (1024.0 * 1024.0)
                priv_mb = pmc.PrivateUsage / (1024.0 * 1024.0)
                return (rss_mb, priv_mb)
        except Exception as exc:
            logger.debug("Failed to query Win32 memory counters: %s", exc)

    # Fallback for non-Windows (resource module)
    try:
        import resource
        usage = resource.getrusage(resource.RUSAGE_SELF)
        # maxrss is in kilobytes on Linux
        return (usage.ru_maxrss / 1024.0, usage.ru_maxrss / 1024.0)
    except Exception:
        return (0.0, 0.0)


class RealTimeArmedSession:
    """
    Context manager and life-cycle controller for armed DAQ runs.
    Automatically:
    1. Inhibits host sleep / hibernate via SetThreadExecutionState.
    2. Elevates process priority to HIGH_PRIORITY_CLASS.
    3. Restores default state and NORMAL_PRIORITY_CLASS upon exit.
    """

    def __init__(self, priority: str = "HIGH") -> None:
        self.priority = priority
        self._is_armed = False

    def enter(self) -> None:
        """Arms real-time OS state."""
        prevent_system_sleep(enable=True)
        set_realtime_priority(level=self.priority)
        self._is_armed = True

    def exit(self) -> None:
        """Restores normal OS state."""
        set_realtime_priority(level="NORMAL")
        prevent_system_sleep(enable=False)
        self._is_armed = False

    def __enter__(self) -> "RealTimeArmedSession":
        self.enter()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.exit()


def audit_os_realtime_readiness() -> dict[str, Any]:
    """
    Audits host operating system real-time configuration.
    Returns diagnostic dict containing power plan, Win32 availability,
    memory usage, and process priority.
    """
    rss_mb, priv_mb = get_process_memory_mb()
    priority_class = get_current_priority_class()

    report: dict[str, Any] = {
        "os_platform": platform.platform(),
        "is_windows": _IS_WINDOWS,
        "win32_available": _WIN32_AVAILABLE,
        "current_rss_mb": round(rss_mb, 2),
        "current_private_mb": round(priv_mb, 2),
        "priority_class": hex(priority_class) if priority_class is not None else "N/A",
        "power_plan": "UNKNOWN",
        "realtime_hardened": False,
    }

    if _IS_WINDOWS:
        try:
            out = subprocess.check_output(["powercfg", "/getactivescheme"], text=True, stderr=subprocess.DEVNULL)
            report["power_plan"] = out.strip()
            if "High performance" in out or "Ultimate Performance" in out:
                report["power_plan_optimal"] = True
            else:
                report["power_plan_optimal"] = False
        except Exception:
            report["power_plan"] = "QUERY_FAILED"
            report["power_plan_optimal"] = False

    report["realtime_hardened"] = bool(report.get("power_plan_optimal", False) and _WIN32_AVAILABLE)
    return report


def generate_nic_and_usb_hardening_script() -> str:
    """
    Generates a PowerShell configuration script for test stand engineers
    to disable USB selective suspend and disable Ethernet NIC interrupt moderation
    and Energy Efficient Ethernet (EEE) for low-latency NI-DAQ network modules.
    """
    return """# ASTRO-TEST: Host OS Hardening PowerShell Configuration Script
# Run as Administrator on Rocket Test Stand Acquisition Workstations

Write-Host "Configuring ASTRO-TEST Host OS Real-Time DAQ Parameters..." -ForegroundColor Cyan

# 1. Disable USB Selective Suspend on all USB Root Hubs
Write-Host "[1/3] Disabling USB Selective Suspend..." -ForegroundColor Yellow
$usbHubs = Get-CimInstance -ClassName Win32_USBHub
Get-ItemProperty -Path 'HKLM:\\SYSTEM\\CurrentControlSet\\Services\\USB' -ErrorAction SilentlyContinue | Out-Null
Set-ItemProperty -Path 'HKLM:\\SYSTEM\\CurrentControlSet\\Services\\USB' -Name 'DisableSelectiveSuspend' -Value 1 -Type DWord -Force
Write-Host "USB Selective Suspend disabled." -ForegroundColor Green

# 2. Disable Energy Efficient Ethernet & Interrupt Moderation on DAQ NICs
Write-Host "[2/3] Hardening Ethernet Network Adapters for TSN / NI cDAQ..." -ForegroundColor Yellow
$adapters = Get-NetAdapter -Physical | Where-Object { $_.Status -eq 'Up' }
foreach ($adapter in $adapters) {
    Write-Host " Configuring adapter: $($adapter.Name) ($($adapter.InterfaceDescription))"
    Set-NetAdapterAdvancedProperty -Name $adapter.Name -DisplayName "Energy Efficient Ethernet" -DisplayValue "Disabled" -ErrorAction SilentlyContinue
    Set-NetAdapterAdvancedProperty -Name $adapter.Name -DisplayName "Interrupt Moderation" -DisplayValue "Disabled" -ErrorAction SilentlyContinue
    Set-NetAdapterAdvancedProperty -Name $adapter.Name -DisplayName "Green Ethernet" -DisplayValue "Disabled" -ErrorAction SilentlyContinue
}
Write-Host "Network adapter low-latency configuration applied." -ForegroundColor Green

# 3. Set Windows Power Plan to High Performance
Write-Host "[3/3] Activating High Performance Power Scheme..." -ForegroundColor Yellow
powercfg /setactive 8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c 2>$null
if ($LASTEXITCODE -ne 0) {
    powercfg /setactive SCHEME_MIN
}
powercfg /getactivescheme
Write-Host "ASTRO-TEST Host Real-Time Hardening Completed Successfully." -ForegroundColor Cyan
"""
