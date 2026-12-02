"""Interactive Workspace View & Dockable Layout Manager (Stage 8).

Governing Specification: ASTRO-MASTER-PY-DAQ-002, Section 12.
Requirements:
- REQ-UI-001: 12-widget catalog, dynamic addition/removal, versioned JSON serialization,
  channel ID binding, decoupled 30 Hz rendering.
"""

import logging
from datetime import datetime, timezone

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.workspace import (
    WidgetCatalogType,
    WidgetConfig,
    WidgetPosition,
    WorkspaceConfig,
)
from astro_test.ui.widgets import (
    BaseWorkspaceWidget,
    WidgetFactory,
)
from astro_test.ui.workspace.workspace_manager import WorkspaceManager

logger = logging.getLogger("astro_test.ui.workspace_view")


class AddWidgetDialog(QDialog):
    """Modal dialog allowing operators to add any of the 12 catalog widgets and bind channels."""

    def __init__(self, available_channels: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Widget to Workspace")
        self.setMinimumSize(450, 420)
        self.setStyleSheet("""
            QDialog { background-color: #020203; color: #f2f2f2; }
            QLabel { color: #f2f2f2; font-family: 'Geist Mono', monospace; font-weight: 700; font-size: 11px; }
            QLineEdit, QComboBox, QListWidget {
                background-color: #0d0d0d; color: #f2f2f2; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 4px; font-family: 'Geist Mono', monospace; font-size: 11px;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        # 1. Widget Type Selector
        layout.addWidget(QLabel("Select Widget Type (12-Widget Catalogue):"))
        self.cb_type = QComboBox()
        for w_type in WidgetCatalogType:
            display_name = w_type.value.replace("_", " ").title()
            self.cb_type.addItem(display_name, w_type)
        layout.addWidget(self.cb_type)

        # 2. Title
        layout.addWidget(QLabel("Widget Title:"))
        self.txt_title = QLineEdit("New Custom Widget")
        layout.addWidget(self.txt_title)

        # 3. Channel Binding (Multi-select)
        layout.addWidget(QLabel("Bind Channels (ID binding):"))
        self.list_channels = QListWidget()
        self.list_channels.setSelectionMode(QListWidget.MultiSelection)
        channels = available_channels or ["CH-001", "CH-002", "CH-003", "CH-004"]
        for ch in channels:
            item = QListWidgetItem(ch)
            self.list_channels.addItem(item)
            if ch in ("CH-001", "CH-002"):
                item.setSelected(True)
        layout.addWidget(self.list_channels, 1)

        # Dialog Buttons
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.cb_type.currentIndexChanged.connect(self._on_type_changed)

    def _on_type_changed(self) -> None:
        selected_type = self.cb_type.currentData()
        val_str = selected_type.value if hasattr(selected_type, "value") else str(selected_type)
        self.txt_title.setText(val_str.replace("_", " ").title())

    def get_widget_config(self) -> WidgetConfig:
        raw_type = self.cb_type.currentData()
        selected_type = WidgetCatalogType(raw_type) if not isinstance(raw_type, WidgetCatalogType) else raw_type
        val_str = selected_type.value if hasattr(selected_type, "value") else str(selected_type)
        title = self.txt_title.text().strip() or val_str.replace("_", " ").title()
        bound_channels = [item.text() for item in self.list_channels.selectedItems()]

        return WidgetConfig(
            widget_type=selected_type,
            title=title,
            channel_ids=bound_channels,
            position=WidgetPosition(dock_area="MAIN", row=0, col=0, row_span=1, col_span=1),
        )


class WorkspaceView(QWidget):
    """
    Main Workspace View offering a flexible, responsive dockable canvas
    hosting any combination of the 12 widgets from the catalog.
    """

    def __init__(
        self,
        coordinator=None,
        workspace_manager: WorkspaceManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.coordinator = coordinator
        self.manager = workspace_manager or WorkspaceManager()
        self._active_widgets: dict[str, BaseWorkspaceWidget] = {}

        self._build_ui()
        self.refresh_workspace_list()

    def set_coordinator(self, coordinator) -> None:
        """Sets coordinator reference and hooks live telemetry callbacks."""
        self.coordinator = coordinator
        for widget in self._active_widgets.values():
            widget.coordinator = coordinator

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        # 1. Workspace Control Toolbar
        toolbar = QFrame()
        toolbar.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 4px 8px;")
        t_layout = QHBoxLayout(toolbar)
        t_layout.setContentsMargins(4, 2, 4, 2)
        t_layout.setSpacing(8)

        lbl_ws = QLabel("WORKSPACE:")
        lbl_ws.setStyleSheet("color: #888888; font-family: 'Geist Mono', monospace; font-weight: 700; font-size: 11px;")
        t_layout.addWidget(lbl_ws)
        self.cb_workspaces = QComboBox()
        self.cb_workspaces.setMinimumWidth(220)
        self.cb_workspaces.setStyleSheet("background-color: #0d0d0d; color: #f2f2f2; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 4px 8px; font-weight: 700; font-family: 'Geist Mono', monospace; font-size: 11px;")
        self.cb_workspaces.currentIndexChanged.connect(self._on_workspace_selected)
        t_layout.addWidget(self.cb_workspaces)

        btn_style = """
            QPushButton {
                background-color: #111111; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 5px 12px; font-family: 'Geist Mono', monospace; font-weight: 700; font-size: 10px;
            }
            QPushButton:hover { background-color: #1a1a1a; color: #ffb829; border-color: #ffb829; }
        """

        self.btn_new = QPushButton("+ NEW")
        self.btn_new.setStyleSheet(btn_style)
        self.btn_new.clicked.connect(self._create_new_workspace)
        t_layout.addWidget(self.btn_new)

        self.btn_save = QPushButton("SAVE +")
        self.btn_save.setStyleSheet(btn_style)
        self.btn_save.clicked.connect(self._save_current_workspace)
        t_layout.addWidget(self.btn_save)

        self.btn_add_widget = QPushButton("+ ADD WIDGET")
        self.btn_add_widget.setStyleSheet("""
            QPushButton {
                background-color: #ffb829; color: #000000; border: 1px solid #ffb829; border-radius: 1px; padding: 5px 14px; font-family: 'Geist Mono', monospace; font-weight: 700; font-size: 11px; letter-spacing: 0.5px;
            }
            QPushButton:hover { background-color: #e5a625; }
        """)
        self.btn_add_widget.clicked.connect(self._open_add_widget_dialog)
        t_layout.addWidget(self.btn_add_widget)

        t_layout.addStretch(1)

        self.btn_export = QPushButton("EXPORT JSON +")
        self.btn_export.setStyleSheet(btn_style)
        self.btn_export.clicked.connect(self._export_json)
        t_layout.addWidget(self.btn_export)

        self.btn_import = QPushButton("IMPORT JSON +")
        self.btn_import.setStyleSheet(btn_style)
        self.btn_import.clicked.connect(self._import_json)
        t_layout.addWidget(self.btn_import)

        layout.addWidget(toolbar)

        # 2. Scrollable Canvas Area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")

        self.canvas = QWidget()
        self.canvas.setStyleSheet("background-color: #020203;")
        self.grid_layout = QGridLayout(self.canvas)
        self.grid_layout.setContentsMargins(6, 6, 6, 6)
        self.grid_layout.setSpacing(10)

        scroll.setWidget(self.canvas)
        layout.addWidget(scroll, 1)

    def refresh_workspace_list(self) -> None:
        """Populates the workspace dropdown from WorkspaceManager."""
        self.cb_workspaces.blockSignals(True)
        self.cb_workspaces.clear()
        workspaces = self.manager.list_workspaces()
        for ws in workspaces:
            self.cb_workspaces.addItem(ws.name, ws.workspace_id)
        self.cb_workspaces.blockSignals(False)

        active = self.manager.get_active_workspace()
        if active:
            idx = self.cb_workspaces.findData(active.workspace_id)
            if idx >= 0:
                self.cb_workspaces.setCurrentIndex(idx)
            self._load_workspace(active)

    def _on_workspace_selected(self) -> None:
        ws_id = self.cb_workspaces.currentData()
        if not ws_id:
            return
        ws = self.manager.get_workspace(ws_id)
        if ws:
            self.manager.set_active_workspace(ws_id)
            self._load_workspace(ws)

    def _load_workspace(self, workspace: WorkspaceConfig) -> None:
        """Instantiates all widgets in the workspace and places them in the layout."""
        # Clear existing widgets
        for wid, w in list(self._active_widgets.items()):
            self.grid_layout.removeWidget(w)
            w.deleteLater()
        self._active_widgets.clear()

        # Place widgets
        for idx, w_cfg in enumerate(workspace.widgets):
            try:
                widget_inst = WidgetFactory.create_widget(
                    config=w_cfg,
                    coordinator=self.coordinator,
                    parent=self.canvas,
                )
                widget_inst.close_requested.connect(self._on_widget_close_requested)
                self._active_widgets[w_cfg.widget_id] = widget_inst

                pos = w_cfg.position
                # Automatic layout if coordinates not explicitly configured
                r = pos.row if pos.row > 0 or pos.col > 0 else idx // 2
                c = pos.col if pos.row > 0 or pos.col > 0 else (idx % 2) * 2
                self.grid_layout.addWidget(widget_inst, r, c, pos.row_span, pos.col_span)
            except Exception as exc:
                logger.error("Failed to instantiate widget %s (%s): %s", w_cfg.widget_id, w_cfg.widget_type, exc)

    def _on_widget_close_requested(self, widget_id: str) -> None:
        """Removes a widget from the active canvas."""
        widget = self._active_widgets.get(widget_id)
        if widget:
            self.grid_layout.removeWidget(widget)
            widget.deleteLater()
            del self._active_widgets[widget_id]

    def _open_add_widget_dialog(self) -> None:
        """Opens modal dialog to add a new widget to the active workspace."""
        channels = []
        if self.coordinator and hasattr(self.coordinator, "channels"):
            channels = list(self.coordinator.channels.keys())
        if not channels:
            channels = ["CH-001", "CH-002", "CH-003", "CH-004"]

        dialog = AddWidgetDialog(available_channels=channels, parent=self)
        if dialog.exec() == QDialog.Accepted:
            new_cfg = dialog.get_widget_config()
            widget_inst = WidgetFactory.create_widget(
                config=new_cfg,
                coordinator=self.coordinator,
                parent=self.canvas,
            )
            widget_inst.close_requested.connect(self._on_widget_close_requested)
            self._active_widgets[new_cfg.widget_id] = widget_inst

            # Place at next available row
            row = len(self._active_widgets) // 2
            col = (len(self._active_widgets) % 2) * 2
            self.grid_layout.addWidget(widget_inst, row, col, 1, 2)

    def _save_current_workspace(self) -> None:
        active = self.manager.get_active_workspace()
        if not active:
            return

        # Snapshot active widgets
        updated_widgets = [w.config for w in self._active_widgets.values()]
        updated_ws = active.model_copy(
            update={
                "widgets": updated_widgets,
                "updated_at_utc": datetime.now(timezone.utc).isoformat(),
            }
        )
        saved_path = self.manager.save_workspace(updated_ws)
        QMessageBox.information(self, "Workspace Saved", f"Workspace saved successfully to:\n{saved_path.name}")

    def _create_new_workspace(self) -> None:
        now = datetime.now(timezone.utc).isoformat()
        name = f"Custom Workspace {len(self.manager.list_workspaces()) + 1}"
        new_ws = WorkspaceConfig(
            name=name,
            description="Operator custom dockable workspace",
            created_at_utc=now,
            updated_at_utc=now,
            widgets=[],
        )
        self.manager.save_workspace(new_ws)
        self.refresh_workspace_list()
        idx = self.cb_workspaces.findData(new_ws.workspace_id)
        if idx >= 0:
            self.cb_workspaces.setCurrentIndex(idx)

    def _export_json(self) -> None:
        active = self.manager.get_active_workspace()
        if not active:
            return

        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Workspace JSON",
            f"{active.workspace_id}.json",
            "JSON Files (*.json)",
        )
        if file_path:
            self.manager.export_workspace_json(active.workspace_id, file_path)
            QMessageBox.information(self, "Export Complete", f"Workspace exported to:\n{file_path}")

    def _import_json(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Import Workspace JSON",
            "",
            "JSON Files (*.json)",
        )
        if file_path:
            try:
                ws = self.manager.import_workspace_json(file_path)
                self.refresh_workspace_list()
                idx = self.cb_workspaces.findData(ws.workspace_id)
                if idx >= 0:
                    self.cb_workspaces.setCurrentIndex(idx)
                QMessageBox.information(self, "Import Complete", f"Imported workspace: {ws.name}")
            except Exception as exc:
                QMessageBox.critical(self, "Import Error", f"Failed to import workspace JSON:\n{exc}")

    def handle_measurement(self, record: MeasurementRecord) -> None:
        """Routes live telemetry sample to all active widgets bound to the channel."""
        for w in self._active_widgets.values():
            w.handle_measurement(record)

    def handle_measurements_batch(self, records: list[MeasurementRecord]) -> None:
        """Routes telemetry batch to all active widgets."""
        for w in self._active_widgets.values():
            w.handle_measurements_batch(records)

    def reset_active_widgets(self) -> None:
        """Resets all active workspace widgets when switching acquisition sources."""
        for w in self._active_widgets.values():
            w.on_refresh()
