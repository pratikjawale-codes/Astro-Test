"""Captures comprehensive high-resolution screenshots of all 11 AstroBase-themed UI screens and tabs."""

import os
import sys
import shutil
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from astro_test.ui.main_window import MainWindow

out_dir = Path("reports/manual/figures")
out_dir.mkdir(parents=True, exist_ok=True)

artifact_dir = Path(r"C:\Users\Asus\.gemini\antigravity\brain\56579b78-f377-43d1-864d-24b28f71658a\astrobase_evidence")
artifact_dir.mkdir(parents=True, exist_ok=True)

app = QApplication.instance()
if app is None:
    app = QApplication(sys.argv)

win = MainWindow()
win.resize(1440, 900)
win.show()

def capture_and_save(filename: str):
    app.processEvents()
    pix = win.grab()
    target_local = out_dir / filename
    pix.save(str(target_local))
    shutil.copy2(target_local, artifact_dir / filename)
    print(f"Captured: {filename}")

# 1. Screen 0 - Tab 0: Operations Console
win.views_stack.setCurrentIndex(0)
win.view_home.tabs.setCurrentIndex(0)
capture_and_save("astrobase_01_operations_console.png")

# 2. Screen 0 - Tab 1: Live Monitoring Trends & Oscilloscope
win.view_home.tabs.setCurrentIndex(1)
capture_and_save("astrobase_02_live_monitoring_trends.png")

# 3. Screen 1: Acquisition Setup & Calibration
win.views_stack.setCurrentIndex(1)
capture_and_save("astrobase_03_acquisition_setup.png")

# 4. Screen 2: Alarm Centre & Safety Trip Matrix
win.views_stack.setCurrentIndex(2)
capture_and_save("astrobase_04_alarm_centre.png")

# 5. Screen 3: Certified Reports & Export Generator
win.views_stack.setCurrentIndex(3)
capture_and_save("astrobase_05_reports_and_exports.png")

# 6. Screen 4: Run Analysis & Spectral Diagnostics
win.views_stack.setCurrentIndex(4)
win.view_run_analysis.tabs.setCurrentIndex(0)
capture_and_save("astrobase_06_run_analysis_spectral.png")

# 7. Screen 5: Multi-Run Overlay & Comparison
win.views_stack.setCurrentIndex(5)
capture_and_save("astrobase_07_run_comparison.png")

# 8. Screen 6: Test Runs Archive & Milestone Annotations
win.views_stack.setCurrentIndex(6)
capture_and_save("astrobase_08_test_runs_archive.png")

# 9. Screen 7: Sensor Metrology & Calibration Certs
win.views_stack.setCurrentIndex(7)
capture_and_save("astrobase_09_sensor_registry.png")

# 10. Screen 8: Aerospace Material & Thermal Expansion
win.views_stack.setCurrentIndex(8)
capture_and_save("astrobase_10_material_registry.png")

# 11. Screen 9: Advisory ML & Model Cards
win.views_stack.setCurrentIndex(9)
win.view_ml_advisory.tabs.setCurrentIndex(0)
capture_and_save("astrobase_11_ml_advisory_anomalies.png")

# 12. Screen 9 - Tab 1: Model Card & Data Lineage
win.view_ml_advisory.tabs.setCurrentIndex(1)
capture_and_save("astrobase_12_ml_model_card_lineage.png")

# 13. Screen 9 - Tab 2: Section 15 Prognostics / RUL Gate
win.view_ml_advisory.tabs.setCurrentIndex(2)
capture_and_save("astrobase_13_ml_prognostics_gate.png")

# 14. Screen 10: System Diagnostics & Maintenance Audit Trail
win.views_stack.setCurrentIndex(10)
capture_and_save("astrobase_14_admin_audit_trail.png")

win.close()
print("All 14 comprehensive UI screen captures successfully written!")
