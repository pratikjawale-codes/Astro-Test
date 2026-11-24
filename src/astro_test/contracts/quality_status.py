"""Quality status contracts and flag dictionary for ASTRO-TEST telemetry.

Defines:
- QualityClassification (VALID, SUSPECT, INVALID, UNKNOWN)
- QualityFlag string enums for explicit metrology and communication status
- QualityStatus bitmask for high-performance bitwise checks and backward compatibility
"""

from enum import Enum, IntFlag


class QualityClassification(str, Enum):
    """Summary quality classification."""
    VALID = "VALID"
    SUSPECT = "SUSPECT"
    INVALID = "INVALID"
    UNKNOWN = "UNKNOWN"


class QualityFlag(str, Enum):
    """
    Standardized quality flag dictionary.
    Every flagged condition is explicit and never silently modifies raw values.
    """
    MISSING_SAMPLE = "MISSING_SAMPLE"
    DUPLICATE_SEQUENCE = "DUPLICATE_SEQUENCE"
    OUT_OF_ORDER = "OUT_OF_ORDER"
    STALE_DATA = "STALE_DATA"
    NON_FINITE = "NON_FINITE"
    MALFORMED = "MALFORMED"
    OUT_OF_RANGE = "OUT_OF_RANGE"
    SATURATED = "SATURATED"
    FLATLINE = "FLATLINE"
    COMMUNICATION_LOSS = "COMMUNICATION_LOSS"
    BUFFER_OVERRUN = "BUFFER_OVERRUN"
    UNSYNCHRONISED = "UNSYNCHRONISED"
    INCOMPLETE_CAPTURE = "INCOMPLETE_CAPTURE"
    MANUAL_ORIGIN = "MANUAL_ORIGIN"
    SYNTHETIC_ORIGIN = "SYNTHETIC_ORIGIN"
    # Stage 10 additions per Master Specification Section 5.4
    CALIBRATION_EXPIRED = "CALIBRATION_EXPIRED"
    DEVICE_ERROR = "DEVICE_ERROR"
    TIMESTAMP_UNCERTAIN = "TIMESTAMP_UNCERTAIN"
    CLOCK_RESET = "CLOCK_RESET"
    GAP_BEFORE = "GAP_BEFORE"
    INTERPOLATED = "INTERPOLATED"
    FILTERED = "FILTERED"
    IMPORTED = "IMPORTED"
    SIMULATED = "SIMULATED"
    OPEN_CIRCUIT = "OPEN_CIRCUIT"
    SHORT_CIRCUIT = "SHORT_CIRCUIT"
    SENSOR_FAULT = "SENSOR_FAULT"


class QualityStatus(IntFlag):
    """
    Bitmask representation of telemetry data quality (preserved for backward compatibility).
    0x0000 = Nominal (GOOD).
    Non-zero bits describe specific defects detected in the sample.
    """
    GOOD = 0x0000
    OUT_OF_RANGE = 0x0001
    NON_FINITE = 0x0002
    DUPLICATE_SEQ = 0x0004
    OUT_OF_ORDER = 0x0008
    MISSING_SEQ = 0x0010
    TIME_SKEW_FUTURE = 0x0020
    STALE_DROPOUT = 0x0040
    FLATLINE = 0x0080
    MALFORMED = 0x0100
    SPIKE_DETECTED = 0x0200
    DRIFT_DETECTED = 0x0400

    def is_good(self) -> bool:
        """Returns True if no error flags are set."""
        return self == QualityStatus.GOOD

    def describe(self) -> list[str]:
        """Returns a list of human-readable defect descriptions."""
        if self == QualityStatus.GOOD:
            return ["GOOD"]
        flags = []
        for member in QualityStatus:
            if member != QualityStatus.GOOD and member in self:
                flags.append(member.name)
        return flags

    def to_quality_classification(self) -> QualityClassification:
        """Maps legacy bitmask to QualityClassification."""
        if self == QualityStatus.GOOD:
            return QualityClassification.VALID
        if self & (QualityStatus.NON_FINITE | QualityStatus.MALFORMED):
            return QualityClassification.INVALID
        return QualityClassification.SUSPECT

    def to_quality_flags(self) -> list[QualityFlag]:
        """Maps legacy bitmask to QualityFlag string enums."""
        flags: list[QualityFlag] = []
        if self & QualityStatus.OUT_OF_RANGE:
            flags.append(QualityFlag.OUT_OF_RANGE)
        if self & QualityStatus.NON_FINITE:
            flags.append(QualityFlag.NON_FINITE)
        if self & QualityStatus.DUPLICATE_SEQ:
            flags.append(QualityFlag.DUPLICATE_SEQUENCE)
        if self & QualityStatus.OUT_OF_ORDER:
            flags.append(QualityFlag.OUT_OF_ORDER)
        if self & QualityStatus.MISSING_SEQ:
            flags.append(QualityFlag.MISSING_SAMPLE)
        if self & QualityStatus.STALE_DROPOUT:
            flags.append(QualityFlag.STALE_DATA)
        if self & QualityStatus.FLATLINE:
            flags.append(QualityFlag.FLATLINE)
        if self & QualityStatus.MALFORMED:
            flags.append(QualityFlag.MALFORMED)
        if self & QualityStatus.TIME_SKEW_FUTURE:
            flags.append(QualityFlag.UNSYNCHRONISED)
        return flags
