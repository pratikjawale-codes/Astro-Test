"""UI Views module for ASTRA-TEST."""

from .operations_view import OperationsOverviewView
from .acquisition_setup_view import AcquisitionSetupView
from .test_runs_view import TestRunsView
from .live_monitoring_view import LiveMonitoringView
from .alarm_centre_view import AlarmCentreView
from .sensor_registry_view import SensorRegistryView
from .run_analysis_view import RunAnalysisView
from .reports_view import ReportsView
from .admin_view import AdminAuditView
from .ml_worker import MLEvaluationWorker

__all__ = [
    "OperationsOverviewView",
    "AcquisitionSetupView",
    "TestRunsView",
    "LiveMonitoringView",
    "AlarmCentreView",
    "SensorRegistryView",
    "RunAnalysisView",
    "ReportsView",
    "AdminAuditView",
    "MLEvaluationWorker",
]
