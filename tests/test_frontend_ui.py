"""Frontend NodeGraphQt customization, widgets, serialization, 200-node stress & <50ms latency tests."""

from __future__ import annotations

import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtTest import QTest

from dynalink_ui.bridge import DebounceController, MockCppBackend
import dynalink_ui.app as app_main
from dynalink_ui.app import MainWindow
from dynalink_ui.schema import ParamSpec, load_schema
from dynalink_ui.serialization import deserialize_project, load_project, save_project
from dynalink_ui.ui import Dynalink, PropertyInspectorPanel
from dynalink_ui.ui.property_panel import (
    AddSliderDialog,
    ChevronComboBox,
    FilePathWidget,
    Float3Widget,
    FloatSliderWidget,
    IntLineEditWidget,
)

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = ROOT / "schemas" / "nodes_schema.json"
REF_SCENE_PATH = ROOT / "examples" / "reference_scene.json"


@pytest.fixture(scope="module")
def qapp():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app


@pytest.fixture(scope="module")
def schema():
    return load_schema(SCHEMA_PATH)


def test_split_view_places_preview_left_of_node_graph(qapp):
    win = MainWindow(backend_mode="mock_cpp")
    try:
        win.show()
        win._act_split_view.setChecked(True)
        qapp.processEvents()
        preview = win.preview_widget
        viewer = win.graph.viewer()
        assert preview.isVisible()
        assert preview.width() > 220
        assert preview.mapToGlobal(QtCore.QPoint(preview.width(), 0)).x() < viewer.mapToGlobal(QtCore.QPoint()).x()
        win._act_split_view.setChecked(False)
        qapp.processEvents()
        assert preview.parentWidget() is win.canvas_container
    finally:
        win.eval_runner.shutdown()
        win.close()


def test_node_ratios_flags_mutex_and_topology_validation(qapp, schema):
    backend = MockCppBackend(schema=schema)
    graph = Dynalink(schema=schema, backend=backend)

    # 1) Node shapes: 32px circles, 14px-high DynaLink capsule
    sphere = graph.create_schema_node("geo.sphere", name="Sphere", pos=(0, 0), node_id="sphere")
    geo_op = graph.create_schema_node("geo.op", name="Geo op A", pos=(0, 100), node_id="geo_op")
    dyn_in = graph.create_schema_node("dyn.input", name="Dynamic input A", pos=(200, 0), node_id="dyn_in")
    dyn_in_b = graph.create_schema_node("dyn.input", name="Dynamic input B", pos=(300, 0), node_id="dyn_in_b")
    substep = graph.create_schema_node("dyn.substep", name="DynaLink & substep", pos=(100, 220), node_id="substep")

    assert sphere.view.shape().boundingRect().width() == pytest.approx(31.0)
    assert sphere.view.shape().boundingRect().height() == pytest.approx(31.0)
    assert not sphere.view.is_capsule and substep.view.is_capsule
    assert sphere.icon == "circle" and geo_op.icon == "stack3"

    # NodeGraphQt supplies a pointer color while updating the dragged wire.
    live_pipe = graph.viewer()._LIVE_PIPE
    cursor = QtCore.QPointF(50, 80)
    live_pipe.draw_path(sphere.outputs()["out"].view, cursor_pos=cursor, color=(127, 119, 221))
    assert live_pipe.path().currentPosition() == cursor

    # Empty capsule: one dot per input port (geo_streams, state_streams) -> 14 + 20 + 14 px
    assert substep.view.shape().boundingRect().height() == pytest.approx(13.0)
    assert substep.view.shape().boundingRect().width() == pytest.approx(47.0)

    # 2) Port data-type validation: geometry -> state MUST be rejected!
    rejections = []
    graph.connection_rejected.connect(lambda r: rejections.append(r))
    ok_bad, reason_bad = graph.connect_nodes(sphere, "out", dyn_in, "in")
    assert not ok_bad
    assert "mismatch" in reason_bad.lower()
    assert len(rejections) == 1

    # Valid connections succeed (including multi-input pill ports on SUBSTEP)
    assert graph.connect_nodes(sphere, "out", geo_op, "in")[0]
    assert graph.connect_nodes(geo_op, "out", substep, "geo_streams")[0]
    assert graph.connect_nodes(dyn_in, "out", substep, "state_streams")[0]
    assert graph.connect_nodes(dyn_in_b, "out", substep, "state_streams")[0]

    # Capsule grows one dot per wire: 3 wires -> 14 + 20 + 20 + 14 px
    assert substep.view.shape().boundingRect().width() == pytest.approx(67.0)
    geo_pipe = substep.inputs()["geo_streams"].view.connected_pipes[0]
    state_pipes = substep.inputs()["state_streams"].view.connected_pipes
    assert geo_pipe.is_dashed  # geometry into DynaLink is read-only
    assert not any(p.is_dashed for p in state_pipes)
    ends = sorted(p.path().pointAtPercent(1.0).x() for p in [geo_pipe, *state_pipes])
    assert ends[1] - ends[0] == pytest.approx(20.0, abs=0.5)
    assert ends[2] - ends[1] == pytest.approx(20.0, abs=0.5)

    # 3) DAG cycle prevention: substep.out (geometry) -> sphere.in (geometry) forms a cycle -> REJECTED!
    ok_cyc, reason_cyc = graph.connect_nodes(substep, "out", sphere, "in")
    assert not ok_cyc
    assert "cycle" in reason_cyc.lower()

    # 4) Bypass flag independent per node
    graph.set_node_bypass("geo_op", True)
    assert geo_op.is_bypassed and geo_op.view.bypass_active
    assert not sphere.is_bypassed
    assert backend.nodes["geo_op"]["bypassed"] is True

    # 5) Display flag globally mutually exclusive
    graph.set_display_node("sphere")
    assert sphere.is_display and not substep.is_display
    assert backend.display_node_id == "sphere"

    graph.set_display_node("substep")
    assert substep.is_display and not sphere.is_display
    assert backend.display_node_id == "substep"
    display_nodes = [n for n in graph.all_nodes() if n.is_display]
    assert len(display_nodes) == 1 and display_nodes[0].id == "substep"


def test_node_hold_bypass_and_right_click_display(qapp, schema):
    graph = Dynalink(schema=schema, backend=MockCppBackend(schema=schema))
    node = graph.create_schema_node("dyn.time_step", pos=(90, 90), node_id="flock")
    graph.widget.resize(640, 480)
    graph.widget.show()
    viewer = graph.viewer()
    viewer._scene_range = QtCore.QRectF(0, 0, 640, 480)
    viewer._update_scene()
    qapp.processEvents()
    position = viewer.mapFromScene(node.view.mapToScene(node.view.shape().boundingRect().center()))
    assert viewer.itemAt(position) is node.view
    normal_fill, normal_edge, normal_width = node.view._colors()
    assert viewer._bypass_hold.interval() == 2000
    viewer._bypass_hold.setInterval(30)
    QTest.mouseClick(viewer.viewport(), QtCore.Qt.LeftButton, pos=position)
    QTest.qWait(60)
    assert not node.is_bypassed
    selected_fill, selected_edge, selected_width = node.view._colors()
    assert selected_fill == normal_fill
    assert selected_width > normal_width
    assert selected_edge.lightness() > normal_edge.lightness()
    QTest.mousePress(viewer.viewport(), QtCore.Qt.LeftButton, pos=position)
    QTest.mouseMove(viewer.viewport(), position + QtCore.QPoint(35, 0))
    QTest.qWait(60)
    QTest.mouseRelease(viewer.viewport(), QtCore.Qt.LeftButton, pos=position + QtCore.QPoint(35, 0))
    assert not node.is_bypassed
    position = viewer.mapFromScene(node.view.mapToScene(node.view.shape().boundingRect().center()))
    QTest.mousePress(viewer.viewport(), QtCore.Qt.LeftButton, pos=position)
    QTest.qWait(60)
    QTest.mouseRelease(viewer.viewport(), QtCore.Qt.LeftButton, pos=position)
    assert node.is_bypassed
    assert node.view._text_item.opacity() == 1.0
    assert node.view._subtitle_item.opacity() == 1.0
    event = QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Mouse, position, viewer.viewport().mapToGlobal(position))
    qapp.sendEvent(viewer.viewport(), event)
    assert node.is_display
    graph.set_node_bypass(node.id, False)

    def render_node():
        image = QtGui.QImage(32, 32, QtGui.QImage.Format_ARGB32)
        image.fill(QtCore.Qt.transparent)
        painter = QtGui.QPainter(image)
        node.view.paint(painter, None, None)
        painter.end()
        return image

    node.set_selected(False)
    assert node.view._colors() == (normal_fill, normal_edge, normal_width)
    display_fill = node.view._display_fill(node.view.shape().boundingRect(), normal_fill)
    assert display_fill.stops()[-1] == (1.0, selected_edge)
    displayed = render_node()
    node.set_selected(True)
    assert node.view._colors() == (normal_fill, selected_edge, selected_width)
    node.set_selected(False)
    graph.set_display_node(None)
    undisplayed = render_node()
    left_lift = displayed.pixelColor(9, 7).lightness() - undisplayed.pixelColor(9, 7).lightness()
    middle_lift = displayed.pixelColor(19, 4).lightness() - undisplayed.pixelColor(19, 4).lightness()
    right_lift = displayed.pixelColor(24, 5).lightness() - undisplayed.pixelColor(24, 5).lightness()
    assert 0 < left_lift < middle_lift < right_lift
    assert displayed.pixelColor(0, 0).alpha() == 0
    graph.widget.close()


def test_all_6_property_widgets_and_debounce(qapp, schema):
    panel = PropertyInspectorPanel()
    debouncer = DebounceController(delay_ms=60)
    flushed = []
    debouncer.flushed.connect(lambda nid, pname, val: flushed.append((nid, pname, val)))
    panel.param_changed.connect(
        lambda nid, pname, val, final: debouncer.schedule(nid, pname, val, immediate=final)
    )

    # Sphere covers: enum, float3, float_slider, int
    sphere_spec = schema.get_node("geo.sphere")
    panel.load_node("sphere", "Sphere", sphere_spec, sphere_spec.default_params())
    assert isinstance(panel.get_widget("primitive_type"), ChevronComboBox)
    assert isinstance(panel.get_widget("radius"), Float3Widget)
    assert isinstance(panel.get_widget("uniform_scale"), FloatSliderWidget)
    assert isinstance(panel.get_widget("rows"), IntLineEditWidget)

    # Bidirectional sync on FloatSliderWidget + debounced high-frequency drag coalescing!
    slider_w: FloatSliderWidget = panel.get_widget("uniform_scale")
    for step_tick in (100, 150, 200, 250, 300):
        slider_w.slider.setSliderDown(True)
        slider_w.slider.setValue(step_tick)
    # Not flushed immediately while dragging
    assert len(flushed) == 0
    # Release (setSliderDown(False) emits sliderReleased automatically in Qt) flushes once
    slider_w.slider.setSliderDown(False)
    assert len(flushed) == 1
    assert flushed[0][1] == "uniform_scale"
    assert flushed[0][2] == pytest.approx(slider_w.value())

    # geo.op covers bool
    op_spec = schema.get_node("geo.op")
    panel.load_node("op", "GEO_OP", op_spec, op_spec.default_params())
    chk = panel.get_widget("enabled")
    assert isinstance(chk, QtWidgets.QCheckBox)
    chk.setChecked(False)
    assert flushed[-1] == ("op", "enabled", False)

    # geo.export covers file_path
    exp_spec = schema.get_node("geo.export")
    panel.load_node("exp", "EXPORT_GEOMETRY", exp_spec, exp_spec.default_params())
    fp = panel.get_widget("output_path")
    assert isinstance(fp, FilePathWidget)
    fp.set_value("./out/custom.obj")
    assert fp.value() == "./out/custom.obj"


def test_reference_scene_lossless_json_roundtrip(qapp, schema, tmp_path):
    backend = MockCppBackend(schema=schema)
    graph = Dynalink(schema=schema, backend=backend)
    load_project(graph, REF_SCENE_PATH)

    assert len(graph.all_nodes()) == 18
    assert graph.display_node_id == "export_geometry"
    assert graph.get_node_by_id("time_step_b").icon == "pulse"  # per-node icon override
    zone = graph.viewer().scene().category_zones["DYNAMICS"]
    for nid in ("dynamic_input_c", "time_step_a", "substep"):
        node_rect = graph.get_node_by_id(nid).view.sceneBoundingRect()
        assert zone.path().boundingRect().contains(node_rect)
    assert not zone.path().boundingRect().intersects(graph.get_node_by_id("sphere").view.sceneBoundingRect())
    assert graph.get_node_by_id("geo_op_b").is_bypassed is True
    assert graph.get_node_by_id("export_geometry").is_display is True
    assert graph.get_node_by_id("sphere").selected() is True

    # Mutate a parameter & camera zoom, save to tmp JSON, reload into fresh graph
    graph.set_node_param("sphere", "rows", 32)
    graph.set_node_param("sphere", "radius", (1.2, 0.8, 0.6))
    graph.viewer().set_zoom(-0.2)
    saved_path = tmp_path / "roundtrip.json"
    save_project(graph, saved_path)

    backend2 = MockCppBackend(schema=schema)
    graph2 = Dynalink(schema=schema, backend=backend2)
    load_project(graph2, saved_path)

    assert len(graph2.all_nodes()) == 18
    assert graph2.display_node_id == "export_geometry"
    assert graph2.get_node_by_id("time_step_b").icon == "pulse"
    assert graph2.get_node_by_id("geo_op_b").is_bypassed is True
    assert graph2.get_node_by_id("sphere").get_param("rows") == 32
    assert graph2.get_node_by_id("sphere").get_param("radius") == (1.2, 0.8, 0.6)
    assert abs(graph2.viewer().get_zoom() - graph.viewer().get_zoom()) < 0.05

    # Verify all 17 connections restored
    edge_count = sum(len(p.connected_ports()) for n in graph2.all_nodes() for p in n.outputs().values())
    assert edge_count == 17


def test_performance_200_nodes_300_edges_and_param_latency_under_50ms(qapp, schema):
    backend = MockCppBackend(schema=schema)
    graph = Dynalink(schema=schema, backend=backend)

    # Create 200 nodes + 300 DAG edges (20 columns x 10 rows = 200 nodes)
    t0 = time.perf_counter()
    nodes = []
    for i in range(200):
        col, row = divmod(i, 10)
        ntype = "geo.sphere" if row == 0 else "geo.op"
        n = graph.create_schema_node(ntype, name=f"N_{i}", pos=(col * 140.0, row * 80.0), node_id=f"n_{i}")
        nodes.append(n)

    edge_added = 0
    # 180 vertical chain edges (col * 10 + r -> col * 10 + r + 1)
    for col in range(20):
        for r in range(9):
            ok, _ = graph.connect_nodes(nodes[col * 10 + r], "out", nodes[col * 10 + r + 1], "in")
            if ok:
                edge_added += 1
    # Add 120 multi-input fan-in edges using SUBSTEP nodes to hit >= 300 edges
    substeps = []
    for k in range(10):
        s = graph.create_schema_node("dyn.substep", name=f"SUB_{k}", pos=(k * 260.0, 900.0), node_id=f"sub_{k}")
        substeps.append(s)
    for k, sub in enumerate(substeps):
        for j in range(12):
            src = nodes[(k * 2 + j % 2) * 10 + (j % 10)]
            ok, _ = graph.connect_nodes(src, "out", sub, "geo_streams")
            if ok:
                edge_added += 1

    build_ms = (time.perf_counter() - t0) * 1000.0
    assert len(graph.all_nodes()) == 210
    assert edge_added == 300

    # Simulate zoom & pan operations smoothly
    viewer = graph.viewer()
    t_pan = time.perf_counter()
    for step in range(10):
        viewer.set_zoom(-0.05 * step)
        viewer._set_viewer_pan(15.0, 10.0)
        qapp.processEvents()
    pan_ms = (time.perf_counter() - t_pan) * 1000.0
    assert pan_ms < 2000.0, f"200-node pan/zoom too slow: {pan_ms:.1f} ms"

    # Measure param edit -> BackendBridge.set_param internal frontend latency (< 50 ms target!)
    latencies_ms = []
    for k in range(20):
        t_p0 = time.perf_counter()
        graph.set_node_param("n_0", "rows", 10 + k, emit_backend=True)
        latencies_ms.append((time.perf_counter() - t_p0) * 1000.0)
    avg_lat = sum(latencies_ms) / len(latencies_ms)
    max_lat = max(latencies_ms)
    print(f"[perf] 210 nodes + 300 edges built in {build_ms:.1f}ms | pan/zoom={pan_ms:.1f}ms | param latency avg={avg_lat:.3f}ms max={max_lat:.3f}ms")
    assert max_lat < 50.0, f"Param-to-bridge latency exceeded 50 ms: {max_lat:.2f} ms"


def test_window_backend_switch_zero_ui_changes(qapp, monkeypatch):
    monkeypatch.setitem(app_main.BACKEND_FACTORIES, "other",
                        lambda schema, **_options: MockCppBackend(schema=schema))
    win = MainWindow(
        schema_path=SCHEMA_PATH,
        backend_mode="mock_cpp",
        scene_path=REF_SCENE_PATH,
        debounce_ms=0,
    )
    win.eval_runner.wait(5000)
    qapp.processEvents()
    assert len(win.graph.all_nodes()) == 18
    assert win.inspector.current_node_id == "sphere"

    graph = win.graph
    backend = win.switch_backend("other")
    assert backend is win._backend
    assert win.graph is graph
    assert backend.nodes.keys() == {node.id for node in graph.all_nodes()}
    win.eval_runner.wait(5000)
    qapp.processEvents()
    assert "Verts:" in win._lbl_stats.text()
    win.close()


def test_timeline_scrubbing_transport_and_project_settings(qapp, tmp_path):
    win = MainWindow(schema_path=SCHEMA_PATH, backend_mode="mock_cpp")
    win.resize(1200, 680)
    win.show()
    qapp.processEvents()
    timeline = win.timeline
    assert not win.findChildren(QtWidgets.QToolBar)
    win.sidebar.first.setValue(10)
    win.sidebar.last.setValue(90)
    assert (timeline.ruler.minimum(), timeline.ruler.maximum()) == (10, 90)
    ruler = timeline.ruler
    QTest.mouseClick(ruler, QtCore.Qt.LeftButton, pos=QtCore.QPoint(ruler.width() // 2, 25))
    assert abs(win.frame_spin.value() - 50) <= 1
    win.sidebar.fps.setValue(30)
    assert win._play_timer.interval() == 33

    win.frame_spin.setValue(10)
    timeline.reverse.setChecked(True)
    win._on_play_tick()
    assert win.frame_spin.value() == 90
    timeline.loop.setChecked(False)
    timeline.time_inc.setChecked(True)
    timeline.play.setChecked(True)
    win._on_play_tick()
    assert not timeline.play.isChecked() and not timeline.reverse.isChecked()
    assert win.frame_spin.value() == 90

    path = tmp_path / "timeline.json"
    win._current_project_path = path
    win._on_save_project()
    timeline.time_inc.setChecked(False)
    timeline.set_bounds(1, 480)
    win.open_project_file(path)
    assert (timeline.first.value(), timeline.last.value(), win.frame_spin.value()) == (10, 90, 90)
    assert win.sidebar.fps.value() == 30 and not timeline.loop.isChecked()
    assert timeline.time_inc.isChecked()
    assert not timeline.time_inc.text()
    win.close()


def test_time_inc_records_and_replays_simulation_frames(qapp, monkeypatch):
    win = MainWindow(schema_path=SCHEMA_PATH, backend_mode="mock_cpp")
    monkeypatch.setattr(win.graph.backend, "get_preview_mesh", lambda _target: {
        "positions": np.zeros((3, 3), dtype=np.float32),
        "indices": np.array([[0, 1, 2]], dtype=np.uint32),
    })
    sphere = win.graph.create_schema_node("geo.sphere", node_id="sphere")
    solver = win.graph.create_schema_node("dyn.substep", node_id="solver")
    assert win.graph.connect_nodes(sphere, "out", solver, "geo_streams")
    win.graph.set_display_node(solver.id)
    assert win.eval_runner.wait()
    ruler = win.timeline.ruler
    clock = win.timeline.time_inc
    zone = win.graph.viewer().scene().category_zones["DYNAMICS"]
    zone_clock = zone._clock.widget()
    assert ruler._accent.name() == clock._active_color.name() == zone_clock._active_color.name() == zone.pen().color().name()
    assert zone._clock.x() == zone.path().boundingRect().left()
    assert zone._clock.y() + zone_clock.height() == zone.path().boundingRect().top() + 1
    assert zone_clock.height() == 14 and clock.width() == 28
    assert zone_clock.width() == 120 and zone_clock.font().pixelSize() == 9
    evaluated = []
    win.eval_runner.evaluation_started.connect(lambda _target, frame: evaluated.append(frame))
    try:
        assert not ruler._cache_visible and not ruler._cached_frames
        QTest.mouseClick(clock, QtCore.Qt.LeftButton)
        assert clock._pulse.isActive() and zone_clock._pulse.isActive()
        assert win.eval_runner.wait()
        for frame in (2, 5):
            win.frame_spin.setValue(frame)
            assert win.eval_runner.wait()
        assert ruler._cache_visible and ruler._cached_frames == ((1, 2), (5, 5))
        assert evaluated == [1, 2, 5]
        win.frame_spin.setValue(2)
        assert evaluated == [1, 2, 5]
        assert win._lbl_stats.text().startswith("Frame 2 |")
        QTest.qWait(230)
        assert not clock._pulse.isActive() and not zone_clock._pulse.isActive()

        win.timeline.time_inc.setChecked(False)
        assert not ruler._cache_visible
        win.timeline.time_inc.setChecked(True)
        assert evaluated == [1, 2, 5]
        assert win.graph.set_node_param(solver.id, "substeps", 2)
        assert not ruler._cached_frames

        def fail(_target, _frame):
            raise RuntimeError("Test solve failure")

        monkeypatch.setattr(win.graph.backend, "evaluate", fail)
        win.frame_spin.setValue(6)
        assert win.eval_runner.wait()
        assert not ruler._cached_frames
        assert "Test solve failure" in win._lbl_stats.text()
    finally:
        win.eval_runner.shutdown()
        win.close()


def test_add_parameter_controls_from_sidebar_and_reload(qapp, tmp_path):
    win = MainWindow(schema_path=SCHEMA_PATH, backend_mode="mock_cpp", debounce_ms=0)
    assert win.windowTitle().startswith("DynaLink Node Editor")
    win.show()
    assert not win.inspector.add_button.isEnabled()
    node = win.graph.create_schema_node("geo.sphere", node_id="edited")
    win.graph.create_schema_node("geo.sphere", node_id="untouched")
    node.set_selected(True)
    win._refresh_inspector_from_selection()
    assert win.inspector.add_button.isEnabled()
    add_group, add_slider = win.inspector.add_button.menu().actions()[:2]

    def enter_group():
        dialog = QtWidgets.QApplication.activeModalWidget()
        assert isinstance(dialog, QtWidgets.QInputDialog)
        dialog.setTextValue("My Controls")
        dialog.accept()

    def enter_slider():
        dialog = QtWidgets.QApplication.activeModalWidget()
        assert isinstance(dialog, AddSliderDialog)
        dialog.name.setText("custom_strength")
        dialog.label.setText("Strength")
        dialog.group.setCurrentIndex(dialog.group.findData("My Controls"))
        dialog.low.setValue(-0.3)
        dialog.high.setValue(2.0)
        dialog.default.setValue(0.5)
        dialog.step.setValue(0.2)
        dialog.target.setCurrentIndex(dialog.target.findData("uniform_scale"))
        dialog.accept()

    QtCore.QTimer.singleShot(0, enter_group)
    add_group.trigger()
    QtCore.QTimer.singleShot(0, enter_slider)
    add_slider.trigger()

    slider = win.inspector.get_widget("custom_strength")
    assert isinstance(slider, FloatSliderWidget)
    assert slider.value() == pytest.approx(0.5)
    slider.slider.setValue(slider.slider.maximum())
    assert win._backend.nodes[node.id]["params"]["custom_strength"] == pytest.approx(2.0)
    assert win._backend.nodes[node.id]["params"]["uniform_scale"] == pytest.approx(2.0)
    assert win.inspector.get_widget("uniform_scale").value() == pytest.approx(2.0)
    slider.slider.setValue(0)
    assert node.get_param("custom_strength") == pytest.approx(-0.3)
    qapp.processEvents()
    group = next(button for button in win.inspector.findChildren(QtWidgets.QToolButton, "ParameterGroup")
                 if button.text() == "My Controls")
    group.click()
    assert slider.isHidden()

    path = tmp_path / "custom_controls.json"
    save_project(win.graph, path)
    win.open_project_file(path)
    restored = win.graph.get_node_by_id("edited")
    assert restored.custom_groups == ("My Controls",)
    assert restored.custom_params[0].step == pytest.approx(0.2)
    assert restored.parameter_links == {"custom_strength": "uniform_scale"}
    assert win.inspector.get_widget("custom_strength").value() == pytest.approx(-0.3)
    assert win._backend.nodes["edited"]["params"]["custom_strength"] == pytest.approx(-0.3)
    assert not win.graph.get_node_by_id("untouched").custom_params
    win.close()


def test_animated_geometry_and_spreadsheet(qapp, tmp_path, monkeypatch):
    win = MainWindow(schema_path=SCHEMA_PATH, backend_mode="mock_cpp")

    def preview_mesh(target):
        scale = win.graph.backend.nodes[target]["params"]["uniform_scale"]
        return {
            "positions": np.array([[0, scale, 0], [1, 0, 0], [0, 0, 1]], dtype=np.float32),
            "indices": np.array([[0, 1, 2]], dtype=np.uint32),
        }

    monkeypatch.setattr(win.graph.backend, "get_preview_mesh", preview_mesh)
    node = win.graph.create_schema_node("geo.sphere", node_id="animated", selected=True)
    win.graph.set_node_param(node.id, "radius", (1, 1, 1))
    win._refresh_inspector_from_selection()
    animation = win.animation_editor
    animation.channel.setCurrentIndex(animation.channel.findData("uniform_scale"))
    animation.frame.setValue(1)
    animation.value.setValue(1.0)
    animation.save_key.click()
    animation.frame.setValue(11)
    animation.value.setValue(3.0)
    animation.save_key.click()
    assert node.animated_values(6)["uniform_scale"] == pytest.approx(2.0)
    assert win.timeline.ruler._keyframes == (1, 11)
    assert animation.dopesheet.model().index(0, 10).data() == "◆"

    win.frame_spin.setValue(6)
    win.graph.set_display_node(node.id)
    win.geometry_spreadsheet.show()
    assert win.eval_runner.wait()
    assert win.inspector.get_widget("uniform_scale").value() == pytest.approx(2.0)
    model = win.geometry_spreadsheet.table.model()
    assert model.rowCount() > 0
    assert model.headerData(1, QtCore.Qt.Horizontal) == "P.x"
    assert win._backend.get_preview_mesh(node.id)["positions"][:, 1].max() == pytest.approx(2.0)
    win.geometry_spreadsheet.domain.setCurrentText("Triangles")
    assert model.headerData(1, QtCore.Qt.Horizontal) == "Point 0"

    path = tmp_path / "animated.json"
    save_project(win.graph, path)
    win.open_project_file(path)
    assert win.eval_runner.wait()
    assert win.graph.get_node_by_id(node.id).animated_values(6)["uniform_scale"] == pytest.approx(2.0)
    win.close()


def test_structured_parameters_and_tabs_round_trip(qapp, schema, tmp_path):
    graph = Dynalink(schema=schema, backend=MockCppBackend(schema=schema))
    node = graph.create_schema_node("geo.op", node_id="custom")
    node.add_parameter_tab("Details")
    node.add_custom_parameter(ParamSpec("ramp", "Ramp", "ramp", "[[0,0],[1,1]]",
                                       options=("Position", "Value"), group="Details"))
    node.add_custom_parameter(ParamSpec("entries", "Entries", "repeat_group", "[]",
                                       options=("Value", "Weight"), group="Details"))
    graph.set_node_param(node.id, "ramp", "[[1,2],[0,0],[0.5,1]]")
    graph.set_node_param(node.id, "entries", "[[1,0.25],[2,0.75]]")
    node.rename_custom_parameter("entries", "Weights")
    node.move_custom_parameter("entries", -1)
    path = tmp_path / "structured.json"
    save_project(graph, path)
    node = load_project(graph, path)["custom"]
    assert node.parameter_tabs == ("Details",)
    assert [spec.label for spec in node.custom_params] == ["Weights", "Ramp"]
    assert node.get_param("ramp") == "[[0,0],[0.5,1],[1,2]]"
    assert node.get_param("entries") == "[[1,0.25],[2,0.75]]"


def test_resizable_preview_viewport(qapp):
    """Verify 3D preview viewport supports edge/corner resizing, clamping, and expand/restore toggle."""
    win = MainWindow(
        schema_path=SCHEMA_PATH,
        backend_mode="mock_cpp",
        scene_path=REF_SCENE_PATH,
        debounce_ms=0,
    )
    win.resize(1460, 720)
    win.show()
    win._act_preview.setChecked(True)
    win.canvas_container.reposition_overlays()
    qapp.processEvents()

    pv = win.preview_widget
    assert pv.isVisible()
    init_w, init_h = pv.width(), pv.height()

    # 1) Corner/edge drag resize signal updates geometry cleanly
    pv.resize_requested.emit(680, 420)
    qapp.processEvents()
    assert pv.width() == 680
    assert pv.height() == 420

    # 2) Clamped safely to minimum and canvas maximum
    pv.resize_requested.emit(50, 50)
    qapp.processEvents()
    assert pv.width() >= 220 and pv.height() >= 160

    pv.resize_requested.emit(5000, 5000)
    qapp.processEvents()
    assert pv.width() <= win.canvas_container.width() - 16
    assert pv.height() <= win.canvas_container.height() - 16

    # 3) Expand / Restore button toggle
    pv.resize_requested.emit(init_w, init_h)
    qapp.processEvents()
    pv.expand_toggled.emit()
    qapp.processEvents()
    assert pv.width() > init_w + 150
    assert pv.height() > init_h + 100
    pv.expand_toggled.emit()
    qapp.processEvents()
    assert pv.width() == init_w
    assert pv.height() == init_h

    # 4) Hit-region checks for resize edges/corner
    assert pv._hit_resize_region(QtCore.QPointF(5.0, 5.0)) == "top_left"
    assert pv._hit_resize_region(QtCore.QPointF(4.0, 80.0)) == "left"
    assert pv._hit_resize_region(QtCore.QPointF(80.0, 4.0)) == "top"
    assert pv._hit_resize_region(QtCore.QPointF(120.0, 120.0)) == ""
    win.close()


def test_image_output_contract_with_mock_backend(qapp):
    win = MainWindow(schema_path=SCHEMA_PATH, backend_mode="mock_cpp", debounce_ms=0)
    blur = win.graph.create_schema_node("comp.blur", node_id="blur")
    win.graph.set_display_node(blur.id)
    assert win.eval_runner.wait(5000)
    qapp.processEvents()
    assert win.preview_widget._image is not None and not win.preview_widget._image.isNull()
    assert "Mock image" in win._lbl_stats.text()
    win.close()
