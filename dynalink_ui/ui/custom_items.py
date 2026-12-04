"""Custom NodeGraphQt QGraphicsItems for the DynaLink node graph (design/node_graph.png, dark theme).

Visual language (see design/README.md):
- Circle nodes with a stroke icon; name and note are drawn to the right of the circle.
- Geometry is teal, Dynamics is purple; every DYNAMICS node sits on a shared backdrop zone.
- DynaLink & substep is a capsule with one port dot per incoming wire.
- Wires into read-only ports (geometry feeding DynaLink) are dashed.
- Bypass fades the body, Display shades the right side, and selection adds an outline glow.
"""

from __future__ import annotations

import html
import math
from typing import List, Optional

from Qt import QtCore, QtGui, QtWidgets
from NodeGraphQt.constants import PortTypeEnum, Z_VAL_PIPE, Z_VAL_PORT
from NodeGraphQt.qgraphics.node_base import NodeItem
from NodeGraphQt.qgraphics.pipe import LivePipeItem, PipeItem
from NodeGraphQt.qgraphics.port import PortItem

from dynalink_ui.schema.loader import (
    CanvasSpec,
    CategorySpec,
    NodeSpec,
    PortSpec,
    hex_to_rgba,
)
from dynalink_ui.ui.icons import CATEGORY_DEFAULT_ICON, paint_icon
from dynalink_ui.ui.solve_indicator import SolveTab

PORT_R = 2.4          # port dot radius
SLOT_PITCH = 20.0     # distance between capsule port dots
SLOT_PAD = 14.0       # capsule end padding to first / last dot
BAND_W = 4.8          # Fetch-style input band thickness
LABEL_GAP = 8.0       # gap between node body and its name / note
WIRE_W = 1.3


def _qcolor(hex_str: str, alpha: int = 255) -> QtGui.QColor:
    r, g, b, a = hex_to_rgba(hex_str, alpha)
    return QtGui.QColor(r, g, b, a)


class LuisaPortItem(PortItem):
    """Port drawn as a small dot, an arc band on top of a circle, or a group of capsule slots."""

    def __init__(
        self,
        parent: Optional[QtWidgets.QGraphicsItem] = None,
        port_spec: Optional[PortSpec] = None,
        fill_hex: str = "#2BB585",
        wire_hex: str = "#1D9E75",
    ) -> None:
        super().__init__(parent)
        self._port_spec = port_spec
        self._data_type = port_spec.data_type if port_spec else "geometry"
        self._port_shape = port_spec.port_shape if port_spec else "circle"
        self._read_only = bool(port_spec.read_only) if port_spec else False
        self._fill_hex = fill_hex
        self._wire_hex = wire_hex
        self._is_drop_target = False
        self.paired_exit = False
        self._slot_count = 1
        self._width = 12.0
        self._height = 12.0
        self.setCacheMode(QtWidgets.QGraphicsItem.NoCache)
        self.setZValue(Z_VAL_PORT + 2)
        self.setCursor(QtCore.Qt.CrossCursor)

    # --- properties used by pipes / controller ---

    @property
    def data_type(self) -> str:
        return self._data_type

    @property
    def port_shape(self) -> str:
        return self._port_shape

    @property
    def read_only(self) -> bool:
        return self._read_only

    @property
    def fill_hex(self) -> str:
        return self._fill_hex

    @property
    def wire_hex(self) -> str:
        return self._wire_hex

    @property
    def is_slot_group(self) -> bool:
        node = self.parentItem()
        return (isinstance(node, LuisaNodeItem) and node.is_capsule and
                self.port_type == PortTypeEnum.IN.value and self._port_shape != "side")

    @property
    def slot_count(self) -> int:
        return self._slot_count

    def set_drop_target(self, enabled: bool) -> None:
        if self._is_drop_target != enabled:
            self._is_drop_target = enabled
            self.update()

    def set_geometry(self, width: float, height: float, slot_count: int = 1) -> None:
        self.prepareGeometryChange()
        self._width, self._height = width, height
        self._slot_count = max(1, slot_count)

    def boundingRect(self) -> QtCore.QRectF:
        return QtCore.QRectF(0.0, 0.0, self._width, self._height)

    # --- wire attachment points ---

    def _slot_local(self, index: int) -> QtCore.QPointF:
        return QtCore.QPointF(SLOT_PITCH / 2.0 + SLOT_PITCH * index, self._height / 2.0)

    def attach_scene_pos(self, pipe=None) -> QtCore.QPointF:
        """Scene point where a wire meets this port (per-wire slot on capsules, top of band on Fetch)."""
        if self.is_slot_group:
            idx = 0
            if pipe is not None and pipe in self.connected_pipes:
                idx = self.connected_pipes.index(pipe)
            return self.mapToScene(self._slot_local(min(idx, self._slot_count - 1)))
        if self._port_shape == "band" or self.paired_exit:
            return self.mapToScene(QtCore.QPointF(self._width / 2.0, 0.0))
        return self.mapToScene(self.boundingRect().center())

    def center_scene_pos(self) -> QtCore.QPointF:
        return self.attach_scene_pos()

    # --- relayout capsule when wires are added / removed ---

    def add_pipe(self, pipe) -> None:
        super().add_pipe(pipe)
        self._notify_node()

    def remove_pipe(self, pipe) -> None:
        super().remove_pipe(pipe)
        self._notify_node()

    def _notify_node(self) -> None:
        node = self.parentItem()
        if isinstance(node, LuisaNodeItem) and node.is_capsule:
            node.relayout_capsule()

    # --- painting ---

    def paint(self, painter: QtGui.QPainter, option, widget) -> None:
        if self.paired_exit and not (self._hovered or self._is_drop_target):
            return
        painter.save()
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        fill = _qcolor(self._wire_hex)
        if self._hovered or self._is_drop_target:
            fill = fill.lighter(135)
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(fill)

        if self.is_slot_group:
            n_wired = len(self.connected_pipes)
            for i in range(self._slot_count):
                c = self._slot_local(i)
                if i < n_wired:
                    painter.setPen(QtCore.Qt.NoPen)
                    painter.setBrush(fill)
                else:
                    painter.setPen(QtGui.QPen(fill, 1.0))
                    painter.setBrush(QtCore.Qt.NoBrush)
                r = PORT_R + (0.8 if self._hovered else 0.0)
                painter.drawEllipse(c, r, r)
        elif self._port_shape == "band":
            node = self.parentItem()
            node_r = node.body_radius if isinstance(node, LuisaNodeItem) else 16.0
            band_r = node_r + 0.5 + BAND_W / 2.0
            center = self.mapFromParent(QtCore.QPointF(node_r, node_r)) if isinstance(node, LuisaNodeItem) else QtCore.QPointF(self._width / 2.0, band_r)
            pen = QtGui.QPen(fill, BAND_W + (0.8 if self._hovered else 0.0))
            pen.setCapStyle(QtCore.Qt.RoundCap)
            painter.setPen(pen)
            painter.setBrush(QtCore.Qt.NoBrush)
            rect = QtCore.QRectF(center.x() - band_r, center.y() - band_r, 2 * band_r, 2 * band_r)
            half = 24.5
            painter.drawArc(rect, int((90 - half) * 16), int(2 * half * 16))
        else:
            c = self.boundingRect().center()
            r = PORT_R + (0.9 if self._hovered else 0.0)
            if self._port_shape == "side" and not self.connected_pipes:
                painter.setPen(QtGui.QPen(fill, 1.0))
                painter.setBrush(QtCore.Qt.NoBrush)
            painter.drawEllipse(c, r, r)
        if self._is_drop_target and self._port_shape != "band":
            center = self._slot_local(0) if self.is_slot_group else self.boundingRect().center()
            painter.setPen(QtGui.QPen(_qcolor(self._fill_hex).lighter(160), 1.4))
            painter.setBrush(QtCore.Qt.NoBrush)
            painter.drawEllipse(center, 5.0, 5.0)
        painter.restore()


def _wire_pen(color: QtGui.QColor, width: float, dashed: bool, length: float = 0.0) -> QtGui.QPen:
    pen = QtGui.QPen(color, width)
    pen.setCapStyle(QtCore.Qt.RoundCap if not dashed else QtCore.Qt.FlatCap)
    if dashed:
        pen.setDashPattern([5.0 / width, 4.0 / width])
        if length > 0.0:
            # Land within a dash at the inlet, even if the total curve length changes.
            pen.setDashOffset(((2.5 - length) % 9.0) / width)
    return pen


def _port_attach(port, pipe=None) -> QtCore.QPointF:
    if isinstance(port, LuisaPortItem):
        return port.attach_scene_pos(pipe)
    r = port.boundingRect()
    return port.scenePos() + QtCore.QPointF(r.width() / 2.0, r.height() / 2.0)


def _vertical_s_curve(p_out: QtCore.QPointF, p_in: QtCore.QPointF) -> QtGui.QPainterPath:
    path = QtGui.QPainterPath(p_out)
    dx = p_in.x() - p_out.x()
    dy = p_in.y() - p_out.y()
    if abs(dx) < 1.5 and dy > 0.0:
        path.lineTo(p_in)
    else:
        ctrl_y = max(38.0, abs(dy) * 0.50)
        path.cubicTo(
            QtCore.QPointF(p_out.x(), p_out.y() + ctrl_y),
            QtCore.QPointF(p_in.x(), p_in.y() - ctrl_y),
            p_in,
        )
    return path


class LuisaPipeItem(PipeItem):
    """Vertical S-curve wire colored by its source port; dashed when it feeds a read-only port."""

    def __init__(self, input_port=None, output_port=None) -> None:
        self._wire_hex = "#1D9E75"
        super().__init__(input_port, output_port)
        self.setCacheMode(QtWidgets.QGraphicsItem.NoCache)
        self.setZValue(Z_VAL_PIPE)
        if getattr(self, "_dir_pointer", None) is not None:
            self._dir_pointer.setVisible(False)

    def _draw_direction_pointer(self) -> None:
        if getattr(self, "_dir_pointer", None) is not None:
            self._dir_pointer.setVisible(False)

    @property
    def is_dashed(self) -> bool:
        return isinstance(self._input_port, LuisaPortItem) and self._input_port.read_only

    def _resolve_wire_color(self) -> QtGui.QColor:
        port = self._output_port or self._input_port
        if isinstance(port, LuisaPortItem):
            self._wire_hex = port.wire_hex
        base = _qcolor(self._wire_hex)
        return base.lighter(130) if (self._active or self._highlight) else base

    def _apply_pen(self, width: float) -> None:
        dashed = self.is_dashed
        self.setPen(_wire_pen(self._resolve_wire_color(), width, dashed, self.path().length() if dashed else 0.0))
        self.update()

    def reset(self) -> None:
        self._active = False
        self._highlight = False
        self._apply_pen(WIRE_W)

    def activate(self) -> None:
        self._active = True
        self._apply_pen(WIRE_W + 0.6)

    def highlight(self) -> None:
        self._highlight = True
        self._apply_pen(WIRE_W + 0.4)

    def draw_path(self, start_port, end_port=None, cursor_pos=None) -> None:
        if not start_port:
            return
        pos1 = _port_attach(start_port, self)
        if cursor_pos is not None:
            pos2 = cursor_pos
        elif end_port is not None:
            pos2 = _port_attach(end_port, self)
        else:
            return

        if self._input_port and self._output_port:
            visible = all([
                self._input_port.isVisible(),
                self._output_port.isVisible(),
                self._input_port.node.isVisible(),
                self._output_port.node.isVisible(),
            ])
            self.setVisible(visible)
            if not visible:
                return

        if start_port.port_type == PortTypeEnum.OUT.value:
            p_out, p_in = pos1, pos2
        else:
            p_out, p_in = pos2, pos1
        self.setPath(_vertical_s_curve(p_out, p_in))
        self.reset()

    def paint(self, painter: QtGui.QPainter, option, widget) -> None:
        painter.save()
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        width = WIRE_W + (0.5 if (self._active or self._highlight) else 0.0)
        dashed = self.is_dashed
        painter.setPen(_wire_pen(self._resolve_wire_color(), width, dashed, self.path().length() if dashed else 0.0))
        painter.setBrush(QtCore.Qt.NoBrush)
        painter.drawPath(self.path())
        painter.restore()


class LuisaLivePipeItem(LivePipeItem):
    """Live drag-connection preview wire with valid / invalid feedback."""

    def __init__(self) -> None:
        super().__init__()
        self.setCacheMode(QtWidgets.QGraphicsItem.NoCache)
        if getattr(self, "_dir_pointer", None) is not None:
            self._dir_pointer.setVisible(False)
        self._invalid = False
        self._wire_hex = "#1D9E75"

    def set_invalid(self, invalid: bool) -> None:
        if self._invalid != invalid:
            self._invalid = invalid
            self.update()

    def draw_index_pointer(self, start_port, cursor_pos, color=None) -> None:
        self.draw_path(start_port, cursor_pos=cursor_pos)

    def draw_path(self, start_port, end_port=None, cursor_pos=None, color=None) -> None:
        # NodeGraphQt passes a pointer color. This preview paints its own wire.
        if not start_port:
            return
        if isinstance(start_port, LuisaPortItem):
            self._wire_hex = start_port.wire_hex
        pos1 = _port_attach(start_port)
        pos2 = cursor_pos if cursor_pos is not None else (_port_attach(end_port) if end_port else pos1)
        if start_port.port_type == PortTypeEnum.OUT.value:
            p_out, p_in = pos1, pos2
        else:
            p_out, p_in = pos2, pos1
        self.setPath(_vertical_s_curve(p_out, p_in))

    def paint(self, painter: QtGui.QPainter, option, widget) -> None:
        painter.save()
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        if self._invalid:
            pen = QtGui.QPen(QtGui.QColor("#E5484D"), 2.0, QtCore.Qt.DashLine)
        else:
            pen = QtGui.QPen(_qcolor(self._wire_hex).lighter(125), 1.8)
        pen.setCapStyle(QtCore.Qt.RoundCap)
        painter.setPen(pen)
        painter.setBrush(QtCore.Qt.NoBrush)
        painter.drawPath(self.path())
        painter.restore()


class LuisaNodeItem(NodeItem):
    """Circle or capsule node with separate selection, Bypass, and Display treatments."""

    def __init__(self, name: str = "node", parent=None) -> None:
        super().__init__(name, parent)
        self.setAcceptHoverEvents(True)
        self.setCacheMode(QtWidgets.QGraphicsItem.NoCache)
        self.setFlag(QtWidgets.QGraphicsItem.ItemSendsGeometryChanges, True)
        self._icon_item.setVisible(False)
        self._x_item.setVisible(False)

        self._node_spec: Optional[NodeSpec] = None
        self._category_spec: Optional[CategorySpec] = None
        self._canvas_spec: CanvasSpec = CanvasSpec()
        self._shape = "circle"
        self._icon_name = ""

        self._target_w: float = 32.0
        self._target_h: float = 32.0
        self._width = self._target_w
        self._height = self._target_h

        self._bypass_active = False
        self._display_active = False
        self._eval_status = "idle"              # "idle" | "running" | "done" | "error"
        self._error_message = ""

        title_font = QtGui.QFont("Segoe UI", 9)
        title_font.setPixelSize(12)
        self._text_item.setFont(title_font)
        self._text_item.setDefaultTextColor(_qcolor(self._canvas_spec.title_color))
        self._text_item.document().setDocumentMargin(0.0)

        self._subtitle_item = QtWidgets.QGraphicsSimpleTextItem("", self)
        sub_font = QtGui.QFont("Segoe UI", 9)
        sub_font.setPixelSize(12)
        self._subtitle_item.setFont(sub_font)
        self._subtitle_item.setBrush(QtGui.QBrush(_qcolor(self._canvas_spec.note_color)))

    # --- configuration ---

    def configure_from_spec(self, node_spec: NodeSpec, category_spec: CategorySpec, canvas_spec: CanvasSpec) -> None:
        self._node_spec = node_spec
        self._category_spec = category_spec
        self._canvas_spec = canvas_spec
        self._shape = node_spec.shape
        self._icon_name = node_spec.icon or CATEGORY_DEFAULT_ICON.get(node_spec.category, "circle")
        self._target_w = float(node_spec.size[0])
        self._target_h = float(node_spec.size[1])
        self._width, self._height = self._target_w, self._target_h
        self._text_item.setDefaultTextColor(_qcolor(canvas_spec.title_color))
        self._subtitle_item.setText(node_spec.subtitle)
        self._subtitle_item.setBrush(QtGui.QBrush(_qcolor(category_spec.subtitle_color)))
        self._properties["color"] = hex_to_rgba(category_spec.node_color)
        self._properties["border_color"] = hex_to_rgba(category_spec.border_color)
        self._update_tooltip()
        self.draw_node()

    @property
    def category(self) -> str:
        return self._node_spec.category if self._node_spec else ""

    @property
    def zone(self) -> str:
        if self._node_spec and self._node_spec.zone is not None:
            return self._node_spec.zone
        return self.category

    @property
    def is_capsule(self) -> bool:
        return self._shape == "capsule"

    @property
    def body_radius(self) -> float:
        return min(self._width, self._height) / 2.0

    @property
    def icon_name(self) -> str:
        return self._icon_name

    def set_icon_name(self, name: str) -> None:
        if name and name != self._icon_name:
            self._icon_name = name
            self.update()

    # --- flags & status ---

    @property
    def bypass_active(self) -> bool:
        return self._bypass_active

    def set_bypass_active(self, active: bool) -> None:
        if self._bypass_active != bool(active):
            self._bypass_active = bool(active)
            self._update_tooltip()
            self.update()

    @property
    def display_active(self) -> bool:
        return self._display_active

    def set_display_active(self, active: bool) -> None:
        if self._display_active != bool(active):
            self._display_active = bool(active)
            self._update_tooltip()
            self.update()

    @property
    def eval_status(self) -> str:
        return self._eval_status

    def set_eval_status(self, status: str, message: str = "") -> None:
        self._eval_status = status
        self._error_message = message if status == "error" else ""
        self._update_tooltip()
        self.update()

    # --- size & layout ---

    def boundingRect(self) -> QtCore.QRectF:
        return QtCore.QRectF(-6.0, -6.0, self._width + 12.0, self._height + 12.0)

    def shape(self) -> QtGui.QPainterPath:
        body = QtCore.QRectF(0.5, 0.5, self._width - 1.0, self._height - 1.0)
        path = QtGui.QPainterPath()
        if self.is_capsule:
            radius = body.height() / 2.0
            path.addRoundedRect(body, radius, radius)
        else:
            path.addEllipse(body)
        return path

    def calc_size(self, add_w: float = 0.0, add_h: float = 0.0):
        return self._width, self._height

    def _set_base_size(self, add_w: float = 0.0, add_h: float = 0.0) -> None:
        if not self.is_capsule:
            self._width, self._height = self._target_w, self._target_h

    def auto_switch_mode(self) -> None:
        return

    def align_label(self, h_offset: float = 0.0, v_offset: float = 0.0) -> None:
        x = self._width + LABEL_GAP + (8.0 if self.is_capsule else 0.0)
        cy = self._height / 2.0
        title_h = self._text_item.boundingRect().height()
        if self._subtitle_item.text():
            sub_h = self._subtitle_item.boundingRect().height()
            self._text_item.setPos(x, cy - 7.5 - title_h / 2.0)
            self._subtitle_item.setPos(x, cy + 8.0 - sub_h / 2.0)
        else:
            self._text_item.setPos(x, cy - title_h / 2.0)

    def align_icon(self, h_offset: float = 0.0, v_offset: float = 0.0) -> None:
        self._icon_item.setVisible(False)

    def _visible_ports(self, ports) -> List[LuisaPortItem]:
        return [p for p in ports if p.isVisible() and isinstance(p, LuisaPortItem)]

    def _layout_circle_ports(self) -> None:
        r = self.body_radius
        cx, cy = self._width / 2.0, self._height / 2.0
        for ports, sign in ((self._visible_ports(self.inputs), -1.0), (self._visible_ports(self.outputs), 1.0)):
            n = len(ports)
            for idx, p in enumerate(ports):
                if p.port_shape == "band":
                    band_r = r + 0.5 + BAND_W / 2.0
                    w = 2.0 * band_r * math.sin(math.radians(24.5)) + BAND_W + 2.0
                    p.set_geometry(w, 10.0)
                    top = cy - band_r - BAND_W / 2.0
                    p.setPos(cx - w / 2.0, top)
                    continue
                p.set_geometry(12.0, 12.0)
                dx = (idx - (n - 1) / 2.0) * 12.0
                dy = math.sqrt(max(r * r - dx * dx, 0.0)) + PORT_R
                p.setPos(cx + dx - 6.0, cy + sign * dy - 6.0)

    def relayout_capsule(self) -> None:
        """Resize the capsule so each incoming wire gets its own dot, then redraw attached wires."""
        if not self.is_capsule:
            return
        all_ins = self._visible_ports(self.inputs)
        all_outs = self._visible_ports(self.outputs)
        side_layout = any(port.port_shape == "side" and port.connected_pipes
                         for port in all_ins + all_outs)
        if side_layout:
            # Put both read-only inputs at the left of the top rim. The wire
            # reaches its dot before entering the painted capsule body.
            ins = sorted(all_ins, key=lambda port: (not port.read_only, port.port_shape == "side"))
        else:
            ins = [port for port in all_ins if port.port_shape != "side"]
        counts = [max(1, len(p.connected_pipes)) for p in ins]
        total = max(1, sum(counts))
        new_w = max(self._target_h * 2.0, 2.0 * SLOT_PAD + SLOT_PITCH * (total - 1))
        if new_w != self._width:
            self.prepareGeometryChange()
            self._width = new_w
        self._height = self._target_h
        x = SLOT_PAD - SLOT_PITCH / 2.0
        for p, k in zip(ins, counts):
            if side_layout and not p.is_slot_group:
                p.set_geometry(12.0, 12.0)
                p.setPos(x + SLOT_PITCH / 2.0 - 6.0, -6.0)
            else:
                p.set_geometry(SLOT_PITCH * k, self._height, k)
                p.setPos(x, -self._height / 2.0 if side_layout else 0.0)
            x += SLOT_PITCH * k
        outs = all_outs if side_layout else [port for port in all_outs if port.port_shape != "side"]
        paired = {port.name: port for port in ins if port.slot_count == 1}
        for idx, p in enumerate(outs):
            p.set_geometry(12.0, 12.0)
            mate = paired.get(p.name)
            cx = (mate.x() + mate.boundingRect().center().x() if mate else
                  self._width * (idx + 1) / (len(outs) + 1))
            p.paired_exit = mate is not None
            if p.paired_exit:
                p.setPos(cx - 6.0, self._height)
            else:
                p.setPos(cx - 6.0, self._height - 6.0 if side_layout else self._height + PORT_R - 5.0)
        if not side_layout:
            for ports, y in ((all_ins, -6.0), (all_outs, self._height - 6.0)):
                for port in (p for p in ports if p.port_shape == "side"):
                    port.set_geometry(12.0, 12.0)
                    radius = self._height / 2.0
                    cx = radius if port.data_type == "geometry" else self._width - radius
                    port.setPos(cx - 6.0, y)
        self.align_label()
        for p in all_ins + all_outs:
            for pipe in list(p.connected_pipes):
                if pipe.input_port is not None and pipe.output_port is not None:
                    pipe.draw_path(pipe.input_port, pipe.output_port)
        self.update()
        self._notify_zone()

    def draw_node(self) -> None:
        for _port, text in self._input_items.items():
            text.setVisible(False)
        for _port, text in self._output_items.items():
            text.setVisible(False)
        self._icon_item.setVisible(False)
        self._x_item.setVisible(False)
        self._set_base_size()
        if self.is_capsule:
            self.relayout_capsule()
        else:
            self._layout_circle_ports()
            self.align_label()
        self.update()

    def post_init(self, viewer=None, pos=None) -> None:
        self.draw_node()
        if pos:
            self.xy_pos = pos

    def add_luisa_port(self, port_spec: PortSpec, port_type: str, fill_hex: str, wire_hex: str) -> LuisaPortItem:
        port = LuisaPortItem(self, port_spec=port_spec, fill_hex=fill_hex, wire_hex=wire_hex)
        port.name = port_spec.name
        port.port_type = port_type
        port.multi_connection = bool(port_spec.multi_input) if port_type == PortTypeEnum.IN.value else True
        port.display_name = False
        port.locked = False
        return self._add_port(port)

    # --- backdrop zone notifications ---

    def itemChange(self, change, value):
        result = super().itemChange(change, value)
        if change == QtWidgets.QGraphicsItem.ItemPositionHasChanged:
            self._notify_zone()
        return result

    def _notify_zone(self) -> None:
        scene = self.scene()
        zones = getattr(scene, "category_zones", None) if scene is not None else None
        if zones and self.zone in zones:
            zones[self.zone].recompute()

    # --- painting ---

    def _highlight_color(self) -> QtGui.QColor:
        cat = self._category_spec
        return _qcolor(cat.selected_border_color if cat else "#5DD3A8").lighter(112)

    def _colors(self):
        cat = self._category_spec
        fill = _qcolor(cat.node_color if cat else "#14342B")
        stroke = _qcolor(cat.border_color if cat else "#1D9E75")
        width = 1.5
        if self.selected:
            stroke = self._highlight_color()
            width = 2.0
        if self._eval_status == "error":
            stroke, width = _qcolor(self._canvas_spec.error_border), 2.0
        elif self._eval_status == "running":
            stroke, width = _qcolor(self._canvas_spec.running_border), 1.8
        return fill, stroke, width

    def _display_fill(self, body: QtCore.QRectF, fill: QtGui.QColor) -> QtGui.QLinearGradient:
        accent = self._highlight_color()
        gradient = QtGui.QLinearGradient(
            body.left(), body.center().y(), body.right(), body.center().y(),
        )
        for position, balance in ((0.0, 0.08), (0.24, 0.22), (0.45, 0.42), (0.64, 0.71), (0.84, 0.92)):
            gradient.setColorAt(position, QtGui.QColor.fromRgbF(
                fill.redF() + (accent.redF() - fill.redF()) * balance,
                fill.greenF() + (accent.greenF() - fill.greenF()) * balance,
                fill.blueF() + (accent.blueF() - fill.blueF()) * balance,
            ))
        gradient.setColorAt(1.0, accent)
        return gradient

    def paint(self, painter: QtGui.QPainter, option, widget) -> None:
        painter.save()
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        fill, stroke, width = self._colors()
        path = self.shape()

        painter.setOpacity(painter.opacity() * (0.33 if self._bypass_active else 1.0))
        if self.selected:
            cat = self._category_spec
            glow = _qcolor(cat.selected_border_color if cat else "#5DD3A8")
            painter.setBrush(QtCore.Qt.NoBrush)
            for spread, alpha in ((10.0, 23), (7.0, 42), (4.0, 94)):
                glow.setAlpha(alpha)
                painter.setPen(QtGui.QPen(glow, spread))
                painter.drawPath(path)
        painter.setBrush(self._display_fill(path.boundingRect(), fill) if self._display_active else fill)
        painter.setPen(QtGui.QPen(stroke, width))
        painter.drawPath(path)
        if not self.is_capsule:
            paint_icon(
                painter,
                self._icon_name,
                path.boundingRect().center(),
                self._width * 17.0 / 32.0,
                self._canvas_spec.icon_color,
            )

        painter.restore()

    def _update_tooltip(self) -> None:
        ntype = self._node_spec.type if self._node_spec else self.type_
        lines = [f"<b>{html.escape(self.name)}</b> <span style='color:#9AA09A'>({html.escape(ntype)})</span>"]
        flags = []
        if self._bypass_active:
            flags.append("<span style='color:#E7CD2F'><b>BYPASS</b></span>")
        if self._display_active:
            flags.append("<span style='color:#00ADF0'><b>DISPLAY</b></span>")
        if flags:
            lines.append("Flags: " + " · ".join(flags))
        lines.append("<span style='color:#8E918C'>Hold left click: Bypass · Right click: Display</span>")
        if self._eval_status == "running":
            lines.append("<span style='color:#F0A830'>Status: Evaluating...</span>")
        elif self._eval_status == "error" and self._error_message:
            esc_err = html.escape(self._error_message).replace("\n", "<br/>")
            lines.append(f"<span style='color:#E5484D'><b>Error:</b></span><br/><pre style='margin:2px 0;'>{esc_err}</pre>")
        self.setToolTip("<br/>".join(lines))


class CategoryZoneItem(QtWidgets.QGraphicsPathItem):
    """Backdrop behind all nodes of one category, with a chamfered bottom-right corner and a label."""

    PAD = 18.0

    def __init__(self, category: str, color_hex: str, label: str) -> None:
        super().__init__()
        self._category = category
        color = _qcolor(color_hex)
        fill = QtGui.QColor(color)
        fill.setAlphaF(0.10)
        edge = QtGui.QColor(color)
        edge.setAlphaF(0.55)
        self.setBrush(fill)
        pen = QtGui.QPen(edge, 0.8)
        pen.setJoinStyle(QtCore.Qt.RoundJoin)
        self.setPen(pen)
        self.setZValue(-20.0)
        self.setAcceptedMouseButtons(QtCore.Qt.NoButton)
        self.setFlag(QtWidgets.QGraphicsItem.ItemIsSelectable, False)

        self._label = QtWidgets.QGraphicsSimpleTextItem(label, self)
        font = QtGui.QFont("Segoe UI", 9)
        font.setPixelSize(12)
        self._label.setFont(font)
        self._label.setBrush(QtGui.QBrush(QtGui.QColor("#8E918C")))
        self._clock = None
        if category == "DYNAMICS":
            self._label.hide()
            self._clock = QtWidgets.QGraphicsProxyWidget(self)
            self._clock.setWidget(SolveTab(label.partition(" / ")[0], accent=color))
            self._clock.setAcceptedMouseButtons(QtCore.Qt.NoButton)
            self._clock.hide()
            self.setToolTip(label)

    @property
    def category(self) -> str:
        return self._category

    def set_solving(self, solving: bool) -> None:
        if self._clock is not None:
            self._clock.widget().set_solving(solving)

    def recompute(self) -> None:
        scene = self.scene()
        if scene is None:
            return
        rect = QtCore.QRectF()
        for item in scene.items():
            if isinstance(item, LuisaNodeItem) and item.zone == self._category and item.isVisible():
                r = item.sceneBoundingRect()
                # include the external label so text never sticks out of the zone
                r = r.united(item.mapRectToScene(item.childrenBoundingRect()))
                rect = r if rect.isNull() else rect.united(r)
        if rect.isNull():
            self.setPath(QtGui.QPainterPath())
            self._label.setVisible(False)
            if self._clock is not None:
                self._clock.hide()
            return
        rect = rect.adjusted(-self.PAD, -self.PAD, self.PAD, self.PAD)
        cx, cy = rect.width() * 0.31, rect.height() * 0.31
        poly = QtGui.QPolygonF([
            rect.topLeft(),
            rect.topRight(),
            QtCore.QPointF(rect.right(), rect.bottom() - cy),
            QtCore.QPointF(rect.right() - cx, rect.bottom()),
            rect.bottomLeft(),
        ])
        path = QtGui.QPainterPath()
        path.addPolygon(poly)
        path.closeSubpath()
        self.setPath(path)
        if self._clock is not None:
            self._clock.setPos(rect.left(), rect.top() - self._clock.widget().height() + 1)
            self._clock.show()
        else:
            lb = self._label.boundingRect()
            self._label.setPos(rect.right() - lb.width(), rect.top() - lb.height() - 10.0)
            self._label.show()


class SectionHeaderItem(QtWidgets.QGraphicsSimpleTextItem):
    """Free canvas label (e.g. 'Geometry / no time integration · ...')."""

    def __init__(self, text: str, x: float, y: float, parent=None) -> None:
        super().__init__(text, parent)
        font = QtGui.QFont("Segoe UI", 9)
        font.setPixelSize(12)
        self.setFont(font)
        self.setBrush(QtGui.QBrush(QtGui.QColor("#8E918C")))
        self.setPos(x, y)
        self.setZValue(-10.0)
        self.setFlag(QtWidgets.QGraphicsItem.ItemIsSelectable, False)
        self.setFlag(QtWidgets.QGraphicsItem.ItemIsMovable, False)
        self.setAcceptedMouseButtons(QtCore.Qt.NoButton)
