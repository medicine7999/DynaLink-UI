"""Animated alarm clock for simulation status."""

from PySide6 import QtCore, QtGui, QtWidgets


class SolveIndicator(QtWidgets.QAbstractButton):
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

    def _paint_clock(self, painter):
        clock_color = self._active_color.lighter(145)
        if self._pulse.isActive():
            progress = (self._phase.elapsed() % 1700) / 1700
            center = -12 + 48 * progress
            sweep = QtGui.QLinearGradient(center - 10, 0, center + 10, 0)
            sweep.setColorAt(0, clock_color)
            sweep.setColorAt(0.5, QtGui.QColor("#f5f2ff"))
            sweep.setColorAt(1, clock_color)
            ink = QtGui.QBrush(sweep)
        else:
            if self.isCheckable() and not self.isChecked():
                clock_color = self._active_color.darker(215)
            ink = QtGui.QBrush(clock_color)
        painter.setBrush(QtCore.Qt.NoBrush)
        pen = QtGui.QPen(ink, 2.15 if self.hasFocus() or self.isDown() else 1.8)
        pen.setCapStyle(QtCore.Qt.RoundCap)
        painter.setPen(pen)
        painter.drawEllipse(QtCore.QPointF(12, 12), 5.5, 5.5)
        painter.drawLines([QtCore.QLineF(12, 8.5, 12, 12), QtCore.QLineF(12, 12, 14.5, 13.3),
                           QtCore.QLineF(5, 7, 8, 4.5), QtCore.QLineF(16, 4.5, 19, 7),
                           QtCore.QLineF(8, 16.5, 6.5, 19), QtCore.QLineF(16, 16.5, 17.5, 19)])


class SolveTab(SolveIndicator):
    """Project the simulation label above the backdrop edge like a folder tab."""

    def __init__(self, title, *, accent):
        super().__init__(accent=accent)
        self._title = title
        font = QtGui.QFont("Segoe UI")
        font.setPixelSize(9)
        font.setWeight(QtGui.QFont.Weight.Normal)
        self.setFont(font)
        self.setFixedSize(max(120, self.fontMetrics().horizontalAdvance(title) + 37), 14)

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
