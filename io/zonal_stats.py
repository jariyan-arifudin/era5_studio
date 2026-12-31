# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""Zonal statistics CSV exporter calculated strictly on original AOI polygons."""

from __future__ import annotations

import csv
import math
import os
from typing import List, Tuple


def compute_zonal_stats_csv(
    raster_records: List[Tuple[str, str, str, str, str]],
    aoi_features_wkt: List[Tuple[str, str, str]],
    out_csv_path: str,
) -> str:
    """Compute zonal statistics per AOI polygon feature (never expanded by +1 px collar).

    :param raster_records: list of (tif_path, dataset_key, variable, level_hpa, period_label)
    :param aoi_features_wkt: list of (feature_id, feature_label, wkt_epsg4326)
    :param out_csv_path: output CSV path
    """
    from osgeo import gdal, ogr, osr
    import numpy as np

    gdal.UseExceptions()
    os.makedirs(os.path.dirname(os.path.abspath(out_csv_path)), exist_ok=True)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)

    rows: List[List[str]] = []

    for tif_path, ds_key, var_key, lvl, period in raster_records:
        if not os.path.exists(tif_path):
            continue
        ds = gdal.Open(tif_path, gdal.GA_ReadOnly)
        if ds is None:
            continue
        gt = ds.GetGeoTransform()
        width, height = ds.RasterXSize, ds.RasterYSize
        unit = str(ds.GetMetadataItem("UNIT") or "")

        features = aoi_features_wkt if aoi_features_wkt else [("bbox", "AOI_BBOX", "")]

        for b_idx in range(1, ds.RasterCount + 1):
            band = ds.GetRasterBand(b_idx)
            b_unit = str(band.GetMetadataItem("units") or unit)
            nodata = band.GetNoDataValue()
            arr = band.ReadAsArray().astype(np.float64)
            if nodata is not None and math.isfinite(float(nodata)):
                arr = np.where(np.isclose(arr, float(nodata), rtol=1e-6, atol=1e-6), np.nan, arr)

            for fid, label, wkt in features:
                if wkt:
                    mem_drv = ogr.GetDriverByName("Memory")
                    vds = mem_drv.CreateDataSource("z_mem")
                    lyr = vds.CreateLayer("poly", srs=srs, geom_type=ogr.wkbMultiPolygon)
                    geom = ogr.CreateGeometryFromWkt(wkt)
                    if geom is None or geom.IsEmpty():
                        vds = None
                        continue
                    feat = ogr.Feature(lyr.GetLayerDefn())
                    feat.SetGeometry(geom)
                    lyr.CreateFeature(feat)
                    feat = None

                    mask_ds = gdal.GetDriverByName("MEM").Create("", width, height, 1, gdal.GDT_Byte)
                    mask_ds.SetGeoTransform(gt)
                    mask_ds.SetProjection(srs.ExportToWkt())
                    mask_ds.GetRasterBand(1).Fill(0)
                    gdal.RasterizeLayer(mask_ds, [1], lyr, burn_values=[1], options=["ALL_TOUCHED=FALSE"])
                    mask = mask_ds.GetRasterBand(1).ReadAsArray() == 1
                    if not np.any(mask):
                        mask_ds.GetRasterBand(1).Fill(0)
                        gdal.RasterizeLayer(mask_ds, [1], lyr, burn_values=[1], options=["ALL_TOUCHED=TRUE"])
                        mask = mask_ds.GetRasterBand(1).ReadAsArray() == 1
                    mask_ds = None
                    vds = None
                    vals = arr[mask]
                else:
                    vals = arr.ravel()

                total = int(vals.size)
                valid_vals = vals[np.isfinite(vals)]
                n_valid = int(valid_vals.size)
                n_nodata = total - n_valid

                if n_valid > 0:
                    mean_v = f"{float(np.mean(valid_vals)):.4f}"
                    min_v = f"{float(np.min(valid_vals)):.4f}"
                    max_v = f"{float(np.max(valid_vals)):.4f}"
                    std_v = f"{float(np.std(valid_vals)):.4f}"
                    sum_v = f"{float(np.sum(valid_vals)):.4f}"
                else:
                    mean_v = min_v = max_v = std_v = sum_v = ""

                rows.append([
                    ds_key,
                    var_key,
                    lvl,
                    period,
                    str(b_idx),
                    str(fid),
                    str(label),
                    str(total),
                    str(n_valid),
                    str(n_nodata),
                    mean_v,
                    min_v,
                    max_v,
                    std_v,
                    sum_v,
                    b_unit,
                ])
        ds = None

    with open(out_csv_path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow([
            "dataset", "variable", "level_hpa", "period", "band",
            "feature_id", "aoi_name", "count_total", "count_valid",
            "count_nodata", "mean", "min", "max", "std", "sum", "unit",
        ])
        w.writerows(rows)
    return out_csv_path
