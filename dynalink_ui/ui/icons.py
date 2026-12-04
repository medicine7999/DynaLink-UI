"""Stroke icons for circle nodes (24x24 viewBox)."""

from __future__ import annotations

from typing import Dict, Tuple

from Qt import QtCore, QtGui
from PySide6 import QtSvg

# Same path data as the design figure so the app and the figure stay in sync.
_ICONS: Dict[str, str] = {
    "circle": '<circle cx="12" cy="12" r="8"/>',
    "stack3": '<path d="M12 4 4 8l8 4 8-4z"/><path d="m4 12 8 4 8-4"/><path d="m4 16 8 4 8-4"/>',
    "sine": '<path d="M3 12q3-9 6 0t6 0 6 0"/>',
    "griddots": "".join(
        f'<circle cx="{x}" cy="{y}" r="1" fill="{{c}}"/>' for x in (5, 12, 19) for y in (5, 12, 19)
    ),
    "share": '<circle cx="6" cy="12" r="3"/><circle cx="18" cy="6" r="3"/>'
             '<circle cx="18" cy="18" r="3"/><path d="m8.7 10.7 6.6-3.4M8.7 13.3l6.6 3.4"/>',
    "ripple": '<path d="M3 7q3-3 6 0t6 0 6 0"/><path d="M3 12q3-3 6 0t6 0 6 0"/>'
              '<path d="M3 17q3-3 6 0t6 0 6 0"/>',
    "triangle": '<path d="M12 4 21 19H3z"/>',
    "clock": '<circle cx="12" cy="12" r="8"/><path d="M12 7v5l3 3"/>',
    "box": '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M12 12l8-4.5M12 12v9M12 12 4 7.5"/>',
    "grain": "".join(
        f'<circle cx="{x}" cy="{y}" r="1" fill="{{c}}"/>'
        for x, y in [(4.5, 9.5), (9.5, 4.5), (9.5, 14.5), (4.5, 19.5),
                     (14.5, 9.5), (19.5, 4.5), (14.5, 19.5), (19.5, 14.5)]
    ),
    "pulse": '<path d="M3 12h4l3-6 4 12 3-6h4"/>',
    "stack2": '<path d="M12 5 4 9l8 4 8-4z"/><path d="m4 15 8 4 8-4"/>',
    "layout": '<rect x="4" y="4" width="6.5" height="6.5" rx="1"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1"/>'
              '<rect x="4" y="13.5" width="6.5" height="6.5" rx="1"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1"/>',
    "arrow": '<path d="M5 12h14M13 6l6 6-6 6"/>',
    "merge": '<path d="M4 5h3l5 7h8M4 19h3l5-7m3-4 5 4-5 4"/>',
    "database": '<ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v6a8 3 0 0 0 16 0V6"/>'
                '<path d="M4 12v6a8 3 0 0 0 16 0v-6"/>',
    "fish": '<path d="M3 12c3-5 9-6 13-2l5-3v10l-5-3c-4 4-10 3-13-2z"/><circle cx="8" cy="11" r="0.6" fill="{c}"/>',
    "wind": '<path d="M3 9h11a3 3 0 1 0-3-3"/><path d="M3 15h15a3 3 0 1 1-3 3"/>',
    "target": '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/>',
    "shield": '<path d="M12 3 5 6v6c0 4.5 3 7.5 7 9 4-1.5 7-4.5 7-9V6z"/>',
}

CATEGORY_DEFAULT_ICON = {"GEOMETRY": "circle", "DYNAMICS": "clock"}

_cache: Dict[Tuple[str, str], QtSvg.QSvgRenderer] = {}


def icon_names() -> Tuple[str, ...]:
    return tuple(_ICONS)


def _renderer(name: str, color: str) -> QtSvg.QSvgRenderer | None:
    key = (name, color)
    if key not in _cache:
        body = _ICONS.get(name)
        if body is None:
            return None
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
            f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{body.replace("{c}", color)}</svg>'
        )
        _cache[key] = QtSvg.QSvgRenderer(QtCore.QByteArray(svg.encode("utf-8")))
    return _cache[key]


def paint_icon(painter: QtGui.QPainter, name: str, center: QtCore.QPointF, size: float, color: str) -> None:
    r = _renderer(name, color)
    if r is None:
        return
    r.render(painter, QtCore.QRectF(center.x() - size / 2.0, center.y() - size / 2.0, size, size))
