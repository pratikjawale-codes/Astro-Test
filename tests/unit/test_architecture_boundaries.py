"""Architecture and Layer Boundary Enforcement Tests for ASTRA-TEST.

Governing Specification: ASTRA-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 4 & Section 8).
Validates:
1. Strict Layer Inversion: Contracts, Storage, Acquisition, Processing layers do not bleed into UI or forbidden layers.
2. Read-Only Safety Boundary (REQ-SAFE-001, REQ-SAFE-002): Zero actuation, relay, valve, ignition, or hardware control methods.
3. Monolith Single-Process Integrity: Zero cloud/server/microservice dependencies (no Redis, Kafka, FastAPI, Celery, Docker).
"""

import ast
from pathlib import Path
import pytest

from astra_test.acquisition.base_source import BaseAcquisitionSource, AcquisitionAdapter
from astra_test.contracts.hardware import DeviceDescriptor, AdapterDiagnostics


_SRC_ROOT = Path(__file__).resolve().parent.parent.parent / "src" / "astra_test"


def _get_python_files(subdir: str) -> list[Path]:
    target_dir = _SRC_ROOT / subdir
    if not target_dir.exists():
        return []
    return [p for p in target_dir.rglob("*.py") if "__pycache__" not in p.parts]


def _extract_imported_modules(py_file: Path) -> list[str]:
    with open(py_file, "r", encoding="utf-8") as f:
        tree = ast.parse(f.read(), filename=str(py_file))
    imported = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported.append(node.module)
    return imported


# ============================================================================
# 1. Layer Dependency Inversion Checks
# ============================================================================

def test_contracts_layer_has_no_downstream_dependencies():
    """Domain contracts must be pure data objects with zero UI, storage, or external dependencies."""
    forbidden = {"PySide6", "pyqtgraph", "matplotlib", "astra_test.ui", "astra_test.storage", "astra_test.reporting"}
    contract_files = _get_python_files("contracts")
    assert len(contract_files) > 0, "Contracts directory must contain contract files"

    violations = []
    for cf in contract_files:
        imports = _extract_imported_modules(cf)
        for imp in imports:
            for forb in forbidden:
                if imp == forb or imp.startswith(forb + "."):
                    violations.append(f"{cf.name} imports forbidden: {imp}")

    assert not violations, f"Contract dependency violations detected:\n" + "\n".join(violations)


def test_storage_layer_has_no_ui_or_analytics_dependencies():
    """Storage layer must handle persistence only; never import UI widgets or ML analysis."""
    forbidden = {"PySide6", "pyqtgraph", "astra_test.ui", "astra_test.analytics", "astra_test.ui.views"}
    storage_files = _get_python_files("storage")
    assert len(storage_files) > 0, "Storage directory must contain python files"

    violations = []
    for sf in storage_files:
        imports = _extract_imported_modules(sf)
        for imp in imports:
            for forb in forbidden:
                if imp == forb or imp.startswith(forb + "."):
                    violations.append(f"{sf.name} imports forbidden: {imp}")

    assert not violations, f"Storage dependency violations detected:\n" + "\n".join(violations)


def test_acquisition_layer_has_no_ui_dependencies():
    """Acquisition and hardware adapters must run outside the UI thread; never import UI."""
    forbidden = {"PySide6", "pyqtgraph", "astra_test.ui"}
    acq_files = _get_python_files("acquisition")
    assert len(acq_files) > 0, "Acquisition directory must contain python files"

    violations = []
    for af in acq_files:
        imports = _extract_imported_modules(af)
        for imp in imports:
            for forb in forbidden:
                if imp == forb or imp.startswith(forb + "."):
                    violations.append(f"{af.name} imports forbidden: {imp}")

    assert not violations, f"Acquisition dependency violations detected:\n" + "\n".join(violations)


def test_materials_and_processing_have_no_ui_dependencies():
    """Core engineering formulas and calculation engines must be UI-independent pure logic."""
    forbidden = {"PySide6", "pyqtgraph", "astra_test.ui"}
    files = _get_python_files("materials") + _get_python_files("analytics")

    violations = []
    for mf in files:
        imports = _extract_imported_modules(mf)
        for imp in imports:
            for forb in forbidden:
                if imp == forb or imp.startswith(forb + "."):
                    violations.append(f"{mf.name} imports forbidden: {imp}")

    assert not violations, f"Processing dependency violations detected:\n" + "\n".join(violations)


# ============================================================================
# 2. Strict Read-Only Safety Boundary (REQ-SAFE-001, REQ-SAFE-002)
# ============================================================================

def test_zero_hardware_actuation_in_codebase():
    """
    MANDATORY SAFETY AUDIT (REQ-SAFE-001):
    AST scan of the entire codebase to assert that no actuator, valve, relay,
    ignition, or physical equipment control functions exist.
    """
    prohibited_function_names = {
        "actuate",
        "open_valve",
        "close_valve",
        "command_valve",
        "set_valve_position",
        "fire_ignition",
        "trigger_ignition",
        "trip_hardware",
        "abort_test_stand",
        "shutdown_equipment",
        "set_relay_state",
        "write_digital_output",
        "write_analog_output",
    }

    violations = []
    for py_file in _SRC_ROOT.rglob("*.py"):
        if "__pycache__" in py_file.parts:
            continue
        with open(py_file, "r", encoding="utf-8") as f:
            try:
                tree = ast.parse(f.read(), filename=str(py_file))
            except Exception:
                continue

        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                fn_name = node.name.lower()
                for prohibited in prohibited_function_names:
                    if fn_name == prohibited or prohibited in fn_name:
                        violations.append(f"{py_file.name}:{node.lineno} -> {node.name}()")

    assert not violations, (
        f"CRITICAL SAFETY VIOLATION: Hardware actuation methods found in codebase:\n"
        + "\n".join(violations)
    )


def test_base_acquisition_source_is_strictly_read_only():
    """Verify that BaseAcquisitionSource exposes strictly read-only methods."""
    prohibited_methods = {"actuate", "write", "send_command", "set_output", "abort"}
    for attr in dir(BaseAcquisitionSource):
        if not attr.startswith("_"):
            assert attr not in prohibited_methods, f"Prohibited control method in BaseAcquisitionSource: {attr}"

    # Verify standard read-only methods exist
    assert hasattr(BaseAcquisitionSource, "connect")
    assert hasattr(BaseAcquisitionSource, "disconnect")
    assert hasattr(BaseAcquisitionSource, "start_stream")
    assert hasattr(BaseAcquisitionSource, "stop_stream")


def test_device_descriptor_enforces_read_only_invariant():
    """DeviceDescriptor must enforce read-only verification default."""
    dev = DeviceDescriptor(
        device_id="Dev1",
        manufacturer="National Instruments",
        model="cDAQ-9189",
        transport="ETHERNET",  # type: ignore
        protocol="NI_DAQMX",   # type: ignore
    )
    assert dev.is_read_only_verified is True


def test_adapter_diagnostics_defaults_to_unauthorized_physical_acquisition():
    """Hardware eligibility must default to False until physical evidence is supplied."""
    diag = AdapterDiagnostics(adapter_id="ADAPT-01")
    assert diag.read_only_capability_confirmed is True
    assert diag.eligible_for_physical_acquisition is False


# ============================================================================
# 3. Monolithic Single-Process Integrity
# ============================================================================

def test_monolithic_single_process_dependencies():
    """Verify no distributed microservices or message broker frameworks are imported in src/."""
    forbidden_frameworks = {
        "fastapi", "flask", "uvicorn", "gunicorn",
        "redis", "celery", "kafka", "pika", "docker", "kubernetes"
    }

    violations = []
    for py_file in _SRC_ROOT.rglob("*.py"):
        if "__pycache__" in py_file.parts:
            continue
        imports = _extract_imported_modules(py_file)
        for imp in imports:
            root_pkg = imp.split(".")[0].lower()
            if root_pkg in forbidden_frameworks:
                violations.append(f"{py_file.name} imports {imp}")

    assert not violations, f"Forbidden microservice/server frameworks imported:\n" + "\n".join(violations)
