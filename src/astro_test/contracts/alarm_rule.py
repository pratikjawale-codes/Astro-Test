"""Advisory alarm rule definitions and default synthetic rule configurations."""

from enum import Enum
from pydantic import BaseModel, ConfigDict, Field

from astro_test.contracts.event import EventSeverity


class AlarmRuleType(str, Enum):
    """Categorization of deterministic alarm evaluation algorithms."""
    THRESHOLD_HIGH = "THRESHOLD_HIGH"
    THRESHOLD_LOW = "THRESHOLD_LOW"
    ROC_HIGH = "ROC_HIGH"
    DROPOUT = "DROPOUT"
    FLATLINE = "FLATLINE"


class AlarmRule(BaseModel):
    """
    Deterministic advisory alarm rule definition.
    SAFETY NOTE: Alarms are advisory only and possess no hardware actuation or abort authority.
    """
    model_config = ConfigDict(frozen=True)

    rule_id: str = Field(..., description="Unique rule identifier (e.g. 'RULE-CH001-HIGH-WARN')")
    rule_version: str = Field(default="1.0.0", description="Rule specification version")
    channel_id: str | None = Field(default=None, description="Monitored channel ID (None for system-wide rules)")
    rule_type: AlarmRuleType = Field(..., description="Type of algorithmic check")
    severity: EventSeverity = Field(..., description="INFO, WARNING, or CRITICAL")
    threshold_value: float = Field(..., description="Limit value triggering condition")
    persistence_seconds: float = Field(default=0.0, ge=0.0, description="Minimum duration condition must persist before trigger")
    hysteresis_value: float = Field(default=0.0, ge=0.0, description="Deadband delta required before condition clears")
    window_seconds: float = Field(default=1.0, gt=0.0, description="Sliding evaluation window for ROC or flatline checks")
    description: str | None = Field(default=None, description="Human-readable rule explanation")
    is_active: bool = Field(default=True, description="Whether this rule is evaluated")
    is_synthetic: bool = Field(default=True, description="Synthetic research rule marker")


def get_default_alarm_rules() -> list[AlarmRule]:
    """
    Returns standard advisory alarm rules configured for the 4 synthetic telemetry channels.
    Strictly labelled SYNTHETIC — NOT ASTROBASE PRODUCTION DATA.
    """
    return [
        # Channel 1: Chamber Pressure (kPa)
        AlarmRule(
            rule_id="RULE-CH001-HIGH-WARN",
            channel_id="CH-001",
            rule_type=AlarmRuleType.THRESHOLD_HIGH,
            severity=EventSeverity.WARNING,
            threshold_value=7500.0,
            persistence_seconds=0.1,
            hysteresis_value=200.0,
            description="Chamber Pressure High Advisory Warning (7500 kPa)",
        ),
        AlarmRule(
            rule_id="RULE-CH001-HIGH-CRIT",
            channel_id="CH-001",
            rule_type=AlarmRuleType.THRESHOLD_HIGH,
            severity=EventSeverity.CRITICAL,
            threshold_value=8500.0,
            persistence_seconds=0.05,
            hysteresis_value=300.0,
            description="Chamber Pressure High Advisory Critical (8500 kPa)",
        ),
        AlarmRule(
            rule_id="RULE-CH001-ROC-WARN",
            channel_id="CH-001",
            rule_type=AlarmRuleType.ROC_HIGH,
            severity=EventSeverity.WARNING,
            threshold_value=4000.0,  # 4000 kPa/s
            persistence_seconds=0.1,
            hysteresis_value=500.0,
            window_seconds=0.5,
            description="Chamber Pressure High Rate-of-Change (4000 kPa/s)",
        ),
        AlarmRule(
            rule_id="RULE-CH001-FLATLINE",
            channel_id="CH-001",
            rule_type=AlarmRuleType.FLATLINE,
            severity=EventSeverity.WARNING,
            threshold_value=0.01,  # variance < 0.01
            persistence_seconds=2.0,
            hysteresis_value=0.0,
            window_seconds=2.0,
            description="Chamber Pressure Signal Flatline Warning",
        ),

        # Channel 2: Feedline Temperature (°C)
        AlarmRule(
            rule_id="RULE-CH002-LOW-WARN",
            channel_id="CH-002",
            rule_type=AlarmRuleType.THRESHOLD_LOW,
            severity=EventSeverity.WARNING,
            threshold_value=-185.0,
            persistence_seconds=0.2,
            hysteresis_value=5.0,
            description="Feedline Temperature Cryogenic Low Warning (-185°C)",
        ),
        AlarmRule(
            rule_id="RULE-CH002-LOW-CRIT",
            channel_id="CH-002",
            rule_type=AlarmRuleType.THRESHOLD_LOW,
            severity=EventSeverity.CRITICAL,
            threshold_value=-195.0,
            persistence_seconds=0.1,
            hysteresis_value=5.0,
            description="Feedline Temperature Extreme Cryogenic Critical (-195°C)",
        ),
        AlarmRule(
            rule_id="RULE-CH002-HIGH-WARN",
            channel_id="CH-002",
            rule_type=AlarmRuleType.THRESHOLD_HIGH,
            severity=EventSeverity.WARNING,
            threshold_value=80.0,
            persistence_seconds=0.5,
            hysteresis_value=5.0,
            description="Feedline Temperature High Warning (+80°C)",
        ),

        # Channel 3: Turbopump Vibration (m/s²)
        AlarmRule(
            rule_id="RULE-CH003-HIGH-WARN",
            channel_id="CH-003",
            rule_type=AlarmRuleType.THRESHOLD_HIGH,
            severity=EventSeverity.WARNING,
            threshold_value=250.0,
            persistence_seconds=0.05,
            hysteresis_value=25.0,
            description="Turbopump Vibration Amplitude Warning (250 m/s²)",
        ),
        AlarmRule(
            rule_id="RULE-CH003-HIGH-CRIT",
            channel_id="CH-003",
            rule_type=AlarmRuleType.THRESHOLD_HIGH,
            severity=EventSeverity.CRITICAL,
            threshold_value=400.0,
            persistence_seconds=0.02,
            hysteresis_value=40.0,
            description="Turbopump Vibration Amplitude Critical (400 m/s²)",
        ),

        # Channel 4: Propellant Flow Rate (L/min)
        AlarmRule(
            rule_id="RULE-CH004-LOW-WARN",
            channel_id="CH-004",
            rule_type=AlarmRuleType.THRESHOLD_LOW,
            severity=EventSeverity.WARNING,
            threshold_value=5.0,
            persistence_seconds=0.5,
            hysteresis_value=1.0,
            description="Propellant Flow Rate Low Warning (5 L/min)",
        ),
        AlarmRule(
            rule_id="RULE-CH004-HIGH-WARN",
            channel_id="CH-004",
            rule_type=AlarmRuleType.THRESHOLD_HIGH,
            severity=EventSeverity.WARNING,
            threshold_value=45.0,
            persistence_seconds=0.5,
            hysteresis_value=1.0,
            description="Propellant Flow Rate High Warning (45 L/min)",
        ),

        # Synthetic Channel Dropout Watchdog Rules (1.5s timeout)
        AlarmRule(
            rule_id="RULE-CH001-DROPOUT",
            channel_id="CH-001",
            rule_type=AlarmRuleType.DROPOUT,
            severity=EventSeverity.WARNING,
            threshold_value=1.5,
            persistence_seconds=0.0,
            description="Chamber Pressure Stale Channel Dropout Warning (1.5s timeout)",
        ),
        AlarmRule(
            rule_id="RULE-CH002-DROPOUT",
            channel_id="CH-002",
            rule_type=AlarmRuleType.DROPOUT,
            severity=EventSeverity.WARNING,
            threshold_value=1.5,
            persistence_seconds=0.0,
            description="Feedline Temperature Stale Channel Dropout Warning (1.5s timeout)",
        ),
        AlarmRule(
            rule_id="RULE-CH003-DROPOUT",
            channel_id="CH-003",
            rule_type=AlarmRuleType.DROPOUT,
            severity=EventSeverity.WARNING,
            threshold_value=1.5,
            persistence_seconds=0.0,
            description="Turbopump Vibration Stale Channel Dropout Warning (1.5s timeout)",
        ),
        AlarmRule(
            rule_id="RULE-CH004-DROPOUT",
            channel_id="CH-004",
            rule_type=AlarmRuleType.DROPOUT,
            severity=EventSeverity.WARNING,
            threshold_value=1.5,
            persistence_seconds=0.0,
            description="Propellant Flow Rate Stale Channel Dropout Warning (1.5s timeout)",
        ),
    ]
