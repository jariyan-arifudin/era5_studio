# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""GDAL-based NetCDF/GRIB/ZIP processor keeping the native EPSG:4326 ERA5 grid.

Zero pip dependencies: uses ``osgeo.gdal``, ``osgeo.ogr``, ``osgeo.osr``, and
``numpy`` bundled with QGIS. Never resamples raster pixels.
"""

from __future__ import annotations

import csv
import datetime
import math
import os
import re
from typing import Callable, Dict, List, Optional, Tuple

from ..core.catalogs import VARIABLE_BY_KEY, WIND_PAIRS
from ..core.processing_utils import compute_native_window, safe_extract_zip, sanitize_filename

NODATA_VAL = -9999.0


def _import_gdal_numpy():
    from osgeo import gdal, ogr, osr
    import numpy as np
    gdal.UseExceptions()
    return gdal, ogr, osr, np


def gdal_version_string() -> str:
    try:
        from osgeo import gdal
        return str(gdal.__version__)
    except Exception:
        return "unavailable"


def unpack_if_zip(downloaded_path: str, work_dir: str) -> List[str]:
    """Return list of extracted data files (handles .zip safely via Zip-Slip check)."""
    low = downloaded_path.lower()
    if low.endswith(".zip"):
        extract_dir = os.path.join(work_dir, sanitize_filename(os.path.basename(downloaded_path)) + "_unz")
        members = safe_extract_zip(downloaded_path, extract_dir)
        data_files = [
            m for m in members
            if m.lower().endswith((".nc", ".nc4", ".cdf", ".grib", ".grb", ".grib2", ".csv", ".tif"))
        ]
        return data_files or members
    return [downloaded_path]


def _normalize_var_match(target_var: str, candidate_text: str) -> bool:
    """Match a CDS variable key against GDAL subdataset name or band metadata."""
    if not candidate_text:
        return False
    low = candidate_text.lower()
    spec = VARIABLE_BY_KEY.get(target_var)
    aliases = [target_var.lower()]
    if spec is not None:
        aliases.extend(a.lower() for a in spec.aliases)

    # Exact token match first (prevents 't' matching 'total_precipitation')
    tokens = [tok for tok in re.split(r"[^a-z0-9_]+", low) if tok]
    for alias in aliases:
        if alias in tokens:
            return True
    # Subdataset suffix match like NETCDF:"...":t2m
    if ":" in low:
        tail = low.rsplit(":", 1)[-1].strip()
        if tail in aliases:
            return True
    return False


def _parse_epoch_timestamp(meta: Dict[str, str], desc: str = "") -> Optional[datetime.datetime]:
    """Extract UTC datetime from NetCDF or GRIB band metadata."""
    # 1. GRIB_VALID_TIME e.g. "1736812800 sec UTC"
    for k in ("GRIB_VALID_TIME", "GRIB_REF_TIME"):
        val = meta.get(k, "")
        if val:
            m = re.search(r"(\d{9,11})", val)
            if m:
                try:
                    return datetime.datetime.fromtimestamp(int(m.group(1)), tz=datetime.timezone.utc).replace(tzinfo=None)
                except (ValueError, OSError, OverflowError) as exc:
                    _ = exc

    # 2. NETCDF_DIM_valid_time / NETCDF_DIM_time
    for time_key in ("NETCDF_DIM_valid_time", "NETCDF_DIM_time", "valid_time", "time"):
        raw = meta.get(time_key, "")
        if not raw:
            continue
        m_num = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*$", raw)
        if not m_num:
            continue
        num = float(m_num.group(1))
        units = meta.get(f"{time_key.replace('NETCDF_DIM_', '')}#units", "") or meta.get("units", "")
        if not units:
            # Look for any units entry referencing 'since'
            for mk, mv in meta.items():
                if mk.lower().endswith("#units") and "since" in mv.lower():
                    units = mv
                    break
        if "since" in units.lower():
            m_u = re.match(r"\s*(seconds|hours|days|minutes)\s+since\s+(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}:\d{2}(?::\d{2})?))?", units, re.I)
            if m_u:
                unit_name, d_str, t_str = m_u.group(1).lower(), m_u.group(2), m_u.group(3) or "00:00:00"
                if len(t_str) == 5:
                    t_str += ":00"
                try:
                    base = datetime.datetime.strptime(f"{d_str} {t_str}", "%Y-%m-%d %H:%M:%S")
                    if unit_name == "seconds":
                        return base + datetime.timedelta(seconds=num)
                    if unit_name == "minutes":
                        return base + datetime.timedelta(minutes=num)
                    if unit_name == "hours":
                        return base + datetime.timedelta(hours=num)
                    if unit_name == "days":
                        return base + datetime.timedelta(days=num)
                except ValueError:
                    pass
        # Fallback: unix epoch heuristic (seconds since 1970)
        if num > 1_000_000_000:
            try:
                return datetime.datetime.fromtimestamp(num, tz=datetime.timezone.utc).replace(tzinfo=None)
            except (ValueError, OSError, OverflowError) as exc:
                _ = exc
        # Fallback: hours since 1900-01-01 (classic ERA5 NetCDF convention)
        if 100_000 <= num <= 2_500_000:
            return datetime.datetime(1900, 1, 1) + datetime.timedelta(hours=num)

    # 3. Direct ISO date inside description
    m_iso = re.search(r"(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}):(\d{2}))?", desc or "")
    if m_iso:
        y_m_d = m_iso.group(1)
        hh = m_iso.group(2) or "00"
        mm = m_iso.group(3) or "00"
        try:
            return datetime.datetime.strptime(f"{y_m_d} {hh}:{mm}", "%Y-%m-%d %H:%M")
        except ValueError:
            pass
    return None


def _open_subdatasets(gdal, file_path: str) -> List[Tuple[str, str]]:
    """Return list of (gdal_path, descriptive_label) for NetCDF/GRIB."""
    ds = gdal.Open(file_path, gdal.GA_ReadOnly)
    if ds is None:
        return []
    subs = ds.GetSubDatasets() or []
    if subs:
        out = [(str(s[0]), str(s[1])) for s in subs]
        ds = None
        return out
    cnt = ds.RasterCount
    ds = None
    if cnt > 0:
        return [(file_path, os.path.basename(file_path))]
    return []


def _wrap_lon_0_360_to_180(arr, gt, np):
    """Shift 0..360 global longitude raster into -180..180 without resampling."""
    ox, px_w, rx, oy, ry, px_h = gt
    width = arr.shape[-1]
    if ox >= -0.01 and (ox + width * px_w) > 180.5:
        shift = int(round((180.0 - ox) / px_w)) % width
        if 0 < shift < width:
            arr_shifted = np.roll(arr, width - shift, axis=-1)
            new_ox = ox - 360.0 if ox >= 180.0 else -180.0
            if ox >= 0 and abs((ox + width * px_w) - 360.0) < px_w * 2.0:
                new_ox = ox - (width - shift) * px_w
            return arr_shifted, (new_ox, px_w, rx, oy, ry, px_h)
    return arr, gt


def _convert_units(arr, var_key: str, raw_unit: str, conv_k2c: bool, conv_m2mm: bool, np):
    """Convert units safely without double-converting or touching NaNs."""
    spec = VARIABLE_BY_KEY.get(var_key)
    u = (raw_unit or "").strip().lower()
    final_unit = raw_unit or (spec.raw_unit if spec else "")

    if spec is None:
        return arr, final_unit

    if spec.conv_kind == "kelvin" and conv_k2c:
        # Only convert if raw units indicate Kelvin or values are clearly Kelvin (>150)
        finite = np.isfinite(arr)
        is_kelvin = ("k" in u and "c" not in u) or (not u and np.any(finite) and float(np.nanmean(arr)) > 150.0)
        if is_kelvin:
            arr = np.where(finite, arr - 273.15, np.nan)
            final_unit = "°C"

    elif spec.conv_kind == "meters" and conv_m2mm:
        # Only convert if units are meters (not already mm)
        is_meters = (u in ("m", "m of water equivalent", "meter", "meters")) or (not u)
        if is_meters and "mm" not in u:
            finite = np.isfinite(arr)
            arr = np.where(finite, arr * 1000.0, np.nan)
            final_unit = "mm"

    return arr, final_unit


def _rasterize_aoi_mask(gdal, ogr, osr, features_wkt: List[Tuple[str, str, str]], out_gt, width: int, height: int, np):
    """Rasterize EPSG:4326 polygon WKTs strictly onto the target native ERA5 grid."""
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    mem_drv = ogr.GetDriverByName("Memory")
    vds = mem_drv.CreateDataSource("aoi_mem")
    lyr = vds.CreateLayer("aoi", srs=srs, geom_type=ogr.wkbMultiPolygon)

    for _fid, _label, wkt in features_wkt:
        geom = ogr.CreateGeometryFromWkt(wkt)
        if geom is None or geom.IsEmpty():
            continue
        feat = ogr.Feature(lyr.GetLayerDefn())
        feat.SetGeometry(geom)
        lyr.CreateFeature(feat)
        feat = None

    mask_ds = gdal.GetDriverByName("MEM").Create("", width, height, 1, gdal.GDT_Byte)
    mask_ds.SetGeoTransform(out_gt)
    mask_ds.SetProjection(srs.ExportToWkt())
    mask_ds.GetRasterBand(1).Fill(0)

    gdal.RasterizeLayer(mask_ds, [1], lyr, burn_values=[1], options=["ALL_TOUCHED=FALSE"])
    mask = mask_ds.GetRasterBand(1).ReadAsArray()

    # Tiny AOI fallback: if polygon covers zero pixel centers, rasterize touched pixels
    if not np.any(mask == 1):
        mask_ds.GetRasterBand(1).Fill(0)
        gdal.RasterizeLayer(mask_ds, [1], lyr, burn_values=[1], options=["ALL_TOUCHED=TRUE"])
        mask = mask_ds.GetRasterBand(1).ReadAsArray()

    mask_ds = None
    vds = None
    return mask == 1


def _write_geotiff(gdal, osr, out_path: str, bands_data, band_descs: List[str], out_gt, unit: str, np):
    """Write single-band or multi-band Float32 compressed EPSG:4326 GeoTIFF."""
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    n_bands = len(bands_data)
    height, width = bands_data[0].shape

    drv = gdal.GetDriverByName("GTiff")
    opts = ["COMPRESS=DEFLATE", "TILED=YES", "PREDICTOR=2"]
    ds = drv.Create(out_path, width, height, n_bands, gdal.GDT_Float32, options=opts)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    ds.SetGeoTransform(out_gt)
    ds.SetProjection(srs.ExportToWkt())
    if unit:
        ds.SetMetadataItem("UNIT", unit)

    for idx, arr in enumerate(bands_data, start=1):
        out_arr = np.where(np.isfinite(arr), arr.astype(np.float32), np.float32(NODATA_VAL))
        band = ds.GetRasterBand(idx)
        band.SetNoDataValue(NODATA_VAL)
        band.WriteArray(out_arr)
        if idx - 1 < len(band_descs) and band_descs[idx - 1]:
            band.SetDescription(band_descs[idx - 1])
        if unit:
            band.SetMetadataItem("units", unit)
        band.FlushCache()

    ds.FlushCache()
    ds = None


def _read_band_array_float(band, xoff: int, yoff: int, xsize: int, ysize: int, np):
    raw = band.ReadAsArray(xoff, yoff, xsize, ysize).astype(np.float64)
    nodata = band.GetNoDataValue()
    meta = band.GetMetadata() or {}
    # Apply explicit CF scale_factor/add_offset only if GDAL hasn't already applied them
    if nodata is not None and math.isfinite(float(nodata)):
        raw = np.where(np.isclose(raw, float(nodata), rtol=1e-6, atol=1e-6), np.nan, raw)
    # Guard fill values stored in metadata
    fill_str = meta.get("_FillValue") or meta.get("missing_value")
    if fill_str:
        try:
            fv = float(fill_str)
            if math.isfinite(fv):
                raw = np.where(np.isclose(raw, fv, rtol=1e-6, atol=1e-6), np.nan, raw)
        except ValueError:
            pass
    # GDAL NetCDF sometimes flags NaN cleanly already; normalize +/-inf
    raw = np.where(np.isfinite(raw), raw, np.nan)
    unit = str(band.GetUnitType() or meta.get("units") or "").strip()
    return raw, unit, meta


def process_chunk_to_geotiffs(
    data_files: List[str],
    out_root: str,
    folder_tag: str,
    variables: List[str],
    temporal_mode: str,
    period_dates: List[str],
    pressure_levels: List[str],
    bbox_nwse: Tuple[float, float, float, float],
    clip_mode: str,
    aoi_features_wkt: List[Tuple[str, str, str]],
    conv_k2c: bool,
    conv_m2mm: bool,
    conv_wind: bool,
    log_cb: Optional[Callable[[str, str], None]] = None,
) -> List[Tuple[str, str, str, str]]:
    """Convert downloaded NetCDF/GRIB chunk into locked GeoTIFF outputs.

    Returns list of tuples: (abs_tif_path, variable, level_hpa, period_label).
    """
    gdal, ogr, osr, np = _import_gdal_numpy()
    collar_px = 1 if clip_mode == "collar" else 0
    written: List[Tuple[str, str, str, str]] = []

    # Cache extracted arrays for wind speed/direction derivation: (level, period_label, var_key) -> (bands, descs, gt)
    wind_cache: Dict[Tuple[str, str, str], Tuple[List, List[str], tuple]] = {}

    raster_files = [f for f in data_files if f.lower().endswith((".nc", ".nc4", ".cdf", ".grib", ".grb", ".grib2", ".tif"))]
    if not raster_files:
        raise RuntimeError("Downloaded archive contained no NetCDF or GRIB raster files.")

    # Index all available subdatasets across chunk files
    subdataset_pool: List[Tuple[str, str, str]] = []
    for rf in raster_files:
        for gd_path, desc in _open_subdatasets(gdal, rf):
            subdataset_pool.append((gd_path, desc, rf))

    levels_to_run = pressure_levels if pressure_levels else [""]

    for var_key in variables:
        for lvl in levels_to_run:
            # Find matching subdatasets (or fall back to inspecting all bands of single file)
            matched_sources = [s for s in subdataset_pool if _normalize_var_match(var_key, s[1]) or _normalize_var_match(var_key, s[0])]
            if not matched_sources:
                matched_sources = subdataset_pool

            # Collect matching bands grouped by period key (YYYY-MM-DD for daily/hourly, YYYY-MM for monthly)
            grouped: Dict[str, List[Tuple[Optional[datetime.datetime], object, str, tuple]]] = {}

            for gd_path, sub_desc, _rf in matched_sources:
                ds = gdal.Open(gd_path, gdal.GA_ReadOnly)
                if ds is None or ds.RasterCount == 0:
                    continue
                gt = ds.GetGeoTransform()
                width, height = ds.RasterXSize, ds.RasterYSize

                # Handle global 0..360 longitude transparently by reading full row once when needed
                needs_wrap = gt[0] >= -0.01 and (gt[0] + width * gt[1]) > 180.5

                for b_idx in range(1, ds.RasterCount + 1):
                    band = ds.GetRasterBand(b_idx)
                    meta = band.GetMetadata() or {}
                    b_desc = band.GetDescription() or ""
                    ds_meta_str = " ".join([sub_desc, b_desc, meta.get("GRIB_ELEMENT", ""), meta.get("GRIB_SHORT_NAME", ""), meta.get("NETCDF_VARNAME", "")])

                    if not _normalize_var_match(var_key, ds_meta_str) and len(matched_sources) != 1 and len(subdataset_pool) > 1:
                        # Skip unrelated variables inside multi-variable GRIB/NetCDF
                        continue

                    # Match pressure level if requested
                    if lvl:
                        lvl_tag = str(meta.get("NETCDF_DIM_pressure_level") or meta.get("GRIB_LEVEL") or "")
                        if lvl_tag and re.sub(r"[^0-9.]", "", lvl_tag) != lvl:
                            # Also check description text for hPa level
                            if f"{lvl} " not in ds_meta_str and f"={lvl}" not in ds_meta_str:
                                continue

                    ts = _parse_epoch_timestamp(meta, b_desc)
                    if temporal_mode == "monthly":
                        pkey = ts.strftime("%Y-%m") if ts else (period_dates[0][:7] if period_dates else "monthly")
                    else:
                        pkey = ts.strftime("%Y-%m-%d") if ts else (period_dates[0] if period_dates else "day")

                    if period_dates:
                        if temporal_mode == "monthly":
                            allowed_p = {d[:7] for d in period_dates}
                        else:
                            allowed_p = set(period_dates)
                        if ts is not None and pkey not in allowed_p:
                            continue

                    if needs_wrap:
                        full_arr, raw_unit, _ = _read_band_array_float(band, 0, 0, width, height, np)
                        full_arr, w_gt = _wrap_lon_0_360_to_180(full_arr, gt, np)
                        xoff, yoff, xsize, ysize = compute_native_window(w_gt, width, height, bbox_nwse, collar_px)
                        arr = full_arr[yoff:yoff + ysize, xoff:xoff + xsize]
                        out_gt = (w_gt[0] + xoff * w_gt[1], w_gt[1], 0.0, w_gt[3] + yoff * w_gt[5], 0.0, w_gt[5])
                    else:
                        xoff, yoff, xsize, ysize = compute_native_window(gt, width, height, bbox_nwse, collar_px)
                        arr, raw_unit, _ = _read_band_array_float(band, xoff, yoff, xsize, ysize, np)
                        out_gt = (gt[0] + xoff * gt[1], gt[1], 0.0, gt[3] + yoff * gt[5], 0.0, gt[5])

                    arr, final_unit = _convert_units(arr, var_key, raw_unit, conv_k2c, conv_m2mm, np)
                    grouped.setdefault(pkey, []).append((ts, arr, final_unit, out_gt))

                ds = None

            if not grouped:
                if log_cb:
                    log_cb("warn", f"No raster bands matched variable '{var_key}'" + (f" ({lvl} hPa)" if lvl else ""))
                continue

            # Write locked GeoTIFF per period
            for pkey in sorted(grouped.keys()):
                entries = sorted(grouped[pkey], key=lambda item: item[0] or datetime.datetime.min)
                out_gt = entries[0][3]
                final_unit = entries[0][2]
                h, w = entries[0][1].shape

                # Strict polygon mask ONLY when clip_mode == 'exact' AND polygon WKTs exist
                mask = None
                if clip_mode == "exact" and aoi_features_wkt:
                    mask = _rasterize_aoi_mask(gdal, ogr, osr, aoi_features_wkt, out_gt, w, h, np)

                bands_arr = []
                band_descs = []
                for idx, (ts, arr, _u, _gt) in enumerate(entries):
                    if mask is not None:
                        arr = np.where(mask, arr, np.nan)
                    bands_arr.append(arr)
                    if temporal_mode == "hourly":
                        lbl = ts.strftime("%Y-%m-%d %H:00 UTC") if ts else f"Band {idx + 1}"
                    else:
                        lbl = f"{var_key} {pkey}"
                    band_descs.append(lbl)

                lvl_suffix = f"_{lvl}hPa" if lvl else ""
                if temporal_mode == "hourly":
                    n_b = len(bands_arr)
                    fname = f"{folder_tag}_{var_key}{lvl_suffix}_hourly_{n_b}band_{pkey}.tif"
                else:
                    fname = f"{folder_tag}_{var_key}{lvl_suffix}_{pkey}.tif"

                out_path = os.path.join(out_root, folder_tag, fname)
                _write_geotiff(gdal, osr, out_path, bands_arr, band_descs, out_gt, final_unit, np)
                written.append((out_path, var_key, lvl, pkey))

                if conv_wind and var_key in ("10m_u_component_of_wind", "10m_v_component_of_wind", "u_component_of_wind", "v_component_of_wind"):
                    wind_cache[(lvl, pkey, var_key)] = (bands_arr, band_descs, out_gt)

    # Derive wind speed & meteorological direction if both u and v were extracted
    if conv_wind:
        for u_key, v_key, prefix in WIND_PAIRS:
            keys_u = [k for k in wind_cache if k[2] == u_key]
            for lvl, pkey, _ in keys_u:
                if (lvl, pkey, v_key) not in wind_cache:
                    continue
                u_bands, u_descs, out_gt = wind_cache[(lvl, pkey, u_key)]
                v_bands, _v_descs, _ = wind_cache[(lvl, pkey, v_key)]
                if len(u_bands) != len(v_bands):
                    continue
                spd_bands, dir_bands = [], []
                for ua, va in zip(u_bands, v_bands):
                    valid = np.isfinite(ua) & np.isfinite(va)
                    spd = np.where(valid, np.hypot(ua, va), np.nan)
                    wdir = np.where(valid, (180.0 + np.degrees(np.arctan2(ua, va))) % 360.0, np.nan)
                    spd_bands.append(spd)
                    dir_bands.append(wdir)

                lvl_suffix = f"_{lvl}hPa" if lvl else ""
                if temporal_mode == "hourly":
                    n_b = len(spd_bands)
                    f_spd = f"{folder_tag}_{prefix}_speed{lvl_suffix}_hourly_{n_b}band_{pkey}.tif"
                    f_dir = f"{folder_tag}_{prefix}_direction{lvl_suffix}_hourly_{n_b}band_{pkey}.tif"
                else:
                    f_spd = f"{folder_tag}_{prefix}_speed{lvl_suffix}_{pkey}.tif"
                    f_dir = f"{folder_tag}_{prefix}_direction{lvl_suffix}_{pkey}.tif"

                p_spd = os.path.join(out_root, folder_tag, f_spd)
                p_dir = os.path.join(out_root, folder_tag, f_dir)
                _write_geotiff(gdal, osr, p_spd, spd_bands, u_descs, out_gt, "m/s", np)
                _write_geotiff(gdal, osr, p_dir, dir_bands, u_descs, out_gt, "deg_from", np)
                written.append((p_spd, f"{prefix}_speed", lvl, pkey))
                written.append((p_dir, f"{prefix}_direction", lvl, pkey))

    return written


def save_timeseries_csv(
    data_files: List[str],
    out_csv_path: str,
    pt_lat: float,
    pt_lon: float,
    variables: List[str],
    conv_k2c: bool,
    conv_m2mm: bool,
) -> str:
    """Copy CDS CSV directly or extract nearest grid point series from NetCDF/GRIB."""
    os.makedirs(os.path.dirname(os.path.abspath(out_csv_path)), exist_ok=True)
    csv_files = [f for f in data_files if f.lower().endswith(".csv")]
    if csv_files:
        # Merge or copy first CSV cleanly
        with open(csv_files[0], "r", encoding="utf-8", errors="replace", newline="") as src,              open(out_csv_path, "w", encoding="utf-8", newline="") as dst:
            dst.write(src.read())
        return out_csv_path

    # Extract point value directly from NetCDF/GRIB raster via GDAL
    gdal, _ogr, _osr, np = _import_gdal_numpy()
    rows: List[List[str]] = []
    for rf in data_files:
        for gd_path, desc in _open_subdatasets(gdal, rf):
            ds = gdal.Open(gd_path, gdal.GA_ReadOnly)
            if ds is None or ds.RasterCount == 0:
                continue
            gt = ds.GetGeoTransform()
            col = int(round((pt_lon - gt[0]) / gt[1]))
            row = int(round((pt_lat - gt[3]) / gt[5]))
            col = max(0, min(ds.RasterXSize - 1, col))
            row = max(0, min(ds.RasterYSize - 1, row))
            for b_idx in range(1, ds.RasterCount + 1):
                band = ds.GetRasterBand(b_idx)
                arr, raw_unit, meta = _read_band_array_float(band, col, row, 1, 1, np)
                matched_var = next((v for v in variables if _normalize_var_match(v, desc)), os.path.basename(rf))
                arr, final_unit = _convert_units(arr, matched_var, raw_unit, conv_k2c, conv_m2mm, np)
                ts = _parse_epoch_timestamp(meta, band.GetDescription() or "")
                val = float(arr[0, 0]) if np.isfinite(arr[0, 0]) else ""
                rows.append([
                    ts.isoformat() if ts else f"band_{b_idx}",
                    matched_var,
                    f"{pt_lat:.4f}",
                    f"{pt_lon:.4f}",
                    f"{val:.6g}" if isinstance(val, float) else "",
                    final_unit,
                ])
            ds = None

    with open(out_csv_path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["datetime_utc", "variable", "latitude", "longitude", "value", "unit"])
        w.writerows(rows)
    return out_csv_path
