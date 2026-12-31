# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""Dataset, variable, preset, unit, and timezone catalogs for ERA5 Studio."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Set, Tuple


PLUGIN_VERSION = "1.2.0"
GITHUB_HOME = "https://github.com/jariyan-arifudin"
GITHUB_REPO = "https://github.com/jariyan-arifudin/era5_studio"
CDS_PORTAL_URL = "https://cds.climate.copernicus.eu/"
CDS_DEFAULT_ENDPOINT = "https://cds.climate.copernicus.eu/api"
LAYER_GROUP_NAME = "ERA5_Studio_Output"


@dataclass(frozen=True)
class DatasetSpec:
    key: str
    folder_tag: str
    label_en: str
    label_id: str
    resolution_deg: float
    ensemble_resolution_deg: float
    approx_km: str
    land_only: bool
    is_point: bool
    cds_ids: Dict[str, str]
    max_fields_hint: int


DATASETS: Dict[str, DatasetSpec] = {
    "land": DatasetSpec(
        key="land",
        folder_tag="era5_land",
        label_en="ERA5-Land (0.1° ~9 km) — land only; sea = NoData",
        label_id="ERA5-Land (0,1° ~9 km) — darat saja; laut = NoData",
        resolution_deg=0.1,
        ensemble_resolution_deg=0.1,
        approx_km="9 km",
        land_only=True,
        is_point=False,
        cds_ids={
            "hourly": "reanalysis-era5-land",
            "daily": "derived-era5-land-daily-statistics",
            "monthly": "reanalysis-era5-land-monthly-means",
        },
        max_fields_hint=1000,
    ),
    "single": DatasetSpec(
        key="single",
        folder_tag="era5_single",
        label_en="ERA5 Single Levels (0.25° ~31 km) — global land + ocean",
        label_id="ERA5 Single Levels (0,25° ~31 km) — darat + laut global",
        resolution_deg=0.25,
        ensemble_resolution_deg=0.5,
        approx_km="31 km",
        land_only=False,
        is_point=False,
        cds_ids={
            "hourly": "reanalysis-era5-single-levels",
            "daily": "derived-era5-single-levels-daily-statistics",
            "monthly": "reanalysis-era5-single-levels-monthly-means",
        },
        max_fields_hint=2000,
    ),
    "pressure": DatasetSpec(
        key="pressure",
        folder_tag="era5_pressure",
        label_en="ERA5 Pressure Levels (0.25° ~31 km) — vertical hPa levels",
        label_id="ERA5 Pressure Levels (0,25° ~31 km) — level vertikal hPa",
        resolution_deg=0.25,
        ensemble_resolution_deg=0.5,
        approx_km="31 km",
        land_only=False,
        is_point=False,
        cds_ids={
            "hourly": "reanalysis-era5-pressure-levels",
            "daily": "derived-era5-pressure-levels-daily-statistics",
            "monthly": "reanalysis-era5-pressure-levels-monthly-means",
        },
        max_fields_hint=1500,
    ),
    "timeseries": DatasetSpec(
        key="timeseries",
        folder_tag="timeseries_csv",
        label_en="ERA5 Time-series (point) — CSV Lat/Lon output",
        label_id="ERA5 Time-series (titik) — output CSV Lat/Lon",
        resolution_deg=0.25,
        ensemble_resolution_deg=0.25,
        approx_km="point",
        land_only=False,
        is_point=True,
        cds_ids={
            "hourly": "reanalysis-era5-single-levels-timeseries",
            "daily": "reanalysis-era5-single-levels-timeseries",
            "monthly": "reanalysis-era5-single-levels-timeseries",
        },
        max_fields_hint=5000,
    ),
}

RASTER_DATASET_ORDER = ("land", "single", "pressure")
ALL_DATASET_ORDER = ("land", "single", "pressure", "timeseries")

# Reverse lookup from CDS dataset id -> (plugin_dataset_key, temporal_mode_hint)
CDS_DATASET_LOOKUP: Dict[str, Tuple[str, str]] = {
    "reanalysis-era5-land": ("land", "hourly"),
    "derived-era5-land-daily-statistics": ("land", "daily"),
    "reanalysis-era5-land-monthly-means": ("land", "monthly"),
    "reanalysis-era5-land-timeseries": ("timeseries", "hourly"),
    "reanalysis-era5-single-levels": ("single", "hourly"),
    "derived-era5-single-levels-daily-statistics": ("single", "daily"),
    "reanalysis-era5-single-levels-monthly-means": ("single", "monthly"),
    "reanalysis-era5-single-levels-timeseries": ("timeseries", "hourly"),
    "reanalysis-era5-pressure-levels": ("pressure", "hourly"),
    "derived-era5-pressure-levels-daily-statistics": ("pressure", "daily"),
    "reanalysis-era5-pressure-levels-monthly-means": ("pressure", "monthly"),
}


@dataclass(frozen=True)
class VariableSpec:
    key: str
    label_en: str
    label_id: str
    category: str
    allowed_datasets: Set[str]
    raw_unit: str
    conv_kind: str  # "none" | "kelvin" | "meters" | "wind_u" | "wind_v"
    aliases: Tuple[str, ...]


VARIABLE_CATALOG: List[VariableSpec] = [
    VariableSpec(
        "2m_temperature", "2m Air Temperature", "Suhu Udara 2 m",
        "Surface", {"land", "single", "timeseries"}, "K", "kelvin",
        ("t2m", "2t", "2m_temperature"),
    ),
    VariableSpec(
        "2m_dewpoint_temperature", "2m Dewpoint Temperature", "Suhu Titik Embun 2 m",
        "Surface", {"land", "single", "timeseries"}, "K", "kelvin",
        ("d2m", "2d", "2m_dewpoint_temperature"),
    ),
    VariableSpec(
        "skin_temperature", "Skin Temperature", "Suhu Permukaan (Skin)",
        "Surface", {"land", "single"}, "K", "kelvin",
        ("skt", "skin_temperature"),
    ),
    VariableSpec(
        "surface_pressure", "Surface Pressure", "Tekanan Permukaan",
        "Surface", {"land", "single", "timeseries"}, "Pa", "none",
        ("sp", "surface_pressure"),
    ),
    VariableSpec(
        "mean_sea_level_pressure", "Mean Sea Level Pressure", "Tekanan Permukaan Laut",
        "Surface", {"single", "timeseries"}, "Pa", "none",
        ("msl", "mean_sea_level_pressure"),
    ),
    VariableSpec(
        "total_precipitation", "Total Precipitation", "Curah Hujan Total",
        "Hydro", {"land", "single", "timeseries"}, "m", "meters",
        ("tp", "total_precipitation"),
    ),
    VariableSpec(
        "total_evaporation", "Total Evaporation", "Evaporasi Total",
        "Hydro", {"land", "single"}, "m", "meters",
        ("e", "total_evaporation"),
    ),
    VariableSpec(
        "potential_evaporation", "Potential Evaporation", "Evaporasi Potensial",
        "Hydro", {"land"}, "m", "meters",
        ("pev", "potential_evaporation"),
    ),
    VariableSpec(
        "runoff", "Total Runoff", "Limpasan Permukaan Total",
        "Hydro", {"land"}, "m", "meters",
        ("ro", "runoff"),
    ),
    VariableSpec(
        "surface_runoff", "Surface Runoff", "Limpasan Permukaan",
        "Hydro", {"land"}, "m", "meters",
        ("sro", "surface_runoff"),
    ),
    VariableSpec(
        "sub_surface_runoff", "Sub-surface Runoff", "Limpasan Bawah Permukaan",
        "Hydro", {"land"}, "m", "meters",
        ("ssro", "sub_surface_runoff"),
    ),
    VariableSpec(
        "volumetric_soil_water_layer_1", "Soil Moisture (Layer 1, 0–7 cm)", "Kelembapan Tanah (Lapisan 1, 0–7 cm)",
        "Soil", {"land"}, "m3/m3", "none",
        ("swvl1", "volumetric_soil_water_layer_1"),
    ),
    VariableSpec(
        "10m_u_component_of_wind", "10m Wind U-Component (West–East)", "Angin 10 m Komponen U (Barat–Timur)",
        "Wind", {"land", "single", "timeseries"}, "m/s", "wind_u",
        ("u10", "10u", "10m_u_component_of_wind"),
    ),
    VariableSpec(
        "10m_v_component_of_wind", "10m Wind V-Component (South–North)", "Angin 10 m Komponen V (Selatan–Utara)",
        "Wind", {"land", "single", "timeseries"}, "m/s", "wind_v",
        ("v10", "10v", "10m_v_component_of_wind"),
    ),
    VariableSpec(
        "surface_solar_radiation_downwards", "Solar Radiation (Downward)", "Radiasi Matahari Permukaan",
        "Energy", {"land", "single", "timeseries"}, "J/m2", "none",
        ("ssrd", "surface_solar_radiation_downwards"),
    ),
    VariableSpec(
        "temperature", "Air Temperature (Pressure Level)", "Suhu Udara (Level Tekanan)",
        "Pressure", {"pressure"}, "K", "kelvin",
        ("t", "temperature"),
    ),
    VariableSpec(
        "relative_humidity", "Relative Humidity", "Kelembapan Relatif",
        "Pressure", {"pressure"}, "%", "none",
        ("r", "relative_humidity"),
    ),
    VariableSpec(
        "geopotential", "Geopotential", "Geopotensial",
        "Pressure", {"pressure"}, "m2/s2", "none",
        ("z", "geopotential"),
    ),
    VariableSpec(
        "u_component_of_wind", "Wind U-Component (Pressure Level)", "Angin Komponen U (Level Tekanan)",
        "Pressure", {"pressure"}, "m/s", "wind_u",
        ("u", "u_component_of_wind"),
    ),
    VariableSpec(
        "v_component_of_wind", "Wind V-Component (Pressure Level)", "Angin Komponen V (Level Tekanan)",
        "Pressure", {"pressure"}, "m/s", "wind_v",
        ("v", "v_component_of_wind"),
    ),
]

VARIABLE_BY_KEY: Dict[str, VariableSpec] = {v.key: v for v in VARIABLE_CATALOG}

WIND_PAIRS: Tuple[Tuple[str, str, str], ...] = (
    ("10m_u_component_of_wind", "10m_v_component_of_wind", "10m_wind"),
    ("u_component_of_wind", "v_component_of_wind", "wind"),
)

WIND_KEYS: Set[str] = {
    "10m_u_component_of_wind",
    "10m_v_component_of_wind",
    "u_component_of_wind",
    "v_component_of_wind",
}

PRESETS: List[Tuple[str, str, str, Tuple[str, ...], str]] = [
    ("basic", "Basic Climate", "Iklim Dasar", ("2m_temperature", "2m_dewpoint_temperature", "total_precipitation"), ""),
    ("wind", "Wind", "Angin", ("10m_u_component_of_wind", "10m_v_component_of_wind"), ""),
    ("hydro", "Hydrology", "Hidrologi", ("total_precipitation", "total_evaporation", "runoff", "volumetric_soil_water_layer_1"), "land"),
    ("energy", "Energy", "Energi", ("surface_solar_radiation_downwards",), ""),
    ("atmo", "Atmosphere", "Atmosfer", ("temperature", "relative_humidity", "u_component_of_wind", "v_component_of_wind"), "pressure"),
]

PRESSURE_LEVELS: List[str] = [
    "1000", "925", "850", "700", "600", "500", "400", "300", "250", "200", "150", "100", "50"
]

PRODUCT_TYPES_HOURLY: List[Tuple[str, str, str]] = [
    ("reanalysis", "Reanalysis (0.25°)", "Reanalysis (0,25°)"),
    ("ensemble_mean", "Ensemble Mean (0.5°)", "Rata-rata Ensemble (0,5°)"),
    ("ensemble_spread", "Ensemble Spread (0.5°)", "Sebaran Ensemble (0,5°)"),
    ("ensemble_members", "Ensemble Members (0.5°)", "Anggota Ensemble (0,5°)"),
]

PRODUCT_TYPES_MONTHLY: List[Tuple[str, str, str]] = [
    ("monthly_averaged_reanalysis", "Monthly Averaged Reanalysis", "Rata-rata Bulanan Reanalysis"),
    ("monthly_averaged_reanalysis_by_hour_of_day", "Monthly Averaged by Hour of Day", "Rata-rata Bulanan per Jam"),
]

DAILY_STATISTICS: List[Tuple[str, str, str]] = [
    ("daily_mean", "Daily Mean", "Rata-rata Harian"),
    ("daily_minimum", "Daily Minimum", "Minimum Harian"),
    ("daily_maximum", "Daily Maximum", "Maksimum Harian"),
    ("daily_sum", "Daily Sum", "Jumlah Harian (Akumulasi)"),
]

FREQUENCIES: List[Tuple[str, str, str]] = [
    ("1_hourly", "1-hourly", "Per 1 jam"),
    ("3_hourly", "3-hourly", "Per 3 jam"),
    ("6_hourly", "6-hourly", "Per 6 jam"),
]

TIME_ZONES: List[str] = [
    f"UTC{offset:+03d}:00" for offset in range(-12, 15)
]

DATA_FORMATS: List[str] = ["netcdf", "grib"]
DOWNLOAD_FORMATS: List[str] = ["unarchived", "zip"]


def default_state_dict() -> dict:
    """Return a fresh copy of dialog defaults."""
    return {
        "datasets": {"land"},
        "temporal_mode": "daily",
        "product_type": "reanalysis",
        "daily_stat": "daily_mean",
        "daily_freq": "1_hourly",
        "time_zone": "UTC+00:00",
        "data_format": "netcdf",
        "download_format": "unarchived",
        "pressure_levels": ["1000", "850", "500"],
        "hours": list(range(24)),
        "variables": ["2m_temperature", "total_precipitation"],
        "conv_k2c": True,
        "conv_m2mm": True,
        "conv_wind": False,
        "aoi_source": "manual",
        "selected_only": False,
        "clip_mode": "collar",
        "bbox": (-7.55, 110.05, -8.22, 110.85),  # (N, W, S, E) default Yogyakarta example
        "pt_lat": -7.7956,
        "pt_lon": 110.3695,
        "zonal_csv": True,
        "auto_load": True,
        "day1_only": True,
        "include_arco": False,
        "auto_rc": True,
        "use_cdsapi_fallback": False,
        "endpoint": CDS_DEFAULT_ENDPOINT,
    }


def variable_allowed_for_datasets(var_key: str, datasets: Set[str]) -> bool:
    """Check whether a variable is valid for at least one selected dataset."""
    spec = VARIABLE_BY_KEY.get(var_key)
    if spec is None:
        # Allow unknown custom keys pasted from CDS API snippets
        return bool(datasets)
    return bool(spec.allowed_datasets & datasets)
