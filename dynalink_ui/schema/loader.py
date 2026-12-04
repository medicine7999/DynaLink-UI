"""Schema-driven node, port, category, and parameter configuration loader."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def hex_to_rgba(hex_str: str, alpha: int = 255) -> Tuple[int, int, int, int]:
    """Convert '#RRGGBB' or '#RRGGBBAA' string to an (r, g, b, a) tuple."""
    s = hex_str.strip().lstrip("#")
    if len(s) == 6:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), alpha)
    if len(s) == 8:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), int(s[6:8], 16))
    raise ValueError(f"Invalid hex color: {hex_str!r}")


@dataclass(frozen=True)
class CanvasSpec:
    background_color: str = "#20211F"
    layout_direction: str = "vertical"
    flag_width_ratio: float = 0.136
    corner_radius: float = 4.0
    bypass_active: str = "#E7CD2F"
    bypass_body_dim: str = "#4C4E4A"
    bypass_separator: str = "#2E2F2D"
    display_active: str = "#00ADF0"
    display_separator: str = "#2E2F2D"
    running_border: str = "#F0A830"
    error_border: str = "#E5484D"
    title_color: str = "#E3E5E0"
    note_color: str = "#8E918C"
    icon_color: str = "#D6D9D4"


@dataclass(frozen=True)
class PortTypeSpec:
    name: str
    color: str
    wire_color: str


@dataclass(frozen=True)
class CategorySpec:
    name: str
    label: str
    node_color: str
    selected_color: str
    selected_border_color: str
    border_color: str
    subtitle_color: str = "#8E918C"
    # Backdrop zone drawn behind every node of this category (empty = no zone)
    zone_color: str = ""


@dataclass(frozen=True)
class PortSpec:
    name: str
    data_type: str
    multi_input: bool = False
    port_shape: str = "circle"  # circle, capsule pill or side attachment, geometry arc band
    port_color: Optional[str] = None
    wire_color: Optional[str] = None
    read_only: bool = False     # wires into this port are drawn dashed (read-only input)


@dataclass(frozen=True)
class ParamSpec:
    name: str
    label: str
    widget: str  # enum | float3 | float_slider | int | bool | file_path
    default: Any
    options: Tuple[str, ...] = ()
    min_val: Optional[float] = None
    max_val: Optional[float] = None
    step: Optional[float] = None
    dialog_mode: str = "open"  # "open" | "save"
    file_filter: str = "All Files (*.*)"
    group: str = ""


@dataclass(frozen=True)
class NodeSpec:
    type: str
    display_name: str
    subtitle: str
    category: str
    size: Tuple[int, int] = (32, 32)
    inputs: Tuple[PortSpec, ...] = ()
    outputs: Tuple[PortSpec, ...] = ()
    params: Tuple[ParamSpec, ...] = ()
    shape: str = "circle"  # "circle" | "capsule"
    icon: str = ""         # icon name from ui.icons (empty = category default)
    zone: Optional[str] = None  # inherit the category when unset; empty means outside

    def get_param(self, name: str) -> Optional[ParamSpec]:
        for p in self.params:
            if p.name == name:
                return p
        return None

    def get_input(self, name: str) -> Optional[PortSpec]:
        for p in self.inputs:
            if p.name == name:
                return p
        return None

    def get_output(self, name: str) -> Optional[PortSpec]:
        for p in self.outputs:
            if p.name == name:
                return p
        return None

    def default_params(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for p in self.params:
            out[p.name] = list(p.default) if isinstance(p.default, (list, tuple)) else p.default
        return out


@dataclass
class NodeSchemaRegistry:
    schema_version: str
    canvas: CanvasSpec
    port_types: Dict[str, PortTypeSpec] = field(default_factory=dict)
    categories: Dict[str, CategorySpec] = field(default_factory=dict)
    nodes: Dict[str, NodeSpec] = field(default_factory=dict)
    node_order: List[str] = field(default_factory=list)

    def get_node(self, node_type: str) -> Optional[NodeSpec]:
        return self.nodes.get(node_type)

    def get_category(self, category_name: str) -> CategorySpec:
        if category_name in self.categories:
            return self.categories[category_name]
        return CategorySpec(
            name=category_name,
            label=category_name,
            node_color="#B7B9B5",
            selected_color="#DADCD8",
            selected_border_color="#FAFBF8",
            border_color="#7A7B78",
        )

    def get_port_color(self, port_spec: PortSpec) -> str:
        if port_spec.port_color:
            return port_spec.port_color
        pt = self.port_types.get(port_spec.data_type)
        return pt.color if pt else "#D0D3D0"

    def get_wire_color(self, port_spec: PortSpec) -> str:
        if port_spec.wire_color:
            return port_spec.wire_color
        pt = self.port_types.get(port_spec.data_type)
        return pt.wire_color if pt else "#C4C7C3"

    def nodes_by_category(self) -> Dict[str, List[NodeSpec]]:
        grouped: Dict[str, List[NodeSpec]] = {}
        for ntype in self.node_order:
            spec = self.nodes[ntype]
            grouped.setdefault(spec.category, []).append(spec)
        return grouped


def load_schema(path: str | Path) -> NodeSchemaRegistry:
    """Load JSON (or YAML if PyYAML is installed) node schema file."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Schema file not found: {p}")

    text = p.read_text(encoding="utf-8")
    if p.suffix.lower() in (".yaml", ".yml"):
        import yaml  # type: ignore[import-untyped]
        raw = yaml.safe_load(text)
    else:
        raw = json.loads(text)

    canvas_raw = raw.get("canvas", {})
    flags_raw = canvas_raw.get("flag_colors", {})
    canvas = CanvasSpec(
        background_color=canvas_raw.get("background_color", "#20211F"),
        layout_direction=canvas_raw.get("layout_direction", "vertical"),
        flag_width_ratio=float(canvas_raw.get("flag_width_ratio", 0.136)),
        corner_radius=float(canvas_raw.get("corner_radius", 4.0)),
        bypass_active=flags_raw.get("bypass_active", "#E7CD2F"),
        bypass_body_dim=flags_raw.get("bypass_body_dim", "#4C4E4A"),
        bypass_separator=flags_raw.get("bypass_separator", "#2E2F2D"),
        display_active=flags_raw.get("display_active", "#00ADF0"),
        display_separator=flags_raw.get("display_separator", "#2E2F2D"),
        running_border=flags_raw.get("running_border", "#F0A830"),
        error_border=flags_raw.get("error_border", "#E5484D"),
        title_color=canvas_raw.get("title_color", "#E3E5E0"),
        note_color=canvas_raw.get("note_color", "#8E918C"),
        icon_color=canvas_raw.get("icon_color", "#D6D9D4"),
    )

    port_types: Dict[str, PortTypeSpec] = {}
    for pt_name, pt_cfg in raw.get("port_types", {}).items():
        color = pt_cfg.get("color", "#D0D3D0")
        port_types[pt_name] = PortTypeSpec(
            name=pt_name,
            color=color,
            wire_color=pt_cfg.get("wire_color", color),
        )

    categories: Dict[str, CategorySpec] = {}
    for cat_name, cat_cfg in raw.get("categories", {}).items():
        default_sel_border = "#FAFBF8" if cat_name == "GEOMETRY" else "#D9C6F5"
        categories[cat_name] = CategorySpec(
            name=cat_name,
            label=cat_cfg.get("label", cat_name),
            node_color=cat_cfg.get("node_color", "#B7B9B5"),
            selected_color=cat_cfg.get("selected_color", "#DADCD8"),
            selected_border_color=cat_cfg.get("selected_border_color", default_sel_border),
            border_color=cat_cfg.get("border_color", "#7A7B78"),
            subtitle_color=cat_cfg.get("subtitle_color", "#8E918C"),
            zone_color=cat_cfg.get("zone_color", ""),
        )

    def _port(p: Dict[str, Any]) -> PortSpec:
        return PortSpec(
            name=p["name"],
            data_type=p.get("data_type", "geometry"),
            multi_input=bool(p.get("multi_input", False)),
            port_shape=p.get("port_shape", "circle"),
            port_color=p.get("port_color"),
            wire_color=p.get("wire_color"),
            read_only=bool(p.get("read_only", False)),
        )

    nodes: Dict[str, NodeSpec] = {}
    node_order: List[str] = []
    for n_raw in raw.get("nodes", []):
        shape = n_raw.get("shape", "circle")
        size_raw = n_raw.get("size", [108, 14] if shape == "capsule" else [32, 32])
        inputs = tuple(_port(inp) for inp in n_raw.get("inputs", []))
        outputs = tuple(_port(outp) for outp in n_raw.get("outputs", []))
        params = tuple(
            ParamSpec(
                name=pr["name"],
                label=pr.get("label", pr["name"]),
                widget=pr.get("widget", "str"),
                default=pr.get("default"),
                options=tuple(pr.get("options", ())),
                min_val=float(pr["min"]) if "min" in pr and pr["min"] is not None else None,
                max_val=float(pr["max"]) if "max" in pr and pr["max"] is not None else None,
                step=float(pr["step"]) if "step" in pr and pr["step"] is not None else None,
                dialog_mode=pr.get("dialog_mode", "open"),
                file_filter=pr.get("file_filter", "All Files (*.*)"),
                group=pr.get("group", ""),
            )
            for pr in n_raw.get("params", [])
        )
        spec = NodeSpec(
            type=n_raw["type"],
            display_name=n_raw.get("display_name", n_raw["type"]),
            subtitle=n_raw.get("subtitle", ""),
            category=n_raw.get("category", "GEOMETRY"),
            size=(int(size_raw[0]), int(size_raw[1])),
            inputs=inputs,
            outputs=outputs,
            params=params,
            shape=shape,
            icon=n_raw.get("icon", ""),
            zone=n_raw.get("zone"),
        )
        nodes[spec.type] = spec
        node_order.append(spec.type)

    return NodeSchemaRegistry(
        schema_version=str(raw.get("schema_version", "1.0")),
        canvas=canvas,
        port_types=port_types,
        categories=categories,
        nodes=nodes,
        node_order=node_order,
    )
