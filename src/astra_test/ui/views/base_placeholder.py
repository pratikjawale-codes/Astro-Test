"""Base placeholder view with honest empty-state representation."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QVBoxLayout,
    QWidget,
)


class BasePlaceholderView(QWidget):
    """
    Standard honest placeholder widget for application foundation (Stage 1).
    Displays verified empty states with explicit roadmap and requirement provenance.
    """

    def __init__(
        self,
        view_title: str,
        description: str,
        target_stage: str,
        requirements: list[str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.view_title = view_title
        self.target_stage = target_stage
        self.requirements = requirements

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setContentsMargins(40, 40, 40, 40)

        card = QFrame()
        card.setObjectName("placeholderCard")
        card_layout = QVBoxLayout(card)
        card_layout.setSpacing(14)
        card_layout.setContentsMargins(30, 30, 30, 30)

        # Title
        title_label = QLabel(view_title)
        title_label.setObjectName("placeholderTitle")
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(title_label)

        # Description
        desc_label = QLabel(description)
        desc_label.setObjectName("placeholderDesc")
        desc_label.setWordWrap(True)
        desc_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(desc_label)

        # Roadmap badge
        stage_badge = QLabel(f"Scheduled Implementation: {target_stage}")
        stage_badge.setObjectName("stageBadge")
        stage_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(stage_badge)

        # Requirements list
        reqs_str = ", ".join(requirements)
        reqs_label = QLabel(f"Governing Requirements: {reqs_str}")
        reqs_label.setObjectName("reqsLabel")
        reqs_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(reqs_label)

        # Status note
        status_note = QLabel("Empty State: No fake data, simulator, or database connected yet.")
        status_note.setObjectName("statusNote")
        status_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(status_note)

        layout.addWidget(card)
