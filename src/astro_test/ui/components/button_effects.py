"""Tactile button click effect and interactive micro-animation system.

Provides universal tactile feedback (instant visual depression and micro-bounce)
for all QAbstractButton and QPushButton instances in the ASTRO-TEST interface.
"""

import logging
from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPropertyAnimation
from PySide6.QtWidgets import QApplication, QGraphicsOpacityEffect, QPushButton, QWidget

logger = logging.getLogger("astro_test.ui.button_effects")


class TactileButtonClickFilter(QObject):
    """
    Universal event filter that intercepts mouse press/release events on buttons
    to deliver an immediate, high-fidelity tactile micro-animation and click response.
    """

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._active_animations: dict[int, QPropertyAnimation] = {}

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        event_type = event.type()

        if event_type == QEvent.Type.MouseButtonPress:
            if isinstance(watched, QPushButton) and watched.isEnabled():
                self._apply_press_feedback(watched)

        elif event_type == QEvent.Type.MouseButtonRelease:
            if isinstance(watched, QPushButton) and watched.isEnabled():
                self._apply_release_feedback(watched)

        return super().eventFilter(watched, event)

    def _apply_press_feedback(self, button: QPushButton) -> None:
        """Triggers an instantaneous visual pulse / depression on press."""
        try:
            effect = button.graphicsEffect()
            if not isinstance(effect, QGraphicsOpacityEffect):
                effect = QGraphicsOpacityEffect(button)
                button.setGraphicsEffect(effect)

            btn_id = id(button)
            if btn_id in self._active_animations:
                self._active_animations[btn_id].stop()

            anim = QPropertyAnimation(effect, b"opacity", button)
            anim.setDuration(90)
            anim.setStartValue(0.68)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.Type.OutQuad)
            anim.start()
            self._active_animations[btn_id] = anim
        except Exception as exc:
            logger.debug("Button feedback error: %s", exc)

    def _apply_release_feedback(self, button: QPushButton) -> None:
        """Smoothly restores normal state upon button release."""
        try:
            effect = button.graphicsEffect()
            if isinstance(effect, QGraphicsOpacityEffect):
                effect.setOpacity(1.0)
        except Exception:
            pass


_GLOBAL_CLICK_FILTER: TactileButtonClickFilter | None = None


def install_button_click_effect(target: QWidget | QApplication | None = None) -> TactileButtonClickFilter:
    """
    Installs the tactile click feedback event filter globally or on a specific widget hierarchy.
    Ensures all buttons throughout the application deliver crisp visual click feedback.
    """
    global _GLOBAL_CLICK_FILTER
    if _GLOBAL_CLICK_FILTER is None:
        _GLOBAL_CLICK_FILTER = TactileButtonClickFilter()

    app = QApplication.instance()
    if app is not None:
        app.installEventFilter(_GLOBAL_CLICK_FILTER)
    if target is not None and target is not app:
        target.installEventFilter(_GLOBAL_CLICK_FILTER)

    return _GLOBAL_CLICK_FILTER
