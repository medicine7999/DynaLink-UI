"""Keyframe editing and a lightweight curve view for numeric parameters."""

from PySide6 import QtCore, QtGui, QtWidgets

from dynalink_ui.animation import INTERPOLATIONS, Keyframe, sample_keys


class CurveView(QtWidgets.QWidget):
    seek = QtCore.Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.keys = ()
        self.first, self.last, self.current = 1, 480, 1
        self.setMinimumHeight(140)

    def _area(self):
        return QtCore.QRectF(self.rect()).adjusted(38, 12, -14, -24)

    def mousePressEvent(self, event):
        area = self._area()
        if event.button() == QtCore.Qt.LeftButton and area.contains(event.position()):
            ratio = (event.position().x() - area.left()) / max(1, area.width())
            self.seek.emit(round(self.first + ratio * (self.last - self.first)))

    def paintEvent(self, _event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        area = self._area()
        painter.setPen(QtGui.QColor("#535760"))
        painter.drawRect(area)
        if not self.keys:
            painter.setPen(QtGui.QColor("#a5a8b1"))
            painter.drawText(area, QtCore.Qt.AlignCenter, "Add a keyframe to see its curve")
            return
        low = min(key.value for key in self.keys)
        high = max(key.value for key in self.keys)
        padding = max(0.01, (high - low) * 0.1, abs(low) * 0.005)
        low, high = low - padding, high + padding

        def point(frame, value):
            return QtCore.QPointF(
                area.left() + area.width() * (frame - self.first) / max(1, self.last - self.first),
                area.bottom() - area.height() * (value - low) / (high - low),
            )

        frames = [self.first + i / 240 * (self.last - self.first) for i in range(241)]
        frames += [key.frame for key in self.keys if self.first <= key.frame <= self.last]
        for key in self.keys[1:]:
            if self.first < key.frame <= self.last:
                frames.append(key.frame - 1e-5)
        painter.save()
        painter.setClipRect(area)
        painter.setPen(QtGui.QPen(QtGui.QColor("#8157a8"), 1.0))
        current = point(self.current, low).x()
        painter.drawLine(QtCore.QLineF(current, area.top(), current, area.bottom()))
        painter.setPen(QtGui.QPen(QtGui.QColor("#bf9dec"), 2))
        painter.drawPolyline(QtGui.QPolygonF([point(frame, sample_keys(self.keys, frame)) for frame in sorted(frames)]))
        painter.setBrush(QtGui.QColor("#e9ccff"))
        for key in self.keys:
            painter.drawEllipse(point(key.frame, key.value), 3.5, 3.5)
        painter.restore()
        painter.setPen(QtGui.QColor("#a5a8b1"))
        painter.drawText(QtCore.QPointF(area.left(), area.bottom() + 16), str(self.first))
        painter.drawText(QtCore.QPointF(area.right() - 22, area.bottom() + 16), str(self.last))
        painter.drawText(QtCore.QPointF(2, area.top() + 9), f"{high:.3g}")
        painter.drawText(QtCore.QPointF(2, area.bottom()), f"{low:.3g}")


class DopesheetModel(QtCore.QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.first, self.last = 1, 480
        self.tracks = []

    def set_tracks(self, first, last, node):
        self.beginResetModel()
        self.first, self.last = first, last
        self.tracks = [] if node is None else [
            (name, node.parameter_spec(name).label, {key.frame: key for key in keys})
            for name, keys in node.keyframes.items()
        ]
        self.endResetModel()

    def rowCount(self, parent=QtCore.QModelIndex()):
        return 0 if parent.isValid() else len(self.tracks)

    def columnCount(self, parent=QtCore.QModelIndex()):
        return 0 if parent.isValid() else self.last - self.first + 1

    def headerData(self, section, orientation, role=QtCore.Qt.DisplayRole):
        if role == QtCore.Qt.DisplayRole:
            return str(self.first + section) if orientation == QtCore.Qt.Horizontal else self.tracks[section][1]
        return None

    def data(self, index, role=QtCore.Qt.DisplayRole):
        if not index.isValid():
            return None
        key = self.tracks[index.row()][2].get(self.first + index.column())
        if role == QtCore.Qt.DisplayRole and key:
            return "◆"
        if role == QtCore.Qt.ForegroundRole and key:
            return QtGui.QColor("#cf9ff9")
        if role == QtCore.Qt.TextAlignmentRole:
            return int(QtCore.Qt.AlignCenter)
        return None


class AnimationEditor(QtWidgets.QDialog):
    keys_changed = QtCore.Signal(str, str)
    seek = QtCore.Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Animation Editor")
        self.resize(680, 390)
        self._node = None
        self._selected_frame = None
        layout = QtWidgets.QVBoxLayout(self)
        self.channel = QtWidgets.QComboBox(self)
        self.channel.setAccessibleName("Animated parameter")
        self.channel.currentIndexChanged.connect(self._change_channel)
        layout.addWidget(self.channel)

        self.curve = CurveView(self)
        self.curve.seek.connect(self.seek)
        self.keys = QtWidgets.QTableWidget(0, 3, self)
        self.keys.setHorizontalHeaderLabels(("Frame", "Value", "Interpolation"))
        self.keys.horizontalHeader().setStretchLastSection(True)
        self.keys.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.keys.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.keys.cellClicked.connect(self._select_key)
        self.keys.cellDoubleClicked.connect(lambda row, _col: self.seek.emit(int(self.keys.item(row, 0).text())))
        self.dopesheet = QtWidgets.QTableView(self)
        self.dopesheet.setModel(DopesheetModel(self.dopesheet))
        self.dopesheet.horizontalHeader().setDefaultSectionSize(40)
        self.dopesheet.clicked.connect(self._select_dopesheet_cell)
        tabs = QtWidgets.QTabWidget(self)
        tabs.addTab(self.curve, "Curve")
        tabs.addTab(self.dopesheet, "Dopesheet")
        tabs.addTab(self.keys, "Key Table")
        layout.addWidget(tabs, 1)

        toolbar = QtWidgets.QHBoxLayout()
        self.frame = QtWidgets.QSpinBox(self)
        self.frame.setRange(1, 10000)
        self.value = QtWidgets.QDoubleSpinBox(self)
        self.value.setRange(-1e9, 1e9)
        self.value.setDecimals(5)
        self.interpolation = QtWidgets.QComboBox(self)
        self.interpolation.addItems(INTERPOLATIONS)
        for label, field in (("Frame", self.frame), ("Value", self.value), ("Interpolation", self.interpolation)):
            toolbar.addWidget(QtWidgets.QLabel(label, self))
            toolbar.addWidget(field)
        self.save_key = QtWidgets.QPushButton("Set Key", self)
        self.delete_key = QtWidgets.QPushButton("Delete Key", self)
        self.save_key.clicked.connect(self._save)
        self.delete_key.clicked.connect(self._delete)
        toolbar.addWidget(self.save_key)
        toolbar.addWidget(self.delete_key)
        layout.addLayout(toolbar)
        self.set_node(None)

    def set_node(self, node):
        previous = self.channel.currentData() if self._node is node else None
        self._node = node
        with QtCore.QSignalBlocker(self.channel):
            self.channel.clear()
            if node is not None:
                for spec in node.animatable_parameters:
                    self.channel.addItem(f"{node.name()} · {spec.label}", spec.name)
            if previous is not None:
                self.channel.setCurrentIndex(max(0, self.channel.findData(previous)))
        self._change_channel()

    def set_time(self, first, last, current):
        if (first, last) != (self.curve.first, self.curve.last):
            self.dopesheet.model().set_tracks(first, last, self._node)
        self.curve.first, self.curve.last, self.curve.current = first, last, current
        self.curve.update()
        if self._selected_frame is None:
            self._load_current_value()

    def _load_current_value(self):
        self.frame.setValue(self.curve.current)
        if self._node is not None and (name := self.channel.currentData()) is not None:
            self.value.setValue(self._node.animated_values(self.curve.current).get(name, self._node.get_param(name)))

    def _change_channel(self):
        self._selected_frame = None
        self._load_current_value()
        self._refresh()

    def update_keys(self):
        self._refresh()
        if self._selected_frame is None:
            self._load_current_value()

    def _refresh(self):
        name = self.channel.currentData()
        active = self._node is not None and name is not None
        keys = self._node.keyframes.get(name, ()) if active else ()
        self.save_key.setEnabled(active)
        self.delete_key.setEnabled(bool(keys))
        self.keys.setRowCount(len(keys))
        for row, key in enumerate(keys):
            for column, text in enumerate((str(key.frame), f"{key.value:g}", key.interpolation)):
                self.keys.setItem(row, column, QtWidgets.QTableWidgetItem(text))
        self.curve.keys = keys
        self.curve.update()
        self.dopesheet.model().set_tracks(self.curve.first, self.curve.last, self._node)

    def _select_dopesheet_cell(self, index):
        model = self.dopesheet.model()
        frame = model.first + index.column()
        name = model.tracks[index.row()][0]
        self.channel.setCurrentIndex(self.channel.findData(name))
        self.seek.emit(frame)
        row = next((row for row, key in enumerate(self.curve.keys) if key.frame == frame), None)
        if row is not None:
            self._select_key(row, 0)

    def _select_key(self, row, _column):
        key = self.curve.keys[row]
        self._selected_frame = key.frame
        self.frame.setValue(key.frame)
        self.value.setValue(key.value)
        self.interpolation.setCurrentText(key.interpolation)

    def _save(self):
        name = self.channel.currentData()
        key = Keyframe(self.frame.value(), self.value.value(), self.interpolation.currentText())
        self._node.set_keyframe(name, key, self._selected_frame)
        self._selected_frame = None
        self._refresh()
        self.keys_changed.emit(self._node.id, name)

    def _delete(self):
        name = self.channel.currentData()
        self._node.delete_keyframe(name, self._selected_frame or self.frame.value())
        self._selected_frame = None
        self._refresh()
        self.keys_changed.emit(self._node.id, name)
