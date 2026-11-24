"""Multi-Monitor Docking & Layout Persistence Manager (Phase 7.1).

Governing Specifications:
- Tier-1 Mission Control & Propulsion Test Cell Console Standards
- REQ-UI-001: Decoupled UI Rendering, Multi-Monitor Layout Persistence
- Versioned JSON Serialization for Air-Gapped Multi-Screen Deployments
"""

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import QByteArray, QPoint, QRect, QSize, Qt
from PySide6.QtGui import QGuiApplication, QScreen
from PySide6.QtWidgets import (
    QDockWidget,
    QMainWindow,
    QWidget,
)

logger = logging.getLogger("astra_test.ui.multi_monitor")

DEFAULT_LAYOUT_FILE = "layouts/default_multi_monitor_layout.json"


class MultiMonitorManager:
    """
    Manages detachable QDockWidgets and multi-screen geometry persistence for MainWindow.
    Allows telemetry strip charts, acoustic spectrograms, alarm annunciators, and pre-fire
    countdown panels to tear off and float across secondary and tertiary physical monitors.
    """

    def __init__(self, main_window: QMainWindow) -> None:
        self.main_window = main_window
        self.docks: dict[str, QDockWidget] = {}
        self.main_window.setDockOptions(
            QMainWindow.DockOption.AnimatedDocks
            | QMainWindow.DockOption.AllowNestedDocks
            | QMainWindow.DockOption.AllowTabbedDocks
            | QMainWindow.DockOption.GroupedDragging
        )

    def register_dockable_widget(
        self,
        dock_id: str,
        title: str,
        widget: QWidget,
        default_area: Qt.DockWidgetArea = Qt.DockWidgetArea.RightDockWidgetArea,
    ) -> QDockWidget:
        """
        Creates and registers a detachable, floatable QDockWidget for a view or widget.
        """
        dock = QDockWidget(title, self.main_window)
        dock.setObjectName(f"Dock_{dock_id}")
        dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
            | QDockWidget.DockWidgetFeature.DockWidgetClosable
        )
        dock.setWidget(widget)
        dock.setStyleSheet("""
            QDockWidget {
                font-family: 'Geist Mono', 'Consolas', monospace;
                font-size: 11px;
                font-weight: 700;
                color: #ffb829;
                border: 1px solid rgba(242, 242, 242, 0.18);
                background: #020203;
            }
            QDockWidget::title {
                background: #111111;
                color: #ffb829;
                padding: 6px 10px;
                border-bottom: 1px solid rgba(242, 242, 242, 0.15);
                text-transform: uppercase;
                letter-spacing: 0.5px;
            }
        """)

        self.main_window.addDockWidget(default_area, dock)
        self.docks[dock_id] = dock
        return dock

    def detach_widget(self, dock_id: str, screen_index: int = 1) -> bool:
        """
        Detaches the dock widget and moves it as a floating window onto the specified physical monitor.
        If screen_index does not exist (e.g. on single-screen laptop), defaults safely to primary screen.
        """
        dock = self.docks.get(dock_id)
        if not dock:
            logger.warning("Cannot detach unknown dock ID: %s", dock_id)
            return False

        dock.setFloating(True)
        screens = QGuiApplication.screens()
        target_screen: Optional[QScreen] = None
        if screens:
            if 0 <= screen_index < len(screens):
                target_screen = screens[screen_index]
            else:
                target_screen = QGuiApplication.primaryScreen() or screens[0]

        if target_screen:
            geom = target_screen.geometry()
            # Position floating dock centered on target screen
            dock.move(geom.x() + 50, geom.y() + 50)
            dock.resize(min(geom.width() - 100, 1000), min(geom.height() - 100, 700))

        dock.show()
        dock.raise_()
        return True

    def dock_widget(self, dock_id: str, area: Qt.DockWidgetArea = Qt.DockWidgetArea.RightDockWidgetArea) -> bool:
        """Docks a floating widget back into the main window docking area."""
        dock = self.docks.get(dock_id)
        if not dock:
            return False
        dock.setFloating(False)
        self.main_window.addDockWidget(area, dock)
        dock.show()
        return True

    def get_connected_screens_info(self) -> list[dict[str, Any]]:
        """Returns metadata for all currently connected physical monitors."""
        screens = QGuiApplication.screens()
        info = []
        for i, s in enumerate(screens):
            geom = s.geometry()
            info.append({
                "screen_index": i,
                "name": s.name(),
                "width": geom.width(),
                "height": geom.height(),
                "x": geom.x(),
                "y": geom.y(),
                "refresh_rate_hz": s.refreshRate(),
                "is_primary": (s == QGuiApplication.primaryScreen()),
            })
        return info

    def save_layout_to_dict(self) -> dict[str, Any]:
        """Serializes current multi-monitor geometry and dock states into a dictionary."""
        dock_states = {}
        for dock_id, dock in self.docks.items():
            pos = dock.pos()
            size = dock.size()
            dock_states[dock_id] = {
                "title": dock.windowTitle(),
                "is_floating": dock.isFloating(),
                "is_visible": dock.isVisible(),
                "x": pos.x(),
                "y": pos.y(),
                "width": size.width(),
                "height": size.height(),
            }

        layout_dict: dict[str, Any] = {
            "schema_version": "1.0.0",
            "saved_at_utc": datetime.now(timezone.utc).isoformat(),
            "main_window": {
                "geometry_hex": self.main_window.saveGeometry().toHex().data().decode("ascii"),
                "state_hex": self.main_window.saveState().toHex().data().decode("ascii"),
                "width": self.main_window.width(),
                "height": self.main_window.height(),
            },
            "screens": self.get_connected_screens_info(),
            "docks": dock_states,
        }
        return layout_dict

    def save_layout_to_file(self, file_path: str | Path) -> Path:
        """Saves current multi-monitor layout to a versioned JSON file."""
        target = Path(file_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        data = self.save_layout_to_dict()
        with open(target, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        logger.info("Saved multi-monitor layout to %s", target)
        return target

    def _clamp_geometry_to_screens(
        self, dock_id: str, x: int, y: int, w: int, h: int
    ) -> tuple[int, int, int, int]:
        """
        Validates whether the requested window coordinates fall within any currently connected display.
        If the window would float off-screen (e.g. layout saved on multi-monitor rig but loaded on a laptop),
        safely clamps and centers the window onto the primary display.
        """
        screens = QGuiApplication.screens()
        if not screens:
            return x, y, w, h

        # A window is considered visible if a grabbable title region (100x30)
        # intersects at least one connected screen.
        title_rect = QRect(x, y, max(100, min(w, 200)), max(30, min(h, 50)))
        is_on_any_screen = any(s.geometry().intersects(title_rect) for s in screens)

        if is_on_any_screen:
            return x, y, w, h

        # Off-screen floating trap detected! Recover onto primary screen
        primary = QGuiApplication.primaryScreen() or screens[0]
        p_geom = primary.geometry()
        clamped_w = min(w, max(400, p_geom.width() - 100))
        clamped_h = min(h, max(300, p_geom.height() - 100))
        clamped_x = p_geom.x() + max(20, (p_geom.width() - clamped_w) // 2)
        clamped_y = p_geom.y() + max(20, (p_geom.height() - clamped_h) // 2)

        logger.warning(
            "Dock '%s' saved coordinates (%d, %d, %d, %d) are outside connected displays. "
            "Safely clamped to primary screen '%s' at (%d, %d, %d, %d).",
            dock_id, x, y, w, h, primary.name(), clamped_x, clamped_y, clamped_w, clamped_h,
        )
        return clamped_x, clamped_y, clamped_w, clamped_h

    def restore_layout_from_dict(self, layout_dict: dict[str, Any]) -> bool:
        """Restores window geometry and dock states from a layout dictionary."""
        try:
            mw_info = layout_dict.get("main_window", {})
            geom_hex = mw_info.get("geometry_hex")
            state_hex = mw_info.get("state_hex")

            if geom_hex:
                self.main_window.restoreGeometry(QByteArray.fromHex(geom_hex.encode("ascii")))
            if state_hex:
                self.main_window.restoreState(QByteArray.fromHex(state_hex.encode("ascii")))

            docks_info = layout_dict.get("docks", {})
            for dock_id, d_info in docks_info.items():
                dock = self.docks.get(dock_id)
                if not dock:
                    continue

                if d_info.get("is_floating"):
                    dock.setFloating(True)
                    x = d_info.get("x", 100)
                    y = d_info.get("y", 100)
                    w = d_info.get("width", 600)
                    h = d_info.get("height", 400)
                    cx, cy, cw, ch = self._clamp_geometry_to_screens(dock_id, x, y, w, h)
                    dock.move(cx, cy)
                    dock.resize(cw, ch)
                else:
                    dock.setFloating(False)

                if d_info.get("is_visible", True):
                    dock.show()
                else:
                    dock.hide()

            logger.info("Successfully restored multi-monitor layout.")
            return True
        except Exception as exc:
            logger.error("Failed to restore multi-monitor layout: %s", exc, exc_info=True)
            return False

    def restore_layout_from_file(self, file_path: str | Path) -> bool:
        """Restores layout from a versioned JSON file."""
        path = Path(file_path)
        if not path.is_file():
            logger.warning("Multi-monitor layout file not found: %s", path)
            return False
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return self.restore_layout_from_dict(data)
        except Exception as exc:
            logger.error("Failed to read multi-monitor layout file %s: %s", path, exc)
            return False

    def reset_default_layout(self) -> None:
        """Restores default docked layout with all registered docks visible."""
        for dock in self.docks.values():
            dock.setFloating(False)
            dock.show()
