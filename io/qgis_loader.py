# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""Main-thread QGIS loader: Singleband gray style inside a single Layer Group."""

from __future__ import annotations

import os
from typing import List, Set, Tuple

from qgis.core import (
    QgsContrastEnhancement,
    QgsProject,
    QgsRasterBandStats,
    QgsRasterLayer,
    QgsSingleBandGrayRenderer,
    QgsVectorLayer,
)

from ..core.catalogs import LAYER_GROUP_NAME
from ..core.qt_compat import qenum


def _apply_singleband_gray(layer: QgsRasterLayer):
    """Style raster as crisp Singleband gray with min–max stretch."""
    provider = layer.dataProvider()
    if provider is None:
        return
    renderer = QgsSingleBandGrayRenderer(provider, 1)
    ce = QgsContrastEnhancement(provider.dataType(1))
    alg = qenum(QgsContrastEnhancement, "ContrastEnhancementAlgorithm", "StretchToMinimumMaximum")
    ce.setContrastEnhancementAlgorithm(alg)

    try:
        stats_all = qenum(QgsRasterBandStats, "Stat", "All")
        stats = provider.bandStatistics(1, stats_all, layer.extent(), 0)
        if stats.minimumValue <= stats.maximumValue:
            ce.setMinimumValue(stats.minimumValue)
            ce.setMaximumValue(stats.maximumValue)
    except Exception as exc:  # keep default renderer stats
        _ = exc

    renderer.setContrastEnhancement(ce)
    layer.setRenderer(renderer)


def load_outputs_to_qgis(
    raster_records: List[Tuple[str, str, str, str, str]],
    csv_paths: List[str],
    day1_only: bool = True,
    group_name: str = LAYER_GROUP_NAME,
) -> int:
    """Load generated GeoTIFFs & CSVs into one QGIS Layer Group (main thread only)."""
    project = QgsProject.instance()
    root = project.layerTreeRoot()

    # Reuse or create single top-level group
    group = root.findGroup(group_name)
    if group is None:
        group = root.insertGroup(0, group_name)

    loaded = 0
    seen_first_series: Set[Tuple[str, str, str]] = set()
    dataset_groups = {}

    for tif_path, ds_key, var_key, lvl, _period in raster_records:
        if not os.path.exists(tif_path):
            continue
        name = os.path.splitext(os.path.basename(tif_path))[0]
        rlayer = QgsRasterLayer(tif_path, name, "gdal")
        if not rlayer.isValid():
            continue

        _apply_singleband_gray(rlayer)
        project.addMapLayer(rlayer, False)

        # Group neatly per dataset inside ERA5_Studio_Output
        sub = dataset_groups.get(ds_key)
        if sub is None:
            sub = group.findGroup(ds_key)
            if sub is None:
                sub = group.addGroup(ds_key)
            dataset_groups[ds_key] = sub

        node = sub.addLayer(rlayer)
        series_key = (ds_key, var_key, lvl)
        if day1_only:
            if series_key not in seen_first_series:
                seen_first_series.add(series_key)
                node.setItemVisibilityChecked(True)
            else:
                node.setItemVisibilityChecked(False)
        else:
            node.setItemVisibilityChecked(True)
        loaded += 1

    for csv_path in csv_paths:
        if not os.path.exists(csv_path):
            continue
        name = os.path.splitext(os.path.basename(csv_path))[0]
        uri = f"file:///{csv_path.replace(os.sep, '/')}?type=csv&detectTypes=yes&geomType=none"
        vlayer = QgsVectorLayer(uri, name, "delimitedtext")
        if vlayer.isValid():
            project.addMapLayer(vlayer, False)
            node = group.addLayer(vlayer)
            node.setItemVisibilityChecked(False)
            loaded += 1

    return loaded
