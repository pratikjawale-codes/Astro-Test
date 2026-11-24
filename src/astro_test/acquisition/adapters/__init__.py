"""National Instruments CompactDAQ & C Series Adapters package (Stage 9)."""

from astro_test.acquisition.adapters.nidaqmx_backend import (
    BaseDaqmxBackend,
    MockDaqmxBackend,
    PhysicalDaqmxBackend,
)
from astro_test.acquisition.adapters.nidaqmx_channels import (
    NIDaqmxIEPEChannel,
    NIDaqmxRTDChannel,
    NIDaqmxStrainChannel,
    NIDaqmxThermocoupleChannel,
    NIDaqmxVoltageChannel,
)
from astro_test.acquisition.adapters.nidaqmx_adapter import NIDaqmxAdapter
from astro_test.acquisition.adapters.nidaqmx_source import NIDaqmxSource
from astro_test.acquisition.adapters.teds import TEDSPayload, TEDSParser
from astro_test.acquisition.adapters.tsn_sync import TSNSyncReport, TSNSyncState, TSNSynchronizer

__all__ = [
    "BaseDaqmxBackend",
    "MockDaqmxBackend",
    "PhysicalDaqmxBackend",
    "NIDaqmxVoltageChannel",
    "NIDaqmxThermocoupleChannel",
    "NIDaqmxStrainChannel",
    "NIDaqmxRTDChannel",
    "NIDaqmxIEPEChannel",
    "NIDaqmxAdapter",
    "NIDaqmxSource",
    "TEDSPayload",
    "TEDSParser",
    "TSNSyncState",
    "TSNSyncReport",
    "TSNSynchronizer",
]
