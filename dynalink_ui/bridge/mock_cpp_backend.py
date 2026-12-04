"""Pure-Python MockCppBackend for UI/protocol validation & fault injection."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from dynalink_ui.bridge.base import BackendBridge, normalize_param_value
from dynalink_ui.schema.loader import NodeSchemaRegistry



def _gradient_image(frame: int, depth: int):
    """A small animated test card, so the image path works without a GPU engine."""
    import numpy as np
    from PySide6.QtGui import QImage

    h, w = 180, 320
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    phase = 0.05 * frame
    rgb = np.stack([0.5 + 0.5 * np.sin(x / 40 + phase),
                    0.5 + 0.5 * np.sin(y / 30 - phase),
                    np.full_like(x, min(1.0, 0.2 * depth))], axis=-1)
    data = np.ascontiguousarray((255 * rgb).astype(np.uint8))
    return QImage(data.data, w, h, data.strides[0], QImage.Format.Format_RGB888).copy()


@dataclass
class CallRecord:
    method: str
    args: Tuple[Any, ...]
    kwargs: Dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.perf_counter)


class MockCppBackend(BackendBridge):
    """Pure-Python mock backend verifying call order, types, Display mutex, Bypass, & errors."""

    def __init__(self, schema: Optional[NodeSchemaRegistry] = None) -> None:
        self._schema = schema
        self.call_log: List[CallRecord] = []
        self.nodes: Dict[str, Dict[str, Any]] = {}
        self.edges: List[Tuple[str, str, str, str]] = []
        self.display_node_id: Optional[str] = None
        self._injected_errors: Dict[str, str] = {}

    @property
    def backend_label(self) -> str:
        return "Mock C++ Backend"

    def inject_error(self, node_id: str, message: str) -> None:
        """Force evaluate() to report an error when target_node_id or an ancestor matches node_id."""
        self._injected_errors[str(node_id)] = message

    def clear_injected_errors(self) -> None:
        self._injected_errors.clear()

    def clear_log(self) -> None:
        self.call_log.clear()

    def create_node(self, node_id: str, node_type: str) -> bool:
        self.call_log.append(CallRecord("create_node", (node_id, node_type)))
        defaults: Dict[str, Any] = {}
        if self._schema is not None:
            spec = self._schema.get_node(node_type)
            if spec is not None:
                defaults = {p.name: normalize_param_value(p.default, p) for p in spec.params}
        self.nodes[node_id] = {
            "type": node_type,
            "params": defaults,
            "bypassed": False,
        }
        return True

    def delete_node(self, node_id: str) -> bool:
        self.call_log.append(CallRecord("delete_node", (node_id,)))
        if node_id not in self.nodes:
            return False
        del self.nodes[node_id]
        self.edges = [e for e in self.edges if e[0] != node_id and e[2] != node_id]
        if self.display_node_id == node_id:
            self.display_node_id = None
        return True

    def connect(self, src_id: str, src_port: str, dst_id: str, dst_port: str) -> bool:
        self.call_log.append(CallRecord("connect", (src_id, src_port, dst_id, dst_port)))
        if src_id not in self.nodes or dst_id not in self.nodes:
            return False
        edge = (src_id, src_port, dst_id, dst_port)
        if edge not in self.edges:
            if self._would_cycle(src_id, dst_id):
                return False
            self.edges.append(edge)
        return True

    def disconnect(self, src_id: str, src_port: str, dst_id: str, dst_port: str) -> bool:
        self.call_log.append(CallRecord("disconnect", (src_id, src_port, dst_id, dst_port)))
        edge = (src_id, src_port, dst_id, dst_port)
        if edge in self.edges:
            self.edges.remove(edge)
            return True
        return False

    def set_param(self, node_id: str, param_name: str, value: Any) -> bool:
        if node_id not in self.nodes:
            self.call_log.append(CallRecord("set_param", (node_id, param_name, value)))
            return False
        param_spec = None
        if self._schema is not None:
            nspec = self._schema.get_node(self.nodes[node_id]["type"])
            if nspec is not None:
                param_spec = nspec.get_param(param_name)
        norm = normalize_param_value(value, param_spec)
        self.call_log.append(CallRecord("set_param", (node_id, param_name, norm)))
        self.nodes[node_id]["params"][param_name] = norm
        return True

    def set_display_node(self, node_id: str) -> bool:
        self.call_log.append(CallRecord("set_display_node", (node_id,)))
        if node_id == "":
            self.display_node_id = None
            return True
        if node_id not in self.nodes:
            return False
        # Globally mutually exclusive
        self.display_node_id = node_id
        return True

    def set_node_bypass(self, node_id: str, bypassed: bool) -> bool:
        self.call_log.append(CallRecord("set_node_bypass", (node_id, bool(bypassed))))
        if node_id not in self.nodes:
            return False
        self.nodes[node_id]["bypassed"] = bool(bypassed)
        return True

    def output_kind(self, node_type: str) -> str:
        return "image" if node_type.startswith("comp.") else "geometry"

    def evaluate(self, target_node_id: str, frame: int = 0) -> Dict[str, Any]:
        t0 = time.perf_counter()
        target = target_node_id or (self.display_node_id or "")
        self.call_log.append(CallRecord("evaluate", (target,), {"frame": int(frame)}))

        if not target or target not in self.nodes:
            return {
                "status": "error",
                "target_node_id": target,
                "frame": int(frame),
                "vertex_count": 0,
                "face_count": 0,
                "eval_ms": (time.perf_counter() - t0) * 1000.0,
                "backend": "mock_cpp",
                "device": "MockDevice",
                "executed_nodes": [],
                "bypassed_nodes": [],
                "error": f"Target node not found: {target!r}",
            }

        ancestors = self._ancestors_topo(target)
        if self.output_kind(self.nodes[target]["type"]) == "image":
            image = _gradient_image(frame, len(ancestors))
            return {
                "status": "ok",
                "target_node_id": target,
                "frame": int(frame),
                "eval_ms": (time.perf_counter() - t0) * 1000.0,
                "image": image,
                "label": "Mock image",
            }
        executed: List[str] = []
        bypassed: List[str] = []
        for nid in ancestors:
            if nid in self._injected_errors:
                return {
                    "status": "error",
                    "target_node_id": target,
                    "error_node_id": nid,
                    "frame": int(frame),
                    "vertex_count": 0,
                    "face_count": 0,
                    "eval_ms": (time.perf_counter() - t0) * 1000.0,
                    "backend": "mock_cpp",
                    "device": "MockDevice",
                    "executed_nodes": executed,
                    "bypassed_nodes": bypassed,
                    "error": self._injected_errors[nid],
                }
            if self.nodes[nid]["bypassed"]:
                bypassed.append(nid)
            else:
                executed.append(nid)

        # Estimate realistic vertex/face count from any upstream geo.sphere parameters
        verts, faces = 0, 0
        for nid in ancestors:
            rec = self.nodes[nid]
            if rec["bypassed"]:
                continue
            if rec["type"] == "geo.sphere":
                rows = int(rec["params"].get("rows", 13))
                cols = int(rec["params"].get("columns", 24))
                conn = rec["params"].get("connectivity", "Quadrilaterals")
                verts += (rows + 1) * (cols + 1)
                faces += (rows * cols) if conn == "Quadrilaterals" else (rows * cols * 2)
            elif rec["type"] == "geo.input":
                verts += 8
                faces += 12

        return {
            "status": "ok",
            "target_node_id": target,
            "frame": int(frame),
            "vertex_count": verts,
            "face_count": faces,
            "eval_ms": (time.perf_counter() - t0) * 1000.0,
            "backend": "mock_cpp",
            "device": "MockDevice",
            "executed_nodes": executed,
            "bypassed_nodes": bypassed,
            "error": "",
        }

    def clear(self) -> None:
        self.nodes.clear()
        self.edges.clear()
        self.display_node_id = None
        self._injected_errors.clear()

    def _would_cycle(self, src_id: str, dst_id: str) -> bool:
        if src_id == dst_id:
            return True
        visited: Set[str] = {dst_id}
        stack = [dst_id]
        while stack:
            cur = stack.pop()
            for s, _, d, _ in self.edges:
                if s == cur:
                    if d == src_id:
                        return True
                    if d not in visited:
                        visited.add(d)
                        stack.append(d)
        return False

    def _ancestors_topo(self, target: str) -> List[str]:
        sub: Set[str] = {target}
        stack = [target]
        while stack:
            cur = stack.pop()
            for s, _, d, _ in self.edges:
                if d == cur and s not in sub:
                    sub.add(s)
                    stack.append(s)

        indeg = {nid: 0 for nid in sub}
        adj: Dict[str, List[str]] = {nid: [] for nid in sub}
        for s, _, d, _ in self.edges:
            if s in sub and d in sub:
                adj[s].append(d)
                indeg[d] += 1

        ready = sorted([nid for nid, deg in indeg.items() if deg == 0])
        order: List[str] = []
        while ready:
            u = ready.pop(0)
            order.append(u)
            for v in adj[u]:
                indeg[v] -= 1
                if indeg[v] == 0:
                    ready.append(v)
                    ready.sort()
        return order
