"""Read-only inspection of the displayed node's evaluated geometry."""

from __future__ import annotations

import numpy as np
from PySide6 import QtCore, QtWidgets


class GeometryTableModel(QtCore.QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.columns = []
        self.count = 0

    def set_arrays(self, arrays):
        self.beginResetModel()
        self.columns = []
        self.count = len(arrays[0][1]) if arrays else 0
        if arrays:
            self.columns.append(("Index", None))
        for label, array in arrays:
            values = np.asarray(array)
            if values.ndim == 1:
                self.columns.append((label, values))
            elif values.ndim == 2:
                labels = {3: "xyz", 4: "xyzw"}.get(values.shape[1])
                for index, column in enumerate(values.T):
                    suffix = labels[index] if labels else str(index)
                    self.columns.append((f"{label}.{suffix}", column))
        self.endResetModel()

    def rowCount(self, parent=QtCore.QModelIndex()):
        return 0 if parent.isValid() else self.count

    def columnCount(self, parent=QtCore.QModelIndex()):
        return 0 if parent.isValid() else len(self.columns)

    def headerData(self, section, orientation, role=QtCore.Qt.DisplayRole):
        if orientation == QtCore.Qt.Horizontal and role == QtCore.Qt.DisplayRole:
            return self.columns[section][0]
        return super().headerData(section, orientation, role)

    def data(self, index, role=QtCore.Qt.DisplayRole):
        if not index.isValid():
            return None
        if role == QtCore.Qt.TextAlignmentRole:
            return int(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        if role == QtCore.Qt.DisplayRole:
            _, column = self.columns[index.column()]
            value = index.row() if column is None else column[index.row()]
            return f"{value:.6g}" if isinstance(value, (float, np.floating)) else str(value)
        return None


class GeometrySpreadsheet(QtWidgets.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Geometry Spreadsheet")
        self.resize(760, 390)
        self._mesh = {}
        self._fish = {}
        self._source = ""
        self._model = GeometryTableModel(self)
        layout = QtWidgets.QVBoxLayout(self)
        toolbar = QtWidgets.QHBoxLayout()
        self.domain = QtWidgets.QComboBox(self)
        self.domain.setAccessibleName("Geometry domain")
        self.domain.addItems(("Points", "Triangles", "Fish"))
        self.domain.currentTextChanged.connect(self._refresh)
        self.summary = QtWidgets.QLabel(self)
        toolbar.addWidget(self.domain)
        toolbar.addWidget(self.summary, 1)
        layout.addLayout(toolbar)
        self.table = QtWidgets.QTableView(self)
        self.table.setModel(self._model)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setDefaultSectionSize(84)
        layout.addWidget(self.table, 1)

    def set_geometry(self, mesh=None, fish=None, source=""):
        self._mesh = mesh or {}
        self._fish = fish or {}
        self._source = source
        if self.isVisible():
            self._refresh()

    def showEvent(self, event):
        self._refresh()
        super().showEvent(event)

    def _refresh(self):
        domain = self.domain.currentText()
        arrays = []
        if domain == "Triangles" and "indices" in self._mesh:
            triangles = self._mesh["indices"]
            arrays.extend((f"Point {index}", column) for index, column in enumerate(triangles.T))
        elif domain == "Fish":
            arrays.extend(self._fish.items())
        elif domain == "Points" and "positions" in self._mesh:
            arrays.append(("P", self._mesh["positions"]))
            arrays.extend(self._mesh.get("particles", {}).items())
            for label, name in (("N", "normals"), ("Cd", "colors")):
                values = self._mesh.get(name)
                if values is not None and len(values) == len(arrays[0][1]):
                    arrays.append((label, values))
        self._model.set_arrays(arrays)
        self.summary.setText(f"{self._source} · {self._model.count} rows" if self._source else "Set a Display node")
