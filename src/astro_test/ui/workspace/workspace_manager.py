"""Workspace Manager for ASTRO-TEST (Stage 8).

Governing Specification: ASTRO-MASTER-PY-DAQ-002, Section 12.
Requirements:
- REQ-UI-001: Versioned JSON workspaces, serialization/deserialization, layout presets.
"""

import json
import logging
from pathlib import Path
from typing import Optional

from astro_test.contracts.workspace import WorkspaceConfig, get_default_workspaces

logger = logging.getLogger("astro_test.ui.workspace_manager")


class WorkspaceManager:
    """
    Manages loading, saving, importing, exporting, and persistence of
    versioned JSON workspace configurations (REQ-UI-001).
    """

    def __init__(self, storage_dir: Path | str | None = None) -> None:
        if storage_dir:
            self.storage_dir = Path(storage_dir)
        else:
            self.storage_dir = Path("workspaces")

        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self._workspaces: dict[str, WorkspaceConfig] = {}
        self._active_workspace_id: str | None = None

        self.initialize_workspaces()

    def initialize_workspaces(self) -> None:
        """Loads saved workspaces from disk, or seeds standard presets if directory is empty."""
        saved_files = list(self.storage_dir.glob("*.json"))
        if not saved_files:
            logger.info("No saved workspaces found in %s. Seeding standard certified defaults.", self.storage_dir)
            for default_ws in get_default_workspaces():
                self.save_workspace(default_ws)
        else:
            for f in saved_files:
                try:
                    with open(f, "r", encoding="utf-8") as fp:
                        data = json.load(fp)
                    ws = WorkspaceConfig.model_validate(data)
                    self._workspaces[ws.workspace_id] = ws
                except Exception as exc:
                    logger.warning("Failed to load workspace file '%s': %s", f, exc)

        # Ensure we always have a sensible active workspace (prefer Default Operational Dashboard)
        if self._workspaces:
            if "WS-DEFAULT-OPERATION" in self._workspaces:
                self._active_workspace_id = "WS-DEFAULT-OPERATION"
            else:
                non_empty = next((ws.workspace_id for ws in self._workspaces.values() if ws.widgets), None)
                self._active_workspace_id = non_empty or next(iter(self._workspaces.keys()))

    def list_workspaces(self) -> list[WorkspaceConfig]:
        """Returns all loaded workspace definitions."""
        return list(self._workspaces.values())

    def get_workspace(self, workspace_id: str) -> Optional[WorkspaceConfig]:
        """Retrieves a workspace by ID."""
        return self._workspaces.get(workspace_id)

    def get_active_workspace(self) -> Optional[WorkspaceConfig]:
        """Returns currently active workspace configuration."""
        if self._active_workspace_id:
            return self._workspaces.get(self._active_workspace_id)
        if self._workspaces:
            return next(iter(self._workspaces.values()))
        return None

    def set_active_workspace(self, workspace_id: str) -> bool:
        """Sets the active workspace ID."""
        if workspace_id in self._workspaces:
            self._active_workspace_id = workspace_id
            return True
        return False

    def save_workspace(self, workspace: WorkspaceConfig) -> Path:
        """Persists a workspace to versioned JSON on disk."""
        self._workspaces[workspace.workspace_id] = workspace
        self._active_workspace_id = workspace.workspace_id

        # Use safe filename
        safe_name = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in workspace.name)
        out_path = self.storage_dir / f"{workspace.workspace_id}_{safe_name}.json"

        with open(out_path, "w", encoding="utf-8") as fp:
            json.dump(workspace.model_dump(), fp, indent=2)

        logger.info("Saved workspace '%s' (ID: %s) to %s", workspace.name, workspace.workspace_id, out_path)
        return out_path

    def delete_workspace(self, workspace_id: str) -> bool:
        """Deletes a workspace from memory and disk."""
        if workspace_id not in self._workspaces:
            return False

        del self._workspaces[workspace_id]

        # Delete matching JSON files
        for f in self.storage_dir.glob(f"{workspace_id}_*.json"):
            try:
                f.unlink(missing_ok=True)
            except Exception as exc:
                logger.warning("Failed to delete workspace file %s: %s", f, exc)

        if self._active_workspace_id == workspace_id:
            self._active_workspace_id = next(iter(self._workspaces.keys())) if self._workspaces else None

        return True

    def export_workspace_json(self, workspace_id: str, dest_path: Path | str) -> Path:
        """Exports a workspace configuration to a specified destination path."""
        ws = self.get_workspace(workspace_id)
        if not ws:
            raise KeyError(f"Workspace with ID '{workspace_id}' not found.")

        dest = Path(dest_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with open(dest, "w", encoding="utf-8") as fp:
            json.dump(ws.model_dump(), fp, indent=2)

        logger.info("Exported workspace %s to %s", workspace_id, dest)
        return dest

    def import_workspace_json(self, src_path: Path | str) -> WorkspaceConfig:
        """Imports and validates a workspace JSON file from an external path."""
        src = Path(src_path)
        if not src.exists():
            raise FileNotFoundError(f"Workspace file not found: {src}")

        with open(src, "r", encoding="utf-8") as fp:
            data = json.load(fp)

        ws = WorkspaceConfig.model_validate(data)
        self.save_workspace(ws)
        return ws
