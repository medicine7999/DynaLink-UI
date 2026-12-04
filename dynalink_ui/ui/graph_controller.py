"""Schema-driven NodeGraphQt controller enforcing vertical layout, type checks, DAG acyclicity, flags & BackendBridge sync."""

from __future__ import annotations

import copy
import json
import math
import re
from dataclasses import replace
from typing import Any, Callable, Dict, List, Optional, Tuple, Type

from Qt import QtCore, QtGui, QtWidgets
from NodeGraphQt import BaseNode, NodeGraph
from NodeGraphQt.constants import (
    LayoutDirectionEnum,
    PipeLayoutEnum,
    PortTypeEnum,
    ViewerEnum,
)
from NodeGraphQt.qgraphics.port import PortItem
from NodeGraphQt.widgets.scene import NodeScene
from NodeGraphQt.widgets.viewer import NodeViewer

from dynalink_ui.bridge.base import BackendBridge, normalize_param_value
from dynalink_ui.animation import Keyframe, sample_keys
from dynalink_ui.schema.loader import (
    ParamSpec,
    NodeSchemaRegistry,
    NodeSpec,
    hex_to_rgba,
)
from dynalink_ui.ui.custom_items import (
    CategoryZoneItem,
    LuisaLivePipeItem,
    LuisaNodeItem,
    LuisaPipeItem,
    LuisaPortItem,
    SectionHeaderItem,
)


class SchemaNode(BaseNode):
    """Generic schema-driven BaseNode. Concrete node classes are generated dynamically from JSON/YAML."""

    __identifier__ = "luisa"
    NODE_NAME = "Node"
    SCHEMA_SPEC: Optional[NodeSpec] = None
    SCHEMA_REGISTRY: Optional[NodeSchemaRegistry] = None

    def __init__(self) -> None:
        super().__init__(qgraphics_item=LuisaNodeItem)
        self._bypass_state: bool = False
        self._display_state: bool = False
        self._param_values: Dict[str, Any] = {}
        self._custom_params: Dict[str, ParamSpec] = {}
        self._custom_groups: List[str] = []
        self._parameter_tabs: List[str] = []
        self._parameter_links: Dict[str, str] = {}
        self._keyframes: Dict[str, Tuple[Keyframe, ...]] = {}

        spec = self.SCHEMA_SPEC
        reg = self.SCHEMA_REGISTRY
        if spec is not None and reg is not None:
            cat = reg.get_category(spec.category)
            self.view.configure_from_spec(spec, cat, reg.canvas)

            # Register schema-declared input and output ports with custom LuisaPortItem
            for p_in in spec.inputs:
                fill_hex = reg.get_port_color(p_in)
                wire_hex = reg.get_wire_color(p_in)
                p_view = self.view.add_luisa_port(p_in, PortTypeEnum.IN.value, fill_hex, wire_hex)
                from NodeGraphQt.base.port import Port
                port_obj = Port(self, p_view)
                port_obj.model.type_ = PortTypeEnum.IN.value
                port_obj.model.name = p_in.name
                port_obj.model.display_name = False
                port_obj.model.multi_connection = bool(p_in.multi_input)
                port_obj.model.visible = True
                port_obj.model.locked = False
                self._inputs.append(port_obj)
                self.model.inputs[p_in.name] = port_obj.model

            for p_out in spec.outputs:
                fill_hex = reg.get_port_color(p_out)
                wire_hex = reg.get_wire_color(p_out)
                p_view = self.view.add_luisa_port(p_out, PortTypeEnum.OUT.value, fill_hex, wire_hex)
                from NodeGraphQt.base.port import Port
                port_obj = Port(self, p_view)
                port_obj.model.type_ = PortTypeEnum.OUT.value
                port_obj.model.name = p_out.name
                port_obj.model.display_name = False
                port_obj.model.multi_connection = True
                port_obj.model.visible = True
                port_obj.model.locked = False
                self._outputs.append(port_obj)
                self.model.outputs[p_out.name] = port_obj.model

            # Initialize parameter store from schema defaults
            for pr in spec.params:
                norm = normalize_param_value(pr.default, pr)
                self._param_values[pr.name] = copy.deepcopy(norm)

            self.view.draw_node()

    @property
    def schema_type(self) -> str:
        return self.SCHEMA_SPEC.type if self.SCHEMA_SPEC else self.type_

    @property
    def schema_spec(self) -> Optional[NodeSpec]:
        return self.SCHEMA_SPEC

    def get_param(self, name: str) -> Any:
        return copy.deepcopy(self._param_values.get(name))

    def get_all_params(self) -> Dict[str, Any]:
        return copy.deepcopy(self._param_values)

    @property
    def custom_params(self) -> Tuple[ParamSpec, ...]:
        return tuple(self._custom_params.values())

    @property
    def custom_groups(self) -> Tuple[str, ...]:
        return tuple(self._custom_groups)

    @property
    def parameter_groups(self) -> Tuple[str, ...]:
        builtin = (p.group for p in self.SCHEMA_SPEC.params if p.group) if self.SCHEMA_SPEC else ()
        return tuple(dict.fromkeys((*builtin, *self._custom_groups)))

    @property
    def parameter_tabs(self) -> Tuple[str, ...]:
        return tuple(self._parameter_tabs)

    def add_parameter_tab(self, label: str) -> None:
        self.add_parameter_group(label)
        self._parameter_tabs.append(label.strip())

    def rename_custom_parameter(self, name: str, label: str) -> None:
        label = label.strip()
        if not label:
            raise ValueError("Enter a display label.")
        self._custom_params[name] = replace(self._custom_params[name], label=label)

    def move_custom_parameter(self, name: str, offset: int) -> None:
        order = list(self._custom_params)
        group = self._custom_params[name].group
        siblings = [key for key in order if self._custom_params[key].group == group]
        current = siblings.index(name)
        target = current + offset
        if 0 <= target < len(siblings):
            a, b = order.index(name), order.index(siblings[target])
            order[a], order[b] = order[b], order[a]
            self._custom_params = {key: self._custom_params[key] for key in order}

    def add_parameter_group(self, label: str) -> None:
        label = label.strip()
        if not label or label.casefold() in {name.casefold() for name in self.parameter_groups}:
            raise ValueError("Enter a new, unique group name.")
        self._custom_groups.append(label)

    def add_custom_parameter(self, spec: ParamSpec) -> None:
        name = spec.name
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name) or name in self._param_values:
            raise ValueError("Use a unique parameter name starting with a letter, with letters, numbers or underscores.")
        if not spec.label.strip():
            raise ValueError("Enter a display label for the parameter.")
        if spec.group and spec.group not in self.parameter_groups:
            raise ValueError("Select an existing parameter group.")
        if spec.widget in ("ramp", "repeat_group"):
            spec = replace(spec, options=tuple(spec.options))
            if not spec.options or (spec.widget == "ramp" and len(spec.options) != 2):
                raise ValueError("Set the parameter's numeric fields.")
            value = self._structured_value(spec, spec.default)
            self._custom_params[name] = spec
            self._param_values[name] = value
            return
        if spec.widget != "float_slider":
            raise ValueError("Unsupported custom parameter type.")
        numbers = (spec.min_val, spec.max_val, spec.default, spec.step)
        if any(not isinstance(value, (int, float)) or not math.isfinite(value) for value in numbers):
            raise ValueError("Slider values must be finite numbers.")
        low, high, default, step = numbers
        if not low < high or not low <= default <= high or not 0.0001 <= step <= high - low:
            raise ValueError("Set a valid range, a default inside it, and a step between 0.0001 and the range size.")
        self._custom_params[name] = spec
        self.set_param_local(name, default)

    @property
    def parameter_links(self) -> Dict[str, str]:
        return dict(self._parameter_links)

    def bind_parameter(self, source: str, target: str) -> None:
        spec = self.SCHEMA_SPEC.get_param(target) if self.SCHEMA_SPEC else None
        slider = self._custom_params.get(source)
        if slider is None or slider.widget != "float_slider" or spec is None or spec.widget not in ("int", "float_slider"):
            raise ValueError("A slider can drive a built-in numeric parameter on this node.")
        if any(key != source and value == target for key, value in self._parameter_links.items()):
            raise ValueError("That parameter already has a slider binding.")
        if target in self._keyframes:
            raise ValueError("Remove the target's keyframes before linking a slider to it.")
        self._parameter_links[source] = target
        self.set_param_local(source, self.get_param(source))

    def parameter_spec(self, name: str) -> Optional[ParamSpec]:
        param_spec = self._custom_params.get(name)
        if param_spec is None and self.SCHEMA_SPEC:
            param_spec = self.SCHEMA_SPEC.get_param(name)
        return param_spec

    @property
    def animatable_parameters(self) -> Tuple[ParamSpec, ...]:
        return tuple(p for p in (*self.SCHEMA_SPEC.params, *self.custom_params)
                     if p.widget in ("int", "float_slider") and p.name not in self._parameter_links.values())

    @property
    def keyframes(self) -> Dict[str, Tuple[Keyframe, ...]]:
        return dict(self._keyframes)

    def set_keyframe(self, name: str, key: Keyframe, previous_frame: Optional[int] = None) -> None:
        if name not in {p.name for p in self.animatable_parameters}:
            raise ValueError("Select an unbound numeric parameter.")
        key = Keyframe(key.frame, normalize_param_value(key.value, self.parameter_spec(name)), key.interpolation)
        keys = [old for old in self._keyframes.get(name, ()) if old.frame not in (key.frame, previous_frame)]
        keys.append(key)
        self._keyframes[name] = tuple(sorted(keys, key=lambda item: item.frame))

    def delete_keyframe(self, name: str, frame: int) -> None:
        keys = tuple(key for key in self._keyframes.get(name, ()) if key.frame != frame)
        if keys:
            self._keyframes[name] = keys
        else:
            self._keyframes.pop(name, None)

    def animated_values(self, frame: int) -> Dict[str, Any]:
        values = {}
        for name, keys in self._keyframes.items():
            value = normalize_param_value(sample_keys(keys, frame), self.parameter_spec(name))
            values[name] = value
            target = self._parameter_links.get(name)
            if target:
                values[target] = normalize_param_value(value, self.parameter_spec(target))
        return values

    def set_param_local(self, name: str, value: Any) -> Any:
        spec = self.parameter_spec(name)
        if spec is not None and spec.widget in ("ramp", "repeat_group"):
            norm = self._structured_value(spec, value)
        else:
            norm = normalize_param_value(value, spec)
        self._param_values[name] = copy.deepcopy(norm)
        target = self._parameter_links.get(name)
        if target:
            self._param_values[target] = normalize_param_value(norm, self.SCHEMA_SPEC.get_param(target))
        return norm

    @staticmethod
    def _structured_value(spec: ParamSpec, value: str) -> str:
        rows = json.loads(value)
        width = len(spec.options)
        if not isinstance(rows, list) or any(
            not isinstance(row, list) or len(row) != width or
            any(type(cell) not in (int, float) or not math.isfinite(cell) for cell in row)
            for row in rows
        ):
            raise ValueError("Invalid parameter rows.")
        if spec.widget == "ramp":
            rows.sort(key=lambda row: row[0])
            positions = [row[0] for row in rows]
            if len(positions) < 2 or len(set(positions)) != len(positions) or positions[0] < 0 or positions[-1] > 1:
                raise ValueError("Use at least two different ramp positions between 0 and 1.")
        return json.dumps(rows, separators=(",", ":"))

    @property
    def is_bypassed(self) -> bool:
        return self._bypass_state

    def set_bypass_local(self, bypassed: bool) -> None:
        self._bypass_state = bool(bypassed)
        self.view.set_bypass_active(self._bypass_state)

    @property
    def is_display(self) -> bool:
        return self._display_state

    def set_display_local(self, active: bool) -> None:
        self._display_state = bool(active)
        self.view.set_display_active(self._display_state)

    def set_eval_status(self, status: str, message: str = "") -> None:
        self.view.set_eval_status(status, message)

    @property
    def icon(self) -> str:
        return self.view.icon_name

    def set_icon(self, name: str) -> None:
        """Per-node icon override (the schema gives each node type a default icon)."""
        self.view.set_icon_name(name)


def build_schema_node_classes(registry: NodeSchemaRegistry) -> Dict[str, Type[SchemaNode]]:
    """Dynamically synthesize BaseNode subclasses strictly from the loaded schema (zero hardcoded nodes)."""
    classes: Dict[str, Type[SchemaNode]] = {}
    for ntype in registry.node_order:
        spec = registry.nodes[ntype]
        safe_cls_name = "SchemaNode_" + "".join(ch if ch.isalnum() else "_" for ch in spec.type)
        # Split "geo.sphere" -> __identifier__="luisa.geo", class name="sphere" OR keep unique type_
        if "." in spec.type:
            prefix, suffix = spec.type.split(".", 1)
            ident = f"luisa.{prefix}"
            cls_name = suffix
        else:
            ident = "luisa"
            cls_name = safe_cls_name

        cls = type(
            cls_name,
            (SchemaNode,),
            {
                "__identifier__": ident,
                "NODE_NAME": spec.display_name,
                "SCHEMA_SPEC": spec,
                "SCHEMA_REGISTRY": registry,
            },
        )
        classes[spec.type] = cls
    return classes


class LuisaNodeScene(NodeScene):
    """Flat #20211F dark canvas matching ui_reference.png (with optional subtle grid toggle)."""

    def __init__(self, bg_hex: str = "#20211F", parent=None) -> None:
        super().__init__(parent)
        self.background_color = hex_to_rgba(bg_hex)[:3]
        self.grid_mode = ViewerEnum.GRID_DISPLAY_NONE.value
        self.grid_color = (42, 43, 40)


class LuisaNodeViewer(NodeViewer):
    """Customized NodeViewer using LuisaPipeItem, strict port data-type validation, and flag signals."""

    flag_bypass_clicked = QtCore.Signal(str)     # node_id
    flag_display_clicked = QtCore.Signal(str)    # node_id
    connection_rejected = QtCore.Signal(str)     # human-readable rejection reason

    def __init__(self, bg_hex: str = "#20211F", undo_stack=None, parent=None) -> None:
        super().__init__(parent=parent, undo_stack=undo_stack)
        # Replace scene with flat dark LuisaNodeScene
        scene = LuisaNodeScene(bg_hex=bg_hex, parent=self)
        self.setScene(scene)
        self.setRenderHint(QtGui.QPainter.Antialiasing, True)
        self.setRenderHint(QtGui.QPainter.TextAntialiasing, True)
        self.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, True)
        self._hold_start = QtCore.QPoint()
        self._hold_node_id = None
        self._drop_target = None
        self._bypass_hold = QtCore.QTimer(self)
        self._bypass_hold.setSingleShot(True)
        self._bypass_hold.setTimerType(QtCore.Qt.PreciseTimer)
        self._bypass_hold.setInterval(2000)
        self._bypass_hold.timeout.connect(self._finish_bypass_hold)

        # Replace default live pipe with LuisaLivePipeItem
        self._LIVE_PIPE = LuisaLivePipeItem()
        self._LIVE_PIPE.setVisible(False)
        self.scene().addItem(self._LIVE_PIPE)
        self.scene().addItem(self._SLICER_PIPE)

        # Re-establish initial scene range cleanly
        self.setSceneRect(self._scene_range)

    def _node_at(self, position):
        item = self.itemAt(position)
        return item if isinstance(item, LuisaNodeItem) else None

    def _finish_bypass_hold(self):
        node = self._node_at(self._hold_start)
        if node is not None and node.id == self._hold_node_id:
            self.flag_bypass_clicked.emit(node.id)
        self._hold_node_id = None

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton and event.modifiers() == QtCore.Qt.NoModifier:
            position = event.position().toPoint()
            node = self._node_at(position)
            if node is not None and not self._LIVE_PIPE.isVisible():
                self._hold_start = position
                self._hold_node_id = node.id
                self._bypass_hold.start()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._bypass_hold.isActive():
            distance = (event.position().toPoint() - self._hold_start).manhattanLength()
            if distance >= QtWidgets.QApplication.startDragDistance() or not event.buttons() & QtCore.Qt.LeftButton:
                self._bypass_hold.stop()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            self._bypass_hold.stop()
        super().mouseReleaseEvent(event)

    def focusOutEvent(self, event):
        self._bypass_hold.stop()
        super().focusOutEvent(event)

    def contextMenuEvent(self, event):
        if event.reason() == QtGui.QContextMenuEvent.Mouse and event.modifiers() == QtCore.Qt.NoModifier:
            node = self._node_at(event.pos())
            if node is not None:
                self.RMB_state = False
                self.flag_display_clicked.emit(node.id)
                event.accept()
                return
        super().contextMenuEvent(event)

    @staticmethod
    def ports_compatible(port_a: PortItem, port_b: PortItem) -> Tuple[bool, str]:
        if port_a is port_b:
            return False, "Cannot connect a port to itself."
        if port_a.node == port_b.node:
            return False, "Self-loop connections are disallowed (DAG)."
        if port_a.port_type == port_b.port_type:
            return False, "Cannot connect two input ports or two output ports."
        if isinstance(port_a, LuisaPortItem) and isinstance(port_b, LuisaPortItem):
            if port_a.data_type != port_b.data_type:
                return (
                    False,
                    f"Port type mismatch: '{port_a.data_type}' cannot connect to '{port_b.data_type}'.",
                )
        return True, ""

    def _can_target(self, port) -> bool:
        return (not port.locked and self.ports_compatible(self._start_port, port)[0]
                and (not self.acyclic or self.acyclic_check(self._start_port, port))
                and self._validate_accept_connection(self._start_port, port)
                and not self._validate_reject_connection(self._start_port, port))

    def _show_drop_target(self, port) -> None:
        if self._drop_target is port:
            return
        if self._drop_target is not None:
            self._drop_target.set_drop_target(False)
        self._drop_target = port
        if port is not None:
            port.set_drop_target(True)

    def _connection_target(self, scene_pos):
        for item in self.scene().items(scene_pos):
            if isinstance(item, PortItem):
                return item, False

        # Measure the hit radius in screen pixels, so zoom does not make
        # one connector easier to hit than another.
        radius = 11
        cursor = self.mapFromScene(scene_pos)
        region = QtCore.QRect(cursor.x() - radius, cursor.y() - radius, 2 * radius + 1, 2 * radius + 1)
        nearby = []
        for item in self.items(region):
            if not isinstance(item, LuisaPortItem) or not self._can_target(item):
                continue
            distance = (self.mapFromScene(item.attach_scene_pos()) - cursor).manhattanLength()
            if distance <= radius:
                nearby.append((distance, item))
        return (min(nearby, key=lambda pair: pair[0])[1], True) if nearby else (None, False)

    def sceneMouseMoveEvent(self, event) -> None:
        super().sceneMouseMoveEvent(event)
        if self._LIVE_PIPE.isVisible() and self._start_port is not None:
            end_port, _ = self._connection_target(event.scenePos())
            has_target = end_port is not None and end_port is not self._start_port
            valid = has_target and self._can_target(end_port)
            self._LIVE_PIPE.set_invalid(has_target and not valid)
            self._show_drop_target(end_port if valid and isinstance(end_port, LuisaPortItem) else None)
            if valid:
                self._LIVE_PIPE.draw_path(self._start_port, end_port=end_port)

    def end_live_connection(self) -> None:
        self._show_drop_target(None)
        super().end_live_connection()

    def start_live_connection(self, selected_port) -> None:
        if not selected_port:
            return
        self._show_drop_target(None)
        self._start_port = selected_port
        if selected_port.port_type == PortTypeEnum.IN.value:
            self._LIVE_PIPE.input_port = selected_port
            self._LIVE_PIPE.output_port = None
        else:
            self._LIVE_PIPE.output_port = selected_port
            self._LIVE_PIPE.input_port = None
        self._LIVE_PIPE.set_invalid(False)
        self._LIVE_PIPE.setVisible(True)
        self._LIVE_PIPE.draw_index_pointer(selected_port, self.mapToScene(self._origin_pos))

    def apply_live_connection(self, event) -> None:
        if not self._LIVE_PIPE.isVisible() or self._start_port is None:
            return
        # Pre-check type mismatch & cycle so we emit clear user feedback before NodeViewer cancels
        scene_pos = event.scenePos()
        end_port, snapped = self._connection_target(scene_pos)

        if end_port is not None and end_port is not self._start_port:
            compat, reason = self.ports_compatible(self._start_port, end_port)
            if not compat:
                self.connection_rejected.emit(reason)
                if self._detached_port:
                    self.establish_connection(self._start_port, self._detached_port)
                    self._detached_port = None
                self.end_live_connection()
                return
            if self.acyclic and not self.acyclic_check(self._start_port, end_port):
                self.connection_rejected.emit("Cycle detected: graph must remain a DAG.")
                if self._detached_port:
                    self.establish_connection(self._start_port, self._detached_port)
                    self._detached_port = None
                self.end_live_connection()
                return

        if snapped:
            event.setScenePos(end_port.attach_scene_pos())
        try:
            super().apply_live_connection(event)
        finally:
            if snapped:
                event.setScenePos(scene_pos)

    def establish_connection(self, start_port, end_port) -> None:
        pipe = LuisaPipeItem()
        self.scene().addItem(pipe)
        pipe.set_connections(start_port, end_port)
        pipe.draw_path(pipe.input_port, pipe.output_port)
        if start_port.node.selected or end_port.node.selected:
            pipe.highlight()
        if not start_port.node.visible or not end_port.node.visible:
            pipe.hide()


class Dynalink(NodeGraph):
    """High-level decoupled NodeGraph controller syncing UI actions to any BackendBridge."""

    display_node_changed = QtCore.Signal(str)       # active display node id (or "")
    bypass_state_changed = QtCore.Signal(str, bool) # (node_id, bypassed)
    param_edited = QtCore.Signal(str, str, object)  # (node_id, param_name, normalized_value)
    connection_rejected = QtCore.Signal(str)        # rejection message
    graph_modified = QtCore.Signal()

    def __init__(
        self,
        schema: NodeSchemaRegistry,
        backend: BackendBridge,
        parent=None,
    ) -> None:
        self._schema = schema
        self._backend = backend
        self._schema_classes: Dict[str, Type[SchemaNode]] = {}
        self._display_node_id: Optional[str] = None
        self._section_headers: List[SectionHeaderItem] = []
        self._suspend_backend_sync: bool = False
        self._custom_id_counter: int = 0
        self.timeline_settings: Dict[str, Any] = {}

        undo_stack = QtWidgets.QUndoStack()
        viewer = LuisaNodeViewer(bg_hex=schema.canvas.background_color, undo_stack=undo_stack)
        super().__init__(
            parent=parent,
            viewer=viewer,
            undo_stack=undo_stack,
            layout_direction=LayoutDirectionEnum.VERTICAL.value,
            pipe_style=PipeLayoutEnum.CURVED.value,
        )
        undo_stack.setParent(self)
        self.set_acyclic(True)
        self.set_grid_mode(ViewerEnum.GRID_DISPLAY_NONE.value)
        self.set_background_color(*hex_to_rgba(schema.canvas.background_color)[:3])

        # Register all schema nodes dynamically (zero hardcoded business nodes!)
        self._register_schema_nodes()
        self._setup_context_menu()
        self._connect_internal_signals()

        # Backdrop zones for categories that declare a zone_color (e.g. the purple Dynamics zone)
        scene = self.viewer().scene()
        scene.category_zones = {}
        for cat_name, cat in self._schema.categories.items():
            if cat.zone_color:
                zone = CategoryZoneItem(cat_name, cat.zone_color, cat.label)
                scene.addItem(zone)
                scene.category_zones[cat_name] = zone

    def refresh_zones(self) -> None:
        for zone in getattr(self.viewer().scene(), "category_zones", {}).values():
            zone.recompute()

    @property
    def schema(self) -> NodeSchemaRegistry:
        return self._schema

    @property
    def backend(self) -> BackendBridge:
        return self._backend

    @property
    def display_node_id(self) -> Optional[str]:
        return self._display_node_id

    def set_backend(self, backend: BackendBridge, resync: bool = True) -> None:
        """Hot-swap the BackendBridge without touching the UI."""
        self._backend = backend
        if resync:
            self.sync_entire_graph_to_backend()

    def _register_schema_nodes(self) -> None:
        self._schema_classes = build_schema_node_classes(self._schema)
        for cls in self._schema_classes.values():
            self.register_node(cls)

    def _setup_context_menu(self) -> None:
        ctx_menu = self.get_context_menu("graph")
        if ctx_menu is None:
            return
        by_cat = self._schema.nodes_by_category()
        for cat_name, specs in by_cat.items():
            sub_menu = ctx_menu.add_menu(f"Create {cat_name}")
            for spec in specs:
                def _make_creator(ntype: str):
                    def _create(graph, _node=None):
                        cursor_scene = graph.viewer().mapToScene(
                            graph.viewer().mapFromGlobal(QtGui.QCursor.pos())
                        )
                        graph.create_schema_node(ntype, pos=(cursor_scene.x(), cursor_scene.y()))
                    return _create
                sub_menu.add_command(spec.display_name, _make_creator(spec.type))

    def _connect_internal_signals(self) -> None:
        viewer: LuisaNodeViewer = self.viewer()
        viewer.flag_bypass_clicked.connect(self.toggle_node_bypass)
        viewer.flag_display_clicked.connect(self.set_display_node)
        viewer.connection_rejected.connect(self.connection_rejected)

        self.node_created.connect(self._on_node_created)
        self.nodes_deleted.connect(self._on_nodes_deleted)
        self.port_connected.connect(self._on_port_connected)
        self.port_disconnected.connect(self._on_port_disconnected)

    # --- High-level schema-aware creation & topology operations ---

    def _full_nodegraphqt_type(self, schema_type: str) -> str:
        cls = self._schema_classes.get(schema_type)
        if cls is None:
            raise KeyError(f"Unknown schema node type: {schema_type!r}")
        return f"{cls.__identifier__}.{cls.__name__}"

    def create_schema_node(
        self,
        schema_type: str,
        name: Optional[str] = None,
        pos: Tuple[float, float] = (0.0, 0.0),
        node_id: Optional[str] = None,
        selected: bool = False,
        push_undo: bool = False,
    ) -> SchemaNode:
        """Create a schema-registered node, optionally preserving an explicit stable node_id."""
        ng_type = self._full_nodegraphqt_type(schema_type)
        spec = self._schema.get_node(schema_type)
        display = name or (spec.display_name if spec else schema_type)

        prev_suspend = self._suspend_backend_sync
        self._suspend_backend_sync = True
        try:
            node: SchemaNode = self.create_node(
                ng_type,
                name=display,
                pos=[float(pos[0]), float(pos[1])],
                selected=selected,
                push_undo=push_undo,
            )
            if node_id:
                old_id = node.id
                if old_id != node_id:
                    self._model.nodes.pop(old_id, None)
                    node.model.id = node_id
                    node.view.id = node_id
                    self._model.nodes[node_id] = node
        finally:
            self._suspend_backend_sync = prev_suspend

        if not self._suspend_backend_sync:
            self._backend.create_node(node.id, node.schema_type)
            for pname, pval in node.get_all_params().items():
                self._backend.set_param(node.id, pname, pval)
            self.graph_modified.emit()
        return node

    def connect_nodes(
        self,
        src_node: SchemaNode,
        src_port_name: str,
        dst_node: SchemaNode,
        dst_port_name: str,
        push_undo: bool = False,
    ) -> Tuple[bool, str]:
        """Strictly validate port data types & DAG acyclicity before connecting two ports."""
        src_port = src_node.outputs().get(src_port_name)
        dst_port = dst_node.inputs().get(dst_port_name)
        if src_port is None:
            msg = f"Output port '{src_port_name}' not found on node '{src_node.name()}'."
            self.connection_rejected.emit(msg)
            return False, msg
        if dst_port is None:
            msg = f"Input port '{dst_port_name}' not found on node '{dst_node.name()}'."
            self.connection_rejected.emit(msg)
            return False, msg

        compat, reason = LuisaNodeViewer.ports_compatible(src_port.view, dst_port.view)
        if not compat:
            self.connection_rejected.emit(reason)
            return False, reason

        if self.acyclic() and not self._viewer.acyclic_check(src_port.view, dst_port.view):
            msg = f"Cycle rejected: connecting '{src_node.name()}' -> '{dst_node.name()}' creates a loop."
            self.connection_rejected.emit(msg)
            return False, msg

        src_port.connect_to(dst_port, push_undo=push_undo, emit_signal=True)
        return True, ""

    def disconnect_nodes(
        self,
        src_node: SchemaNode,
        src_port_name: str,
        dst_node: SchemaNode,
        dst_port_name: str,
        push_undo: bool = False,
    ) -> bool:
        src_port = src_node.outputs().get(src_port_name)
        dst_port = dst_node.inputs().get(dst_port_name)
        if src_port is None or dst_port is None:
            return False
        if dst_port not in src_port.connected_ports():
            return False
        src_port.disconnect_from(dst_port, push_undo=push_undo, emit_signal=True)
        return True

    # --- Flag & Parameter synchronization with BackendBridge ---

    def set_node_param(self, node_id: str, param_name: str, value: Any, emit_backend: bool = True) -> Any:
        node = self.get_node_by_id(node_id)
        if not isinstance(node, SchemaNode):
            return value
        norm = node.set_param_local(param_name, value)
        if emit_backend and not self._suspend_backend_sync:
            self._backend.set_param(node_id, param_name, norm)
            target = node.parameter_links.get(param_name)
            if target:
                self._backend.set_param(node_id, target, node.get_param(target))
        self.param_edited.emit(node_id, param_name, norm)
        self.graph_modified.emit()
        return norm

    def set_node_bypass(self, node_id: str, bypassed: bool, emit_backend: bool = True) -> bool:
        node = self.get_node_by_id(node_id)
        if not isinstance(node, SchemaNode):
            return False
        node.set_bypass_local(bool(bypassed))
        if emit_backend and not self._suspend_backend_sync:
            self._backend.set_node_bypass(node_id, bool(bypassed))
        self.graph_modified.emit()
        self.bypass_state_changed.emit(node_id, bool(bypassed))
        return True

    def toggle_node_bypass(self, node_id: str) -> bool:
        node = self.get_node_by_id(node_id)
        if not isinstance(node, SchemaNode):
            return False
        return self.set_node_bypass(node_id, not node.is_bypassed)

    def set_display_node(self, node_id: Optional[str], emit_backend: bool = True) -> bool:
        """Globally mutually exclusive Display flag across all nodes in the graph."""
        if node_id is not None and node_id != "":
            target = self.get_node_by_id(node_id)
            if not isinstance(target, SchemaNode):
                return False
        else:
            node_id = None

        # Clear Display on all other nodes (strict global mutex)
        for n in self.all_nodes():
            if isinstance(n, SchemaNode):
                n.set_display_local(n.id == node_id)

        self._display_node_id = node_id
        if emit_backend and not self._suspend_backend_sync:
            self._backend.set_display_node(node_id or "")
        self.graph_modified.emit()
        self.display_node_changed.emit(node_id or "")
        return True

    def set_node_eval_status(self, node_id: str, status: str, message: str = "") -> None:
        node = self.get_node_by_id(node_id)
        if isinstance(node, SchemaNode):
            node.set_eval_status(status, message)

    def reset_all_eval_statuses(self) -> None:
        for n in self.all_nodes():
            if isinstance(n, SchemaNode):
                n.set_eval_status("idle", "")

    # --- Section header labels on canvas ---

    def set_section_headers(self, headers: List[Tuple[str, float, float]]) -> None:
        self.clear_section_headers()
        scene = self.viewer().scene()
        for text, x, y in headers:
            item = SectionHeaderItem(text, x, y)
            scene.addItem(item)
            self._section_headers.append(item)

    def clear_section_headers(self) -> None:
        scene = self.viewer().scene()
        for item in self._section_headers:
            if item.scene() is scene:
                scene.removeItem(item)
        self._section_headers.clear()

    def clear_all(self) -> None:
        prev = self._suspend_backend_sync
        self._suspend_backend_sync = True
        try:
            self.clear_section_headers()
            self.clear_session()
            self._display_node_id = None
        finally:
            self._suspend_backend_sync = prev
        self.refresh_zones()
        self._backend.clear()

    def sync_entire_graph_to_backend(self) -> None:
        """Push full current UI graph topology, params, bypass & display flags to active BackendBridge."""
        self._backend.clear()
        nodes = [n for n in self.all_nodes() if isinstance(n, SchemaNode)]
        for n in nodes:
            self._backend.create_node(n.id, n.schema_type)
            for pname, pval in n.get_all_params().items():
                self._backend.set_param(n.id, pname, pval)
            if n.is_bypassed:
                self._backend.set_node_bypass(n.id, True)

        # Replay all unique edges
        seen = set()
        for n in nodes:
            for out_name, out_port in n.outputs().items():
                for dst_port in out_port.connected_ports():
                    dst_node = dst_port.node()
                    edge = (n.id, out_name, dst_node.id, dst_port.name())
                    if edge not in seen:
                        seen.add(edge)
                        self._backend.connect(*edge)

        if self._display_node_id:
            self._backend.set_display_node(self._display_node_id)

    # --- Internal signal slots forwarding interactive UI edits to BackendBridge ---

    def _on_node_created(self, node) -> None:
        if self._suspend_backend_sync or not isinstance(node, SchemaNode):
            return
        self._backend.create_node(node.id, node.schema_type)
        for pname, pval in node.get_all_params().items():
            self._backend.set_param(node.id, pname, pval)
        self.graph_modified.emit()

    def _on_nodes_deleted(self, node_ids: List[str]) -> None:
        self.refresh_zones()
        if self._suspend_backend_sync:
            return
        for nid in node_ids:
            if self._display_node_id == nid:
                self._display_node_id = None
                self.display_node_changed.emit("")
            self._backend.delete_node(nid)
        self.graph_modified.emit()

    def _on_port_connected(self, in_port, out_port) -> None:
        if self._suspend_backend_sync:
            return
        # NodeGraphQt emits (in_port, out_port); guard order defensively
        if in_port.type_() == PortTypeEnum.OUT.value:
            out_port, in_port = in_port, out_port
        self._backend.connect(
            out_port.node().id,
            out_port.name(),
            in_port.node().id,
            in_port.name(),
        )
        self.graph_modified.emit()

    def _on_port_disconnected(self, in_port, out_port) -> None:
        if self._suspend_backend_sync:
            return
        if in_port.type_() == PortTypeEnum.OUT.value:
            out_port, in_port = in_port, out_port
        self._backend.disconnect(
            out_port.node().id,
            out_port.name(),
            in_port.node().id,
            in_port.name(),
        )
        self.graph_modified.emit()
