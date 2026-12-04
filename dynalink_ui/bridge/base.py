"""Unified BackendBridge abstract base class and parameter normalization helpers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, Optional, Tuple

from dynalink_ui.schema.loader import ParamSpec


def normalize_param_value(value: Any, param_spec: Optional[ParamSpec] = None) -> Any:
    """Normalize Python UI values to strict bridge-safe primitive types.

    Standardizes:
      - float3       -> tuple[float, float, float]
      - float_slider -> float (clamped to [min_val, max_val] if specified)
      - int          -> int (clamped to [min_val, max_val] if specified)
      - bool         -> bool
      - enum / file_path / str -> str
    """
    if param_spec is None:
        if isinstance(value, bool):
            return bool(value)
        if isinstance(value, int):
            return int(value)
        if isinstance(value, float):
            return float(value)
        if isinstance(value, str):
            return str(value)
        if isinstance(value, (list, tuple)) and len(value) == 3:
            return (float(value[0]), float(value[1]), float(value[2]))
        return value

    widget = param_spec.widget
    if widget == "float3":
        if not isinstance(value, (list, tuple)) or len(value) != 3:
            raise TypeError(f"Parameter '{param_spec.name}' expects a 3-element float3 sequence, got {value!r}")
        coords = []
        for comp in value:
            fv = float(comp)
            if param_spec.min_val is not None:
                fv = max(param_spec.min_val, fv)
            if param_spec.max_val is not None:
                fv = min(param_spec.max_val, fv)
            coords.append(fv)
        return (coords[0], coords[1], coords[2])

    if widget == "float_slider":
        fv = float(value)
        if param_spec.min_val is not None:
            fv = max(param_spec.min_val, fv)
        if param_spec.max_val is not None:
            fv = min(param_spec.max_val, fv)
        return fv

    if widget == "int":
        iv = int(round(float(value)))
        if param_spec.min_val is not None:
            iv = max(int(param_spec.min_val), iv)
        if param_spec.max_val is not None:
            iv = min(int(param_spec.max_val), iv)
        return iv

    if widget == "bool":
        return bool(value)

    if widget == "enum":
        sv = str(value)
        if param_spec.options and sv not in param_spec.options:
            raise ValueError(
                f"Parameter '{param_spec.name}' value {sv!r} not in allowed options {param_spec.options}"
            )
        return sv

    if widget == "file_path":
        return str(value)

    return value


class BackendBridge(ABC):
    """The input/output contract between the node editor and a compute engine.

    Input: the editor mirrors every graph edit into the backend through
    ``create_node``, ``delete_node``, ``connect``, ``disconnect``, ``set_param``,
    ``set_display_node`` and ``set_node_bypass``. Node types, ports and
    parameters come from the schema JSON, so the editor itself knows no node.

    Output: ``evaluate`` runs on a worker thread and returns a dict:

    ============== =====================================================
    ``status``     ``"ok"`` or ``"error"``
    ``error``      message when status is ``"error"``
    ``frame``      evaluated frame
    ``target_node_id`` evaluated node
    ``eval_ms``    evaluation time
    ``image``      optional ``QImage`` for image outputs
    ``mesh``       optional mesh dict shown instead of the image
    ``label``      optional short text shown in the viewport header
    ``vertex_count`` / ``face_count`` geometry statistics
    ============== =====================================================

    Geometry results are fetched afterwards with ``get_preview_mesh`` (and
    ``get_school_attributes`` for per-point attribute arrays).
    """

    @property
    def backend_label(self) -> str:
        return self.__class__.__name__

    @abstractmethod
    def create_node(self, node_id: str, node_type: str) -> bool:
        """Triggered when the frontend creates a node."""

    @abstractmethod
    def delete_node(self, node_id: str) -> bool:
        """Triggered when the frontend deletes a node."""

    @abstractmethod
    def connect(self, src_id: str, src_port: str, dst_id: str, dst_port: str) -> bool:
        """Triggered when establishing a port connection."""

    @abstractmethod
    def disconnect(self, src_id: str, src_port: str, dst_id: str, dst_port: str) -> bool:
        """Triggered when removing a port connection."""

    @abstractmethod
    def set_param(self, node_id: str, param_name: str, value: Any) -> bool:
        """Triggered when a property panel parameter changes (value normalized to float3/int/float/bool/str)."""

    @abstractmethod
    def set_display_node(self, node_id: str) -> bool:
        """Triggered when clicking a node's right Display flag (globally mutually exclusive)."""

    @abstractmethod
    def set_node_bypass(self, node_id: str, bypassed: bool) -> bool:
        """Triggered when toggling a node's left Bypass flag."""

    @abstractmethod
    def evaluate(self, target_node_id: str, frame: int = 0) -> Dict[str, Any]:
        """Triggered on refresh, playback, or export; returns lightweight stats & status/error dict."""

    def output_kind(self, node_type: str) -> str:
        """``"image"`` when the node's evaluation returns an image, else ``"geometry"``."""
        return "geometry"

    def can_write(self, node_type: str) -> bool:
        """True when ``write_image`` can render this node type to disk."""
        return False

    def write_image(self, target_node_id: str, frame: int = 0) -> Dict[str, Any]:
        raise RuntimeError(f"{self.backend_label} cannot write images")

    def native_view(self, node_type: str, parent: Any = None) -> Any:
        """Optional widget the engine draws this image node into itself, such as a GPU viewport.

        Return a ``QWidget`` (for example a ``createWindowContainer`` around the
        ``dynalink_ui.viewport`` window) to show instead of the painted image, or
        ``None``. While it is shown, ``evaluate`` may return ``native_view: True``
        and no ``image``; such frames are not cached by TimeInc.
        """
        return None

    def release_native_view(self) -> None:
        """Destroy the widget from ``native_view`` before the engine goes away."""
        return None

    # Optional non-abstract helpers supported by concrete backends
    def get_preview_mesh(self, node_id: str = "") -> Optional[Dict[str, Any]]:
        """Optional hook returning {'positions', 'normals', 'indices', ...} numpy arrays for viewport preview."""
        return None

    def get_school_attributes(self, node_id: str = "") -> Optional[Dict[str, Any]]:
        """Optional hook returning per-point attribute arrays (position, velocity, orient, pscale, ...)."""
        return None

    def clear(self) -> None:
        """Optional hook to reset backend graph state when loading a new project."""
        return None
