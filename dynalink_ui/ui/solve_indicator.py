"""Animated clock for simulation status; the hands turn while solving."""

import math

from PySide6 import QtCore, QtGui, QtWidgets


class SolveIndicator(QtWidgets.QAbstractButton):
    # Sped up relative to a real clock: most solves take seconds, not minutes,
    # so a literal 60s/60min face would barely look alive.
    _SECOND_HAND_PERIOD_MS = 1800
    _MINUTE_HAND_PERIOD_MS = 24000
    _IDLE_MINUTE_ANGLE = -20.0
    _IDLE_SECOND_ANGLE = 135.0

    def __init__(self, parent=None, *, accent, cache_toggle=False):
        super().__init__(parent)
        self.setCheckable(cache_toggle)
        self.setFocusPolicy(QtCore.Qt.StrongFocus if cache_toggle else QtCore.Qt.NoFocus)
        size = 28 if cache_toggle else 24
        self.setFixedSize(size, size)
        self.setAttribute(QtCore.Qt.WA_TranslucentBackground)
        self._active_color = QtGui.QColor(accent)
        self._phase = QtCore.QElapsedTimer()
        self._pulse = QtCore.QTimer(self, interval=40)
        self._pulse.timeout.connect(self.update)
        # Bridge the short gap between successive playback frames.
        self._idle = QtCore.QTimer(self, interval=180, singleShot=True)
        self._idle.timeout.connect(self._settle)
        self._settle()

    def set_solving(self, solving):
        if solving:
            self._idle.stop()
            if not self._pulse.isActive():
                self._phase.start()
                self._pulse.start()
            self._describe_status("Solving simulation")
            self.update()
        elif self._pulse.isActive():
            self._idle.start()

    def _settle(self):
        self._pulse.stop()
        self._describe_status("Simulation idle")
        self.update()

    def _describe_status(self, status):
        if self.isCheckable():
            self.setToolTip(f"Toggle simulation cache · {status}")
            self.setAccessibleName("Toggle simulation cache")
        else:
            self.setToolTip(status)
            self.setAccessibleName(status)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        painter.scale(self.width() / 24, self.height() / 24)
        background = self._active_color.darker(160)
        if not (self.isChecked() or self._pulse.isActive()):
            background = QtGui.QColor(self._active_color)
            background.setAlpha(64)
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(background)
        painter.drawRoundedRect(QtCore.QRectF(1, 1, 22, 22), 4, 4)
        self._paint_clock(painter)

    @staticmethod
    def _hand_point(angle_deg, length):
        rad = math.radians(angle_deg)
        return QtCore.QPointF(12 + length * math.sin(rad), 12 - length * math.cos(rad))

    def _paint_clock(self, painter):
        clock_color = self._active_color.lighter(145)
        if self._pulse.isActive():
            elapsed = self._phase.elapsed()
            minute_angle = (elapsed % self._MINUTE_HAND_PERIOD_MS) / self._MINUTE_HAND_PERIOD_MS * 360.0
            second_angle = (elapsed % self._SECOND_HAND_PERIOD_MS) / self._SECOND_HAND_PERIOD_MS * 360.0
        else:
            if self.isCheckable() and not self.isChecked():
                clock_color = self._active_color.lighter(120)
            minute_angle, second_angle = self._IDLE_MINUTE_ANGLE, self._IDLE_SECOND_ANGLE
        painter.setBrush(QtCore.Qt.NoBrush)
        face_pen = QtGui.QPen(clock_color, 1.8)
        face_pen.setCapStyle(QtCore.Qt.RoundCap)
        painter.setPen(face_pen)
        painter.drawEllipse(QtCore.QPointF(12, 12), 5.5, 5.5)
        minute_pen = QtGui.QPen(clock_color, 2.15 if self.hasFocus() or self.isDown() else 1.8)
        minute_pen.setCapStyle(QtCore.Qt.RoundCap)
        painter.setPen(minute_pen)
        painter.drawLine(QtCore.QLineF(QtCore.QPointF(12, 12), self._hand_point(minute_angle, 3.6)))
        second_pen = QtGui.QPen(clock_color, 1.2)
        second_pen.setCapStyle(QtCore.Qt.RoundCap)
        painter.setPen(second_pen)
        painter.drawLine(QtCore.QLineF(QtCore.QPointF(12, 12), self._hand_point(second_angle, 5.0)))
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(clock_color)
        painter.drawEllipse(QtCore.QPointF(12, 12), 1.0, 1.0)


class SolveTab(SolveIndicator):
    """Project the simulation label above the backdrop edge like a folder tab."""

    def __init__(self, title, *, accent):
        super().__init__(accent=accent)
        self._title = title
        font = QtGui.QFont("Segoe UI")
        font.setPixelSize(9)
        font.setWeight(QtGui.QFont.Weight.Normal)
        self._tab_font = font
        self.setFont(font)
        self.setFixedSize(max(120, self.fontMetrics().horizontalAdvance(title) + 37), 14)

    def changeEvent(self, event):
        # A graphics proxy pushes the scene's font onto its widget whenever the scene
        # or application font changes. The tab keeps its own 9 px label.
        if event.type() == QtCore.QEvent.FontChange and self.font() != self._tab_font:
            self.setFont(self._tab_font)
        super().changeEvent(event)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        width, height = self.width(), self.height()
        accent = self._active_color
        tab = QtGui.QPainterPath(QtCore.QPointF(0, height))
        tab.lineTo(0, 3)
        tab.quadTo(0, 0, 3, 0)
        tab.lineTo(width - 13, 0)
        tab.quadTo(width - 11, 0, width - 9, 3)
        tab.lineTo(width, height)
        tab.closeSubpath()
        painter.fillPath(tab, QtGui.QBrush(accent.darker(220)))

        painter.setFont(self.font())
        painter.setPen(accent.lighter(155))
        painter.drawText(QtCore.QRectF(20, 0, width - 31, height - 1),
                         QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, self._title)
        painter.translate(3, 0.5)
        painter.scale(0.55, 0.55)
        self._paint_clock(painter)
