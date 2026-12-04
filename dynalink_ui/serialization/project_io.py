"""Lossless .json project serialization (nodes, pos, connections, params, Bypass, Display, zoom & view center)."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6 import QtCore

from dynalink_ui.animation import Keyframe
from dynalink_ui.schema import ParamSpec
from dynalink_ui.ui.graph_controller import Dynalink, SchemaNode


_LEGACY_PARTICLE_NODE_NAMES = {
    "dyn.flock": {"pop flock", "pop_flock"},
    "dyn.wander": {"pop wander", "pop_wander"},
}


def _json_safe(val: Any) -> Any:
    if isinstance(val, tuple):
        return [_json_safe(v) for v in val]
    if isinstance(val, list):
        return [_json_safe(v) for v in val]
    if isinstance(val, dict):
        return {str(k): _json_safe(v) for k, v in val.items()}
    return val


def serialize_project(graph: Dynalink) -> Dict[str, Any]:
    """Export complete graph topology, parameters, Bypass/Display flags, section headers, and camera state."""
    nodes_data: List[Dict[str, Any]] = []
    connections_data: List[Dict[str, str]] = []
    seen_edges = set()

    selected_ids: List[str] = []
    for node in graph.all_nodes():
        if not isinstance(node, SchemaNode):
            continue
        x, y = node.pos()
        if node.selected():
            selected_ids.append(node.id)
        entry: Dict[str, Any] = {
            "id": node.id,
            "type": node.schema_type,
            "name": node.name(),
            "pos": [float(x), float(y)],
            "bypass": bool(node.is_bypassed),
            "params": _json_safe(node.get_all_params()),
        }
        spec = node.schema_spec
        if spec is not None and node.icon and node.icon != spec.icon:
            entry["icon"] = node.icon
        if node.custom_groups:
            entry["custom_parameter_groups"] = list(node.custom_groups)
        if node.parameter_tabs:
            entry["parameter_tabs"] = list(node.parameter_tabs)
        if node.custom_params:
            entry["custom_parameters"] = [_json_safe(asdict(param)) for param in node.custom_params]
        if node.parameter_links:
            entry["parameter_links"] = node.parameter_links
        if node.keyframes:
            entry["keyframes"] = {name: [asdict(key) for key in keys] for name, keys in node.keyframes.items()}
        nodes_data.append(entry)
        for out_name, out_port in node.outputs().items():
            for dst_port in out_port.connected_ports():
                dst_node = dst_port.node()
                key = (node.id, out_name, dst_node.id, dst_port.name())
                if key not in seen_edges:
                    seen_edges.add(key)
                    connections_data.append({
                        "src_id": node.id,
                        "src_port": out_name,
                        "dst_id": dst_node.id,
                        "dst_port": dst_port.name(),
                    })

    # Capture viewer zoom and scene center coordinates losslessly
    viewer = graph.viewer()
    zoom = float(viewer.get_zoom())
    center_pt = viewer.mapToScene(viewer.viewport().rect().center())
    view_center = [float(center_pt.x()), float(center_pt.y())]

    headers = [
        {"text": h.text(), "pos": [float(h.pos().x()), float(h.pos().y())]}
        for h in getattr(graph, "_section_headers", [])
    ]

    payload = {
        "project_version": "1.0",
        "schema_version": graph.schema.schema_version,
        "view": {
            "zoom": zoom,
            "center": view_center,
        },
        "display_node_id": graph.display_node_id,
        "selected_node_ids": selected_ids,
        "section_headers": headers,
        "nodes": nodes_data,
        "connections": connections_data,
    }
    if graph.timeline_settings:
        payload["timeline"] = dict(graph.timeline_settings)
    return payload


def deserialize_project(graph: Dynalink, data: Dict[str, Any]) -> Dict[str, SchemaNode]:
    """Losslessly restore nodes, positions, connections, params, Bypass, Display, and viewport state."""
    graph.clear_all()
    timeline = data.get("timeline")
    graph.timeline_settings = {}
    if isinstance(timeline, dict):
        graph.timeline_settings.update({
            key: value for key, value in timeline.items()
            if key in ("first", "last", "frame", "fps") and type(value) is int and 1 <= value <= 10000
        })
        if isinstance(timeline.get("loop"), bool):
            graph.timeline_settings["loop"] = timeline["loop"]
        time_inc = timeline.get("time_inc", timeline.get("time_ink"))
        if isinstance(time_inc, bool):
            graph.timeline_settings["time_inc"] = time_inc
    prev_suspend = graph._suspend_backend_sync
    graph._suspend_backend_sync = True

    created: Dict[str, SchemaNode] = {}
    try:
        for nd in data.get("nodes", []):
            nid = str(nd["id"])
            ntype = str(nd["type"])
            name = nd.get("name")
            if isinstance(name, str) and name.casefold() in _LEGACY_PARTICLE_NODE_NAMES.get(ntype, ()):
                name = None
            pos = nd.get("pos", [0.0, 0.0])
            node = graph.create_schema_node(
                ntype,
                name=name,
                pos=(float(pos[0]), float(pos[1])),
                node_id=nid,
                selected=False,
                push_undo=False,
            )
            tabs = set(nd.get("parameter_tabs", ()))
            for label in nd.get("custom_parameter_groups", ()):
                if label in tabs:
                    node.add_parameter_tab(label)
                else:
                    node.add_parameter_group(label)
            for definition in nd.get("custom_parameters", ()):
                node.add_custom_parameter(ParamSpec(**definition))
            for pname, pval in nd.get("params", {}).items():
                node.set_param_local(pname, pval)
            for source, target in nd.get("parameter_links", {}).items():
                node.bind_parameter(source, target)
            for name, keys in nd.get("keyframes", {}).items():
                for key in keys:
                    node.set_keyframe(name, Keyframe(**key))
            node.set_bypass_local(bool(nd.get("bypass", False)))
            if nd.get("icon"):
                node.set_icon(str(nd["icon"]))
            created[nid] = node

        for conn in data.get("connections", []):
            src_node = created.get(str(conn["src_id"]))
            dst_node = created.get(str(conn["dst_id"]))
            if src_node is not None and dst_node is not None:
                graph.connect_nodes(
                    src_node,
                    str(conn["src_port"]),
                    dst_node,
                    str(conn["dst_port"]),
                    push_undo=False,
                )

        # Restore global Display mutex
        disp_id = data.get("display_node_id")
        if disp_id and str(disp_id) in created:
            graph.set_display_node(str(disp_id), emit_backend=False)
        else:
            graph.set_display_node(None, emit_backend=False)

        # Restore canvas section headers if saved
        headers = [
            (str(h["text"]), float(h["pos"][0]), float(h["pos"][1]))
            for h in data.get("section_headers", [])
        ]
        if headers:
            graph.set_section_headers(headers)

        # Restore selection state
        sel_ids = set(str(x) for x in data.get("selected_node_ids", []))
        for nid, node in created.items():
            node.set_selected(nid in sel_ids)
    finally:
        graph._suspend_backend_sync = prev_suspend
    graph.refresh_zones()

    # Synchronize full restored state to active BackendBridge cleanly in deterministic order
    graph.sync_entire_graph_to_backend()

    # Restore zoom and view center
    view_cfg = data.get("view")
    if isinstance(view_cfg, dict):
        viewer = graph.viewer()
        viewer.reset_zoom()
        zoom = float(view_cfg.get("zoom", 0.0))
        if abs(zoom) > 1e-4:
            viewer.set_zoom(zoom)
        center = view_cfg.get("center")
        if isinstance(center, (list, tuple)) and len(center) == 2:
            cx, cy = float(center[0]), float(center[1])
            sr = viewer._scene_range
            dx = cx - sr.center().x()
            dy = cy - sr.center().y()
            viewer._scene_range.translate(dx, dy)
            viewer._update_scene()

    return created


def save_project(graph: Dynalink, path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = serialize_project(graph)
    p.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return p


def load_project(graph: Dynalink, path: str | Path) -> Dict[str, SchemaNode]:
    p = Path(path)
    data = json.loads(p.read_text(encoding="utf-8"))
    return deserialize_project(graph, data)
