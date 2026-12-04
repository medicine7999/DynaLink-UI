"""Frame ruler, transport controls, and project-level playback settings."""

from __future__ import annotations

import math

from PySide6 import QtCore, QtGui, QtWidgets

from dynalink_ui.ui.property_panel import parameter_lock
from dynalink_ui.ui.solve_indicator import SolveIndicator


class FrameRuler(QtWidgets.QSlider):
    def __init__(self, *, accent):
        super().__init__(QtCore.Qt.Horizontal)
        self._accent = accent
        self.setMinimumHeight(42)
        self.setAccessibleName("Frame ruler")
        self._keyframes = ()
        self._cache_visible = False
        self._cached_frames = ()

    def set_cache_visible(self, visible):
        self._cache_visible = visible
        self.update()

    def set_cached_frames(self, frames):
        runs = []
        for frame in sorted(frames):
            if runs and runs[-1][1] + 1 == frame:
                runs[-1] = (runs[-1][0], frame)
            else:
                runs.append((frame, frame))
        self._cached_frames = tuple(runs)
        self.update()

    def set_keyframes(self, frames):
        self._keyframes = tuple(sorted(set(frames)))
        self.update()

    def _x(self, frame):
        return 12 + (self.width() - 24) * (frame - self.minimum()) / max(1, self.maximum() - self.minimum())

    def _seek(self, event):
        ratio = (event.position().x() - 12) / max(1, self.width() - 24)
        self.setValue(self.minimum() + round(ratio * (self.maximum() - self.minimum())))

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            self.setFocus()
            self._seek(event)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & QtCore.Qt.LeftButton:
            self._seek(event)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        font = painter.font()
        font.setPointSize(9)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        first, last = self.minimum(), self.maximum()
        span = last - first
        gutter = max(42, metrics.horizontalAdvance(str(last)) + 12)
        target = max(1, math.ceil(span * gutter / max(1, self.width() - 24)))
        scale = 10 ** int(math.log10(target))
        major = next(m * scale for m in (1, 2, 5, 10) if m * scale >= target)
        minor = max(1, major // 5)
        y = 25
        left, right = self._x(first), self._x(last)
        painter.setPen(QtGui.QColor("#9fa4ad"))
        painter.drawLine(QtCore.QLineF(left, y, right, y))
        for frame in range((first + minor - 1) // minor * minor, last + 1, minor):
            x = self._x(frame)
            painter.drawLine(QtCore.QLineF(x, y - (7 if frame % major == 0 else 3), x, y))
        painter.setPen(QtGui.QColor("#414750"))
        labels = [first]
        labels.extend(
            f for f in range((first + major - 1) // major * major, last, major)
            if self._x(f) - left > gutter / 2 and right - self._x(f) > gutter / 2
        )
        if last != first:
            labels.append(last)
        for frame in labels:
            label = str(frame)
            x = max(0, min(self.width() - metrics.horizontalAdvance(label),
                           self._x(frame) - metrics.horizontalAdvance(label) / 2))
            painter.drawText(QtCore.QPointF(x, 14), label)
        painter.setPen(QtCore.Qt.NoPen)
        if self._cache_visible:
            half_step = (right - left) / max(1, span) / 2
            for start, end in self._cached_frames:
                if end < first or start > last:
                    continue
                start_x = self._x(max(first, start)) - half_step
                end_x = self._x(min(last, end)) + half_step
                painter.fillRect(QtCore.QRectF(start_x, y + 12, max(1, end_x - start_x), 3),
                                 self._accent)
        painter.setBrush(QtGui.QColor("#f6e5ae"))
        for frame in self._keyframes:
            if first <= frame <= last:
                mark = self._x(frame)
                painter.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(mark, y + 1),
                    QtCore.QPointF(mark + 4, y + 5), QtCore.QPointF(mark, y + 9),
                    QtCore.QPointF(mark - 4, y + 5)]))
        x = self._x(self.value())
        painter.setPen(QtGui.QPen(self._accent.darker(160), 2))
        painter.drawLine(QtCore.QLineF(x, y - 5, x, y + 9))


def frame_field(label, value, low=1, high=10000):
    field = QtWidgets.QSpinBox()
    field.setRange(low, high)
    field.setValue(value)
    field.setButtonSymbols(QtWidgets.QAbstractSpinBox.NoButtons)
    field.setKeyboardTracking(False)
    field.setAccessibleName(label)
    field.setToolTip(label)
    return field


class Timeline(QtWidgets.QFrame):
    def __init__(self, parent=None, *, accent):
        super().__init__(parent)
        self.setObjectName("Timeline")
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(8, 5, 8, 5)
        row.setSpacing(5)
        self.first = frame_field("First Frame", 1)
        self.last = frame_field("Last Frame", 480)
        self.frame = frame_field("Current Frame", 1, 1, 480)
        self.ruler = FrameRuler(accent=accent)
        self.time_inc = SolveIndicator(self, accent=accent, cache_toggle=True)
        self.time_inc.toggled.connect(self.ruler.set_cache_visible)
        for field in (self.first, self.last, self.frame):
            field.setFixedWidth(52)
        row.addWidget(self.time_inc)
        row.addWidget(self.first)
        row.addWidget(self.ruler, 1)
        row.addWidget(self.frame)
        row.addWidget(self.last)

        def button(label, glyph, callback=None, checkable=False):
            widget = QtWidgets.QToolButton(self)
            widget.setText(glyph)
            widget.setToolTip(label)
            widget.setAccessibleName(label)
            widget.setCheckable(checkable)
            if callback is not None:
                widget.clicked.connect(callback)
            row.addWidget(widget)
            return widget

        button("First Frame", "⇤", lambda: self.frame.setValue(self.first.value()))
        button("Previous Frame", "‹", lambda: self.frame.stepDown())
        self.reverse = button("Play Backward", "◀", checkable=True)
        self.play = button("Play Forward", "▶", checkable=True)
        button("Stop", "■", self.stop)
        button("Next Frame", "›", lambda: self.frame.stepUp())
        button("Last Frame", "⇥", lambda: self.frame.setValue(self.last.value()))
        self.loop = button("Loop Playback", "↻", checkable=True)
        self.loop.setChecked(True)
        self.play.toggled.connect(lambda on: on and self.reverse.setChecked(False))
        self.reverse.toggled.connect(lambda on: on and self.play.setChecked(False))
        self.first.valueChanged.connect(self._update_range)
        self.last.valueChanged.connect(self._update_range)
        self.frame.valueChanged.connect(self.ruler.setValue)
        self.ruler.valueChanged.connect(self.frame.setValue)
        self._update_range()

    def _update_range(self):
        self.first.setMaximum(self.last.value())
        self.last.setMinimum(self.first.value())
        with QtCore.QSignalBlocker(self.ruler):
            self.ruler.setRange(self.first.value(), self.last.value())
            self.frame.setRange(self.first.value(), self.last.value())
            self.ruler.setValue(self.frame.value())

    def set_bounds(self, first, last):
        with QtCore.QSignalBlocker(self.first), QtCore.QSignalBlocker(self.last):
            self.first.setMaximum(10000)
            self.last.setMinimum(1)
            self.first.setValue(first)
            self.last.setValue(max(self.first.value(), last))
        self._update_range()

    def stop(self):
        self.play.setChecked(False)
        self.reverse.setChecked(False)


class ParameterSidebar(QtWidgets.QFrame):
    def __init__(self, inspector, timeline, parent=None):
        super().__init__(parent)
        self.setObjectName("ParameterSidebar")
        self.setMinimumWidth(300)
        self.setMaximumWidth(420)
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.tabs = QtWidgets.QTabWidget(self)
        self.tabs.setTabPosition(QtWidgets.QTabWidget.South)
        global_page = QtWidgets.QWidget()
        global_layout = QtWidgets.QVBoxLayout(global_page)
        global_layout.setContentsMargins(8, 4, 8, 8)
        global_layout.addWidget(self._heading("Global Parameters"))
        form = QtWidgets.QFormLayout()
        form.setLabelAlignment(QtCore.Qt.AlignRight)
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.AllNonFixedFieldsGrow)
        self.first = frame_field("First Frame", timeline.first.value())
        self.last = frame_field("Last Frame", timeline.last.value())
        self.fps = frame_field("FPS", 24, 1, 120)
        self._locks = []
        for label, field, mirror in (
            ("First Frame", self.first, timeline.first), ("Last Frame", self.last, timeline.last),
            ("Playback FPS", self.fps, None),
        ):
            row = QtWidgets.QHBoxLayout()
            row.setSpacing(4)
            row.addWidget(field)
            lock = parameter_lock(global_page, label)
            lock.toggled.connect(field.setReadOnly)
            if mirror is not None:
                lock.toggled.connect(mirror.setReadOnly)
            row.addWidget(lock)
            self._locks.append(lock)
            form.addRow(label, row)
        global_layout.addLayout(form)
        self.first.valueChanged.connect(timeline.first.setValue)
        self.last.valueChanged.connect(timeline.last.setValue)
        timeline.first.valueChanged.connect(lambda value: self._sync_bounds(timeline))
        timeline.last.valueChanged.connect(lambda value: self._sync_bounds(timeline))
        self._sync_bounds(timeline)
        self.messages = QtWidgets.QPlainTextEdit()
        self.messages.setReadOnly(True)
        self.messages.setPlaceholderText("No messages")
        self.messages.document().setMaximumBlockCount(100)
        self.tabs.addTab(global_page, "Global Parameters")
        self._global_page = global_page
        self.tabs.addTab(self.messages, "Messages")
        self.tabs.setFixedHeight(153)
        outer.addWidget(self.tabs)
        outer.addWidget(self._heading("Operator Parameters"))
        outer.addWidget(inspector, 1)

    def move_global_controls_to(self, timeline):
        """Use the timeline's range fields and move playback controls beside them."""
        self.tabs.removeTab(self.tabs.indexOf(self._global_page))
        self._global_page.hide()
        self.tabs.hide()

        row = timeline.layout()
        row.addWidget(QtWidgets.QLabel("FPS", timeline))
        self.fps.setFixedWidth(38)
        row.addWidget(self.fps)
        self.fps.show()

        options = QtWidgets.QToolButton(timeline)
        options.setText("⋯")
        options.setToolTip("Timeline Options")
        options.setAccessibleName("Timeline Options")
        options.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QtWidgets.QMenu(options)
        for label, lock in zip(("First Frame", "Last Frame", "Playback FPS"), self._locks):
            action = menu.addAction(f"Lock {label}")
            action.setCheckable(True)
            action.setChecked(lock.isChecked())
            action.toggled.connect(lock.setChecked)
            lock.toggled.connect(action.setChecked)
        options.setMenu(menu)
        row.addWidget(options)

    def set_messages_visible(self, visible):
        self.tabs.setVisible(visible)

    def reset_locks(self):
        for lock in self._locks:
            lock.setChecked(False)

    def _sync_bounds(self, timeline):
        with QtCore.QSignalBlocker(self.first), QtCore.QSignalBlocker(self.last):
            self.first.setMaximum(timeline.last.value())
            self.last.setMinimum(timeline.first.value())
            self.first.setValue(timeline.first.value())
            self.last.setValue(timeline.last.value())

    @staticmethod
    def _heading(text):
        label = QtWidgets.QLabel(text)
        label.setObjectName("ParameterHeading")
        return label
