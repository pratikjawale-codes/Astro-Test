"""National Instruments CompactDAQ & C Series Adapters package (Stage 9)."""

from astra_test.acquisition.adapters.nidaqmx_backend import (
    BaseDaqmxBackend,
    MockDaqmxBackend,
    PhysicalDaqmxBackend,
)
from astra_test.acquisition.adapters.nidaqmx_channels import (
    NIDaqmxIEPEChannel,
    NIDaqmxRTDChannel,
    NIDaqmxStrainChannel,
    NIDaqmxThermocoupleChannel,
    NIDaqmxVoltageChannel,
)
from astra_test.acquisition.adapters.nidaqmx_adapter import NIDaqmxAdapter
from astra_test.acquisition.adapters.nidaqmx_source import NIDaqmxSource
from astra_test.acquisition.adapters.teds import TEDSPayload, TEDSParser
from astra_test.acquisition.adapters.tsn_sync import TSNSyncReport, TSNSyncState, TSNSynchronizer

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
