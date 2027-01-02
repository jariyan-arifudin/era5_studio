# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""Cancellable QgsTask executing CDS downloads, clipping, conversions, and zonal stats."""

from __future__ import annotations

import datetime
import os
import shutil
import tempfile
from typing import List, Tuple

from qgis.PyQt.QtCore import pyqtSignal
from qgis.core import Qgis, QgsMessageLog, QgsTask

from ..core.catalogs import DATASETS
from ..core.citations import build_citations_text
from ..core.planner import BatchConfig, build_request_chunks
from ..core.processing_utils import iter_dates
from ..core.qt_compat import qenum
from ..io.cds_client import CdsApiError, CdsCancelled, CdsRestClient, read_cdsapirc
from ..io.raster_pipeline import process_chunk_to_geotiffs, save_timeseries_csv, unpack_if_zip
from ..io.zonal_stats import compute_zonal_stats_csv


class Era5BatchTask(QgsTask):
    """Runs all network and GDAL operations off the QGIS main UI thread."""

    logMessage = pyqtSignal(str, str)  # (level: info|ok|warn|err, text)
    taskCompleted = pyqtSignal(bool, bool, str, list, list)  # (ok, cancelled, error_msg, raster_records, csv_paths)

    def __init__(self, cfg: BatchConfig):
        can_cancel = qenum(QgsTask, "Flag", "CanCancel")
        super().__init__("ERA5 Studio Batch Download", can_cancel)
        self.cfg = cfg
        self.error_message = ""
        self.cancelled = False
        self.raster_records: List[Tuple[str, str, str, str, str]] = []  # (path, ds_key, var, lvl, period)
        self.csv_paths: List[str] = []

    def _emit_log(self, level: str, text: str):
        self.logMessage.emit(level, text)
        lvl_map = {
            "err": qenum(Qgis, "MessageLevel", "Critical"),
            "warn": qenum(Qgis, "MessageLevel", "Warning"),
        }
        q_lvl = lvl_map.get(level, qenum(Qgis, "MessageLevel", "Info"))
        QgsMessageLog.logMessage(text, "ERA5 Studio", q_lvl)

    def _resolve_credentials(self) -> Tuple[str, str]:
        if self.cfg.auto_rc:
            found, rc_url, rc_key = read_cdsapirc()
            if found:
                return rc_url, rc_key
        return self.cfg.endpoint, self.cfg.api_key

    def run(self) -> bool:
        tmp_dir = tempfile.mkdtemp(prefix="era5_studio_")
        try:
            endpoint, api_key = self._resolve_credentials()
            if not api_key:
                raise CdsApiError("CDS API key is empty. Configure credentials in Tab 3 (Settings).")

            client = CdsRestClient(
                endpoint=endpoint,
                api_key=api_key,
                use_cdsapi_fallback=self.cfg.use_cdsapi_fallback,
            )

            chunks = build_request_chunks(self.cfg)
            if not chunks:
                raise RuntimeError("No valid CDS request chunks generated from current configuration.")

            os.makedirs(self.cfg.out_dir, exist_ok=True)
            total_steps = len(chunks) + 2  # chunks + zonal + citations

            for idx, chunk in enumerate(chunks, start=1):
                if self.isCanceled():
                    self.cancelled = True
                    return False

                base_pct = ((idx - 1) / total_steps) * 100.0
                self.setProgress(base_pct)
                self._emit_log(
                    "info",
                    f"[{idx}/{len(chunks)}] Requesting {chunk.cds_dataset_id} ({chunk.year:04d}-{chunk.month:02d})...",
                )

                ext = ".csv" if chunk.dataset_key == "timeseries" else (
                    ".zip" if self.cfg.download_format == "zip" else (
                        ".grib" if self.cfg.data_format == "grib" else ".nc"
                    )
                )
                raw_target = os.path.join(tmp_dir, f"chunk_{idx:03d}_{chunk.dataset_key}{ext}")

                client.retrieve(
                    dataset_id=chunk.cds_dataset_id,
                    request_payload=chunk.request_payload,
                    target_path=raw_target,
                    is_canceled=self.isCanceled,
                    log_cb=self._emit_log,
                )

                if self.isCanceled():
                    self.cancelled = True
                    return False

                extracted = unpack_if_zip(raw_target, tmp_dir)

                if chunk.dataset_key == "timeseries":
                    ts_csv = os.path.join(
                        self.cfg.out_dir,
                        "timeseries_csv",
                        f"point_{self.cfg.pt_lat:.4f}_{self.cfg.pt_lon:.4f}.csv",
                    )
                    save_timeseries_csv(
                        extracted,
                        ts_csv,
                        self.cfg.pt_lat,
                        self.cfg.pt_lon,
                        chunk.variables,
                        self.cfg.conv_k2c,
                        self.cfg.conv_m2mm,
                    )
                    self.csv_paths.append(ts_csv)
                    self._emit_log("ok", f"Saved point time-series CSV: {os.path.basename(ts_csv)}")
                else:
                    spec = DATASETS[chunk.dataset_key]
                    # Restrict period labels to dates actually inside this monthly chunk
                    if self.cfg.temporal_mode == "monthly":
                        p_dates = [f"{chunk.year:04d}-{chunk.month:02d}-01"]
                    else:
                        p_dates = [f"{chunk.year:04d}-{chunk.month:02d}-{d}" for d in chunk.days]

                    bbox = self.cfg.bbox or (-7.55, 110.05, -8.22, 110.85)
                    written = process_chunk_to_geotiffs(
                        data_files=extracted,
                        out_root=self.cfg.out_dir,
                        folder_tag=spec.folder_tag,
                        variables=chunk.variables,
                        temporal_mode=self.cfg.temporal_mode,
                        period_dates=p_dates,
                        pressure_levels=self.cfg.pressure_levels if chunk.dataset_key == "pressure" else [],
                        bbox_nwse=bbox,
                        clip_mode=self.cfg.clip_mode,
                        aoi_features_wkt=self.cfg.aoi_features_wkt,
                        conv_k2c=self.cfg.conv_k2c,
                        conv_m2mm=self.cfg.conv_m2mm,
                        conv_wind=self.cfg.conv_wind,
                        log_cb=self._emit_log,
                    )
                    for tif_path, var_k, lvl, period_lbl in written:
                        self.raster_records.append((tif_path, chunk.dataset_key, var_k, lvl, period_lbl))
                    self._emit_log("ok", f"Processed {len(written)} GeoTIFF file(s) for {chunk.dataset_key} ({chunk.year:04d}-{chunk.month:02d}).")

                self.setProgress((idx / total_steps) * 100.0)

            # Zonal statistics strictly on original AOI polygons (never +1 px collar!)
            if self.cfg.zonal_csv and self.raster_records:
                if self.isCanceled():
                    self.cancelled = True
                    return False
                self._emit_log("info", "Computing zonal statistics strictly on original AOI polygon...")
                s_tag = self.cfg.start_date.isoformat()
                e_tag = self.cfg.end_date.isoformat()
                z_csv = os.path.join(self.cfg.out_dir, "zonal_stats", f"zonal_stats_{s_tag}_{e_tag}.csv")
                compute_zonal_stats_csv(self.raster_records, self.cfg.aoi_features_wkt, z_csv)
                self.csv_paths.append(z_csv)
                self._emit_log("ok", f"Saved zonal statistics CSV: {os.path.basename(z_csv)}")

            self.setProgress(((len(chunks) + 1) / total_steps) * 100.0)

            # Save dynamic CITATIONS_AND_LICENSE.txt automatically
            cit_path = os.path.join(self.cfg.out_dir, "CITATIONS_AND_LICENSE.txt")
            cit_text = build_citations_text(
                datasets=self.cfg.datasets,
                temporal_mode=self.cfg.temporal_mode,
                include_arco=self.cfg.include_arco,
                access_date=datetime.date.today().isoformat(),
            )
            with open(cit_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(cit_text)
            self._emit_log("ok", "Saved CITATIONS_AND_LICENSE.txt")

            self.setProgress(100.0)
            return True

        except CdsCancelled:
            self.cancelled = True
            return False
        except Exception as exc:
            self.error_message = str(exc)
            self._emit_log("err", f"Error: {self.error_message}")
            return False
        finally:
            try:
                shutil.rmtree(tmp_dir, ignore_errors=True)
            except OSError as exc:
                _ = exc

    def finished(self, result: bool):
        self.taskCompleted.emit(
            bool(result and not self.cancelled),
            self.cancelled,
            self.error_message,
            self.raster_records,
            self.csv_paths,
        )
