"""Main window and CLI for the DynaLink node editor."""

from __future__ import annotations

import argparse
import os
import sys
import time
from collections import OrderedDict
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, Optional

from PySide6 import QtCore, QtGui, QtWidgets

from dynalink_ui.ui.timeline import ParameterSidebar, Timeline
from dynalink_ui.ui.property_panel import AddSliderDialog, AddStructuredParameterDialog
from dynalink_ui.ui.geometry_spreadsheet import GeometrySpreadsheet
from dynalink_ui.ui.animation_editor import AnimationEditor
from dynalink_ui.animation import Keyframe
from NodeGraphQt.constants import ViewerEnum

from dynalink_ui.bridge import (
    AsyncEvalRunner,
    BackendBridge,
    DebounceController,
    MockCppBackend,
)
from dynalink_ui.schema import NodeSchemaRegistry, load_schema
from dynalink_ui.serialization import load_project, save_project
from dynalink_ui.ui import (
    Dynalink,
    MeshPreviewWidget,
    PropertyInspectorPanel,
    SchemaNode,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SCHEMA_PATH = PROJECT_ROOT / "schemas" / "nodes_schema.json"
FRAME_CACHE_LIMIT = 256 * 1024 * 1024


def _snapshot_size(value: Any) -> int:
    if isinstance(value, QtGui.QImage):
        return value.sizeInBytes()
    if isinstance(value, dict):
        return sys.getsizeof(value) + sum(_snapshot_size(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return sys.getsizeof(value) + sum(_snapshot_size(item) for item in value)
    return sys.getsizeof(value)
DEFAULT_SCENE_PATH = PROJECT_ROOT / "examples" / "reference_scene.json"
THEME_QSS_PATH = Path(__file__).resolve().parent / "ui" / "theme.qss"


BACKEND_FACTORIES: Dict[str, Any] = {
    "mock_cpp": lambda schema, **_options: MockCppBackend(schema=schema),
}
"""Backend name -> factory(schema, **options). Engines register themselves here."""


def register_backend(name: str, factory) -> None:
    """Make a compute engine selectable by name (for example from the Run > Backend menu)."""
    BACKEND_FACTORIES[name] = factory


def create_backend(mode: str, schema: NodeSchemaRegistry, **options: Any) -> BackendBridge:
    key = mode.strip().lower()
    if key not in BACKEND_FACTORIES:
        raise ValueError(f"Unknown backend {mode!r}. Registered: {', '.join(BACKEND_FACTORIES)}")
    return BACKEND_FACTORIES[key](schema, **options)


class CanvasContainer(QtWidgets.QWidget):
    """Hosts the NodeGraphQt viewer and its resizable 3D preview."""

    def __init__(
        self,
        graph_widget: QtWidgets.QWidget,
        preview: MeshPreviewWidget,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._preview = preview
        self._parameter_overlay: Optional[QtWidgets.QWidget] = None
        self._preview_custom_size: Optional[tuple[int, int]] = None
        self._preview_pre_expand_size: Optional[tuple[int, int]] = None
        self._preview_expanded: bool = False
        self._split_view = False

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._split = QtWidgets.QSplitter(QtCore.Qt.Horizontal, self)
        self._split.setChildrenCollapsible(False)
        self._split.addWidget(graph_widget)
        layout.addWidget(self._split)

        self._preview.setParent(self)
        self._preview.setVisible(False)
        self._preview.raise_()

        self._preview.resize_requested.connect(self.set_preview_size)
        self._preview.expand_toggled.connect(self.toggle_preview_expanded)

    def set_split_view(self, enabled: bool) -> None:
        if self._split_view == enabled:
            return
        visible = not self._preview.isHidden()
        self._split_view = enabled
        self._preview.set_docked(enabled)
        if enabled:
            self._split.insertWidget(0, self._preview)
            self._split.setSizes([self.width() * 46 // 100, self.width() * 54 // 100])
        else:
            self._preview.setParent(self)
        self._preview.setVisible(visible)
        self.reposition_overlays()

    def set_parameter_overlay(self, panel: QtWidgets.QWidget) -> None:
        panel.setProperty("floatingParameters", True)
        panel.setParent(self)
        self._parameter_overlay = panel
        self.reposition_overlays()

    def set_preview_size(self, req_w: int, req_h: int) -> None:
        """Apply user-dragged 3D preview viewport dimensions, clamped cleanly inside the canvas."""
        w, h = self.width(), self.height()
        max_w = max(220, w - 16)
        max_h = max(160, h - 16)
        clamped_w = max(220, min(int(req_w), max_w))
        clamped_h = max(160, min(int(req_h), max_h))
        self._preview_custom_size = (clamped_w, clamped_h)
        if self._preview_expanded and (clamped_w < int(w * 0.65) or clamped_h < int(h * 0.65)):
            self._preview_expanded = False
            self._preview.set_expanded_state(False)
        self.reposition_overlays()

    def toggle_preview_expanded(self) -> None:
        """Toggle the 3D preview between compact corner size and expanded large viewport."""
        w, h = self.width(), self.height()
        if not self._preview_expanded:
            self._preview_pre_expand_size = self._preview_custom_size or (
                self._preview.width(),
                self._preview.height(),
            )
            self._preview_expanded = True
            self._preview.set_expanded_state(True)
            exp_w = max(480, min(w - 24, int(w * 0.72)))
            exp_h = max(360, min(h - 24, int(h * 0.80)))
            self._preview_custom_size = (exp_w, exp_h)
        else:
            self._preview_expanded = False
            self._preview.set_expanded_state(False)
            self._preview_custom_size = self._preview_pre_expand_size
        self.reposition_overlays()

    def reposition_overlays(self) -> None:
        w, h = self.width(), self.height()
        if not self._split_view and self._preview.isVisible():
            max_w = max(220, w - 16)
            max_h = max(160, h - 16)
            if self._preview_custom_size is not None:
                pv_w = max(220, min(self._preview_custom_size[0], max_w))
                pv_h = max(160, min(self._preview_custom_size[1], max_h))
            else:
                pv_w = min(430, max(320, int(w * 0.36)))
                pv_h = min(260, max(170, h - 18))
            self._preview.setGeometry(w - pv_w - 6, h - pv_h - 8, pv_w, pv_h)
            self._preview.raise_()
        if self._parameter_overlay is not None:
            width = min(380, max(0, w - 20))
            height = min(510, max(0, h - 20))
            self._parameter_overlay.setGeometry(w - width - 10, 10, width, height)
            self._parameter_overlay.raise_()

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self.reposition_overlays()


class MainWindow(QtWidgets.QMainWindow):
    image_preview_changed = QtCore.Signal(QtGui.QImage, str)
    # Every finished image result, for hosts that add their own viewports.
    image_result_ready = QtCore.Signal(dict, str)
    """Main application window wiring customized NodeGraphQt canvas, Property Panel, and BackendBridge."""

    def __init__(
        self,
        schema_path: str | Path = DEFAULT_SCHEMA_PATH,
        backend_mode: str = "mock_cpp",
        backend_options: Optional[Dict[str, Any]] = None,
        debounce_ms: int = 100,
        scene_path: Optional[str | Path] = None,
        chrome_visible: bool = True,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("DynaLink Node Editor")

        self._schema = load_schema(schema_path)
        self._backend_options = dict(backend_options or {})
        self._current_project_path: Optional[Path] = None
        self._current_frame: int = 1
        self._frame_cache = OrderedDict()
        self._frame_cache_bytes = 0
        self._graph_revision = 0
        self._eval_revision = 0
        self._eval_is_simulation = False
        self._auto_evaluate: bool = True
        self.image_preview_in_dock = False
        self._last_param_latency_ms: float = 0.0

        # Resolve initial backend gracefully (falling back to Mock if native .pyd missing and auto)
        try:
            self._backend_mode = backend_mode
            self._backend = create_backend(backend_mode, self._schema, **self._backend_options)
        except Exception as exc:
            print(f"[warn] Backend '{backend_mode}' unavailable ({exc}); falling back to mock_cpp.", file=sys.stderr)
            self._backend_mode = "mock_cpp"
            self._backend = MockCppBackend(schema=self._schema)

        # Core decoupled frontend graph controller
        self.graph = Dynalink(schema=self._schema, backend=self._backend, parent=self)

        # Debounce & non-blocking QThread evaluation runner
        self.debouncer = DebounceController(delay_ms=debounce_ms, parent=self)
        self.eval_runner = AsyncEvalRunner(parent=self)
        self._play_timer = QtCore.QTimer(self)
        self._play_timer.timeout.connect(self._on_play_tick)

        self.inspector = PropertyInspectorPanel(parent=self, show_header=True, show_locks=True)
        self.preview_widget = MeshPreviewWidget(parent=self)
        self.geometry_spreadsheet = GeometrySpreadsheet(self)
        self.animation_editor = AnimationEditor(self)
        self.canvas_container = CanvasContainer(self.graph.widget, self.preview_widget, parent=self)
        time_category = self._schema.get_category("DYNAMICS")
        accent = (time_category.zone_color or time_category.border_color) if time_category else "#7B6CD9"
        self.timeline = Timeline(self, accent=QtGui.QColor(accent))
        self.sidebar = ParameterSidebar(self.inspector, self.timeline, self)
        self.frame_spin = self.timeline.frame
        self.btn_play = self.timeline.play
        self._update_playback_rate(self.sidebar.fps.value())
        self.sidebar.fps.valueChanged.connect(self._update_playback_rate)
        self.frame_spin.valueChanged.connect(self._on_frame_changed)
        self.btn_play.toggled.connect(self._on_play_toggled)
        self.timeline.reverse.toggled.connect(self._on_play_toggled)
        self.animation_editor.seek.connect(self.frame_spin.setValue)
        self.animation_editor.keys_changed.connect(self._on_keys_changed)
        self.timeline.first.valueChanged.connect(self._update_animation_time)
        self.timeline.last.valueChanged.connect(self._update_animation_time)

        workspace = QtWidgets.QWidget(self)
        layout = QtWidgets.QVBoxLayout(workspace)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        split = QtWidgets.QSplitter(QtCore.Qt.Horizontal, workspace)
        split.addWidget(self.canvas_container)
        split.addWidget(self.sidebar)
        split.setChildrenCollapsible(False)
        split.setStretchFactor(0, 1)
        split.setSizes([1100, 325])
        layout.addWidget(split, 1)
        layout.addWidget(self.timeline)
        self.setCentralWidget(workspace)

        self._build_menus()
        self._build_status_bar()
        self._wire_signals()

        if not chrome_visible:
            self.menuBar().setVisible(False)
            self.statusBar().setVisible(False)

        self.resize(1460, 680)
        if scene_path is not None and Path(scene_path).exists():
            self.open_project_file(scene_path)

    # --- UI construction ---

    def _build_menus(self) -> None:
        mb = self.menuBar()

        # File Menu
        m_file = mb.addMenu("&File")
        m_file.addAction("New Graph", self._on_new_graph, QtGui.QKeySequence.New)
        m_file.addAction("Open Project (.json)...", self._on_open_project, QtGui.QKeySequence.Open)
        m_file.addAction("Save Project (.json)", self._on_save_project, QtGui.QKeySequence.Save)
        m_file.addAction("Save Project As...", self._on_save_project_as, QtGui.QKeySequence.SaveAs)
        m_file.addSeparator()
        m_file.addAction("Load Reference Scene (15 Nodes)", lambda: self.open_project_file(DEFAULT_SCENE_PATH))
        m_file.addSeparator()
        m_file.addAction("Exit", self.close, QtGui.QKeySequence.Quit)

        # Edit Menu
        m_edit = mb.addMenu("&Edit")
        m_edit.addAction(self.graph.viewer().qaction_for_undo())
        m_edit.addAction(self.graph.viewer().qaction_for_redo())
        m_edit.addSeparator()
        m_edit.addAction("Delete Selected", self._on_delete_selected, QtGui.QKeySequence.Delete)
        m_edit.addAction("Frame All Nodes", self.frame_all_nodes, QtGui.QKeySequence("F"))

        # View Menu
        m_view = mb.addMenu("&View")
        self._act_inspector = m_view.addAction("Show Property Panel")
        self._act_inspector.setCheckable(True)
        self._act_inspector.setChecked(True)
        self._act_inspector.toggled.connect(self._toggle_inspector)

        self._act_preview = m_view.addAction("Show Viewport")
        self._act_preview.setCheckable(True)
        self._act_preview.setChecked(False)
        self._act_preview.toggled.connect(self._toggle_preview)
        self._act_split_view = m_view.addAction("Viewport Left / Node Graph Right")
        self._act_split_view.setCheckable(True)
        self._act_split_view.toggled.connect(self.set_split_view)
        m_view.addAction("Geometry Spreadsheet", self.geometry_spreadsheet.show)
        m_view.addAction("Animation Editor", self.animation_editor.show)

        self._act_grid = m_view.addAction("Show Canvas Grid")
        self._act_grid.setCheckable(True)
        self._act_grid.setChecked(False)
        self._act_grid.toggled.connect(self._toggle_grid)

        # Demos Menu
        self.demos_menu = mb.addMenu("&Demos")
        self.demos_menu.addAction(
            "Reference Scene",
            lambda: self._load_demo_scene(DEFAULT_SCENE_PATH, show_preview=False, start_play=False),
        )
        self.demos_menu.addAction("Stress Test (200 Nodes / 300 Edges)", self._load_stress_demo)

        run = mb.addMenu("&Run")
        run.addAction("Evaluate", lambda: self.trigger_evaluate(immediate=True))
        run.addAction("Render Selected Write Node", self._render_write_node)
        backend_menu = run.addMenu("Backend")
        group = QtGui.QActionGroup(self)
        self._backend_actions = {}
        for mode in BACKEND_FACTORIES:
            label = mode
            action = backend_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(mode == self._backend_mode)
            group.addAction(action)
            action.triggered.connect(lambda _checked, mode=mode: self._select_backend(mode))
            self._backend_actions[mode] = action

    def _build_status_bar(self) -> None:
        sb = self.statusBar()
        sb.messageChanged.connect(
            lambda msg: self.sidebar.messages.appendPlainText(msg) if msg else None
        )
        self._lbl_backend = QtWidgets.QLabel(f"Backend: {self._backend.backend_label}")
        self._lbl_stats = QtWidgets.QLabel("Ready")
        self._lbl_display = QtWidgets.QLabel("Display: None")
        sb.addWidget(self._lbl_backend, 1)
        sb.addPermanentWidget(self._lbl_display)
        sb.addPermanentWidget(QtWidgets.QLabel(" | "))
        sb.addPermanentWidget(self._lbl_stats)

    def _wire_signals(self) -> None:
        self.graph.graph_modified.connect(self._invalidate_frame_cache)
        self.graph.node_selection_changed.connect(self._on_selection_changed)
        self.graph.node_selected.connect(lambda _n: self._refresh_inspector_from_selection())
        self.graph.display_node_changed.connect(self._on_display_node_changed)
        self.graph.bypass_state_changed.connect(self._on_bypass_changed)
        self.graph.connection_rejected.connect(self._on_connection_rejected)
        self._image_rewire = QtCore.QTimer(self, interval=0, singleShot=True)
        self._image_rewire.timeout.connect(self._evaluate_image_after_rewire)
        self.graph.port_connected.connect(lambda *_: self._image_rewire.start())
        self.graph.port_disconnected.connect(lambda *_: self._image_rewire.start())
        self.graph.nodes_deleted.connect(lambda *_: self._image_rewire.start())

        self.inspector.param_changed.connect(self._on_inspector_param_changed)
        self.inspector.add_group_requested.connect(self._add_parameter_group)
        self.inspector.add_tab_requested.connect(lambda node_id: self._add_parameter_group(node_id, as_tab=True))
        self.inspector.add_slider_requested.connect(self._add_float_slider)
        self.inspector.add_structured_requested.connect(self._add_structured_parameter)
        self.inspector.param_action_requested.connect(self._on_parameter_action)
        self.debouncer.flushed.connect(self._on_debounced_param_flush)

        self.eval_runner.node_status_changed.connect(self.graph.set_node_eval_status)
        self.eval_runner.evaluation_started.connect(self._on_evaluation_started)
        self.eval_runner.evaluation_finished.connect(self._on_evaluation_finished)
        self.timeline.time_inc.toggled.connect(self._on_time_inc_toggled)

    # --- Backend switching (zero UI core code changes!) ---

    def switch_backend(self, mode: str) -> BackendBridge:
        """Hot-swap the compute engine; the editor itself does not change."""
        new_backend = create_backend(mode, self._schema, **self._backend_options)
        # A native viewport belongs to the old engine's device; drop it first.
        self.release_native_view()
        self._invalidate_frame_cache()
        self._backend_mode = mode
        self._backend = new_backend
        self._backend_actions[mode].setChecked(True)
        self.graph.set_backend(new_backend, resync=True)
        self._lbl_backend.setText(f"Backend: {new_backend.backend_label}")
        self.graph.reset_all_eval_statuses()
        if self._auto_evaluate and self.graph.display_node_id:
            self.trigger_evaluate(immediate=True)
        return new_backend

    def _select_backend(self, mode: str) -> None:
        if mode == self._backend_mode:
            return
        try:
            self.switch_backend(mode)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Backend Switch Failed", str(exc))
            self._backend_actions[self._backend_mode].setChecked(True)

    # --- Inspector & Debounce handling ---

    def _on_selection_changed(self, _selected, _deselected) -> None:
        self._refresh_inspector_from_selection()

    def _refresh_inspector_from_selection(self) -> None:
        selected = [n for n in self.graph.selected_nodes() if isinstance(n, SchemaNode)]
        if not selected:
            self.inspector.clear_inspector()
            self.animation_editor.set_node(None)
            self.timeline.ruler.set_keyframes(())
            self.canvas_container.reposition_overlays()
            return
        node = selected[-1]
        if node.schema_spec is not None:
            self.inspector.load_node(
                node.id, node.name(), node.schema_spec, {**node.get_all_params(), **node.animated_values(self._current_frame)},
                custom_params=node.custom_params, custom_groups=node.custom_groups,
                parameter_links=node.parameter_links,
                parameter_tabs=node.parameter_tabs,
            )
            self.animation_editor.set_node(node)
            self.timeline.ruler.set_keyframes(key.frame for keys in node.keyframes.values() for key in keys)
            self.canvas_container.reposition_overlays()

    def _add_parameter_group(self, node_id: str, as_tab: bool = False) -> None:
        node = self.graph.get_node_by_id(node_id)
        if not isinstance(node, SchemaNode):
            return

        title = "Add Parameter Tab" if as_tab else "Add Parameter Group"
        label, accepted = QtWidgets.QInputDialog.getText(self, title, "Name")
        if not accepted:
            return
        try:
            if as_tab:
                node.add_parameter_tab(label)
            else:
                node.add_parameter_group(label)
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, title, str(exc))
            return
        self.graph.graph_modified.emit()
        self._refresh_inspector_from_selection()
        if as_tab:
            self.inspector.tab_bar.setCurrentIndex(self.inspector.tab_bar.count() - 1)

    def _on_parameter_action(self, node_id: str, name: str, action: str) -> None:
        node = self.graph.get_node_by_id(node_id)
        if not isinstance(node, SchemaNode):
            return
        spec = node.parameter_spec(name)
        if spec is None:
            return
        if action == "reset":
            self._on_debounced_param_flush(node_id, name, spec.default)
        elif action == "rename":
            label, accepted = QtWidgets.QInputDialog.getText(self, "Rename Parameter", "Display label", text=spec.label)
            if not accepted or not label.strip():
                return
            node.rename_custom_parameter(name, label)
            self.graph.graph_modified.emit()
        elif action in ("up", "down"):
            node.move_custom_parameter(name, -1 if action == "up" else 1)
            self.graph.graph_modified.emit()
        self._refresh_inspector_from_selection()

    def _add_float_slider(self, node_id: str) -> None:
        node = self.graph.get_node_by_id(node_id)
        if not isinstance(node, SchemaNode):
            return

        driven = set(node.parameter_links.values()) | node.keyframes.keys()
        targets = tuple(param for param in node.schema_spec.params
                        if param.widget in ("int", "float_slider") and param.name not in driven)
        dialog = AddSliderDialog(node.parameter_groups, self, targets)
        try:
            while dialog.exec() == QtWidgets.QDialog.Accepted:
                spec = dialog.parameter()
                try:
                    node.add_custom_parameter(spec)
                except ValueError as exc:
                    QtWidgets.QMessageBox.warning(self, "Add Float Slider", str(exc))
                    continue
                destination = dialog.target.currentData()
                if destination:
                    node.bind_parameter(spec.name, destination)
                self.graph.set_node_param(node.id, spec.name, spec.default)
                self._refresh_inspector_from_selection()
                break
        finally:
            dialog.deleteLater()

    def _add_structured_parameter(self, node_id: str, kind: str) -> None:
        node = self.graph.get_node_by_id(node_id)
        if not isinstance(node, SchemaNode):
            return
        dialog = AddStructuredParameterDialog(kind, node.parameter_groups, self)
        try:
            while dialog.exec() == QtWidgets.QDialog.Accepted:
                try:
                    spec = dialog.parameter()
                    node.add_custom_parameter(spec)
                except ValueError as exc:
                    QtWidgets.QMessageBox.warning(self, dialog.windowTitle(), str(exc))
                    continue
                self.graph.set_node_param(node_id, spec.name, spec.default)
                self._refresh_inspector_from_selection()
                break
        finally:
            dialog.deleteLater()

    def _on_inspector_param_changed(self, node_id: str, param_name: str, value: Any, is_final: bool) -> None:
        self._param_t0 = time.perf_counter()
        self.debouncer.schedule(node_id, param_name, value, immediate=is_final)

    def _on_debounced_param_flush(self, node_id: str, param_name: str, value: Any) -> None:
        node = self.graph.get_node_by_id(node_id)
        if isinstance(node, SchemaNode) and (track := node.keyframes.get(param_name)):
            existing = next((key for key in track if key.frame == self._current_frame), None)
            node.set_keyframe(param_name, Keyframe(self._current_frame, value,
                                                  existing.interpolation if existing else "Linear"))
            self._on_keys_changed(node_id, param_name)
            return
        self.graph.set_node_param(node_id, param_name, value, emit_backend=True)
        if isinstance(node, SchemaNode) and self.inspector.current_node_id == node_id:
            target = node.parameter_links.get(param_name)
            if target and (widget := self.inspector.get_widget(target)) is not None:
                widget.set_value(node.get_param(target))
        if hasattr(self, "_param_t0"):
            self._last_param_latency_ms = (time.perf_counter() - self._param_t0) * 1000.0
        if self._auto_evaluate and self.graph.display_node_id:
            self.trigger_evaluate()

    # --- Evaluation & Playback ---

    def _invalidate_frame_cache(self) -> None:
        self._graph_revision += 1
        self.eval_runner.discard_pending()
        self._frame_cache.clear()
        self._frame_cache_bytes = 0
        self.timeline.ruler.set_cached_frames(())

    def _on_time_inc_toggled(self, enabled: bool) -> None:
        if enabled and self._auto_evaluate and self.graph.display_node_id and not self.eval_runner.is_running:
            self.trigger_evaluate()

    def _on_evaluation_started(self, target_id: str, _frame: int) -> None:
        self._eval_revision = self._graph_revision
        pending = [self.graph.get_node_by_id(target_id)]
        visited = set()
        self._eval_is_simulation = False
        while pending:
            node = pending.pop()
            if not isinstance(node, SchemaNode) or node.id in visited:
                continue
            visited.add(node.id)
            if node.schema_spec.category == "DYNAMICS" and not node.is_bypassed:
                self._eval_is_simulation = True
                break
            pending.extend(source.node() for port in node.inputs().values() for source in port.connected_ports())
        self._set_solving(self._eval_is_simulation)

    def _set_solving(self, solving: bool) -> None:
        self.timeline.time_inc.set_solving(solving)
        zone = self.graph.viewer().scene().category_zones.get("DYNAMICS")
        if zone is not None:
            zone.set_solving(solving)

    def _remember_frame(self, frame: int, result: dict, mesh, school_attrs) -> None:
        stats = {key: result[key] for key in
                 ("frame", "target_node_id", "vertex_count", "face_count", "eval_ms", "metrics") if key in result}
        snapshot = deepcopy((stats, mesh, school_attrs))
        if "image" in result:
            snapshot[0]["image"] = result["image"].copy()
        size = _snapshot_size(snapshot)
        if frame in self._frame_cache:
            self._frame_cache_bytes -= self._frame_cache.pop(frame)[0]
        if size <= FRAME_CACHE_LIMIT:
            self._frame_cache[frame] = (size, snapshot)
            self._frame_cache_bytes += size
            while self._frame_cache_bytes > FRAME_CACHE_LIMIT:
                _, (evicted_size, _) = self._frame_cache.popitem(last=False)
                self._frame_cache_bytes -= evicted_size
        self.timeline.ruler.set_cached_frames(self._frame_cache)

    def trigger_evaluate(self, target_node_id: Optional[str] = None, immediate: bool = False,
                         *, write_image: bool = False) -> None:
        target = target_node_id or self.graph.display_node_id
        if not target:
            self._lbl_stats.setText("No Display node active")
            return
        frame = self._current_frame
        if not immediate and not write_image and target == self.graph.display_node_id and self.timeline.time_inc.isChecked():
            cached = self._frame_cache.get(frame)
            if cached is not None:
                self.eval_runner.discard_pending()
                self._frame_cache.move_to_end(frame)
                self._show_evaluated_frame(*cached[1])
                return
        self.graph.reset_all_eval_statuses()
        overrides = tuple(
            (node.id, name, value)
            for node in self.graph.all_nodes() if isinstance(node, SchemaNode)
            for name, value in node.animated_values(self._current_frame).items()
        )
        self.eval_runner.submit(self._backend, target, frame, overrides, write_image=write_image)

    def _render_write_node(self) -> None:
        selected = self.graph.selected_nodes()
        display = self.graph.get_node_by_id(self.graph.display_node_id) if self.graph.display_node_id else None
        node = selected[0] if len(selected) == 1 else display
        if not isinstance(node, SchemaNode) or not self._backend.can_write(node.schema_type):
            self.statusBar().showMessage("Select a node the backend can write to render the current frame", 5000)
            return
        if self.eval_runner.is_running:
            self.statusBar().showMessage("Wait for the current evaluation to finish", 5000)
            return
        self.trigger_evaluate(node.id, immediate=True, write_image=True)

    def _evaluate_image_after_rewire(self) -> None:
        target = self.graph.display_node_id
        node = self.graph.get_node_by_id(target) if target else None
        if self._auto_evaluate and self._is_image_output(node):
            self.trigger_evaluate()

    def _on_keys_changed(self, node_id: str, name: str) -> None:
        node = self.graph.get_node_by_id(node_id)
        if not isinstance(node, SchemaNode):
            return
        if name not in node.keyframes:
            self.graph.set_node_param(node_id, name, node.get_param(name))
            if self.inspector.current_node_id == node_id:
                for param in (name, node.parameter_links.get(name, "")):
                    if (widget := self.inspector.get_widget(param)) is not None:
                        widget.set_value(node.get_param(param))
        self.graph.graph_modified.emit()
        if self.inspector.current_node_id == node_id:
            self.timeline.ruler.set_keyframes(key.frame for keys in node.keyframes.values() for key in keys)
            self.animation_editor.update_keys()
            self._update_animated_controls(node)
        if self._auto_evaluate and self.graph.display_node_id:
            self.trigger_evaluate()

    def _on_evaluation_finished(self, result: Dict[str, Any]) -> None:
        self._set_solving(False)
        if "image" in result and (path := result.get("exported_path")):
            self.statusBar().showMessage(f"Rendered: {path}", 6000)
        if self._eval_revision != self._graph_revision:
            return
        frame = result.get("frame", self._current_frame)
        target_id = result.get("target_node_id", "")
        status = result.get("status", "error")
        node = self.graph.get_node_by_id(target_id) if target_id else None
        if status == "ok" and result.get("native_view") and self.preview_widget.native_view is not None:
            # The engine drew this frame into its own viewport; there is no image to cache.
            if frame == self._current_frame and target_id == self.graph.display_node_id:
                ms = float(result.get("eval_ms", 0.0))
                label = f"{result.get('label') or 'Viewport'} | Frame {frame} | {ms:.2f} ms"
                self.preview_widget.set_native_view(self.preview_widget.native_view, label)
                self._lbl_stats.setText(label)
            return
        if status == "ok" and self._is_image_output(node) and self._eval_is_simulation:
            if self.timeline.time_inc.isChecked() and target_id == self.graph.display_node_id:
                self._remember_frame(frame, result, None, None)
            if frame == self._current_frame and target_id == self.graph.display_node_id:
                self._show_evaluated_frame(result, None, None)
            return
        if self._is_image_output(node):
            if status != "ok":
                err = str(result.get("error") or "Image evaluation error").splitlines()[0]
                self._lbl_stats.setText(f"ERROR: {err}")
                self.sidebar.messages.appendPlainText(err)
                if frame == self._current_frame and target_id == self.graph.display_node_id:
                    self.preview_widget.set_image(QtGui.QImage(), err)
                    self.image_preview_changed.emit(QtGui.QImage(), err)
            elif frame == self._current_frame and target_id == self.graph.display_node_id:
                image = result["image"]
                label = f"{image.width()} × {image.height()} | Frame {frame} | {result['eval_ms']:.2f} ms"
                if result.get("label"):
                    label = f"{result['label']} | {label}"
                if (mesh := result.get("mesh")) is not None:
                    self.preview_widget.set_mesh(mesh, label)
                else:
                    self.preview_widget.set_image(image, label)
                self.image_preview_changed.emit(image, label)
                self.image_result_ready.emit(result, label)
                self._lbl_stats.setText(label)
            return
        if status == "ok":
            record = (self._eval_is_simulation and self.timeline.time_inc.isChecked()
                      and target_id == self.graph.display_node_id)
            if not record and frame != self._current_frame:
                return
            mesh = self._backend.get_preview_mesh(target_id)
            school_attrs = self._backend.get_school_attributes(target_id)
            if record and (mesh is not None or school_attrs is not None):
                self._remember_frame(frame, result, mesh, school_attrs)
            if frame == self._current_frame:
                self._show_evaluated_frame(result, mesh, school_attrs)
        elif frame == self._current_frame:
            self.geometry_spreadsheet.set_geometry()
            err = str(result.get("error") or "Evaluation error").splitlines()[0]
            self._lbl_stats.setText(f"ERROR: {err}")
            self.sidebar.messages.appendPlainText(err)

    def _show_evaluated_frame(self, result: dict, mesh, school_attrs) -> None:
        verts = result.get("vertex_count", 0)
        faces = result.get("face_count", 0)
        ms = float(result.get("eval_ms", 0.0))
        frame = result.get("frame", self._current_frame)
        if (image := result.get("image")) is not None:
            label = f"{result.get('label') or 'Image'} | Frame {frame} | {ms:.2f} ms"
            self.preview_widget.set_image(image, label)
            self.image_preview_changed.emit(image, label)
            self._lbl_stats.setText(label)
            return
        prefix = f"{result['label']} | " if result.get("label") else ""
        stats_str = f"Frame {frame} | {prefix}Verts: {verts} | Faces: {faces} | Eval: {ms:.2f} ms"
        pv_str = f"{prefix}Verts: {verts} | Faces: {faces} | {ms:.2f} ms"
        self._lbl_stats.setText(stats_str)
        target_id = result.get("target_node_id", "")
        self.preview_widget.set_mesh(mesh, pv_str, school_attrs=school_attrs)
        displayed = self.graph.get_node_by_id(target_id)
        self.geometry_spreadsheet.set_geometry(mesh, school_attrs, displayed.name() if displayed else target_id)

    def _on_display_node_changed(self, node_id: str) -> None:
        self.geometry_spreadsheet.set_geometry()
        node = self.graph.get_node_by_id(node_id) if node_id else None
        name = node.name() if node else "None"
        self._lbl_display.setText(f"Display: {name}")
        self._set_viewport_target(node)
        if self._auto_evaluate and node_id:
            self.trigger_evaluate(node_id)

    def release_native_view(self) -> None:
        """Hide the engine's native viewport and let the engine destroy it."""
        self.preview_widget.set_native_view(None)
        self._backend.release_native_view()

    def _set_viewport_target(self, node) -> None:
        view = self._backend.native_view(node.schema_type, self.preview_widget) if self._is_image_output(node) else None
        if view is not None:
            self.preview_widget.set_native_view(view, "Waiting for frame")
            self.image_preview_changed.emit(QtGui.QImage(), "Shown in the native viewport")
            if not self.image_preview_in_dock:
                self._act_preview.setChecked(True)
            return
        if self.preview_widget.native_view is not None:
            self.preview_widget.set_native_view(None)
        if self._is_image_output(node):
            self.preview_widget.set_image(QtGui.QImage(), "Waiting for image", reset_view=True)
            self.image_preview_changed.emit(QtGui.QImage(), "Waiting for image")
            if not self.image_preview_in_dock:
                self._act_preview.setChecked(True)
        else:
            self.preview_widget.set_mesh(None)
            self.image_preview_changed.emit(QtGui.QImage(), "Set Display on an image node")

    def _is_image_output(self, node) -> bool:
        return isinstance(node, SchemaNode) and self._backend.output_kind(node.schema_type) == "image"

    def _on_bypass_changed(self, _node_id: str, _bypassed: bool) -> None:
        if self._auto_evaluate and self.graph.display_node_id:
            self.trigger_evaluate()

    def _on_connection_rejected(self, reason: str) -> None:
        self.statusBar().showMessage(f"Connection rejected: {reason}", 4500)

    def _on_frame_changed(self, val: int) -> None:
        self._current_frame = int(val)
        self._update_animation_time()
        node = self.graph.get_node_by_id(self.inspector.current_node_id or "")
        if isinstance(node, SchemaNode):
            self._update_animated_controls(node)
        if self._auto_evaluate and self.graph.display_node_id:
            self.trigger_evaluate()

    def _update_animation_time(self, *_args) -> None:
        self.animation_editor.set_time(self.timeline.first.value(), self.timeline.last.value(), self._current_frame)

    def _update_animated_controls(self, node: SchemaNode) -> None:
        for name, value in node.animated_values(self._current_frame).items():
            if (widget := self.inspector.get_widget(name)) is not None:
                widget.set_value(value)

    def _update_playback_rate(self, fps: int) -> None:
        self._play_timer.setInterval(round(1000 / fps))

    def _on_play_toggled(self, _playing: bool) -> None:
        if self.btn_play.isChecked() or self.timeline.reverse.isChecked():
            self._play_timer.start()
        else:
            self._play_timer.stop()

    def _on_play_tick(self) -> None:
        if self.eval_runner.is_running:
            return
        first, last = self.frame_spin.minimum(), self.frame_spin.maximum()
        nxt = self._current_frame + (-1 if self.timeline.reverse.isChecked() else 1)
        if not first <= nxt <= last:
            if not self.timeline.loop.isChecked():
                self.timeline.stop()
                return
            nxt = first if nxt > last else last
        self.frame_spin.setValue(nxt)

    # --- View toggles & File operations ---

    def _toggle_inspector(self, visible: bool) -> None:
        self.sidebar.setVisible(visible)
        if visible:
            self.canvas_container.reposition_overlays()

    def _toggle_preview(self, visible: bool) -> None:
        self.preview_widget.setVisible(visible)
        if visible:
            self.canvas_container.reposition_overlays()

    def _toggle_grid(self, show_grid: bool) -> None:
        mode = ViewerEnum.GRID_DISPLAY_DOTS.value if show_grid else ViewerEnum.GRID_DISPLAY_NONE.value
        self.graph.set_grid_mode(mode)

    def _on_delete_selected(self) -> None:
        sel = self.graph.selected_nodes()
        if sel:
            self.graph.delete_nodes(sel)

    def frame_all_nodes(self) -> None:
        self.graph.fit_to_selection() if self.graph.selected_nodes() else self.graph.center_on(self.graph.all_nodes())

    def _on_new_graph(self) -> None:
        self.timeline.stop()
        self._invalidate_frame_cache()
        self.inspector.reset_locks()
        self.sidebar.reset_locks()
        self.graph.clear_all()
        self._set_viewport_target(None)
        self.inspector.clear_inspector()
        self._current_project_path = None
        self._restore_timeline()
        self._lbl_display.setText("Display: None")
        self._lbl_stats.setText("New Graph")

    def _load_demo_scene(
        self,
        path: Path,
        show_preview: bool = True,
        start_play: bool = False,
        start_frame: int = 0,
    ) -> None:
        self.open_project_file(path)
        self.frame_spin.setValue(start_frame)
        self._act_preview.setChecked(show_preview)
        self.canvas_container.reposition_overlays()
        if start_play:
            self.btn_play.setChecked(True)

    def set_split_view(self, enabled: bool) -> None:
        self.canvas_container.set_split_view(enabled)
        if enabled:
            self._act_preview.setChecked(True)
            self._act_inspector.setChecked(False)
            QtCore.QTimer.singleShot(0, self.frame_all_nodes)

    def _load_stress_demo(self) -> None:
        self.timeline.stop()
        self._invalidate_frame_cache()
        self.graph.clear_all()
        prev = self.graph._suspend_backend_sync
        self.graph._suspend_backend_sync = True
        try:
            nodes = []
            for i in range(200):
                col, row = divmod(i, 10)
                ntype = "geo.sphere" if row == 0 else "geo.op"
                n = self.graph.create_schema_node(
                    ntype, name=f"N_{i}", pos=(col * 150.0, row * 72.0), node_id=f"n_{i}"
                )
                nodes.append(n)
            for col in range(20):
                for r in range(9):
                    self.graph.connect_nodes(nodes[col * 10 + r], "out", nodes[col * 10 + r + 1], "in")
            for k in range(10):
                sub = self.graph.create_schema_node(
                    "dyn.substep", name=f"SUB_{k}", pos=(k * 280.0, 820.0), node_id=f"sub_{k}"
                )
                for j in range(12):
                    src = nodes[(k * 2 + j % 2) * 10 + (j % 10)]
                    self.graph.connect_nodes(src, "out", sub, "geo_streams")
            self.graph.set_display_node("sub_0", emit_backend=False)
        finally:
            self.graph._suspend_backend_sync = prev
        self.graph.sync_entire_graph_to_backend()
        self.frame_all_nodes()
        self.trigger_evaluate("sub_0", immediate=True)
        self.statusBar().showMessage("Loaded 210 nodes + 300 edges stress graph.", 4000)

    def open_project_file(self, path: str | Path) -> None:
        p = Path(path)
        self.timeline.stop()
        self._invalidate_frame_cache()
        self.inspector.reset_locks()
        self.sidebar.reset_locks()
        load_project(self.graph, p)
        self._restore_timeline(self.graph.timeline_settings)
        self._current_project_path = p
        self._refresh_inspector_from_selection()
        if self.graph.display_node_id:
            node = self.graph.get_node_by_id(self.graph.display_node_id)
            self._lbl_display.setText(f"Display: {node.name() if node else self.graph.display_node_id}")
            self._set_viewport_target(node)
            if self._auto_evaluate:
                self.trigger_evaluate(self.graph.display_node_id)
        else:
            self._set_viewport_target(None)

    def _restore_timeline(self, settings=None) -> None:
        settings = settings or {}
        with QtCore.QSignalBlocker(self.frame_spin):
            self.timeline.set_bounds(settings.get("first", 1), settings.get("last", 480))
            self.frame_spin.setValue(settings.get("frame", self.timeline.first.value()))
        self.timeline.ruler.setValue(self.frame_spin.value())
        self._current_frame = self.frame_spin.value()
        self._update_animation_time()
        self.sidebar._sync_bounds(self.timeline)
        self.sidebar.fps.setValue(settings.get("fps", 24))
        self.timeline.loop.setChecked(settings.get("loop", True))
        with QtCore.QSignalBlocker(self.timeline.time_inc):
            self.timeline.time_inc.setChecked(settings.get("time_inc", False))
        self.timeline.ruler.set_cache_visible(self.timeline.time_inc.isChecked())

    def _store_timeline(self) -> None:
        self.graph.timeline_settings = {
            "first": self.timeline.first.value(), "last": self.timeline.last.value(),
            "frame": self.frame_spin.value(), "fps": self.sidebar.fps.value(),
            "loop": self.timeline.loop.isChecked(),
            "time_inc": self.timeline.time_inc.isChecked(),
        }

    def _on_open_project(self) -> None:
        chosen, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Open NodeGraph Project", str(PROJECT_ROOT / "examples"), "NodeGraph Project (*.json)"
        )
        if chosen:
            self.open_project_file(chosen)

    def _on_save_project(self) -> None:
        if self._current_project_path is None:
            self._on_save_project_as()
            return
        self._store_timeline()
        save_project(self.graph, self._current_project_path)
        self.statusBar().showMessage(f"Saved: {self._current_project_path}", 3000)

    def _on_save_project_as(self) -> None:
        chosen, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save NodeGraph Project", str(PROJECT_ROOT / "examples" / "scene.json"), "NodeGraph Project (*.json)"
        )
        if chosen:
            if not chosen.lower().endswith(".json"):
                chosen += ".json"
            self._current_project_path = Path(chosen)
            self._store_timeline()
            save_project(self.graph, self._current_project_path)
            self.statusBar().showMessage(f"Saved: {self._current_project_path}", 3000)


def apply_dark_theme(app: QtWidgets.QApplication) -> None:
    if THEME_QSS_PATH.exists():
        app.setStyleSheet(THEME_QSS_PATH.read_text(encoding="utf-8"))


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="DynaLink node editor")
    ap.add_argument("--schema", default=str(DEFAULT_SCHEMA_PATH), help="Path to nodes schema JSON/YAML")
    ap.add_argument("--scene", default=str(DEFAULT_SCENE_PATH), help="Initial project .json to load")
    ap.add_argument("--backend", default="mock_cpp", help="Registered backend name")
    ap.add_argument("--debounce-ms", type=int, default=100, help="Slider/parameter debounce window in ms")
    ap.add_argument("--geometry", default="1460x680", help="Window WxH dimensions")
    ap.add_argument("--no-chrome", action="store_true", help="Hide menu and status bar")
    ap.add_argument("--side-by-side", action="store_true", help="Place the viewport left of the node graph")
    ap.add_argument("--screenshot", default="", help="Render and save screenshot PNG to path, then exit")
    return ap.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    apply_dark_theme(app)

    scene_arg = Path(args.scene) if args.scene else None
    win = MainWindow(
        schema_path=args.schema,
        backend_mode=args.backend,
        debounce_ms=args.debounce_ms,
        scene_path=scene_arg if (scene_arg and scene_arg.exists()) else None,
        chrome_visible=not args.no_chrome,
    )

    if "x" in args.geometry.lower():
        w_s, h_s = args.geometry.lower().split("x", 1)
        win.resize(int(w_s), int(h_s))

    win.show()
    if args.side_by_side:
        win._act_split_view.setChecked(True)
    win.canvas_container.reposition_overlays()

    if args.screenshot:
        out_path = Path(args.screenshot)
        out_path.parent.mkdir(parents=True, exist_ok=True)

        def _capture_and_quit():
            win.eval_runner.wait(8000)
            app.processEvents()
            win.canvas_container.reposition_overlays()
            app.processEvents()
            pix = win.grab()
            pix.save(str(out_path))
            print(f"[screenshot] Saved {out_path} ({pix.width()}x{pix.height()})", flush=True)
            app.quit()

        QtCore.QTimer.singleShot(350, _capture_and_quit)

    rc = app.exec()
    # Never destroy the window (and its QThread) while a GPU evaluation is still running.
    win.eval_runner.shutdown()
    win.release_native_view()
    return rc


if __name__ == "__main__":
    sys.exit(main())
