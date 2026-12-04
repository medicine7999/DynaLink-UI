"""Native viewport hook in the main window, and schema zones, without a GPU."""

from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6 import QtWidgets

from dynalink_ui.app import MainWindow
from dynalink_ui.bridge import MockCppBackend
from dynalink_ui.schema import load_schema
from dynalink_ui.ui import Dynalink

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = ROOT / "schemas" / "nodes_schema.json"


@pytest.fixture(scope="module")
def qapp():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class NativeBackend(MockCppBackend):
    """Mock engine that draws image nodes into its own widget."""

    def __init__(self, schema=None):
        super().__init__(schema=schema)
        self.view = None
        self.released = 0

    def native_view(self, node_type, parent=None):
        if not node_type.startswith("comp."):
            return None
        if self.view is None:
            self.view = QtWidgets.QWidget(parent)
        return self.view

    def release_native_view(self):
        self.released += 1
        self.view = None

    def evaluate(self, target_node_id, frame=0):
        result = super().evaluate(target_node_id, frame)
        if self.view is not None and result.get("status") == "ok":
            result.pop("image", None)
            result.update(native_view=True, label="Engine view")
        return result


def test_native_view_replaces_the_painted_image(qapp, monkeypatch):
    import dynalink_ui.app as app_main

    monkeypatch.setitem(app_main.BACKEND_FACTORIES, "native", lambda schema, **_: NativeBackend(schema))
    win = MainWindow(schema_path=SCHEMA_PATH, backend_mode="native", debounce_ms=0)
    try:
        backend = win._backend
        blur = win.graph.create_schema_node("comp.blur", node_id="blur")
        win.graph.set_display_node(blur.id)
        assert win.eval_runner.wait(5000)
        qapp.processEvents()
        preview = win.preview_widget
        assert preview.native_view is backend.view is not None
        assert preview.native_view.parentWidget() is preview
        assert "Engine view | Frame" in win._lbl_stats.text()
        # Native frames have no image, so TimeInc keeps nothing.
        assert not win._frame_cache

        # Back to a geometry node: the painted preview returns.
        sphere = win.graph.create_schema_node("geo.sphere", node_id="sphere")
        win.graph.set_display_node(sphere.id)
        assert win.eval_runner.wait(5000)
        assert preview.native_view is None

        # Switching engines lets the old one destroy its view.
        win.switch_backend("mock_cpp")
        assert backend.released == 1
    finally:
        win.eval_runner.shutdown()
        win.close()


def test_schema_zone_overrides_the_category_backdrop(qapp, tmp_path):
    data = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    nodes = data["nodes"]
    geo = next(n for n in nodes if n.get("category") == "GEOMETRY")
    geo["zone"] = "DYNAMICS"
    path = tmp_path / "schema.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    schema = load_schema(path)
    assert schema.get_node(geo["type"]).zone == "DYNAMICS"

    graph = Dynalink(schema=schema, backend=MockCppBackend(schema=schema))
    node = graph.create_schema_node(geo["type"], pos=(0, 0))
    assert node.view.category == "GEOMETRY"
    assert node.view.zone == "DYNAMICS"
