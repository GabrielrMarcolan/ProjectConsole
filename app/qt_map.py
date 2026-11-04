"""Image-backed Qt view for shared territory plots."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QGraphicsEllipseItem, QGraphicsPixmapItem, QGraphicsPolygonItem, QGraphicsScene, QGraphicsTextItem, QGraphicsView

try:
    from .operations import MAP_HEIGHT, MAP_WIDTH, point_in_polygon
except ImportError:
    from operations import MAP_HEIGHT, MAP_WIDTH, point_in_polygon


OWNER_COLORS = {
    "NEUTRAL": "#e6c45a",
    "LSH": "#45db88",
    "ENEMY": "#ed4245",
    "GOVERNMENT": "#a678df",
}
MISSION_COLORS = {
    "LOW": "#45db88",
    "MEDIUM": "#e6c45a",
    "HIGH": "#ff9d45",
    "EXTREME": "#ff4d5a",
}


def map_image_path():
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "app" / "img" / "example_map.png"
    return Path(__file__).resolve().parents[1] / "img" / "example_map.png"


class TerritoryMapCanvas(QGraphicsView):
    """Pan/zoom map with selectable territory and administrator polygon editing."""

    plotSelected = Signal(object)
    mapClicked = Signal(float, float)

    def __init__(self, *, admin=False, parent=None):
        super().__init__(parent)
        self.admin = bool(admin)
        self.plots = []
        self.selected_plot_id = None
        self.drawing = False
        self.editing_boundary = False
        self.draw_points = []
        self.dragging_vertex = None
        self._did_initial_fit = False
        self._image = QPixmap(str(map_image_path()))
        if self._image.isNull():
            raise RuntimeError(f"Could not load map image: {map_image_path()}")
        self._scene = QGraphicsScene(self)
        self._scene.setSceneRect(0, 0, MAP_WIDTH, MAP_HEIGHT)
        self.setScene(self._scene)
        self._scene.addItem(QGraphicsPixmapItem(self._image))
        self.setRenderHints(
            self.renderHints()
            | QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
        )
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setBackgroundBrush(QColor("#0d1511"))
        self.setMinimumSize(420, 300)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._did_initial_fit:
            self.fitInView(self._scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
            self._did_initial_fit = True

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self._did_initial_fit:
            self.fitInView(self._scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def set_plots(self, plots):
        self.plots = [dict(plot) for plot in plots]
        self.selected_plot_id = (
            self.selected_plot_id
            if any(int(plot["id"]) == self.selected_plot_id for plot in self.plots)
            else None
        )
        self._render_plots()

    def set_selected_plot(self, plot_id):
        self.selected_plot_id = int(plot_id) if plot_id is not None else None
        self._render_plots()

    def start_drawing(self):
        if not self.admin:
            raise PermissionError("Administrator privileges are required.")
        self.drawing = True
        self.editing_boundary = False
        self.draw_points = []
        self.dragging_vertex = None
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self._render_draft()

    def edit_boundary(self, plot):
        if not self.admin:
            raise PermissionError("Administrator privileges are required.")
        self.drawing = True
        self.editing_boundary = True
        self.draw_points = [tuple(point) for point in plot["polygon"]]
        self.selected_plot_id = int(plot["id"])
        self.dragging_vertex = None
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self._render_plots()

    def cancel_drawing(self):
        self.drawing = False
        self.editing_boundary = False
        self.draw_points = []
        self.dragging_vertex = None
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self._render_plots()

    def center_map(self):
        self.fitInView(self._scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def zoom(self, direction):
        factor = 1.2 if direction > 0 else 1 / 1.2
        current = self.transform().m11()
        if 0.15 <= current * factor <= 5:
            self.scale(factor, factor)

    def wheelEvent(self, event):
        self.zoom(1 if event.angleDelta().y() > 0 else -1)
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton and self.admin and self.drawing:
            self._insert_vertex(self.mapToScene(event.position().toPoint()))
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            point = self.mapToScene(event.position().toPoint())
            if self.drawing and self.editing_boundary:
                vertex = self._nearest_vertex(point)
                if vertex is not None:
                    self.dragging_vertex = vertex
                    event.accept()
                    return
                event.accept()
                return
            if self.drawing:
                if not (0 <= point.x() <= MAP_WIDTH and 0 <= point.y() <= MAP_HEIGHT):
                    event.accept()
                    return
                self.draw_points.append((point.x(), point.y()))
                self._render_draft()
                event.accept()
                return
            self._select_at(point)
            self._press_position = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.dragging_vertex is not None:
            point = self.mapToScene(event.position().toPoint())
            self.draw_points[self.dragging_vertex] = (
                min(MAP_WIDTH, max(0.0, point.x())),
                min(MAP_HEIGHT, max(0.0, point.y())),
            )
            self._render_draft()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self.dragging_vertex = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if self.admin and self.drawing and self.editing_boundary and len(self.draw_points) > 3:
            point = self.mapToScene(event.position().toPoint())
            vertex = self._nearest_vertex(point)
            if vertex is not None:
                self.draw_points.pop(vertex)
                self._render_draft()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def _select_at(self, point):
        selected = next(
            (
                plot for plot in reversed(self.plots)
                if point_in_polygon((point.x(), point.y()), plot["polygon"])
            ),
            None,
        )
        plot_id = int(selected["id"]) if selected else None
        self.set_selected_plot(plot_id)
        self.plotSelected.emit(plot_id)
        self.mapClicked.emit(point.x(), point.y())

    def _nearest_vertex(self, point):
        if not self.draw_points:
            return None
        threshold = max(6.0, 12.0 / max(self.transform().m11(), 0.01))
        closest = min(
            range(len(self.draw_points)),
            key=lambda index: (self.draw_points[index][0] - point.x()) ** 2
            + (self.draw_points[index][1] - point.y()) ** 2,
        )
        x, y = self.draw_points[closest]
        return closest if (x - point.x()) ** 2 + (y - point.y()) ** 2 <= threshold**2 else None

    def _insert_vertex(self, point):
        if len(self.draw_points) < 2:
            return
        best = None
        for index, start in enumerate(self.draw_points):
            end = self.draw_points[(index + 1) % len(self.draw_points)]
            dx, dy = end[0] - start[0], end[1] - start[1]
            length_squared = dx * dx + dy * dy
            fraction = 0 if not length_squared else max(
                0,
                min(1, ((point.x() - start[0]) * dx + (point.y() - start[1]) * dy) / length_squared),
            )
            projected = (start[0] + fraction * dx, start[1] + fraction * dy)
            distance = (projected[0] - point.x()) ** 2 + (projected[1] - point.y()) ** 2
            if best is None or distance < best[0]:
                best = (distance, index, projected)
        threshold = max(6.0, 12.0 / max(self.transform().m11(), 0.01))
        if best and best[0] <= threshold**2:
            self.draw_points.insert(best[1] + 1, best[2])
            self._render_draft()

    def _render_plots(self):
        for item in self._scene.items():
            if item.data(0) == "plot":
                self._scene.removeItem(item)
        for plot in self.plots:
            polygon = QPolygonF([QPointF(float(x), float(y)) for x, y in plot["polygon"]])
            owner = str(plot.get("actual_owner") if self.admin else plot.get("owner", "NEUTRAL")).upper()
            color_value = (
                OWNER_COLORS.get(owner, OWNER_COLORS["NEUTRAL"])
                if owner in ("ENEMY", "GOVERNMENT")
                else plot.get("custom_color") or OWNER_COLORS.get(owner, OWNER_COLORS["NEUTRAL"])
            )
            color = QColor(color_value)
            selected = int(plot["id"]) == self.selected_plot_id
            item = QGraphicsPolygonItem(polygon)
            item.setData(0, "plot")
            item.setData(1, int(plot["id"]))
            color.setAlpha(92)
            item.setBrush(QBrush(color))
            item.setPen(QPen(QColor("#54f5a1" if selected else color.name()), 3 if selected else 1.5))
            item.setZValue(1)
            self._scene.addItem(item)

            mission = plot.get("mission")
            show_name = self.admin or str(plot.get("owner", "")).upper() == "LSH"
            if show_name:
                center = polygon.boundingRect().center()
                label = QGraphicsTextItem(str(plot.get("name", "")))
                label.setDefaultTextColor(QColor("#f1f5ed"))
                label.setPos(center)
                label.setZValue(2)
                label.setData(0, "plot")
                self._scene.addItem(label)
            if mission and (mission.get("revealed") or mission.get("system_recon") or mission.get("manual_ping")):
                bounds = polygon.boundingRect()
                marker = QGraphicsEllipseItem(bounds.center().x() - 6, bounds.center().y() - 6, 12, 12)
                marker_color = (
                    "#ed4245" if mission.get("system_recon")
                    else "#3498db" if mission.get("manual_ping")
                    else MISSION_COLORS.get(str(mission.get("relocation_risk", "LOW")).upper(), "#45db88")
                )
                marker.setBrush(QBrush(QColor(marker_color)))
                marker.setPen(QPen(QColor("#101010"), 1))
                marker.setZValue(3)
                marker.setData(0, "plot")
                self._scene.addItem(marker)
        self._render_draft()

    def _render_draft(self):
        for item in self._scene.items():
            if item.data(0) == "draft":
                self._scene.removeItem(item)
        if not self.draw_points:
            return
        polygon = QPolygonF([QPointF(x, y) for x, y in self.draw_points])
        draft = QGraphicsPolygonItem(polygon)
        draft.setData(0, "draft")
        draft.setBrush(QBrush(QColor(84, 221, 245, 60)) if len(self.draw_points) >= 3 else Qt.BrushStyle.NoBrush)
        draft.setPen(QPen(QColor("#54ddf5"), 2, Qt.PenStyle.DashLine))
        draft.setZValue(10)
        self._scene.addItem(draft)
        for x, y in self.draw_points:
            vertex = QGraphicsEllipseItem(x - 5, y - 5, 10, 10)
            vertex.setData(0, "draft")
            vertex.setBrush(QBrush(QColor("#54ddf5")))
            vertex.setPen(QPen(QColor("#070b09"), 1))
            vertex.setZValue(11)
            self._scene.addItem(vertex)
