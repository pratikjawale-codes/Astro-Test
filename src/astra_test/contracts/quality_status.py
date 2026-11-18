"""Quality status bitmask flags for ASTRA-TEST telemetry."""

from enum import IntFlag


class QualityStatus(IntFlag):
    """
    Bitmask representation of telemetry data quality.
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
