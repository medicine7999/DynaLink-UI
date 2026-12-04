"""Interactive image, mesh and oriented-point previews."""

from __future__ import annotations

import math
from typing import Any, Dict, Optional

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets


def _quat_rotate_batch(q: np.ndarray, v: np.ndarray) -> np.ndarray:
    qv = q[:, :3]
    qw = q[:, 3:4]
    t = 2.0 * np.cross(qv, v)
    return v + qw * t + np.cross(qv, t)


class MeshPreviewWidget(QtWidgets.QWidget):
    """Resizable, rotatable interactive 3D viewport showing GPU/CPU meshes or oriented point instances (SoA attributes)."""

    resize_requested = QtCore.Signal(int, int)
    expand_toggled = QtCore.Signal()

    _EDGE_MARGIN = 9
    _CORNER_MARGIN = 18
    _HEADER_H = 24

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(220, 160)
        self.setMouseTracking(True)
        self._mesh: Optional[Dict[str, Any]] = None
        self._school_attrs: Optional[Dict[str, Any]] = None
        self._image: QtGui.QImage | None = None
        self._image_zoom = 1.0
        self._image_pan = QtCore.QPointF()
        tile = QtGui.QPixmap(20, 20)
        tile.fill(QtGui.QColor("#292D31"))
        with QtGui.QPainter(tile) as painter:
            painter.fillRect(0, 0, 10, 10, QtGui.QColor("#3A4045"))
            painter.fillRect(10, 10, 10, 10, QtGui.QColor("#3A4045"))
        self._checkerboard = QtGui.QBrush(tile)
        self._yaw: float = 0.52
        self._pitch: float = 0.24
        self._dist: float = 3.8
        self._auto_frame: bool = True
        self._terrain_zoom = 1.0
        self._last_pos: Optional[QtCore.QPointF] = None
        self._info_text: str = "No geometry evaluated"
        self._expanded: bool = False
        self._docked = False
        self._hover_expand: bool = False
        # Native child viewport (an engine-drawn window container) below the header.
        self._native_view: Optional[QtWidgets.QWidget] = None

        # Interactive edge/corner resize drag state (anchored to bottom-right)
        self._resize_mode: str = ""  # "", "left", "top", "top_left"
        self._resize_start_global: Optional[QtCore.QPointF] = None
        self._resize_start_size: QtCore.QSize = QtCore.QSize(380, 240)

        self.setToolTip(
            "Drag left/top border or top-left grip to resize · Click ⤢ to expand · "
            "Left-drag inside to orbit · Scroll wheel to zoom · Double-click to re-center"
        )

    def set_expanded_state(self, expanded: bool) -> None:
        self._expanded = bool(expanded)
        self.update()

    def set_docked(self, enabled: bool) -> None:
        self._docked = enabled
        self._hover_expand = False
        self.update()

    def _expand_button_rect(self) -> QtCore.QRectF:
        if self._docked:
            return QtCore.QRectF()
        return QtCore.QRectF(self.width() - 26.0, 3.0, 21.0, 18.0)

    def _hit_resize_region(self, pos: QtCore.QPointF) -> str:
        if self._docked:
            return ""
        x, y = pos.x(), pos.y()
        if x <= self._CORNER_MARGIN and y <= self._CORNER_MARGIN:
            return "top_left"
        if x <= self._EDGE_MARGIN:
            return "left"
        if y <= self._EDGE_MARGIN:
            return "top"
        return ""

    def set_native_view(self, view: Optional[QtWidgets.QWidget], info_text: str = "") -> None:
        """Show a native child viewport under the header, or None to return to painted previews.

        Nothing may be painted over a window container, so the header stays above it.
        """
        if view is not self._native_view:
            if self._native_view is not None:
                self._native_view.hide()
            self._native_view = view
            if view is not None:
                self._image = None
                self._mesh = None
                self._school_attrs = None
                view.setParent(self)
                self._place_native_view()
                view.show()
                self.setToolTip("Left-drag to orbit · Middle-drag to pan · Scroll to zoom · "
                                "Right-drag with WASD/QE to fly · F to frame")
        if info_text:
            self._info_text = info_text
        self.update()

    @property
    def native_view(self) -> Optional[QtWidgets.QWidget]:
        return self._native_view

    def _place_native_view(self) -> None:
        if self._native_view is not None:
            self._native_view.setGeometry(self.rect().adjusted(1, self._HEADER_H + 1, -1, -1))

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self._place_native_view()

    def set_mesh(
        self,
        mesh: Optional[Dict[str, Any]],
        info_text: str = "",
        school_attrs: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.set_native_view(None)
        if mesh is not None and mesh.get("terrain_surface") and not (self._mesh or {}).get("terrain_surface"):
            self._yaw, self._pitch = 0.32, 0.66
            self._terrain_zoom = 1.0
        if self._image is not None:
            self._image = None
            self.setToolTip("Drag inside to orbit · Scroll to zoom · Double-click to re-center")
        self._mesh = mesh
        self._school_attrs = school_attrs
        if info_text:
            self._info_text = info_text
        elif mesh is not None:
            verts = len(mesh.get("positions", []))
            faces = mesh.get("face_count", len(mesh.get("indices", [])))
            self._info_text = f"Verts: {verts} | Faces: {faces}"
        else:
            self._info_text = "No geometry"
        self.update()

    def set_image(self, image: QtGui.QImage, info_text: str = "", reset_view: bool = False) -> None:
        self.set_native_view(None)
        if self._image is None or reset_view:
            self._image_zoom = 1.0
            self._image_pan = QtCore.QPointF()
        self._image = image
        self._mesh = None
        self._school_attrs = None
        self._info_text = info_text or f"{image.width()} × {image.height()}"
        self.setToolTip("Drag to pan · Scroll to zoom · Double-click to fit")
        self.update()

    def _image_area(self) -> QtCore.QRectF:
        return QtCore.QRectF(self.rect().adjusted(1, self._HEADER_H + 1, -1, -1))

    def _paint_image(self, painter: QtGui.QPainter) -> None:
        area = self._image_area()
        painter.save()
        painter.setClipRect(area)
        if self._image.isNull():
            painter.setPen(QtGui.QColor("#B0B4B7"))
            painter.drawText(area.adjusted(8, 0, -8, 0), QtCore.Qt.AlignCenter | QtCore.Qt.TextWordWrap,
                             self._info_text)
        else:
            fit = min(area.width() / self._image.width(), area.height() / self._image.height())
            width = self._image.width() * fit * self._image_zoom
            height = self._image.height() * fit * self._image_zoom
            center = area.center() + self._image_pan
            bounds = QtCore.QRectF(center.x() - width / 2, center.y() - height / 2, width, height)
            painter.fillRect(bounds, self._checkerboard)
            painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, fit * self._image_zoom < 2)
            painter.drawImage(bounds, self._image)
        painter.restore()

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == QtCore.Qt.LeftButton:
            pos = event.position()
            if self._expand_button_rect().contains(pos):
                self.expand_toggled.emit()
                event.accept()
                return
            region = self._hit_resize_region(pos)
            if region:
                self._resize_mode = region
                self._resize_start_global = event.globalPosition()
                self._resize_start_size = QtCore.QSize(self.width(), self.height())
                self._last_pos = None
                self.update()
                event.accept()
                return
            self._last_pos = pos
            event.accept()

    def mouseDoubleClickEvent(self, event: QtGui.QMouseEvent) -> None:
        pos = event.position()
        if not self._docked and pos.y() <= self._HEADER_H:
            self.expand_toggled.emit()
            event.accept()
            return
        if self._image is not None:
            self._image_zoom = 1.0
            self._image_pan = QtCore.QPointF()
        else:
            self._auto_frame = True
            if (self._mesh or {}).get("terrain_surface"):
                self._yaw, self._pitch = 0.32, 0.66
                self._terrain_zoom = 1.0
            else:
                self._yaw, self._pitch = 0.52, 0.24
            self._dist = 3.8
        self.update()

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        pos = event.position()
        if self._resize_mode and (event.buttons() & QtCore.Qt.LeftButton) and self._resize_start_global is not None:
            delta = event.globalPosition() - self._resize_start_global
            new_w = self._resize_start_size.width()
            new_h = self._resize_start_size.height()
            if "left" in self._resize_mode:
                new_w = int(round(self._resize_start_size.width() - delta.x()))
            if "top" in self._resize_mode:
                new_h = int(round(self._resize_start_size.height() - delta.y()))
            self.resize_requested.emit(new_w, new_h)
            event.accept()
            return

        if self._last_pos is not None and (event.buttons() & QtCore.Qt.LeftButton):
            delta = pos - self._last_pos
            self._last_pos = pos
            if self._image is not None:
                self._image_pan += delta
            else:
                self._yaw += delta.x() * 0.012
                self._pitch = max(-1.45, min(1.45, self._pitch + delta.y() * 0.012))
            self.update()
            event.accept()
            return

        # Hover cursor feedback for edges, corner grip, and expand toggle button
        over_btn = self._expand_button_rect().contains(pos)
        if over_btn != self._hover_expand:
            self._hover_expand = over_btn
            self.update()
        if over_btn:
            self.setCursor(QtCore.Qt.PointingHandCursor)
            return
        region = self._hit_resize_region(pos)
        if region == "top_left":
            self.setCursor(QtCore.Qt.SizeFDiagCursor)
        elif region == "left":
            self.setCursor(QtCore.Qt.SizeHorCursor)
        elif region == "top":
            self.setCursor(QtCore.Qt.SizeVerCursor)
        else:
            self.setCursor(QtCore.Qt.ArrowCursor)

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:
        if self._resize_mode:
            self._resize_mode = ""
            self._resize_start_global = None
            self.update()
        self._last_pos = None

    def leaveEvent(self, event: QtCore.QEvent) -> None:
        if self._hover_expand:
            self._hover_expand = False
            self.update()
        if not self._resize_mode:
            self.setCursor(QtCore.Qt.ArrowCursor)
        super().leaveEvent(event)

    def _draw_chrome_overlay(self, painter: QtGui.QPainter, w: int, h: int) -> None:
        # Subtle translucent top header strip
        painter.fillRect(QtCore.QRect(1, 1, max(0, w - 2), self._HEADER_H), QtGui.QColor(22, 24, 22, 185))
        painter.setPen(QtGui.QPen(QtGui.QColor(60, 64, 60, 170), 1.0))
        painter.drawLine(1, self._HEADER_H, w - 2, self._HEADER_H)

        if not self._docked:
            grip_col = QtGui.QColor("#92BE9E") if self._resize_mode else QtGui.QColor("#787E78")
            painter.setPen(QtGui.QPen(grip_col, 1.3))
            painter.drawLine(4, 13, 13, 4)
            painter.drawLine(4, 9, 9, 4)
            painter.drawLine(8, 13, 13, 8)

        # Info text (elided cleanly between grip and expand button)
        painter.setPen(QtGui.QColor("#C2C6C0"))
        text_rect = QtCore.QRect(10 if self._docked else 20, 2,
                                max(20, w - (20 if self._docked else 50)), self._HEADER_H - 3)
        elided = painter.fontMetrics().elidedText(self._info_text, QtCore.Qt.ElideRight, text_rect.width())
        painter.drawText(text_rect, QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, elided)

        # Top-right Expand / Restore button
        if not self._docked:
            btn_rect = self._expand_button_rect()
            btn_bg = QtGui.QColor("#3E4742") if self._hover_expand else QtGui.QColor("#2A2D2A")
            painter.setPen(QtGui.QPen(QtGui.QColor("#5C645E"), 1.0))
            painter.setBrush(btn_bg)
            painter.drawRoundedRect(btn_rect, 3.0, 3.0)
            painter.setPen(QtGui.QColor("#D2D6D0"))
            glyph = "⤡" if self._expanded else "⤢"
            painter.drawText(btn_rect, QtCore.Qt.AlignCenter, glyph)

        # Highlight border when actively resizing
        border_col = QtGui.QColor("#82B394") if self._resize_mode else QtGui.QColor("#3C3F3D")
        painter.setPen(QtGui.QPen(border_col, 1.5 if self._resize_mode else 1.0))
        painter.setBrush(QtCore.Qt.NoBrush)
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        step = event.angleDelta().y() / 120.0
        if self._image is not None:
            zoom = max(0.1, min(30.0, self._image_zoom * (1.2 ** step)))
            pivot = event.position() - self._image_area().center()
            self._image_pan = pivot + (self._image_pan - pivot) * (zoom / self._image_zoom)
            self._image_zoom = zoom
        elif (self._mesh or {}).get("terrain_surface"):
            self._terrain_zoom = max(0.25, min(5.0, self._terrain_zoom * (1.12 ** step)))
        else:
            self._auto_frame = False
            self._dist = max(0.6, min(28.0, self._dist * (0.9 ** step)))
        self.update()

    def _project(self, pts_world: np.ndarray, pivot: np.ndarray, dist: float, w: int, h: int):
        rel = pts_world - pivot[None, :]
        cy, sy = math.cos(self._yaw), math.sin(self._yaw)
        cp, sp = math.cos(self._pitch), math.sin(self._pitch)
        rot_y = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]], dtype=np.float32)
        rot_x = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]], dtype=np.float32)
        cam = (rel @ rot_y.T) @ rot_x.T
        z_cam = cam[:, 2] + dist
        valid_z = np.maximum(z_cam, 0.20)
        avail_h = max(60, h - self._HEADER_H)
        focal = min(w, avail_h) * 0.94
        sx = (cam[:, 0] / valid_z) * focal + w * 0.5
        sy_arr = (-cam[:, 1] / valid_z) * focal + self._HEADER_H + avail_h * 0.52
        return cam, sx, sy_arr

    def _draw_floor_grid(self, painter: QtGui.QPainter, pivot: np.ndarray, floor_y: float, extent: float, dist: float, w: int, h: int) -> None:
        grid_lines = []
        gx0, gz0 = float(pivot[0]), float(pivot[2])
        for v in np.linspace(-extent, extent, 9, dtype=np.float32):
            grid_lines.append([gx0 + v, floor_y, gz0 - extent])
            grid_lines.append([gx0 + v, floor_y, gz0 + extent])
            grid_lines.append([gx0 - extent, floor_y, gz0 + v])
            grid_lines.append([gx0 + extent, floor_y, gz0 + v])
        g_pts = np.asarray(grid_lines, dtype=np.float32)
        _, gsx, gsy = self._project(g_pts, pivot, dist, w, h)
        painter.setPen(QtGui.QPen(QtGui.QColor(68, 72, 68, 85), 1.0))
        for i in range(0, len(gsx), 2):
            painter.drawLine(
                QtCore.QPointF(float(gsx[i]), float(gsy[i])),
                QtCore.QPointF(float(gsx[i + 1]), float(gsy[i + 1])),
            )

    def _paint_fish_school_soa(self, painter: QtGui.QPainter, w: int, h: int) -> None:
        attrs = self._school_attrs
        assert attrs is not None
        P = np.asarray(attrs["position"], dtype=np.float32)
        Q = np.asarray(attrs["orient"], dtype=np.float32)
        L = np.asarray(attrs["pscale"], dtype=np.float32)
        team = np.asarray(attrs["team"], dtype=np.int32)
        strag = np.asarray(attrs["strag_group"], dtype=np.int32)
        phase = np.asarray(attrs.get("phase", np.zeros(len(P))), dtype=np.float32)
        amp = np.asarray(attrs.get("amplitude", np.full(len(P), 0.35)), dtype=np.float32)
        n = len(P)
        if n == 0:
            return

        pmin = P.min(axis=0)
        pmax = P.max(axis=0)
        pivot = 0.5 * (pmin + pmax)
        radius = max(0.85, float(np.linalg.norm(pmax - pmin)) * 0.5)
        dist = max(2.0, radius * 2.15) if self._auto_frame else self._dist
        floor_y = float(pmin[1]) - 0.35
        self._draw_floor_grid(painter, pivot, floor_y, max(1.4, min(3.2, radius * 1.1)), dist, w, h)

        # Build crisp 6-point streamlined fish silhouette + wagging tail per fish (all N fish, 60 FPS!)
        wag = np.sin(phase) * amp * 0.24 * L  # lateral tail swing
        zero = np.zeros(n, dtype=np.float32)
        # Local vertices: nose (+Z), dorsal mid, ventral mid, peduncle, tail_top, tail_bot
        l_nose = np.stack([zero, zero, 0.52 * L], axis=-1)
        l_top = np.stack([zero, 0.14 * L, 0.10 * L], axis=-1)
        l_bot = np.stack([zero, -0.13 * L, 0.10 * L], axis=-1)
        l_ped = np.stack([wag * 0.45, zero, -0.34 * L], axis=-1)
        l_ft = np.stack([wag, 0.16 * L, -0.54 * L], axis=-1)
        l_fb = np.stack([wag, -0.16 * L, -0.54 * L], axis=-1)

        local_all = np.concatenate([l_nose, l_top, l_bot, l_ped, l_ft, l_fb], axis=0)
        q_rep = np.tile(Q, (6, 1))
        p_rep = np.tile(P, (6, 1))
        world_all = _quat_rotate_batch(q_rep, local_all) + p_rep
        cam, sx, sy = self._project(world_all, pivot, dist, w, h)

        # Reshape to (6, N)
        sx6 = sx.reshape(6, n)
        sy6 = sy.reshape(6, n)
        z_fish = cam[:n, 2]
        order = np.argsort(z_fish)  # back-to-front

        # Simple heading shading for crisp depth cue
        fwd = _quat_rotate_batch(Q, np.tile(np.array([[0.0, 0.0, 1.0]], dtype=np.float32), (n, 1)))
        light = np.array([0.45, 0.70, 0.55], dtype=np.float32)
        light /= np.linalg.norm(light)
        shade_arr = 0.58 + 0.42 * np.abs(fwd @ light)

        outline = QtGui.QPen(QtGui.QColor(18, 22, 26, 140), 0.7)
        painter.setPen(outline)

        for i in order:
            lit = float(shade_arr[i])
            if strag[i] != 0:
                cr, cg, cb = 0.98, 0.78, 0.22  # Gold stragglers
            elif team[i] == 1:
                cr, cg, cb = 0.72, 0.48, 0.95  # Violet Team B
            else:
                cr, cg, cb = 0.40, 0.84, 0.98  # Cyan-silver Team A

            body_col = QtGui.QColor(
                int(min(255, cr * 255.0 * lit)),
                int(min(255, cg * 255.0 * lit)),
                int(min(255, cb * 255.0 * lit)),
                240,
            )
            fin_col = body_col.darker(118)

            # Body quad: nose -> top -> peduncle -> bottom
            body_poly = QtGui.QPolygonF([
                QtCore.QPointF(float(sx6[0, i]), float(sy6[0, i])),
                QtCore.QPointF(float(sx6[1, i]), float(sy6[1, i])),
                QtCore.QPointF(float(sx6[3, i]), float(sy6[3, i])),
                QtCore.QPointF(float(sx6[2, i]), float(sy6[2, i])),
            ])
            painter.setBrush(body_col)
            painter.drawPolygon(body_poly)

            # Forked tail fin triangle: peduncle -> tail_top -> tail_bot
            fin_poly = QtGui.QPolygonF([
                QtCore.QPointF(float(sx6[3, i]), float(sy6[3, i])),
                QtCore.QPointF(float(sx6[4, i]), float(sy6[4, i])),
                QtCore.QPointF(float(sx6[5, i]), float(sy6[5, i])),
            ])
            painter.setBrush(fin_col)
            painter.drawPolygon(fin_poly)

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        painter.fillRect(self.rect(), QtGui.QColor("#1A1B19"))

        w, h = self.width(), self.height()

        if self._native_view is not None:
            self._draw_chrome_overlay(painter, w, h)
            painter.end()
            return

        if self._image is not None:
            self._paint_image(painter)
            self._draw_chrome_overlay(painter, w, h)
            painter.end()
            return

        # Use crisp SoA fish silhouette renderer when displaying a multi-fish school
        if self._school_attrs is not None and len(self._school_attrs.get("position", [])) > 0:
            self._paint_fish_school_soa(painter, w, h)
            self._draw_chrome_overlay(painter, w, h)
            painter.end()
            return

        if self._mesh is None or len(self._mesh.get("positions", [])) == 0:
            painter.setPen(QtGui.QColor("#80847E"))
            painter.drawText(self.rect(), QtCore.Qt.AlignCenter, self._info_text)
            self._draw_chrome_overlay(painter, w, h)
            painter.end()
            return

        pts = np.asarray(self._mesh["positions"], dtype=np.float32)
        tris = np.asarray(self._mesh["indices"], dtype=np.int32)
        cols = self._mesh.get("colors")
        has_colors = cols is not None and len(cols) == len(pts)
        if has_colors:
            cols = np.asarray(cols, dtype=np.float32)

        if pts.ndim != 2 or pts.shape[1] != 3:
            painter.end()
            return

        pmin = pts.min(axis=0)
        pmax = pts.max(axis=0)
        centroid = 0.5 * (pmin + pmax)
        radius = float(np.linalg.norm(pmax - pmin)) * 0.5
        terrain_surface = self._mesh.get("terrain_surface", False)
        if terrain_surface:
            pivot = centroid
            dist = max(0.6, radius * 2.5)
        elif radius < 1.8 and abs(float(centroid[1])) < 1.2:
            pivot = np.array([0.0, 0.0, 0.0], dtype=np.float32)
            dist = self._dist
            floor_y = -1.25
        else:
            pivot = centroid
            dist = max(2.2, radius * 2.35) if self._auto_frame else self._dist
            floor_y = float(pmin[1]) - 0.35

        if not terrain_surface:
            self._draw_floor_grid(painter, pivot, floor_y, max(1.6, min(3.5, radius * 1.15)), dist, w, h)
        cam, sx, sy_arr = self._project(pts, pivot, dist, w, h)
        if terrain_surface:
            area = self._image_area()
            scale = 0.9 * self._terrain_zoom * min(
                area.width() / max(float(np.ptp(sx)), 1e-6),
                area.height() / max(float(np.ptp(sy_arr)), 1e-6),
            )
            sx = (sx - 0.5 * (sx.min() + sx.max())) * scale + area.center().x()
            sy_arr = (sy_arr - 0.5 * (sy_arr.min() + sy_arr.max())) * scale + area.center().y()
            painter.setClipRect(area)

        if len(tris) == 0:
            pen = QtGui.QPen(QtGui.QColor("#ba98e1"), 3.0, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap)
            painter.setPen(pen)
            painter.drawPoints(QtGui.QPolygonF([
                QtCore.QPointF(float(x), float(y)) for x, y in zip(sx, sy_arr)
            ]))
            self._draw_chrome_overlay(painter, w, h)
            painter.end()
            return

        show_wire = self._mesh.get("show_wire", True)
        draw_tris = tris[::max(1, len(tris) // 3600)] if show_wire else tris
        v0 = cam[draw_tris[:, 0]]
        v1 = cam[draw_tris[:, 1]]
        v2 = cam[draw_tris[:, 2]]
        fn = np.cross(v1 - v0, v2 - v0)
        fn = fn / np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-6)

        tri_z = (v0[:, 2] + v1[:, 2] + v2[:, 2]) / 3.0
        order = np.argsort(tri_z)

        light = np.array([0.4, 0.65, 0.64], dtype=np.float32)
        light /= np.linalg.norm(light)
        ndotl = np.abs(fn @ light)

        wire_pen = QtGui.QPen(QtGui.QColor(42, 48, 54, 115), 0.65)
        painter.setPen(wire_pen if show_wire else QtCore.Qt.NoPen)
        for ti in order:
            a, b, c = draw_tris[ti]
            lit = 0.35 + 0.65 * float(ndotl[ti])
            if has_colors:
                cr, cg, cb = (cols[a] + cols[b] + cols[c]) / 3.0 if not show_wire else cols[a]
                brush_col = QtGui.QColor(
                    int(min(255, cr * 255.0 * lit)),
                    int(min(255, cg * 255.0 * lit)),
                    int(min(255, cb * 255.0 * lit)),
                    232 if show_wire else 255,
                )
            else:
                shade = int(58 + 148 * float(ndotl[ti]))
                brush_col = QtGui.QColor(shade, int(shade * 1.03), int(min(255, shade * 1.08)), 228 if show_wire else 255)
            poly = QtGui.QPolygonF([
                QtCore.QPointF(float(sx[a]), float(sy_arr[a])),
                QtCore.QPointF(float(sx[b]), float(sy_arr[b])),
                QtCore.QPointF(float(sx[c]), float(sy_arr[c])),
            ])
            painter.setBrush(brush_col)
            painter.drawPolygon(poly)

        painter.setClipping(False)
        self._draw_chrome_overlay(painter, w, h)
        painter.end()
