"""UI Views module for ASTRO-TEST.

Contains the 11 formal screen views and worker threads.
"""

from .home_dashboard_view import HomeDashboardView
from .operations_view import OperationsOverviewView
from .acquisition_setup_view import AcquisitionSetupView
from .test_runs_view import TestRunsView
from .live_monitoring_view import LiveMonitoringView
from .alarm_centre_view import AlarmCentreView
from .sensor_registry_view import SensorRegistryView
from .material_registry_view import MaterialRegistryView
from .run_analysis_view import RunAnalysisView
from .run_comparison_view import RunComparisonView
from .ml_advisory_view import MLAdvisoryView
from .reports_view import ReportsView
from .workflows_view import WorkflowsView
from .admin_view import AdminAuditView
from .ml_worker import MLEvaluationWorker

__all__ = [
    "HomeDashboardView",
    "OperationsOverviewView",
    "AcquisitionSetupView",
    "TestRunsView",
    "LiveMonitoringView",
    "AlarmCentreView",
    "SensorRegistryView",
    "MaterialRegistryView",
    "RunAnalysisView",
    "RunComparisonView",
    "MLAdvisoryView",
    "ReportsView",
    "WorkflowsView",
    "AdminAuditView",
    "MLEvaluationWorker",
]
