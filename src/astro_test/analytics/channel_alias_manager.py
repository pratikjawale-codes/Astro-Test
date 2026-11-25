"""Dynamic Channel Alias & Test Stand Mapping Profiles for ASTRO-TEST.

Enables test engineers to map cryptic DAQ hardware addresses (e.g. AI_01, Slot3_Pin12)
to standardized aerospace propulsion channel names (e.g. PT_CHAMBER_101, THRUST_AXIAL).
Provides JSON profile persistence, validation, and auto-mapping integration.
"""

from pathlib import Path
import json
import logging
from typing import Any
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger("astro_test.analytics.channel_alias_manager")

DEFAULT_PROFILES_DIR = Path("data/channel_profiles")


class ChannelAliasProfile(BaseModel):
    """Declarative hardware pin-to-channel mapping and file ingestion profile."""
    model_config = ConfigDict(frozen=True)

    profile_id: str = Field(..., description="Unique profile identifier (e.g. BAY-3-EVEREST)")
    stand_id: str = Field(default="DEFAULT_STAND", description="Test bay or stand designation")
    description: str = Field(default="", description="Operator human-readable description")
    delimiter: str = Field(default=",", description="CSV field delimiter character (',', ';', '\\t', '|', ' ')")
    encoding: str = Field(default="utf-8", description="File text character encoding")
    header_row_index: int = Field(default=0, description="0-based row index for column headers")
    timestamp_column: str | None = Field(default=None, description="Explicit timestamp column name")
    ignored_columns: list[str] = Field(
        default_factory=list,
        description="List of raw column headers to ignore during unpivoting"
    )
    aliases: dict[str, str] = Field(
        default_factory=dict,
        description="Dictionary mapping raw DAQ pin names to standard channel IDs"
    )
    units_override: dict[str, str] = Field(
        default_factory=dict,
        description="Optional engineering unit overrides per raw pin"
    )


class ChannelAliasManager:
    """Manages persistence, retrieval, and translation of channel alias profiles."""

    def __init__(self, profiles_dir: Path | str | None = None) -> None:
        self.profiles_dir = Path(profiles_dir or DEFAULT_PROFILES_DIR)
        self.profiles_dir.mkdir(parents=True, exist_ok=True)
        self._ensure_seed_profiles()

    def _ensure_seed_profiles(self) -> None:
        """Seeds default reference profiles if directory is empty."""
        seed_path = self.profiles_dir / "EVEREST_BAY_3_HOTFIRE.json"
        if not seed_path.exists():
            seed_profile = ChannelAliasProfile(
                profile_id="EVEREST_BAY_3_HOTFIRE",
                stand_id="BAY-3-EVEREST",
                description="AstroBase Everest Engine Hot-Fire DAQ Pin Mapping",
                aliases={
                    "AI_01": "PT_CHAMBER_101",
                    "AI_02": "PT_LOX_MANIFOLD",
                    "AI_03": "PT_FUEL_MANIFOLD",
                    "AI_04": "THRUST_AXIAL",
                    "AI_05": "VIB_TURBOPUMP_X",
                    "AI_06": "FLOW_LOX",
                    "AI_07": "FLOW_FUEL",
                    "TC_01": "TC_LOX_FEEDLINE",
                    "TC_02": "TC_FUEL_FEEDLINE",
                    "TC_03": "TC_NOZZLE_THROAT",
                },
                units_override={
                    "AI_01": "bar",
                    "AI_02": "bar",
                    "AI_03": "bar",
                    "AI_04": "kN",
                    "AI_05": "g",
                    "AI_06": "kg/s",
                    "AI_07": "kg/s",
                    "TC_01": "K",
                    "TC_02": "K",
                    "TC_03": "°C",
                },
            )
            self.save_profile(seed_profile)

    def save_profile(self, profile: ChannelAliasProfile) -> Path:
        """Persists profile to disk as formatted JSON."""
        safe_name = profile.profile_id.replace(" ", "_").replace("/", "_")
        target_path = self.profiles_dir / f"{safe_name}.json"
        data = profile.model_dump(mode="json")
        target_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        logger.info("Saved channel alias profile '%s' to %s", profile.profile_id, target_path)
        return target_path

    def load_profile(self, profile_id_or_path: str | Path) -> ChannelAliasProfile:
        """Loads profile by profile ID or absolute/relative file path."""
        p = Path(profile_id_or_path)
        if not p.is_file():
            safe_name = str(profile_id_or_path).replace(" ", "_").replace("/", "_")
            p = self.profiles_dir / f"{safe_name}.json"

        if not p.exists():
            raise FileNotFoundError(f"Channel alias profile not found: {profile_id_or_path}")

        raw_data = json.loads(p.read_text(encoding="utf-8"))
        return ChannelAliasProfile(**raw_data)

    def list_profiles(self) -> list[ChannelAliasProfile]:
        """Returns all available channel alias profiles on disk."""
        profiles: list[ChannelAliasProfile] = []
        for f in sorted(self.profiles_dir.glob("*.json")):
            try:
                profiles.append(self.load_profile(f))
            except Exception as e:
                logger.warning("Failed to load channel alias profile from %s: %s", f, e)
        return profiles

    def delete_profile(self, profile_id: str) -> bool:
        """Deletes a profile from disk."""
        safe_name = profile_id.replace(" ", "_").replace("/", "_")
        p = self.profiles_dir / f"{safe_name}.json"
        if p.exists():
            p.unlink()
            logger.info("Deleted channel alias profile: %s", profile_id)
            return True
        return False

    @staticmethod
    def resolve_channel(channel_id: str, alias_map: dict[str, str]) -> str:
        """Resolves channel ID using alias dictionary with case-insensitive fallback."""
        if not alias_map:
            return channel_id
        if channel_id in alias_map:
            return alias_map[channel_id]
        # Case-insensitive lookup
        lower_id = channel_id.lower().strip()
        for k, v in alias_map.items():
            if k.lower().strip() == lower_id:
                return v
        return channel_id

    @classmethod
    def translate_headers(
        cls,
        headers: list[str],
        alias_map: dict[str, str],
        units_override: dict[str, str] | None = None,
    ) -> tuple[list[str], dict[str, str]]:
        """
        Translates a list of column headers through an alias map and returns
        (mapped_headers, applied_unit_overrides).
        """
        mapped: list[str] = []
        unit_map: dict[str, str] = {}
        for h in headers:
            resolved = cls.resolve_channel(h, alias_map)
            mapped.append(resolved)
            if units_override and h in units_override:
                unit_map[resolved] = units_override[h]
        return mapped, unit_map
