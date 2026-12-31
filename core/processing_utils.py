# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""Pure-Python helpers for dates, bounding boxes, native grid windows, units, and safe ZIP extraction."""

from __future__ import annotations

import datetime
import math
import os
import zipfile
from typing import List, Optional, Tuple


def iter_dates(start: datetime.date, end: datetime.date) -> List[datetime.date]:
    if start > end:
        return []
    days = (end - start).days + 1
    return [start + datetime.timedelta(days=i) for i in range(days)]


def iter_months(start: datetime.date, end: datetime.date) -> List[Tuple[int, int]]:
    s_key = (start.year, start.month)
    e_key = (end.year, end.month)
    if s_key > e_key:
        return []
    result: List[Tuple[int, int]] = []
    y, m = s_key
    while (y, m) <= e_key:
        result.append((y, m))
        m += 1
        if m > 12:
            m = 1
            y += 1
    return result


def group_dates_by_month(dates: List[datetime.date]) -> List[Tuple[int, int, List[str]]]:
    """Group date list into (year, month, ['01','02',...]) chunks for CDS API."""
    buckets = {}
    for dt in dates:
        key = (dt.year, dt.month)
        buckets.setdefault(key, []).append(f"{dt.day:02d}")
    return [(y, m, buckets[(y, m)]) for (y, m) in sorted(buckets)]


def auto_timezone_from_lon(mid_lon: float) -> str:
    """Estimate integer UTC offset string from midpoint longitude."""
    offset = int(max(-12, min(14, round(mid_lon / 15.0))))
    return f"UTC{offset:+03d}:00"


def cds_timezone_str(ui_tz: str) -> str:
    """Convert 'UTC+07:00' to CDS lowercase format 'utc+07:00'."""
    s = (ui_tz or "UTC+00:00").strip().lower()
    if not s.startswith("utc"):
        return "utc+00:00"
    return s


def is_bbox_in_indonesia(bbox: Tuple[float, float, float, float]) -> bool:
    """Return True when bbox center falls roughly inside Indonesia (95°E–141°E, 12°S–7°N)."""
    north, west, south, east = bbox
    mid_lon = (west + east) / 2.0
    mid_lat = (north + south) / 2.0
    return 95.0 <= mid_lon <= 141.0 and -12.0 <= mid_lat <= 7.0


def validate_bbox(bbox: Optional[Tuple[float, float, float, float]]) -> Optional[str]:
    """Validate [N, W, S, E] bounding box; returns error code or None if valid."""
    if bbox is None or len(bbox) != 4:
        return "empty"
    n, w, s, e = bbox
    if any(not math.isfinite(float(v)) for v in bbox):
        return "empty"
    if n <= s or e <= w:
        return "inverted"
    if n > 90.0 or s < -90.0:
        return "lat_bounds"
    if w < -180.0 or e > 180.0:
        return "lon_bounds"
    return None


def compute_native_window(
    geotransform: Tuple[float, float, float, float, float, float],
    raster_width: int,
    raster_height: int,
    bbox_nwse: Tuple[float, float, float, float],
    collar_pixels: int = 0,
) -> Tuple[int, int, int, int]:
    """Compute unresampled pixel window (xoff, yoff, xsize, ysize) covering bbox + optional collar."""
    origin_x, px_w, _, origin_y, _, px_h = geotransform
    north, west, south, east = bbox_nwse

    if px_w <= 0 or px_h >= 0:
        raise ValueError("Unsupported raster orientation; expected north-up EPSG:4326 grid.")

    # Pixel indices covering [west, east] and [south, north]
    col_min = math.floor((west - origin_x) / px_w)
    col_max = math.ceil((east - origin_x) / px_w)
    row_min = math.floor((north - origin_y) / px_h)
    row_max = math.ceil((south - origin_y) / px_h)

    if col_max <= col_min:
        col_max = col_min + 1
    if row_max <= row_min:
        row_max = row_min + 1

    pad = max(0, int(collar_pixels))
    x0 = max(0, col_min - pad)
    x1 = min(raster_width, col_max + pad)
    y0 = max(0, row_min - pad)
    y1 = min(raster_height, row_max + pad)

    if x1 <= x0 or y1 <= y0:
        raise ValueError("AOI bounding box does not intersect the downloaded ERA5 raster grid.")

    return int(x0), int(y0), int(x1 - x0), int(y1 - y0)


def wind_speed_dir_met(u: float, v: float) -> Tuple[float, float]:
    """Compute wind speed (m/s) and meteorological direction (degrees FROM, 0–360)."""
    spd = math.hypot(u, v)
    direction = (180.0 + math.degrees(math.atan2(u, v))) % 360.0
    return spd, direction


def safe_extract_zip(zip_path: str, dest_dir: str) -> List[str]:
    """Extract a ZIP archive safely while blocking Zip-Slip path traversal."""
    extracted: List[str] = []
    dest_abs = os.path.realpath(dest_dir)
    os.makedirs(dest_abs, exist_ok=True)

    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            member = info.filename
            if info.is_dir():
                continue
            target_path = os.path.realpath(os.path.join(dest_abs, member))
            # os.path.commonpath works across Python 3.7–3.14 (QGIS 3.22 through QGIS 4.x)
            if os.path.commonpath([dest_abs, target_path]) != dest_abs:
                raise ValueError(f"Blocked unsafe ZIP member path: {member}")
            os.makedirs(os.path.dirname(target_path), exist_ok=True)
            with zf.open(info, "r") as src, open(target_path, "wb") as dst:
                while True:
                    chunk = src.read(65536)
                    if not chunk:
                        break
                    dst.write(chunk)
            extracted.append(target_path)
    return extracted


def sanitize_filename(text: str) -> str:
    """Replace characters unsafe for Windows/macOS/Linux filenames."""
    bad = '<>:"/\\|?* '
    out = "".join("_" if ch in bad else ch for ch in text.strip())
    while "__" in out:
        out = out.replace("__", "_")
    return out.strip("_.") or "output"
