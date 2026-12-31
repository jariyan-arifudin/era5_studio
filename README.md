# ERA5 Studio (`era5_studio`)

**Unofficial QGIS Plugin · Powered by Copernicus CDS**

ERA5 Studio is an independent, open-source QGIS plugin (compatible with **QGIS 3.22+ / 4.x**, **PyQt5 / PyQt6**) that streamlines global retrieval, native-grid clipping, unit conversion, zonal aggregation, and automatic grayscale visualization of ERA5 datasets from the Copernicus Climate Data Store (CDS).

> **Disclaimer:** ERA5 Studio is **not** an official product of ECMWF, the European Commission, or the Copernicus Climate Change Service (C3S). You must accept each dataset's licence directly on the CDS portal before executing requests.

- **Author:** Jariyan Arifudin
- **GitHub:** https://github.com/jariyan-arifudin
- **Repository:** https://github.com/jariyan-arifudin/era5_studio
- **Issues:** https://github.com/jariyan-arifudin/era5_studio/issues
- **Licence:** GNU GPL v2.0 or later (`GPL-2.0-or-later`)

## Key Features

- **Multi-Dataset Global Batch (`1x Run`):**
  - **ERA5-Land** (`0.1° × 0.1°`, ~9 km native, global land only; sea = `NoData`)
  - **ERA5 Single Levels** (`0.25° × 0.25°`, ~31 km native; ensemble `0.5°`, global land + ocean)
  - **ERA5 Pressure Levels** (`0.25° × 0.25°`, vertical `hPa` levels)
  - **ERA5 Time-series (point)** (CSV output for Lat/Lon coordinates)
- **Safe AST-Based CDS API Request Importer:** Paste snippets directly from CDS ("Corresponding API request"), supporting both legacy inline `client.retrieve("dataset", {...})` and modern separated `dataset = "..."` + `request = {...}` + `client.retrieve(dataset, request).download()` syntax—parsed strictly with Python `ast.parse` / `ast.literal_eval` (zero `eval()` / `exec()`).
- **Native QGIS Dialog & Widgets:** Three linear tabs (`1. Data & Variables`, `2. Area & Output`, `3. Settings`), `QgsMapLayerComboBox`, `QgsExtentGroupBox` (auto-reprojected to `EPSG:4326`), `QgsFileWidget`, `QgsPasswordLineEdit`, `QgsMessageBar`, `QgsCollapsibleGroupBox`, optional **Grid Preview** pane, and real-time **Pre-flight Validator** with Quick Fix actions.
- **Zero Extra `pip` Dependencies:** Uses Python standard library (`urllib`, `zipfile`, `ast`, `csv`, `json`) for CDS REST v1 retrieval (with optional fallback if `cdsapi` is already installed) and QGIS's bundled GDAL/OGR for NetCDF, GRIB, and ZIP archives.
- **Non-Blocking Background Processing:** Downloads, extraction, clipping, unit conversion, and zonal statistics run inside `QgsTask` with full **Cancel** support.
- **Locked Output Structure (Native `EPSG:4326`, No Resampling):**
  - Daily statistics: 1 single-band GeoTIFF per variable per day (`era5_land/era5_land_<var>_<YYYY-MM-DD>.tif`).
  - Hourly: 1 multi-band GeoTIFF per variable per day (`era5_land/era5_land_<var>_hourly_<N>band_<YYYY-MM-DD>.tif`).
  - Monthly averaged: 1 single-band GeoTIFF per variable per month (`era5_land/era5_land_<var>_<YYYY-MM>.tif`).
  - Point time-series: `timeseries_csv/point_<lat>_<lon>.csv`.
  - Zonal statistics (strictly on the original AOI polygon even when `+1 px` collar is enabled): `zonal_stats/zonal_stats_<start>_<end>.csv`.
  - Attribution file: `CITATIONS_AND_LICENSE.txt`.
- **Automatic QGIS Visualization:** Loads output GeoTIFFs styled as **Singleband gray** inside a single Layer Group (`ERA5_Studio_Output`), optionally showing only **Day 1** checked for smooth performance.
- **Bilingual Interface (`EN | ID`):** Defaults to English and toggles cleanly to Bahasa Indonesia (persisted via `QgsSettings`).

## CDS Credentials Setup

1. Create a free account at `https://cds.climate.copernicus.eu/`.
2. Accept the licence terms on the download page of each dataset you plan to retrieve.
3. Either create `~/.cdsapirc` in your home folder:
   ```ini
   url: https://cds.climate.copernicus.eu/api
   key: YOUR_PERSONAL_ACCESS_TOKEN
   ```
   or disable **Auto-read `~/.cdsapirc`** in Tab 3 (`Settings`) and enter the endpoint URL and token manually.
4. Click **Test Connection** in Tab 3 to verify access.

## Installation

1. In QGIS, open **Plugins → Manage and Install Plugins… → Install from ZIP**.
2. Select `ERA5_Studio_v1.2.0.zip` and click **Install Plugin**.
3. Enable **ERA5 Studio** and click its toolbar icon (or **Raster → ERA5 Studio**).

## Security & Hygiene Notes

- No `eval()`, `exec()`, `subprocess`, shell calls, `pickle`, or automatic `pip install`.
- ZIP extraction validates resolved paths to prevent path traversal (Zip-Slip).
- Credentials are never written to plugin files or logs.
- All network errors, HTTP 401/403 responses, timeouts, and invalid inputs are handled cleanly without crashing QGIS.
