"""Dark schema-driven Property Inspector Panel implementing all 6 standard widget types.

Widget types:
  - enum         : QComboBox with custom dark chevron arrow
  - float3       : 3 independent numeric fields with range clamp + horizontal mouse-drag scrubbing
  - float_slider : Numeric input + horizontal QSlider with bidirectional sync + immediate flush on release
  - int          : Integer numeric input with min/max range enforcement
  - bool         : Styled dark QCheckBox
  - file_path    : Path line edit + '...' browse button opening Qt open/save file dialog
"""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from dynalink_ui.schema.loader import NodeSpec, ParamSpec


def _fmt_num(val: float) -> str:
    """Format floats cleanly like ui_reference.png ('0.5', '0', '1') without noisy trailing zeros."""
    if abs(val) < 1e-9:
        return "0"
    if abs(val - round(val)) < 1e-6:
        return str(int(round(val)))
    s = f"{val:.4f}".rstrip("0").rstrip(".")
    return s if s else "0"


class ScrubFloatLineEdit(QtWidgets.QLineEdit):
    """Dark numeric line edit supporting typed input, wheel step, and horizontal mouse-drag scrubbing."""

    value_changed = QtCore.Signal(float, bool)  # (value, is_final)

    def __init__(
        self,
        value: float = 0.0,
        min_val: Optional[float] = None,
        max_val: Optional[float] = None,
        step: float = 0.01,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._value = float(value)
        self._min = min_val
        self._max = max_val
        self._step = max(1e-5, float(step))
        self._dragging = False
        self._drag_start_x = 0.0
        self._drag_start_val = 0.0
        self._press_pos: Optional[QtCore.QPointF] = None

        self.setText(_fmt_num(self._value))
        self.setAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)
        self.setToolTip("Type a value or drag horizontally to scrub")
        self.editingFinished.connect(self._commit_text)

    def value(self) -> float:
        return self._value

    def set_value(self, val: float, emit: bool = False, is_final: bool = True) -> None:
        clamped = float(val)
        if self._min is not None:
            clamped = max(self._min, clamped)
        if self._max is not None:
            clamped = min(self._max, clamped)
        self._value = clamped
        self.blockSignals(True)
        self.setText(_fmt_num(clamped))
        self.blockSignals(False)
        if emit:
            self.value_changed.emit(clamped, is_final)

    def _commit_text(self) -> None:
        try:
            parsed = float(self.text().strip())
        except ValueError:
            self.setText(_fmt_num(self._value))
            return
        self.set_value(parsed, emit=True, is_final=True)

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == QtCore.Qt.LeftButton:
            self._press_pos = event.position()
            self._drag_start_x = event.globalPosition().x()
            self._drag_start_val = self._value
            self._dragging = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        if (event.buttons() & QtCore.Qt.LeftButton) and self._press_pos is not None:
            dx_total = event.globalPosition().x() - self._drag_start_x
            if not self._dragging and abs(dx_total) >= 5.0:
                self._dragging = True
                self.setCursor(QtCore.Qt.SizeHorCursor)
            if self._dragging:
                sens = self._step * (0.2 if (event.modifiers() & QtCore.Qt.ShiftModifier) else 1.0)
                new_val = self._drag_start_val + dx_total * sens
                self.set_value(new_val, emit=True, is_final=False)
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:
        was_dragging = self._dragging
        self._dragging = False
        self._press_pos = None
        self.unsetCursor()
        if was_dragging:
            self.value_changed.emit(self._value, True)
            event.accept()
            return
        super().mouseReleaseEvent(event)


class ChevronComboBox(QtWidgets.QComboBox):
    """Dark flat QComboBox painting a crisp subtle downward chevron matching ui_reference.png."""

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        super().paintEvent(event)
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        pen = QtGui.QPen(QtGui.QColor("#9BA09A"), 1.25)
        pen.setCapStyle(QtCore.Qt.RoundCap)
        pen.setJoinStyle(QtCore.Qt.RoundJoin)
        painter.setPen(pen)
        cx = self.width() - 13.0
        cy = self.height() / 2.0
        path = QtGui.QPainterPath()
        path.moveTo(cx - 3.6, cy - 1.8)
        path.lineTo(cx, cy + 2.0)
        path.lineTo(cx + 3.6, cy - 1.8)
        painter.drawPath(path)
        painter.end()


class Float3Widget(QtWidgets.QWidget):
    """3-column float vector input with independent edit + mouse-drag micro-scrub."""

    value_changed = QtCore.Signal(tuple, bool)  # ((x, y, z), is_final)

    def __init__(self, spec: ParamSpec, value: Any, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        vals = list(value) if isinstance(value, (list, tuple)) and len(value) == 3 else [0.0, 0.0, 0.0]
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        self.editors: List[ScrubFloatLineEdit] = []
        for idx in range(3):
            ed = ScrubFloatLineEdit(
                value=float(vals[idx]),
                min_val=spec.min_val,
                max_val=spec.max_val,
                step=spec.step or 0.01,
                parent=self,
            )
            ed.value_changed.connect(self._on_comp_changed)
            layout.addWidget(ed, 1)
            self.editors.append(ed)

    def _on_comp_changed(self, _val: float, is_final: bool) -> None:
        self.value_changed.emit(self.value(), is_final)

    def value(self) -> Tuple[float, float, float]:
        return (self.editors[0].value(), self.editors[1].value(), self.editors[2].value())

    def set_value(self, vals: Any) -> None:
        if isinstance(vals, (list, tuple)) and len(vals) == 3:
            for ed, v in zip(self.editors, vals):
                ed.set_value(float(v), emit=False)


class FloatSliderWidget(QtWidgets.QWidget):
    """Bidirectionally synced numeric box + horizontal slider matching Uniform Scale in ui_reference.png."""

    value_changed = QtCore.Signal(float, bool)  # (value, is_final)

    def __init__(self, spec: ParamSpec, value: float, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._min = float(spec.min_val) if spec.min_val is not None else 0.0
        self._max = float(spec.max_val) if spec.max_val is not None else 10.0
        self._step = float(spec.step) if spec.step is not None else 0.01
        self._ticks = max(10, int(round((self._max - self._min) / max(self._step, 1e-6))))
        self._ticks = min(self._ticks, 10000)

        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.edit = ScrubFloatLineEdit(
            value=float(value),
            min_val=self._min,
            max_val=self._max,
            step=self._step,
            parent=self,
        )
        self.edit.setFixedWidth(74)

        self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal, self)
        self.slider.setRange(0, self._ticks)
        self.slider.setSingleStep(1)

        layout.addWidget(self.edit, 0)
        layout.addWidget(self.slider, 1)

        self.set_value(float(value))

        self.edit.value_changed.connect(self._on_edit_changed)
        self.slider.valueChanged.connect(self._on_slider_moved)
        self.slider.sliderReleased.connect(self._on_slider_released)

    def _float_to_tick(self, fv: float) -> int:
        if self._max <= self._min:
            return 0
        ratio = max(0.0, min(1.0, (fv - self._min) / (self._max - self._min)))
        return int(round(ratio * self._ticks))

    def _tick_to_float(self, tick: int) -> float:
        if tick == 0:
            return self._min
        if tick == self._ticks:
            return self._max
        ratio = tick / float(self._ticks)
        raw = self._min + ratio * (self._max - self._min)
        if self._step > 0:
            raw = self._min + round((raw - self._min) / self._step) * self._step
        return max(self._min, min(self._max, round(raw, 6)))

    def value(self) -> float:
        return self.edit.value()

    def set_value(self, fv: float) -> None:
        self.edit.set_value(fv, emit=False)
        self.slider.blockSignals(True)
        self.slider.setValue(self._float_to_tick(self.edit.value()))
        self.slider.blockSignals(False)

    def _on_edit_changed(self, fv: float, is_final: bool) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(self._float_to_tick(fv))
        self.slider.blockSignals(False)
        self.value_changed.emit(fv, is_final)

    def _on_slider_moved(self, tick: int) -> None:
        fv = self._tick_to_float(tick)
        self.edit.set_value(fv, emit=False)
        self.value_changed.emit(fv, not self.slider.isSliderDown())

    def _on_slider_released(self) -> None:
        self.value_changed.emit(self.edit.value(), True)


class IntLineEditWidget(QtWidgets.QLineEdit):
    """Clean dark integer input box with min/max clamping matching Rows/Columns in ui_reference.png."""

    value_changed = QtCore.Signal(int, bool)

    def __init__(self, spec: ParamSpec, value: int, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._min = int(spec.min_val) if spec.min_val is not None else -1_000_000
        self._max = int(spec.max_val) if spec.max_val is not None else 1_000_000
        self._value = max(self._min, min(self._max, int(value)))
        self.setValidator(QtGui.QIntValidator(self._min, self._max, self))
        self.setText(str(self._value))
        self.editingFinished.connect(self._commit)

    def value(self) -> int:
        return self._value

    def set_value(self, iv: int, emit: bool = False) -> None:
        clamped = max(self._min, min(self._max, int(iv)))
        self._value = clamped
        self.blockSignals(True)
        self.setText(str(clamped))
        self.blockSignals(False)
        if emit:
            self.value_changed.emit(clamped, True)

    def _commit(self) -> None:
        try:
            iv = int(self.text().strip())
        except ValueError:
            self.setText(str(self._value))
            return
        self.set_value(iv, emit=True)


class FilePathWidget(QtWidgets.QWidget):
    """File path edit + browse button supporting open/save modes from schema."""

    value_changed = QtCore.Signal(str, bool)

    def __init__(self, spec: ParamSpec, value: str, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._dialog_mode = spec.dialog_mode
        self._file_filter = spec.file_filter

        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)

        self.edit = QtWidgets.QLineEdit(str(value or ""), self)
        self.btn = QtWidgets.QPushButton("...", self)
        self.btn.setFixedWidth(28)
        self.btn.setToolTip("Browse file path")

        layout.addWidget(self.edit, 1)
        layout.addWidget(self.btn, 0)

        self.edit.editingFinished.connect(lambda: self.value_changed.emit(self.edit.text(), True))
        self.btn.clicked.connect(self._browse)

    def value(self) -> str:
        return self.edit.text()

    def set_value(self, path: str) -> None:
        self.edit.blockSignals(True)
        self.edit.setText(str(path or ""))
        self.edit.blockSignals(False)

    def _browse(self) -> None:
        if self._dialog_mode == "save":
            chosen, _ = QtWidgets.QFileDialog.getSaveFileName(
                self, "Select Output File", self.edit.text(), self._file_filter
            )
        else:
            chosen, _ = QtWidgets.QFileDialog.getOpenFileName(
                self, "Select Input File", self.edit.text(), self._file_filter
            )
        if chosen:
            self.set_value(chosen)
            self.value_changed.emit(chosen, True)


def parameter_lock(parent, label):
    button = QtWidgets.QToolButton(parent)
    button.setObjectName("ParameterLock")
    button.setCheckable(True)
    button.setToolTip(f"Lock {label}")
    button.setAccessibleName(f"Lock {label}")
    for locked in (False, True):
        pixmap = QtGui.QPixmap(16, 16)
        pixmap.fill(QtCore.Qt.transparent)
        painter = QtGui.QPainter(pixmap)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        color = QtGui.QColor("#373d46")
        painter.setPen(QtGui.QPen(color, 1.4))
        painter.drawArc(QtCore.QRectF(5, 2, 6, 8), 0, 180 * 16)
        painter.setBrush(color if locked else QtCore.Qt.NoBrush)
        painter.drawRoundedRect(QtCore.QRectF(3.5, 7, 9, 7), 1.2, 1.2)
        painter.end()
        if not locked:
            icon = QtGui.QIcon()
        icon.addPixmap(pixmap, QtGui.QIcon.Normal, QtGui.QIcon.On if locked else QtGui.QIcon.Off)
    button.setIcon(icon)
    return button


class AddSliderDialog(QtWidgets.QDialog):
    def __init__(self, groups: Tuple[str, ...], parent: QtWidgets.QWidget,
                 targets: Tuple[ParamSpec, ...] = ()) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Float Slider")
        form = QtWidgets.QFormLayout(self)
        self.name = QtWidgets.QLineEdit(self)
        self.name.setPlaceholderText("custom_strength")
        self.label = QtWidgets.QLineEdit(self)
        self.label.setPlaceholderText("Custom Strength")
        self.group = QtWidgets.QComboBox(self)
        self.group.addItem("Ungrouped", "")
        for group in groups:
            self.group.addItem(group, group)
        self.group.setCurrentIndex(self.group.count() - 1)
        form.addRow("Parameter name", self.name)
        form.addRow("Display label", self.label)
        form.addRow("Group", self.group)
        self.target = QtWidgets.QComboBox(self)
        self.target.addItem("None", "")
        for target in targets:
            self.target.addItem(target.label, target.name)
        form.addRow("Controls", self.target)
        self.low = self._number(form, "Minimum", 0.0)
        self.high = self._number(form, "Maximum", 1.0)
        self.default = self._number(form, "Default", 0.5)
        self.step = self._number(form, "Step", 0.01)
        self.step.setMinimum(0.0001)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel, parent=self
        )
        buttons.button(QtWidgets.QDialogButtonBox.Ok).setText("Add Slider")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _number(self, form: QtWidgets.QFormLayout, label: str, value: float) -> QtWidgets.QDoubleSpinBox:
        field = QtWidgets.QDoubleSpinBox(self)
        field.setDecimals(4)
        field.setRange(-1e9, 1e9)
        field.setValue(value)
        form.addRow(label, field)
        return field

    def parameter(self) -> ParamSpec:
        name = self.name.text().strip()
        return ParamSpec(
            name=name, label=self.label.text().strip() or name, widget="float_slider",
            default=self.default.value(), min_val=self.low.value(), max_val=self.high.value(),
            step=self.step.value(), group=self.group.currentData(),
        )


class AddStructuredParameterDialog(QtWidgets.QDialog):
    def __init__(self, kind, groups, parent):
        super().__init__(parent)
        self.kind = kind
        self.setWindowTitle("Add Ramp" if kind == "ramp" else "Add Repeatable Group")
        form = QtWidgets.QFormLayout(self)
        self.name = QtWidgets.QLineEdit(self)
        self.label = QtWidgets.QLineEdit(self)
        self.group = QtWidgets.QComboBox(self)
        self.group.addItem("Ungrouped", "")
        for name in groups:
            self.group.addItem(name, name)
        self.group.setCurrentIndex(self.group.count() - 1)
        self.fields = QtWidgets.QLineEdit("Value, Weight", self)
        form.addRow("Parameter name", self.name)
        form.addRow("Display label", self.label)
        form.addRow("Group or tab", self.group)
        if kind == "repeat_group":
            form.addRow("Numeric field labels", self.fields)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel, parent=self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def parameter(self):
        name = self.name.text().strip()
        if self.kind == "ramp":
            labels, default = ("Position", "Value"), "[[0,0],[1,1]]"
        else:
            labels = tuple(text.strip() for text in self.fields.text().split(",") if text.strip())
            if not labels or len(set(labels)) != len(labels):
                raise ValueError("Enter one or more unique field labels, separated by commas.")
            default = "[]"
        return ParamSpec(name, self.label.text().strip() or name, self.kind, default,
                         options=labels, group=self.group.currentData())


class StructuredParameterWidget(QtWidgets.QPushButton):
    value_changed = QtCore.Signal(str, bool)

    def __init__(self, spec, value, parent):
        super().__init__(parent)
        self.spec = spec
        self.set_value(value)
        self.clicked.connect(self._edit)

    def set_value(self, value):
        self.rows = json.loads(value)
        unit = "points" if self.spec.widget == "ramp" else "entries"
        self.setText(f"Edit… ({len(self.rows)} {unit})")

    def _edit(self):
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle(self.spec.label)
        dialog.resize(440, 290)
        layout = QtWidgets.QVBoxLayout(dialog)
        fields = self.spec.options
        is_ramp = self.spec.widget == "ramp"
        table = QtWidgets.QTableWidget(0, len(fields), dialog)
        table.setHorizontalHeaderLabels(fields)
        table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        layout.addWidget(table)

        def add_entry(row):
            index = table.rowCount()
            table.insertRow(index)
            for column, value in enumerate(row):
                box = QtWidgets.QDoubleSpinBox(table)
                box.setDecimals(5)
                box.setRange(0, 1) if is_ramp and column == 0 else box.setRange(-1e9, 1e9)
                box.setValue(value)
                table.setCellWidget(index, column, box)

        for row in self.rows:
            add_entry(row)
        tools = QtWidgets.QHBoxLayout()
        add = QtWidgets.QPushButton("Add Row", dialog)
        delete = QtWidgets.QPushButton("Remove Selected Row", dialog)
        add.clicked.connect(lambda: add_entry([0.5, 0.5] if is_ramp else [0.0] * len(fields)))
        delete.clicked.connect(lambda: table.removeRow(table.currentRow()) if table.currentRow() >= 0 else None)
        tools.addWidget(add)
        tools.addWidget(delete)
        layout.addLayout(tools)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel, parent=dialog)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        while dialog.exec() == QtWidgets.QDialog.Accepted:
            rows = [[table.cellWidget(r, c).value() for c in range(len(fields))] for r in range(table.rowCount())]
            if is_ramp and (len(rows) < 2 or len({row[0] for row in rows}) != len(rows)):
                QtWidgets.QMessageBox.warning(self, self.spec.label, "Use at least two distinct ramp positions.")
                continue
            value = json.dumps(sorted(rows) if is_ramp else rows)
            self.set_value(value)
            self.value_changed.emit(value, True)
            break
        dialog.deleteLater()


class PropertyInspectorPanel(QtWidgets.QFrame):
    """Displays schema parameters and custom controls for the selected node."""

    param_changed = QtCore.Signal(str, str, object, bool)  # (node_id, param_name, value, is_final)
    add_group_requested = QtCore.Signal(str)
    add_slider_requested = QtCore.Signal(str)
    add_tab_requested = QtCore.Signal(str)
    add_structured_requested = QtCore.Signal(str, str)
    param_action_requested = QtCore.Signal(str, str, str)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None, show_header: bool = False,
                 show_locks: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName("PropertyInspectorPanel")
        self._show_locks = show_locks
        self._locked: set[tuple[str, str]] = set()
        self._current_node_id: Optional[str] = None
        self._widgets: Dict[str, QtWidgets.QWidget] = {}
        self._preview_rows = []
        self._group_buttons = {}

        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(12, 8, 12, 10)
        outer.setSpacing(4)

        self._header_bar = QtWidgets.QWidget(self)
        hdr_layout = QtWidgets.QHBoxLayout(self._header_bar)
        hdr_layout.setContentsMargins(0, 0, 0, 4)
        self._title_lbl = QtWidgets.QLabel("No Node Selected", self._header_bar)
        self._title_lbl.setObjectName("InspectorHeaderLabel")
        self._sub_lbl = QtWidgets.QLabel("", self._header_bar)
        self._sub_lbl.setObjectName("InspectorSubLabel")
        hdr_layout.addWidget(self._title_lbl)
        hdr_layout.addStretch(1)
        hdr_layout.addWidget(self._sub_lbl)
        self.add_button = QtWidgets.QToolButton(self._header_bar)
        self.add_button.setText("Add")
        self.add_button.setAccessibleName("Add operator parameter")
        self.add_button.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.add_button.setEnabled(False)
        menu = QtWidgets.QMenu(self.add_button)
        menu.addAction("Parameter Group…", lambda: self.add_group_requested.emit(self._current_node_id))
        menu.addAction("Float Slider…", lambda: self.add_slider_requested.emit(self._current_node_id))
        menu.addAction("Parameter Tab…", lambda: self.add_tab_requested.emit(self._current_node_id))
        menu.addAction("Ramp…", lambda: self.add_structured_requested.emit(self._current_node_id, "ramp"))
        menu.addAction("Repeatable Group…", lambda: self.add_structured_requested.emit(self._current_node_id, "repeat_group"))
        self.add_button.setMenu(menu)
        hdr_layout.addWidget(self.add_button)
        self._header_bar.setVisible(show_header)
        outer.addWidget(self._header_bar)
        self.search = QtWidgets.QLineEdit(self)
        self.search.setPlaceholderText("Find a parameter…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter_rows)
        self.search.setVisible(show_header)
        outer.addWidget(self.search)
        self.tab_bar = QtWidgets.QTabBar(self)
        self.tab_bar.setExpanding(False)
        self.tab_bar.currentChanged.connect(self._filter_rows)
        self.tab_bar.hide()
        outer.addWidget(self.tab_bar)

        self._scroll = QtWidgets.QScrollArea(self)
        self._scroll.setObjectName("PropertyScrollArea")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)

        self._content = QtWidgets.QWidget()
        self._content.setObjectName("PropertyPanelContent")
        self._form = QtWidgets.QGridLayout(self._content)
        self._form.setContentsMargins(0, 0, 0, 0)
        self._form.setHorizontalSpacing(10)
        self._form.setVerticalSpacing(6)
        self._form.setColumnStretch(0, 0)
        self._form.setColumnStretch(1, 1)

        self._scroll.setWidget(self._content)
        outer.addWidget(self._scroll, 1)

    @property
    def current_node_id(self) -> Optional[str]:
        return self._current_node_id

    def get_widget(self, param_name: str) -> Optional[QtWidgets.QWidget]:
        return self._widgets.get(param_name)

    def clear_inspector(self) -> None:
        self._current_node_id = None
        self.add_button.setEnabled(False)
        self._preview_rows.clear()
        self._group_buttons.clear()
        with QtCore.QSignalBlocker(self.tab_bar):
            while self.tab_bar.count():
                self.tab_bar.removeTab(self.tab_bar.count() - 1)
        self.tab_bar.hide()
        self._widgets.clear()
        self._title_lbl.setText("No Node Selected")
        self._sub_lbl.setText("")
        while self._form.count():
            item = self._form.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        for row in range(self._form.rowCount()):
            self._form.setRowStretch(row, 0)

    def reset_locks(self) -> None:
        self._locked.clear()

    def load_node(self, node_id: str, node_name: str, spec: NodeSpec, values: Dict[str, Any],
                  *, custom_params: Tuple[ParamSpec, ...] = (), custom_groups: Tuple[str, ...] = (),
                  parameter_links: Optional[Dict[str, str]] = None, parameter_tabs: Tuple[str, ...] = ()) -> None:
        selected_tab = self.tab_bar.tabData(self.tab_bar.currentIndex()) if self._current_node_id == node_id else None
        self.clear_inspector()
        self._current_node_id = node_id
        self._title_lbl.setText(node_name)
        self.add_button.setEnabled(True)
        if parameter_tabs:
            with QtCore.QSignalBlocker(self.tab_bar):
                self.tab_bar.addTab("Parameters")
                self.tab_bar.setTabData(0, "")
                for tab in parameter_tabs:
                    index = self.tab_bar.addTab(tab)
                    self.tab_bar.setTabData(index, tab)
                    if tab == selected_tab:
                        self.tab_bar.setCurrentIndex(index)
            self.tab_bar.show()

        groups: Dict[str, List[ParamSpec]] = {}
        for param in spec.params:
            groups.setdefault(param.group, []).append(param)
        for group in custom_groups:
            groups.setdefault(group, [])
        for param in custom_params:
            groups.setdefault(param.group, []).append(param)

        if not groups:
            empty = QtWidgets.QLabel("No editable parameters for this node.", self._content)
            empty.setStyleSheet("color: #848882; padding: 8px 0px;")
            self._form.addWidget(empty, 0, 0, 1, 3)
            self._form.setRowStretch(1, 1)
            return

        row = 0
        driven = {target: source for source, target in (parameter_links or {}).items()}
        custom_names = {p.name for p in custom_params}
        for group, params in groups.items():
            if group and group not in parameter_tabs:
                toggle = QtWidgets.QToolButton(self._content)
                toggle.setObjectName("ParameterGroup")
                toggle.setText(group)
                toggle.setCheckable(True)
                toggle.setChecked(True)
                toggle.setArrowType(QtCore.Qt.DownArrow)
                toggle.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
                toggle.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
                toggle.toggled.connect(lambda expanded, button=toggle: self._toggle_group(button, expanded))
                self._group_buttons[group] = toggle
                self._form.addWidget(toggle, row, 0, 1, 3)
                row += 1
            for pr in params:
                widgets = self._add_param_row(row, node_id, pr, values.get(pr.name, pr.default),
                                              driven.get(pr.name, ""), pr.name in custom_names)
                self._preview_rows.append((group, pr, widgets))
                row += 1

        self._form.setRowStretch(row, 1)
        self._filter_rows()

    def _add_param_row(self, row, node_id, pr, value, driver, custom):
        label = QtWidgets.QLabel(pr.label, self._content)
        label.setObjectName("ParamRowLabel")
        label.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        label.setMinimumWidth(98)
        label.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        label.customContextMenuRequested.connect(
            lambda point: self._param_menu(label, point, node_id, pr.name, custom, driver)
        )
        widget = self._create_param_widget(node_id, pr, value)
        if driver:
            widget.setEnabled(False)
            widget.setToolTip(f"Controlled by {driver}")
        self._widgets[pr.name] = widget
        self._form.addWidget(label, row, 0)
        self._form.addWidget(widget, row, 1)
        if not self._show_locks:
            return (label, widget)

        lock = parameter_lock(self._content, pr.label)
        key = (node_id, pr.name)
        lock.setChecked(key in self._locked)
        widget.setDisabled(bool(driver) or lock.isChecked())
        lock.setEnabled(not driver)
        lock.toggled.connect(lambda on: self._set_locked(key, widget, on))
        self._form.addWidget(lock, row, 2)
        return (label, widget, lock)

    def _toggle_group(self, button, expanded):
        button.setArrowType(QtCore.Qt.DownArrow if expanded else QtCore.Qt.RightArrow)
        self._filter_rows()

    def _filter_rows(self, *_args):
        query = self.search.text().strip().casefold()
        active_tab = self.tab_bar.tabData(self.tab_bar.currentIndex())
        tabs = {self.tab_bar.tabData(index) for index in range(1, self.tab_bar.count())}
        visible_groups = set()
        for group, param, widgets in self._preview_rows:
            on_tab = group == active_tab if group in tabs else not active_tab
            matches = query in f"{param.name} {param.label} {group}".casefold()
            if on_tab and matches:
                visible_groups.add(group)
            toggle = self._group_buttons.get(group)
            show = on_tab and matches and (query or toggle is None or toggle.isChecked())
            for widget in widgets:
                widget.setVisible(bool(show))
        for group, button in self._group_buttons.items():
            button.setVisible(not active_tab and (not query or group in visible_groups))

    def _param_menu(self, label, point, node_id, name, custom, driver):
        menu = QtWidgets.QMenu(label)
        commands = [] if driver else [("Restore Default", "reset")]
        if custom:
            commands += [("Rename…", "rename"), ("Move Up", "up"), ("Move Down", "down")]
        for text, action in commands:
            menu.addAction(text, lambda action=action: self.param_action_requested.emit(node_id, name, action))
        if commands:
            menu.exec(label.mapToGlobal(point))

    def _set_locked(self, key, widget, locked):
        widget.setDisabled(locked)
        if locked:
            self._locked.add(key)
        else:
            self._locked.discard(key)

    def _create_param_widget(self, node_id: str, pr: ParamSpec, cur_val: Any) -> QtWidgets.QWidget:
        wtype = pr.widget
        if wtype in ("ramp", "repeat_group"):
            widget = StructuredParameterWidget(pr, cur_val, self._content)
            widget.value_changed.connect(lambda value, final: self.param_changed.emit(node_id, pr.name, value, final))
            return widget

        if wtype == "enum":
            cb = ChevronComboBox(self._content)
            for opt in pr.options:
                cb.addItem(str(opt))
            idx = cb.findText(str(cur_val))
            if idx >= 0:
                cb.setCurrentIndex(idx)
            cb.currentTextChanged.connect(
                lambda txt, nid=node_id, pname=pr.name: self.param_changed.emit(nid, pname, txt, True)
            )
            return cb

        if wtype == "float3":
            w = Float3Widget(pr, cur_val, self._content)
            w.value_changed.connect(
                lambda vec, final, nid=node_id, pname=pr.name: self.param_changed.emit(nid, pname, vec, final)
            )
            return w

        if wtype == "float_slider":
            w = FloatSliderWidget(pr, float(cur_val), self._content)
            w.value_changed.connect(
                lambda fv, final, nid=node_id, pname=pr.name: self.param_changed.emit(nid, pname, fv, final)
            )
            return w

        if wtype == "int":
            w = IntLineEditWidget(pr, int(cur_val), self._content)
            w.value_changed.connect(
                lambda iv, final, nid=node_id, pname=pr.name: self.param_changed.emit(nid, pname, iv, final)
            )
            return w

        if wtype == "bool":
            cb = QtWidgets.QCheckBox(self._content)
            cb.setChecked(bool(cur_val))
            cb.toggled.connect(
                lambda checked, nid=node_id, pname=pr.name: self.param_changed.emit(nid, pname, bool(checked), True)
            )
            return cb

        if wtype == "file_path":
            w = FilePathWidget(pr, str(cur_val or ""), self._content)
            w.value_changed.connect(
                lambda path, final, nid=node_id, pname=pr.name: self.param_changed.emit(nid, pname, path, final)
            )
            return w

        # Generic string fallback
        le = QtWidgets.QLineEdit(str(cur_val or ""), self._content)
        le.editingFinished.connect(
            lambda nid=node_id, pname=pr.name, edit=le: self.param_changed.emit(nid, pname, edit.text(), True)
        )
        return le
