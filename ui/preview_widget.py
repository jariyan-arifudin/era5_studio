# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""Lightweight optional EPSG:4326 Grid Preview widget using QPainter."""

from __future__ import annotations

import math
from typing import Optional, Set, Tuple

from qgis.PyQt.QtCore import QRectF, Qt
from qgis.PyQt.QtGui import QBrush, QColor, QFont, QPainter, QPalette, QPen
from qgis.PyQt.QtWidgets import QLabel, QVBoxLayout, QWidget

from ..core.catalogs import DATASETS
from ..core.i18n import tr
from ..core.qt_compat import qenum


class _GridCanvas(QWidget):
    """Draws native ERA5 grid spacing, AOI bbox, +1 px collar, and point marker."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(280, 260)
        self._datasets: Set[str] = {"land"}
        self._bbox: Tuple[float, float, float, float] = (-7.55, 110.05, -8.22, 110.85)
        self._clip_mode: str = "collar"
        self._pt_lat: float = -7.7956
        self._pt_lon: float = 110.3695
        self._show_nodata_note: bool = True

    def update_state(
        self,
        datasets: Set[str],
        bbox: Optional[Tuple[float, float, float, float]],
        clip_mode: str,
        pt_lat: float,
        pt_lon: float,
    ):
        self._datasets = set(datasets)
        if bbox is not None and len(bbox) == 4 and bbox[0] > bbox[2] and bbox[3] > bbox[1]:
            self._bbox = bbox
        self._clip_mode = clip_mode
        self._pt_lat = pt_lat
        self._pt_lon = pt_lon
        self._show_nodata_note = "land" in self._datasets and "single" not in self._datasets
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(qenum(QPainter, "RenderHint", "Antialiasing"), True)

        pal = self.palette()
        bg = pal.color(qenum(QPalette, "ColorRole", "Base"))
        fg = pal.color(qenum(QPalette, "ColorRole", "Text"))
        mid = pal.color(qenum(QPalette, "ColorRole", "Mid"))

        w = float(self.width())
        h = float(self.height())
        p.fillRect(self.rect(), bg)

        # Neatline margin
        pad_l, pad_r, pad_t, pad_b = 46.0, 14.0, 18.0, 34.0
        plot = QRectF(pad_l, pad_t, max(40.0, w - pad_l - pad_r), max(40.0, h - pad_t - pad_b))

        # Active cell size (finest raster dataset selected)
        if "land" in self._datasets:
            res = DATASETS["land"].resolution_deg
            res_lbl = "0.1° (~9 km)"
        elif "single" in self._datasets:
            res = DATASETS["single"].resolution_deg
            res_lbl = "0.25° (~31 km)"
        elif "pressure" in self._datasets:
            res = DATASETS["pressure"].resolution_deg
            res_lbl = "0.25° (~31 km)"
        else:
            res = 0.25
            res_lbl = "Point CSV"

        n, west, s, east = self._bbox
        # Expand viewport by 2 pixels around AOI (or 3 for collar clarity)
        pad_deg = res * 2.5
        vn, vs = min(90.0, n + pad_deg), max(-90.0, s - pad_deg)
        vw, ve = max(-180.0, west - pad_deg), min(180.0, east + pad_deg)
        span_x = max(res, ve - vw)
        span_y = max(res, vn - vs)

        def to_xy(lon: float, lat: float) -> Tuple[float, float]:
            x = plot.left() + ((lon - vw) / span_x) * plot.width()
            y = plot.top() + ((vn - lat) / span_y) * plot.height()
            return x, y

        # Draw grid cells inside viewport (cap lines to keep crisp even on huge bboxes)
        col_start = math.floor(vw / res) * res
        row_start = math.floor(vs / res) * res
        max_cols = int(math.ceil(span_x / res)) + 1
        max_rows = int(math.ceil(span_y / res)) + 1
        step_x = res * max(1, max_cols // 20)
        step_y = res * max(1, max_rows // 16)

        grid_pen = QPen(mid, 0.8)
        p.setPen(grid_pen)
        p.save()
        p.setClipRect(plot)

        # Conceptual coastal hatching on southern 20% strip when ERA5-Land only
        if self._show_nodata_note:
            hatch_color = QColor(fg.red(), fg.green(), fg.blue(), 42)
            p.fillRect(
                QRectF(plot.left(), plot.top() + plot.height() * 0.78, plot.width(), plot.height() * 0.22),
                QBrush(hatch_color, qenum(Qt, "BrushStyle", "BDiagPattern")),
            )

        # Grid lines
        lon = col_start
        guard = 0
        while lon <= ve + step_x and guard < 60:
            x, _ = to_xy(lon, vs)
            p.drawLine(int(x), int(plot.top()), int(x), int(plot.bottom()))
            lon += step_x
            guard += 1

        lat = row_start
        guard = 0
        while lat <= vn + step_y and guard < 60:
            _, y = to_xy(vw, lat)
            p.drawLine(int(plot.left()), int(y), int(plot.right()), int(y))
            lat += step_y
            guard += 1

        # Draw +1 px collar box if enabled
        if self._clip_mode == "collar" and (self._datasets & {"land", "single", "pressure"}):
            cn = math.ceil(n / res) * res + res
            cs = math.floor(s / res) * res - res
            cw = math.floor(west / res) * res - res
            ce = math.ceil(east / res) * res + res
            cx0, cy0 = to_xy(cw, cn)
            cx1, cy1 = to_xy(ce, cs)
            collar_rect = QRectF(cx0, cy0, cx1 - cx0, cy1 - cy0)
            p.fillRect(collar_rect, QColor(230, 168, 36, 38))
            p.setPen(QPen(QColor(204, 138, 10), 1.6, qenum(Qt, "PenStyle", "DashLine")))
            p.drawRect(collar_rect)

        # Draw AOI bounding rectangle
        if self._datasets & {"land", "single", "pressure"}:
            ax0, ay0 = to_xy(west, n)
            ax1, ay1 = to_xy(east, s)
            aoi_rect = QRectF(ax0, ay0, ax1 - ax0, ay1 - ay0)
            p.fillRect(aoi_rect, QColor(196, 44, 44, 28))
            p.setPen(QPen(QColor(196, 44, 44), 1.8))
            p.drawRect(aoi_rect)

        # Draw Time-series point marker if active
        if "timeseries" in self._datasets:
            px, py = to_xy(self._pt_lon, self._pt_lat)
            p.setPen(QPen(QColor(255, 255, 255), 1.5))
            p.setBrush(QBrush(QColor(25, 118, 210)))
            p.drawEllipse(QRectF(px - 5, py - 5, 10, 10))

        p.restore()

        # Neatline border
        p.setPen(QPen(fg, 1.0))
        p.setBrush(qenum(Qt, "BrushStyle", "NoBrush"))
        p.drawRect(plot)

        # Axis ticks
        font = QFont()
        font.setPointSize(8)
        p.setFont(font)
        p.setPen(fg)
        p.drawText(QRectF(2, plot.top() - 4, pad_l - 6, 16), qenum(Qt, "AlignmentFlag", "AlignRight"), f"{vn:.2f}°")
        p.drawText(QRectF(2, plot.bottom() - 10, pad_l - 6, 16), qenum(Qt, "AlignmentFlag", "AlignRight"), f"{vs:.2f}°")
        p.drawText(QRectF(plot.left(), plot.bottom() + 4, 80, 14), qenum(Qt, "AlignmentFlag", "AlignLeft"), f"{vw:.2f}°")
        p.drawText(QRectF(plot.right() - 80, plot.bottom() + 4, 80, 14), qenum(Qt, "AlignmentFlag", "AlignRight"), f"{ve:.2f}°")

        # Resolution & Legend strip below plot
        p.drawText(
            QRectF(pad_l, plot.bottom() + 18, plot.width(), 14),
            qenum(Qt, "AlignmentFlag", "AlignLeft"),
            f"Grid: {res_lbl} · Mode: {self._clip_mode}",
        )
        p.end()


class GridPreviewPanel(QWidget):
    """Collapsible side panel wrapping _GridCanvas + concise legend labels."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumWidth(300)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.setSpacing(4)

        self.lbl_title = QLabel("<b>EPSG:4326 Grid Preview</b>")
        lay.addWidget(self.lbl_title)

        self.canvas = _GridCanvas(self)
        lay.addWidget(self.canvas, 1)

        self.lbl_legend = QLabel()
        self.lbl_legend.setWordWrap(True)
        lay.addWidget(self.lbl_legend)

    def update_preview(
        self,
        lang: str,
        datasets: Set[str],
        bbox: Optional[Tuple[float, float, float, float]],
        clip_mode: str,
        pt_lat: float,
        pt_lon: float,
    ):
        self.lbl_title.setText(f"<b>{tr(lang, 'preview_title')}</b>")
        parts = [
            "<span style='color:#C42C2C;'>■</span> AOI",
        ]
        if clip_mode == "collar":
            parts.append("<span style='color:#CC8A0A;'>□</span> +1 px collar")
        if "timeseries" in datasets:
            parts.append("<span style='color:#1976D2;'>●</span> Point")
        legend_html = " &nbsp;&nbsp; ".join(parts)
        if "land" in datasets and "single" not in datasets:
            legend_html += f"<br>{tr(lang, 'preview_note_nodata')}"
        self.lbl_legend.setText(legend_html)
        self.canvas.update_state(datasets, bbox, clip_mode, pt_lat, pt_lon)
