# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""Single-source-of-truth batch output planner, CDS chunker, and pre-flight validator."""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from .catalogs import (
    DATASETS,
    RASTER_DATASET_ORDER,
    VARIABLE_BY_KEY,
    variable_allowed_for_datasets,
)
from .i18n import tr
from .processing_utils import (
    cds_timezone_str,
    group_dates_by_month,
    is_bbox_in_indonesia,
    iter_dates,
    iter_months,
    validate_bbox,
)


@dataclass
class BatchConfig:
    datasets: Set[str]
    temporal_mode: str  # daily | hourly | monthly
    start_date: datetime.date
    end_date: datetime.date
    hours: List[int]
    pressure_levels: List[str]
    variables: List[str]
    product_type: str
    daily_stat: str
    daily_freq: str
    time_zone: str
    data_format: str
    download_format: str
    conv_k2c: bool
    conv_m2mm: bool
    conv_wind: bool
    aoi_source: str  # layer | canvas | manual
    has_aoi_layer: bool
    aoi_layer_name: str
    aoi_selected_only: bool
    aoi_selected_count: int
    bbox: Optional[Tuple[float, float, float, float]]  # (N, W, S, E)
    clip_mode: str  # exact | collar
    pt_lat: float
    pt_lon: float
    zonal_csv: bool
    auto_load: bool
    day1_only: bool
    include_arco: bool
    out_dir: str
    auto_rc: bool
    cdsapirc_found: bool
    endpoint: str
    api_key: str
    use_cdsapi_fallback: bool = False
    # Pre-serialized EPSG:4326 polygon WKTs for thread-safe QgsTask access
    aoi_features_wkt: List[Tuple[str, str, str]] = field(default_factory=list)  # (fid, label, wkt)


@dataclass
class PlannedOutput:
    rel_path: str
    kind: str  # "raster" | "csv_zonal" | "csv_timeseries" | "citations"
    dataset_key: str = ""
    variable: str = ""
    level_hpa: str = ""
    period_label: str = ""
    band_count: int = 1


@dataclass
class RequestChunk:
    dataset_key: str
    cds_dataset_id: str
    temporal_mode: str
    variables: List[str]
    level_hpa: Optional[str]
    year: int
    month: int
    days: List[str]
    request_payload: Dict[str, object]


@dataclass
class PreflightItem:
    level: str  # "ok" | "warn" | "err"
    label: str
    detail: str
    fix_action: str = ""  # "" | "settings" | "tab1" | "tab2" | "add_single"


@dataclass
class ValidationResult:
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    tab_errors: Dict[str, int] = field(default_factory=lambda: {"data": 0, "spatial": 0, "settings": 0})
    items: List[PreflightItem] = field(default_factory=list)
    planned_outputs: List[PlannedOutput] = field(default_factory=list)
    chunk_count: int = 0
    summary_text: str = ""

    @property
    def is_valid(self) -> bool:
        return len(self.errors) == 0


def _active_raster_datasets(cfg: BatchConfig) -> List[str]:
    return [k for k in RASTER_DATASET_ORDER if k in cfg.datasets]


def build_planned_outputs(cfg: BatchConfig) -> List[PlannedOutput]:
    """Single source of truth for preview list, summary counts, task writer, and layer loader."""
    outputs: List[PlannedOutput] = []
    raster_ds = _active_raster_datasets(cfg)
    dates = iter_dates(cfg.start_date, cfg.end_date)
    months = iter_months(cfg.start_date, cfg.end_date)

    for ds in raster_ds:
        spec = DATASETS[ds]
        tag = spec.folder_tag
        compatible_vars = [v for v in cfg.variables if variable_allowed_for_datasets(v, {ds})]
        if not compatible_vars:
            continue
        levels = cfg.pressure_levels if ds == "pressure" else [""]

        for var in compatible_vars:
            for lvl in levels:
                lvl_suffix = f"_{lvl}hPa" if lvl else ""
                if cfg.temporal_mode == "daily":
                    for dt in dates:
                        ds_str = dt.isoformat()
                        outputs.append(
                            PlannedOutput(
                                rel_path=f"{tag}/{tag}_{var}{lvl_suffix}_{ds_str}.tif",
                                kind="raster",
                                dataset_key=ds,
                                variable=var,
                                level_hpa=lvl,
                                period_label=ds_str,
                                band_count=1,
                            )
                        )
                elif cfg.temporal_mode == "hourly":
                    n_bands = max(1, len(cfg.hours))
                    for dt in dates:
                        ds_str = dt.isoformat()
                        outputs.append(
                            PlannedOutput(
                                rel_path=f"{tag}/{tag}_{var}{lvl_suffix}_hourly_{n_bands}band_{ds_str}.tif",
                                kind="raster",
                                dataset_key=ds,
                                variable=var,
                                level_hpa=lvl,
                                period_label=ds_str,
                                band_count=n_bands,
                            )
                        )
                elif cfg.temporal_mode == "monthly":
                    for y, m in months:
                        ym = f"{y:04d}-{m:02d}"
                        outputs.append(
                            PlannedOutput(
                                rel_path=f"{tag}/{tag}_{var}{lvl_suffix}_{ym}.tif",
                                kind="raster",
                                dataset_key=ds,
                                variable=var,
                                level_hpa=lvl,
                                period_label=ym,
                                band_count=1,
                            )
                        )

    if "timeseries" in cfg.datasets:
        lat_s = f"{cfg.pt_lat:.4f}"
        lon_s = f"{cfg.pt_lon:.4f}"
        outputs.append(
            PlannedOutput(
                rel_path=f"timeseries_csv/point_{lat_s}_{lon_s}.csv",
                kind="csv_timeseries",
                dataset_key="timeseries",
                period_label=f"{cfg.start_date.isoformat()}_{cfg.end_date.isoformat()}",
            )
        )

    if raster_ds and cfg.zonal_csv and dates:
        s_tag = cfg.start_date.isoformat()
        e_tag = cfg.end_date.isoformat()
        outputs.append(
            PlannedOutput(
                rel_path=f"zonal_stats/zonal_stats_{s_tag}_{e_tag}.csv",
                kind="csv_zonal",
                period_label=f"{s_tag}_{e_tag}",
            )
        )

    if outputs:
        outputs.append(PlannedOutput(rel_path="CITATIONS_AND_LICENSE.txt", kind="citations"))

    return outputs


def build_request_chunks(cfg: BatchConfig) -> List[RequestChunk]:
    """Split requests by month to respect CDS field limits cleanly."""
    chunks: List[RequestChunk] = []
    dates = iter_dates(cfg.start_date, cfg.end_date)
    if not dates:
        return chunks
    month_groups = group_dates_by_month(dates)
    hours_fmt = [f"{h:02d}:00" for h in sorted(set(cfg.hours))]

    for ds in _active_raster_datasets(cfg):
        spec = DATASETS[ds]
        compatible_vars = [v for v in cfg.variables if variable_allowed_for_datasets(v, {ds})]
        if not compatible_vars:
            continue
        cds_id = spec.cds_ids[cfg.temporal_mode]
        area = list(cfg.bbox) if cfg.bbox is not None else None

        # Slight bbox buffer when downloading so +1 px collar pixels are always present in source file
        dl_area = None
        if area is not None:
            pad = spec.resolution_deg * 2.0 if cfg.clip_mode == "collar" else spec.resolution_deg
            dl_area = [
                round(min(90.0, area[0] + pad), 4),
                round(max(-180.0, area[1] - pad), 4),
                round(max(-90.0, area[2] - pad), 4),
                round(min(180.0, area[3] + pad), 4),
            ]

        for y, m, day_strs in month_groups:
            payload: Dict[str, object] = {
                "variable": list(compatible_vars),
                "year": f"{y:04d}",
                "month": f"{m:02d}",
                "data_format": cfg.data_format,
                "download_format": cfg.download_format,
            }
            if dl_area is not None:
                payload["area"] = dl_area

            if cfg.temporal_mode == "daily":
                payload["day"] = day_strs
                payload["daily_statistic"] = cfg.daily_stat
                payload["time_zone"] = cds_timezone_str(cfg.time_zone)
                payload["frequency"] = cfg.daily_freq
                if ds in ("single", "pressure"):
                    payload["product_type"] = [cfg.product_type]
            elif cfg.temporal_mode == "hourly":
                payload["day"] = day_strs
                payload["time"] = hours_fmt or ["00:00"]
                if ds in ("single", "pressure"):
                    payload["product_type"] = [cfg.product_type]
            elif cfg.temporal_mode == "monthly":
                if ds == "land":
                    payload["product_type"] = ["monthly_averaged_reanalysis"]
                    payload["time"] = ["00:00"]
                else:
                    pt = cfg.product_type
                    if not pt.startswith("monthly_averaged"):
                        pt = "monthly_averaged_reanalysis"
                    payload["product_type"] = [pt]
                    payload["time"] = ["00:00"]

            if ds == "pressure":
                payload["pressure_level"] = list(cfg.pressure_levels)

            chunks.append(
                RequestChunk(
                    dataset_key=ds,
                    cds_dataset_id=cds_id,
                    temporal_mode=cfg.temporal_mode,
                    variables=list(compatible_vars),
                    level_hpa=None,
                    year=y,
                    month=m,
                    days=day_strs,
                    request_payload=payload,
                )
            )

    if "timeseries" in cfg.datasets:
        ts_vars = [v for v in cfg.variables if variable_allowed_for_datasets(v, {"timeseries"})]
        if ts_vars:
            payload = {
                "variable": list(ts_vars),
                "location": {"longitude": round(cfg.pt_lon, 4), "latitude": round(cfg.pt_lat, 4)},
                "date": [f"{cfg.start_date.isoformat()}/{cfg.end_date.isoformat()}"],
                "data_format": "csv",
            }
            chunks.append(
                RequestChunk(
                    dataset_key="timeseries",
                    cds_dataset_id=DATASETS["timeseries"].cds_ids["hourly"],
                    temporal_mode="hourly",
                    variables=list(ts_vars),
                    level_hpa=None,
                    year=cfg.start_date.year,
                    month=cfg.start_date.month,
                    days=[],
                    request_payload=payload,
                )
            )

    return chunks


def validate_before_run(cfg: BatchConfig, lang: str = "en") -> ValidationResult:
    """Run full pre-flight validation and construct checklist items."""
    res = ValidationResult()
    is_id = lang == "id"
    raster_ds = set(_active_raster_datasets(cfg))
    has_raster = bool(raster_ds)
    has_ts = "timeseries" in cfg.datasets

    def add_err(tab: str, label: str, msg: str, fix: str = ""):
        res.errors.append(msg)
        res.tab_errors[tab] = res.tab_errors.get(tab, 0) + 1
        res.items.append(PreflightItem("err", label, msg, fix))

    def add_warn(label: str, msg: str, fix: str = ""):
        res.warnings.append(msg)
        res.items.append(PreflightItem("warn", label, msg, fix))

    def add_ok(label: str, detail: str):
        res.items.append(PreflightItem("ok", label, detail))

    # 1. Credentials check
    creds_ok = (cfg.auto_rc and cfg.cdsapirc_found) or (
        bool(cfg.endpoint.strip()) and bool(cfg.api_key.strip())
    )
    if creds_ok:
        src = "~/.cdsapirc" if (cfg.auto_rc and cfg.cdsapirc_found) else "Manual key"
        add_ok("CDS Credentials" if not is_id else "Kredensial CDS", src)
    else:
        msg = (
            "Kredensial CDS API belum siap (atur di Tab 3: Pengaturan)."
            if is_id else "CDS API credentials missing (configure in Tab 3: Settings)."
        )
        add_err("settings", "CDS Credentials" if not is_id else "Kredensial CDS", msg, "settings")

    # 2. Datasets & Variables
    ds_var_ok = True
    if not cfg.datasets:
        ds_var_ok = False
        msg = "Pilih minimal 1 dataset." if is_id else "Select at least 1 dataset."
        add_err("data", "Datasets", msg, "tab1")

    if not cfg.variables:
        ds_var_ok = False
        msg = "Pilih minimal 1 variabel." if is_id else "Select at least 1 variable."
        add_err("data", "Variables" if not is_id else "Variabel", msg, "tab1")
    elif cfg.datasets:
        incompat = [v for v in cfg.variables if not variable_allowed_for_datasets(v, cfg.datasets)]
        if incompat:
            ds_var_ok = False
            joined = ", ".join(incompat[:3])
            msg = (
                f"Variabel tidak kompatibel dengan dataset aktif: {joined}."
                if is_id else f"Incompatible variables for selected dataset(s): {joined}."
            )
            add_err("data", "Variables" if not is_id else "Variabel", msg, "tab1")

    if "pressure" in cfg.datasets and not cfg.pressure_levels:
        ds_var_ok = False
        msg = "Pilih minimal 1 level tekanan (hPa)." if is_id else "Select at least 1 pressure level (hPa)."
        add_err("data", "Pressure Levels" if not is_id else "Level Tekanan", msg, "tab1")

    if ds_var_ok and cfg.datasets and cfg.variables:
        add_ok(
            "Datasets & Variables" if not is_id else "Dataset & Variabel",
            f"{len(cfg.datasets)} dataset, {len(cfg.variables)} var",
        )

    # 3. Temporal period & hours
    date_ok = True
    if cfg.temporal_mode == "monthly":
        months = iter_months(cfg.start_date, cfg.end_date)
        if not months:
            date_ok = False
            msg = "Bulan mulai > bulan akhir." if is_id else "Start month is after end month."
            add_err("data", "Period" if not is_id else "Periode", msg, "tab1")
    else:
        days = (cfg.end_date - cfg.start_date).days + 1
        if days <= 0:
            date_ok = False
            msg = "Tanggal mulai > tanggal akhir." if is_id else "Start date is after end date."
            add_err("data", "Period" if not is_id else "Periode", msg, "tab1")
        elif days > 31 and cfg.temporal_mode == "hourly" and "land" in cfg.datasets:
            msg = (
                f"Rentang {days} hari ERA5-Land per jam cukup besar; otomatis dipecah per bulan."
                if is_id else f"{days}-day ERA5-Land hourly range is large; auto-chunked by month."
            )
            add_warn("Chunking", msg)

    if has_raster and cfg.temporal_mode == "hourly":
        if not cfg.hours:
            date_ok = False
            msg = "Pilih minimal 1 jam UTC untuk mode Per Jam." if is_id else "Select at least 1 UTC hour for Hourly mode."
            add_err("data", "Hours" if not is_id else "Jam UTC", msg, "tab1")
        elif len(cfg.hours) < 24:
            msg = (
                f"Hanya {len(cfg.hours)} jam dipilih; GeoTIFF akan berisi {len(cfg.hours)} band (bukan 24)."
                if is_id else f"Only {len(cfg.hours)} hour(s) selected; output GeoTIFF will have {len(cfg.hours)} band(s)."
            )
            add_warn("Hourly Bands" if not is_id else "Band Per Jam", msg)

    if date_ok:
        add_ok(
            "Temporal Period" if not is_id else "Periode Waktu",
            f"{cfg.start_date.isoformat()} → {cfg.end_date.isoformat()} ({cfg.temporal_mode})",
        )

    # 4. Spatial Extent & AOI
    if has_raster:
        spatial_ok = True
        if cfg.aoi_source == "layer":
            if not cfg.has_aoi_layer:
                spatial_ok = False
                msg = "Pilih layer poligon AOI." if is_id else "Select a polygon AOI vector layer."
                add_err("spatial", "AOI Layer", msg, "tab2")
            elif cfg.aoi_selected_only and cfg.aoi_selected_count == 0:
                spatial_ok = False
                msg = (
                    "Opsi 'fitur terpilih saja' aktif tetapi 0 fitur dipilih."
                    if is_id else "'Selected features only' is checked, but 0 features are selected."
                )
                add_err("spatial", "AOI Selection" if not is_id else "Seleksi AOI", msg, "tab2")

        bbox_err = validate_bbox(cfg.bbox)
        if bbox_err is not None:
            spatial_ok = False
            err_map = {
                "empty": ("Extent bbox kosong/tidak valid.", "Extent bbox is empty or invalid."),
                "inverted": ("Bbox terbalik: pastikan N > S dan E > W.", "Inverted bbox: ensure N > S and E > W."),
                "lat_bounds": ("Lintang harus dalam rentang -90° s/d 90°.", "Latitude must be between -90° and 90°."),
                "lon_bounds": ("Bujur harus dalam rentang -180° s/d 180°.", "Longitude must be between -180° and 180°."),
            }
            msg = err_map[bbox_err][0] if is_id else err_map[bbox_err][1]
            add_err("spatial", "EPSG:4326 Extent", msg, "tab2")
        elif spatial_ok and cfg.bbox is not None:
            n, w, s, e = cfg.bbox
            add_ok("EPSG:4326 Extent", f"N {n:.2f}, W {w:.2f}, S {s:.2f}, E {e:.2f}")
            if cfg.temporal_mode == "daily" and cfg.time_zone.upper() == "UTC+00:00" and is_bbox_in_indonesia(cfg.bbox):
                add_warn("Time Zone" if not is_id else "Zona Waktu", tr(lang, "tz_hint_id"), "tab1")

    if has_ts:
        if -90.0 <= cfg.pt_lat <= 90.0 and -180.0 <= cfg.pt_lon <= 180.0:
            add_ok("Time-Series Point" if not is_id else "Titik Time-Series", f"{cfg.pt_lat:.4f}, {cfg.pt_lon:.4f}")
        else:
            msg = "Koordinat titik di luar rentang Lat/Lon valid." if is_id else "Point coordinates are outside valid Lat/Lon bounds."
            add_err("spatial", "Point Lat/Lon" if not is_id else "Lat/Lon Titik", msg, "tab2")

    # 5. Output Directory
    if not cfg.out_dir or not cfg.out_dir.strip():
        msg = "Folder output belum ditentukan." if is_id else "Output directory is required."
        add_err("spatial", "Output Folder" if not is_id else "Folder Output", msg, "tab2")

    # 6. Coastal NoData notice (ERA5-Land without Single Levels)
    if "land" in cfg.datasets and "single" not in cfg.datasets:
        add_warn("Coastal NoData" if not is_id else "NoData Pesisir", tr(lang, "coastal_warn"), "add_single")

    # 7. Planned outputs & summary
    res.planned_outputs = build_planned_outputs(cfg)
    chunks = build_request_chunks(cfg)
    res.chunk_count = len(chunks)

    tif_n = sum(1 for p in res.planned_outputs if p.kind == "raster")
    csv_n = sum(1 for p in res.planned_outputs if p.kind in ("csv_zonal", "csv_timeseries"))

    if tif_n > 50:
        msg = (
            f"{tif_n} file GeoTIFF direncanakan; pertimbangkan 'Tampilkan Hari 1 saja' untuk performa."
            if is_id else f"{tif_n} GeoTIFF files planned; keep 'Show Day 1 only' checked for responsiveness."
        )
        add_warn("Large Batch" if not is_id else "Batch Besar", msg)

    res.summary_text = tr(
        lang,
        "summary_tpl",
        ds=len(cfg.datasets),
        var=len(cfg.variables),
        tif=tif_n,
        csv=csv_n,
        chunks=res.chunk_count,
    )
    return res
