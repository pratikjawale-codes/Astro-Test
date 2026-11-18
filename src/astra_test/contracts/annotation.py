"""Run annotation and phase marker data contracts."""

from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class RunAnnotation(BaseModel):
    """
    Timestamped operator note or test phase marker attached to a run.
    """
    model_config = ConfigDict(frozen=True)

    annotation_id: int | None = Field(default=None, description="Database primary key")
    run_id: str = Field(..., description="Associated run ID")
    timestamp: datetime = Field(..., description="Timestamp of annotation (UTC)")
    relative_time_s: float = Field(default=0.0, description="Seconds elapsed since run start")
    author: str = Field(..., description="Operator or engineer identifier")
    annotation_type: str = Field(default="OPERATOR_NOTE", description="PHASE_MARKER, OPERATOR_NOTE, QUALITY_FLAG")
    note: str = Field(..., description="Content of annotation")
