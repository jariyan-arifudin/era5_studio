# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""Live AOI & ERA5 EPSG:4326 Grid Preview panel embedded with QgsMapCanvas."""

from __future__ import annotations

import math
from typing import List, Optional, Set, Tuple

from qgis.PyQt.QtCore import QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QBrush, QColor, QPainter, QPen, QPolygonF
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
    QgsRectangle,
)
from qgis.gui import QgsMapCanvas, QgsMapCanvasItem

from ..core.catalogs import DATASETS, LAYER_GROUP_NAME
from ..core.i18n import tr
from ..core.qt_compat import qenum

WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")


class Era5GridOverlayItem(QgsMapCanvasItem):
    """Vector overlay rendering active AOI polygon/extent and native ERA5 grid cells."""

    MAX_CELLS = 1600

    def __init__(self, canvas: QgsMapCanvas):
        super().__init__(canvas)
        self._canvas = canvas
        self.aoi_geoms_4326: List[QgsGeometry] = []
        self.bbox_4326: Optional[QgsRectangle] = None
        self.step_deg: float = 0.1
        self.clip_mode: str = "exact"
        self.show_graticule: bool = True
        self.point_4326: Optional[QgsPointXY] = None
        self.rendered_cells: int = 0
        self.truncated: bool = False

    def set_state(
        self,
        bbox_4326: Optional[QgsRectangle],
        aoi_geoms_4326: Optional[List[QgsGeometry]],
        step_deg: float = 0.1,
        clip_mode: str = "exact",
        show_graticule: bool = True,
        point_4326: Optional[QgsPointXY] = None,
    ):
        self.prepareGeometryChange()
        self.bbox_4326 = bbox_4326
        self.aoi_geoms_4326 = aoi_geoms_4326 or []
        self.step_deg = max(0.05, float(step_deg))
        self.clip_mode = clip_mode
        self.show_graticule = show_graticule
        self.point_4326 = point_4326
        self.updatePosition()
        self.update()

    def boundingRect(self) -> QRectF:
        return QRectF(self._canvas.rect())

    def _to_canvas_point(
        self, pt_4326: QgsPointXY, xform: Optional[QgsCoordinateTransform]
    ) -> QPointF:
        pt_map = xform.transform(pt_4326) if xform is not None else pt_4326
        return self.toCanvasCoordinates(pt_map)

    def _cell_polygon_canvas(
        self,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        xform: Optional[QgsCoordinateTransform],
    ) -> QPolygonF:
        corners = [
            QgsPointXY(x0, y0),
            QgsPointXY(x1, y0),
            QgsPointXY(x1, y1),
            QgsPointXY(x0, y1),
        ]
        return QPolygonF([self._to_canvas_point(c, xform) for c in corners])

    def _draw_qgs_geom(
        self,
        painter: QPainter,
        geom: QgsGeometry,
        xform: Optional[QgsCoordinateTransform],
    ):
        if geom.isEmpty():
            return
        g = QgsGeometry(geom)
        if xform is not None:
            try:
                g.transform(xform)
            except Exception:
                return
        if g.isMultipart():
            polys = g.asMultiPolygon()
        else:
            single = g.asPolygon()
            polys = [single] if single else []

        for poly in polys:
            for ring_idx, ring in enumerate(poly):
                if not ring:
                    continue
                qpoly = QPolygonF([self.toCanvasCoordinates(pt) for pt in ring])
                if ring_idx == 0:
                    painter.drawPolygon(qpoly)
                else:
                    painter.drawPolyline(qpoly)

    def paint(self, painter: QPainter, option=None, widget=None):
        if self.bbox_4326 is None or self.bbox_4326.isEmpty() or self.bbox_4326.isNull():
            return

        dest_crs = self._canvas.mapSettings().destinationCrs()
        xform = None
        if dest_crs.isValid() and dest_crs != WGS84:
            xform = QgsCoordinateTransform(WGS84, dest_crs, QgsProject.instance())

        pen_dash = qenum(Qt, "PenStyle", "DashLine")
        pen_solid = qenum(Qt, "PenStyle", "SolidLine")

        painter.save()
        painter.setRenderHint(qenum(QPainter, "RenderHint", "Antialiasing"), True)

        s = self.step_deg
        w = math.floor(self.bbox_4326.xMinimum() / s) * s
        e = math.ceil(self.bbox_4326.xMaximum() / s) * s
        lat_s = math.floor(self.bbox_4326.yMinimum() / s) * s
        lat_n = math.ceil(self.bbox_4326.yMaximum() / s) * s

        n_cols = max(1, int(round((e - w) / s)))
        n_rows = max(1, int(round((lat_n - lat_s) / s)))
        self.truncated = (n_cols * n_rows) > self.MAX_CELLS
        self.rendered_cells = 0

        # Graticule lines
        if self.show_graticule and n_cols <= 60 and n_rows <= 60:
            painter.setPen(QPen(QColor(80, 95, 110, 95), 0.8, pen_dash))
            for c in range(n_cols + 1):
                lon = w + c * s
                p0 = self._to_canvas_point(QgsPointXY(lon, lat_s), xform)
                p1 = self._to_canvas_point(QgsPointXY(lon, lat_n), xform)
                painter.drawLine(p0, p1)
            for r in range(n_rows + 1):
                lat = lat_s + r * s
                p0 = self._to_canvas_point(QgsPointXY(w, lat), xform)
                p1 = self._to_canvas_point(QgsPointXY(e, lat), xform)
                painter.drawLine(p0, p1)

        # Native ERA5 cells (exact AOI intersection + optional +1 px collar)
        if not self.truncated:
            inside_cells: Set[Tuple[int, int]] = set()
            use_poly = len(self.aoi_geoms_4326) > 0
            for r in range(n_rows):
                y0 = lat_s + r * s
                y1 = y0 + s
                for c in range(n_cols):
                    x0 = w + c * s
                    x1 = x0 + s
                    if not use_poly:
                        inside_cells.add((r, c))
                    else:
                        cell_geom = QgsGeometry.fromRect(QgsRectangle(x0, y0, x1, y1))
                        if any(cell_geom.intersects(g) for g in self.aoi_geoms_4326):
                            inside_cells.add((r, c))

            collar_cells: Set[Tuple[int, int]] = set()
            if self.clip_mode == "collar":
                for r, c in inside_cells:
                    for dr in (-1, 0, 1):
                        for dc in (-1, 0, 1):
                            nb = (r + dr, c + dc)
                            if nb not in inside_cells:
                                collar_cells.add(nb)

            if collar_cells:
                painter.setPen(QPen(QColor(204, 138, 10, 220), 1.1, pen_dash))
                painter.setBrush(QBrush(QColor(230, 168, 36, 40)))
                for r, c in collar_cells:
                    x0 = w + c * s
                    y0 = lat_s + r * s
                    painter.drawPolygon(self._cell_polygon_canvas(x0, y0, x0 + s, y0 + s, xform))

            painter.setPen(QPen(QColor(31, 95, 139, 185), 0.9, pen_solid))
            painter.setBrush(QBrush(QColor(31, 95, 139, 55)))
            for r, c in inside_cells:
                x0 = w + c * s
                y0 = lat_s + r * s
                painter.drawPolygon(self._cell_polygon_canvas(x0, y0, x0 + s, y0 + s, xform))

            self.rendered_cells = len(inside_cells) + len(collar_cells)

        # AOI outline
        painter.setPen(QPen(QColor(185, 56, 44, 240), 2.0, pen_solid))
        painter.setBrush(QBrush(QColor(185, 56, 44, 26)))
        if self.aoi_geoms_4326:
            for geom in self.aoi_geoms_4326:
                self._draw_qgs_geom(painter, geom, xform)
        else:
            rect_poly = self._cell_polygon_canvas(
                self.bbox_4326.xMinimum(),
                self.bbox_4326.yMinimum(),
                self.bbox_4326.xMaximum(),
                self.bbox_4326.yMaximum(),
                xform,
            )
            painter.drawPolygon(rect_poly)

        # Optional Time-Series point marker
        if self.point_4326 is not None:
            ppt = self._to_canvas_point(self.point_4326, xform)
            painter.setPen(QPen(QColor(255, 255, 255), 1.4))
            painter.setBrush(QBrush(QColor(25, 118, 210)))
            painter.drawEllipse(ppt, 5.0, 5.0)

        painter.restore()


class GridPreviewPanel(QWidget):
    """Collapsible right panel embedding a real QgsMapCanvas synced with the project."""

    def __init__(self, iface=None, parent=None, output_group_name: str = LAYER_GROUP_NAME):
        super().__init__(parent)
        self.iface = iface
        self.output_group_name = output_group_name
        self._last_zoom_extent_4326: Optional[QgsRectangle] = None
        self._last_state: Optional[dict] = None

        self.setMinimumWidth(380)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.setSpacing(5)

        self.lbl_title = QLabel("<b>EPSG:4326 Grid Preview</b>")
        lay.addWidget(self.lbl_title)

        tb = QHBoxLayout()
        tb.setSpacing(6)
        self.chk_bg_layers = QCheckBox("Project Layers")
        self.chk_bg_layers.setChecked(True)
        self.chk_grat = QCheckBox("Graticule")
        self.chk_grat.setChecked(True)
        self.btn_zoom_aoi = QPushButton("Zoom to AOI")
        tb.addWidget(self.chk_bg_layers)
        tb.addWidget(self.chk_grat)
        tb.addStretch(1)
        tb.addWidget(self.btn_zoom_aoi)
        lay.addLayout(tb)

        self.canvas = QgsMapCanvas(self)
        self.canvas.setMinimumSize(360, 290)
        self.canvas.setFrameShape(qenum(QFrame, "Shape", "StyledPanel"))
        self.canvas.enableAntiAliasing(True)
        lay.addWidget(self.canvas, 1)

        self.overlay = Era5GridOverlayItem(self.canvas)

        self.lbl_legend = QLabel()
        self.lbl_legend.setWordWrap(True)
        self.lbl_meta = QLabel()
        self.lbl_meta.setWordWrap(True)
        self.lbl_meta.setStyleSheet("color: #555555; font-size: 11px;")
        lay.addWidget(self.lbl_legend)
        lay.addWidget(self.lbl_meta)

        self.chk_bg_layers.toggled.connect(self._on_bg_toggle)
        self.chk_grat.toggled.connect(self._on_grat_toggle)
        self.btn_zoom_aoi.clicked.connect(self.zoom_to_aoi)

    def _collect_project_layers(self, aoi_layer=None):
        root = QgsProject.instance().layerTreeRoot()
        out_grp = root.findGroup(self.output_group_name)
        skip_ids = {tl.layerId() for tl in out_grp.findLayers()} if out_grp else set()

        chosen = []
        seen = set()
        if aoi_layer is not None and aoi_layer.isValid():
            chosen.append(aoi_layer)
            seen.add(aoi_layer.id())

        if self.chk_bg_layers.isChecked() and self.iface is not None and self.iface.mapCanvas() is not None:
            for lyr in self.iface.mapCanvas().layers():
                if lyr is not None and lyr.isValid() and lyr.id() not in seen and lyr.id() not in skip_ids:
                    chosen.append(lyr)
                    seen.add(lyr.id())
        return chosen

    def _on_bg_toggle(self, _checked: bool):
        if self._last_state is not None:
            self.update_preview(**self._last_state, zoom=False)

    def _on_grat_toggle(self, checked: bool):
        self.overlay.show_graticule = checked
        self.overlay.update()

    def update_preview(
        self,
        lang: str,
        datasets: Set[str],
        bbox: Optional[Tuple[float, float, float, float]],
        clip_mode: str,
        pt_lat: float,
        pt_lon: float,
        source_label: str = "Manual bbox",
        aoi_layer=None,
        selected_only: bool = False,
        zoom: bool = False,
    ):
        self._last_state = dict(
            lang=lang,
            datasets=set(datasets),
            bbox=bbox,
            clip_mode=clip_mode,
            pt_lat=pt_lat,
            pt_lon=pt_lon,
            source_label=source_label,
            aoi_layer=aoi_layer,
            selected_only=selected_only,
        )

        self.lbl_title.setText(f"<b>{tr(lang, 'preview_title')}</b>")

        if "land" in datasets:
            step_deg = DATASETS["land"].resolution_deg
            res_lbl = "~9 km"
        elif "single" in datasets:
            step_deg = DATASETS["single"].resolution_deg
            res_lbl = "~31 km"
        elif "pressure" in datasets:
            step_deg = DATASETS["pressure"].resolution_deg
            res_lbl = "~31 km"
        else:
            step_deg = 0.25
            res_lbl = "Point CSV"

        bbox_4326 = None
        if bbox is not None and len(bbox) == 4 and bbox[0] > bbox[2] and bbox[3] > bbox[1]:
            n, w, s, e = bbox
            bbox_4326 = QgsRectangle(w, s, e, n)

        if self.iface is not None and self.iface.mapCanvas() is not None:
            main_canvas = self.iface.mapCanvas()
            dest_crs = main_canvas.mapSettings().destinationCrs()
            if dest_crs.isValid():
                self.canvas.setDestinationCrs(dest_crs)
            self.canvas.setCanvasColor(main_canvas.canvasColor())

        layers = self._collect_project_layers(aoi_layer=aoi_layer)
        self.canvas.setLayers(layers)

        aoi_geoms_4326: List[QgsGeometry] = []
        if aoi_layer is not None and aoi_layer.isValid():
            lyr_crs = aoi_layer.crs()
            to_4326 = (
                QgsCoordinateTransform(lyr_crs, WGS84, QgsProject.instance())
                if lyr_crs.isValid() and lyr_crs != WGS84
                else None
            )
            feats = aoi_layer.selectedFeatures() if selected_only else aoi_layer.getFeatures()
            for idx, feat in enumerate(feats):
                if idx >= 500:
                    break
                g = feat.geometry()
                if g and not g.isEmpty():
                    g_copy = QgsGeometry(g)
                    if to_4326 is not None:
                        try:
                            g_copy.transform(to_4326)
                        except Exception as exc:
                            _ = exc
                            continue
                    aoi_geoms_4326.append(g_copy)

        pt = QgsPointXY(pt_lon, pt_lat) if "timeseries" in datasets else None
        self.overlay.set_state(
            bbox_4326=bbox_4326,
            aoi_geoms_4326=aoi_geoms_4326,
            step_deg=step_deg,
            clip_mode=clip_mode,
            show_graticule=self.chk_grat.isChecked(),
            point_4326=pt,
        )

        self._last_zoom_extent_4326 = QgsRectangle(bbox_4326) if bbox_4326 is not None else None
        if zoom:
            self.zoom_to_aoi()
        self.canvas.refresh()

        parts = [
            "<span style='color:#B9382C;'><b>■</b></span> AOI",
            f"<span style='color:#1F5F8B;'><b>□</b></span> Grid {step_deg}° ({res_lbl})",
        ]
        if clip_mode == "collar":
            parts.append("<span style='color:#CC8A0A;'><b>--</b></span> Collar +1 px")
        if "timeseries" in datasets:
            parts.append("<span style='color:#1976D2;'><b>●</b></span> Point")
        legend_html = " &nbsp;&nbsp; ".join(parts)
        if "land" in datasets and "single" not in datasets:
            legend_html += f"<br>{tr(lang, 'preview_note_nodata')}"
        self.lbl_legend.setText(legend_html)

        if self.overlay.truncated:
            self.lbl_meta.setText(
                f"Source: {source_label} · Clip: {clip_mode} · Zoom in / narrow bbox to display individual grid cells."
            )
        else:
            self.lbl_meta.setText(
                f"Source: {source_label} · Clip: {clip_mode} · {self.overlay.rendered_cells} grid cell(s)"
            )

    def zoom_to_aoi(self):
        if self._last_zoom_extent_4326 is None or self._last_zoom_extent_4326.isEmpty():
            return
        ext = QgsRectangle(self._last_zoom_extent_4326)
        dest_crs = self.canvas.mapSettings().destinationCrs()
        if dest_crs.isValid() and dest_crs != WGS84:
            xform = QgsCoordinateTransform(WGS84, dest_crs, QgsProject.instance())
            try:
                ext = xform.transformBoundingBox(ext)
            except Exception as exc:
                _ = exc
        ext.scale(1.22)
        self.canvas.setExtent(ext)
        self.canvas.refresh()

    def cleanup(self):
        """Release map canvas references cleanly on dialog close/unload."""
        try:
            self.canvas.stopRendering()
            self.canvas.setLayers([])
        except Exception as exc:
            _ = exc
