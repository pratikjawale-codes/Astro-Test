"""Run control and active status bar widget."""

from datetime import datetime, timezone
from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from astra_test.contracts.run import RunState


class RunControlWidget(QFrame):
    """
    Control banner displaying active run state, elapsed mission timer,
    telemetry count statistics, and Start/Pause/Stop actions.
    """

    start_requested = Signal()
    pause_requested = Signal()
    resume_requested = Signal()
    stop_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._current_state = RunState.CONFIGURED
        self._start_time: datetime | None = None
        self._elapsed_seconds = 0.0

        self._build_ui()

        # 1-second mission timer update
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_timer_tick)

    def _build_ui(self) -> None:
        self.setObjectName("runControlCard")
        self.setStyleSheet("""
            #runControlCard {
                background-color: #111827;
                border: 1px solid #1f2937;
                border-radius: 8px;
                padding: 10px 16px;
            }
            #runTitle {
                color: #f8fafc;
                font-size: 16px;
                font-weight: 700;
            }
            #runIdLabel {
                color: #64748b;
                font-size: 11px;
                font-family: 'Consolas', monospace;
            }
            #missionTimer {
                color: #38bdf8;
                font-size: 24px;
                font-weight: 800;
                font-family: 'Consolas', monospace;
            }
            QPushButton.controlBtn {
                border-radius: 6px;
                padding: 8px 16px;
                font-weight: 700;
                font-size: 12px;
            }
            #btnStart {
                background-color: #059669;
                color: #ffffff;
                border: none;
            }
            #btnStart:hover { background-color: #10b981; }
            #btnStart:pressed { background-color: #047857; padding-top: 10px; padding-left: 18px; }
            #btnStart:disabled { background-color: #1f2937; color: #475569; }

            #btnPause {
                background-color: #d97706;
                color: #ffffff;
                border: none;
            }
            #btnPause:hover { background-color: #f59e0b; }
            #btnPause:pressed { background-color: #b45309; padding-top: 10px; padding-left: 18px; }
            #btnPause:disabled { background-color: #1f2937; color: #475569; }

            #btnStop {
                background-color: #dc2626;
                color: #ffffff;
                border: none;
            }
            #btnStop:hover { background-color: #ef4444; }
            #btnStop:pressed { background-color: #b91c1c; padding-top: 10px; padding-left: 18px; }
            #btnStop:disabled { background-color: #1f2937; color: #475569; }
        """)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(20)

        # 1. Run Metadata
        meta_layout = QVBoxLayout()
        meta_layout.setSpacing(2)
        self.lbl_run_name = QLabel("No Active Test Run")
        self.lbl_run_name.setObjectName("runTitle")
        self.lbl_run_id = QLabel("ID: RUN-IDLE | Operator: —")
        self.lbl_run_id.setObjectName("runIdLabel")
        meta_layout.addWidget(self.lbl_run_name)
        meta_layout.addWidget(self.lbl_run_id)
        layout.addLayout(meta_layout)

        layout.addStretch(1)

        # 2. Mission Clock
        timer_layout = QVBoxLayout()
        timer_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        timer_layout.setSpacing(1)
        self.lbl_timer = QLabel("T+ 00:00:00")
        self.lbl_timer.setObjectName("missionTimer")
        self.lbl_status_badge = QLabel("CONFIGURED")
        self.lbl_status_badge.setStyleSheet(
            "background-color: #334155; color: #94a3b8; border-radius: 3px; padding: 2px 6px; font-weight: 700; font-size: 10px;"
        )
        self.lbl_status_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        timer_layout.addWidget(self.lbl_timer)
        timer_layout.addWidget(self.lbl_status_badge)
        layout.addLayout(timer_layout)

        layout.addStretch(1)

        # 3. Telemetry Counters
        stats_layout = QVBoxLayout()
        stats_layout.setSpacing(2)
        self.lbl_samples_count = QLabel("Samples: 0")
        self.lbl_samples_count.setStyleSheet("color: #94a3b8; font-size: 11px;")
        self.lbl_defects_count = QLabel("Defects / Missing: 0")
        self.lbl_defects_count.setStyleSheet("color: #64748b; font-size: 11px;")
        stats_layout.addWidget(self.lbl_samples_count)
        stats_layout.addWidget(self.lbl_defects_count)
        layout.addLayout(stats_layout)

        layout.addSpacing(16)

        # 4. Action Buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(8)

        self.btn_start = QPushButton("START RECORDING")
        self.btn_start.setObjectName("btnStart")
        self.btn_start.setProperty("class", "controlBtn")
        self.btn_start.clicked.connect(self._on_start_clicked)
        btn_layout.addWidget(self.btn_start)

        self.btn_pause = QPushButton("PAUSE")
        self.btn_pause.setObjectName("btnPause")
        self.btn_pause.setProperty("class", "controlBtn")
        self.btn_pause.setEnabled(False)
        self.btn_pause.clicked.connect(self._on_pause_clicked)
        btn_layout.addWidget(self.btn_pause)

        self.btn_stop = QPushButton("STOP RUN")
        self.btn_stop.setObjectName("btnStop")
        self.btn_stop.setProperty("class", "controlBtn")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._on_stop_clicked)
        btn_layout.addWidget(self.btn_stop)

        layout.addLayout(btn_layout)

    def set_run_metadata(self, run_id: str, run_name: str, operator: str) -> None:
        """Configures active run details."""
        self.lbl_run_name.setText(run_name)
        self.lbl_run_id.setText(f"ID: {run_id} | Operator: {operator}")

    def update_state(self, new_state: RunState) -> None:
        """Updates UI buttons and badges according to new RunState."""
        self._current_state = new_state
        self.lbl_status_badge.setText(new_state.value)

        if new_state == RunState.RUNNING:
            self.lbl_status_badge.setStyleSheet(
                "background-color: #064e3b; color: #34d399; border-radius: 3px; padding: 2px 6px; font-weight: 700; font-size: 10px;"
            )
            self.btn_start.setEnabled(False)
            self.btn_pause.setEnabled(True)
            self.btn_pause.setText("PAUSE")
            self.btn_stop.setEnabled(True)
            if not self._timer.isActive():
                self._start_time = datetime.now(timezone.utc)
                self._timer.start(1000)

        elif new_state == RunState.PAUSED:
            self.lbl_status_badge.setStyleSheet(
                "background-color: #78350f; color: #fbbf24; border-radius: 3px; padding: 2px 6px; font-weight: 700; font-size: 10px;"
            )
            self.btn_pause.setText("RESUME")
            self.btn_pause.setEnabled(True)

        elif new_state in (RunState.COMPLETED, RunState.ABORTED):
            self.lbl_status_badge.setStyleSheet(
                "background-color: #1e293b; color: #94a3b8; border-radius: 3px; padding: 2px 6px; font-weight: 700; font-size: 10px;"
            )
            self.btn_start.setEnabled(True)
            self.btn_start.setText("NEW RUN")
            self.btn_pause.setEnabled(False)
            self.btn_stop.setEnabled(False)
            self._timer.stop()

    def update_counters(self, total_samples: int, total_defects: int) -> None:
        """Updates sample and defect readout counters."""
        self.lbl_samples_count.setText(f"Samples: {total_samples:,}")
        self.lbl_defects_count.setText(f"Defects / Missing: {total_defects:,}")

    def _on_start_clicked(self) -> None:
        self.start_requested.emit()

    def _on_pause_clicked(self) -> None:
        if self._current_state == RunState.RUNNING:
            self.pause_requested.emit()
        elif self._current_state == RunState.PAUSED:
            self.resume_requested.emit()

    def _on_stop_clicked(self) -> None:
        self.stop_requested.emit()

    def _on_timer_tick(self) -> None:
        if self._start_time and self._current_state == RunState.RUNNING:
            elapsed = (datetime.now(timezone.utc) - self._start_time).total_seconds()
            hours = int(elapsed // 3600)
            minutes = int((elapsed % 3600) // 60)
            seconds = int(elapsed % 60)
            self.lbl_timer.setText(f"T+ {hours:02d}:{minutes:02d}:{seconds:02d}")
