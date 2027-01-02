# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""Main custom PyQt5/PyQt6 dialog for ERA5 Studio (3 linear tabs + native QGIS widgets)."""

from __future__ import annotations

import datetime
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from qgis.PyQt.QtCore import QDate, Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices, QFont, QGuiApplication, QIcon
from qgis.PyQt.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from qgis.core import (
    Qgis,
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsMapLayerProxyModel,
    QgsProject,
    QgsRectangle,
    QgsSettings,
)
from qgis.gui import (
    QgsCollapsibleGroupBox,
    QgsExtentGroupBox,
    QgsFileWidget,
    QgsMapLayerComboBox,
    QgsMessageBar,
    QgsPasswordLineEdit,
)

from ..core.catalogs import (
    ALL_DATASET_ORDER,
    CDS_DEFAULT_ENDPOINT,
    CDS_PORTAL_URL,
    DAILY_STATISTICS,
    DATASETS,
    DATA_FORMATS,
    DOWNLOAD_FORMATS,
    FREQUENCIES,
    PLUGIN_VERSION,
    PRESETS,
    PRESSURE_LEVELS,
    PRODUCT_TYPES_HOURLY,
    PRODUCT_TYPES_MONTHLY,
    TIME_ZONES,
    VARIABLE_BY_KEY,
    VARIABLE_CATALOG,
    WIND_KEYS,
    default_state_dict,
    variable_allowed_for_datasets,
)
from ..core.citations import build_citations_text, modified_data_credit
from ..core.i18n import tr
from ..core.planner import BatchConfig, ValidationResult, validate_before_run
from ..core.processing_utils import auto_timezone_from_lon, is_bbox_in_indonesia
from ..core.qt_compat import date_to_qdate, exec_dialog, qdate_to_date, qenum, qt_version_string
from ..io.cds_client import has_cdsapi_installed, read_cdsapirc
from ..io.qgis_loader import load_outputs_to_qgis
from ..io.raster_pipeline import gdal_version_string
from ..tasks.batch_task import Era5BatchTask
from ..tasks.test_conn_task import TestConnectionTask
from .help_dialog import HelpDialog
from .import_modal import ImportCdsModal
from .preflight_widget import PreflightValidatorWidget
from .preview_widget import GridPreviewPanel


SETTINGS_PREFIX = "ERA5Studio/"


class Era5StudioDialog(QDialog):
    """ERA5 Studio main dialog: palette-safe, EN/ID bilingual, non-blocking QgsTask."""

    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.settings = QgsSettings()
        self.lang = str(self.settings.value(SETTINGS_PREFIX + "lang", "en"))
        if self.lang not in ("en", "id"):
            self.lang = "en"

        self._updating_ui = False
        self._syncing_extent = False
        self._base_width = 760
        self._preview_width = 420
        self._active_task: Optional[Era5BatchTask] = None
        self._conn_task: Optional[TestConnectionTask] = None
        self._last_validation: Optional[ValidationResult] = None
        self._last_out_dir = ""
        self._cdsapirc_found = False

        # Selected variables tracked explicitly so search filter never loses selection
        defaults = default_state_dict()
        self._selected_vars: Set[str] = set(defaults["variables"])

        self.resize(self._base_width, 740)
        self.setMinimumSize(700, 620)
        plugin_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        icon_path = os.path.join(plugin_root, "icon.png")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))

        self._build_ui(icon_path)
        self._load_persisted_settings()
        self._apply_language()
        self._sync_ui_constraints()
        self._revalidate()

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self, icon_path: str):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(6)

        # Header Strip
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        self.lbl_icon = QLabel()
        if os.path.exists(icon_path):
            self.lbl_icon.setPixmap(QIcon(icon_path).pixmap(28, 28))
        hdr.addWidget(self.lbl_icon)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        t_row = QHBoxLayout()
        t_row.setSpacing(6)
        self.lbl_title = QLabel("<b>ERA5 Studio</b>")
        f_t = self.lbl_title.font()
        f_t.setPointSize(f_t.pointSize() + 3)
        self.lbl_title.setFont(f_t)
        self.lbl_unofficial = QLabel()
        self.lbl_unofficial.setStyleSheet(
            "border: 1px solid #888; border-radius: 3px; padding: 1px 6px; font-size: 10px;"
        )
        t_row.addWidget(self.lbl_title)
        t_row.addWidget(self.lbl_unofficial)
        t_row.addStretch(1)
        title_col.addLayout(t_row)
        self.lbl_subtitle = QLabel()
        f_s = self.lbl_subtitle.font()
        f_s.setPointSize(max(8, f_s.pointSize() - 1))
        self.lbl_subtitle.setFont(f_s)
        title_col.addWidget(self.lbl_subtitle)
        hdr.addLayout(title_col, 1)

        self.btn_api_badge = QPushButton()
        self.btn_api_badge.clicked.connect(lambda: self.tabs.setCurrentIndex(2))
        hdr.addWidget(self.btn_api_badge)

        self.btn_preview = QPushButton()
        self.btn_preview.setCheckable(True)
        self.btn_preview.setChecked(False)
        self.btn_preview.toggled.connect(self._toggle_preview_panel)
        hdr.addWidget(self.btn_preview)

        self.btn_lang = QPushButton("EN | ID")
        self.btn_lang.setToolTip("Toggle UI language between English and Bahasa Indonesia")
        self.btn_lang.clicked.connect(self._toggle_language)
        hdr.addWidget(self.btn_lang)
        outer.addLayout(hdr)

        # Persistent QgsMessageBar
        self.msg_bar = QgsMessageBar(self)
        self.msg_bar.setSizePolicy(
            qenum(QSizePolicy, "Policy", "Expanding"),
            qenum(QSizePolicy, "Policy", "Fixed"),
        )
        outer.addWidget(self.msg_bar)

        # Main Splitter: Left = 3-Tab Linear Workflow | Right = Optional Grid Preview
        self.splitter = QSplitter(qenum(Qt, "Orientation", "Horizontal"), self)
        self.splitter.setChildrenCollapsible(False)
        self.tabs = QTabWidget(self.splitter)
        self.tabs.setMinimumWidth(640)
        self.tabs.addTab(self._build_tab_data(), "")
        self.tabs.addTab(self._build_tab_spatial(), "")
        self.tabs.addTab(self._build_tab_settings(), "")
        self.tabs.currentChanged.connect(lambda _idx: self._revalidate())
        self.splitter.addWidget(self.tabs)

        self.preview_panel = GridPreviewPanel(iface=self.iface, parent=self.splitter)
        self.preview_panel.setVisible(False)
        self.splitter.addWidget(self.preview_panel)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        outer.addWidget(self.splitter, 1)

        # Real-time Pre-flight Validator above Execution Log
        self.preflight = PreflightValidatorWidget(self)
        self.preflight.quickFixRequested.connect(self._on_quick_fix)
        outer.addWidget(self.preflight)

        # Collapsible Execution Log
        self.grp_log = QgsCollapsibleGroupBox("Execution Log")
        self.grp_log.setCollapsed(True)
        log_lay = QVBoxLayout(self.grp_log)
        log_lay.setContentsMargins(6, 4, 6, 4)
        self.txt_log = QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        self.txt_log.setMaximumHeight(120)
        mono = QFont("Consolas")
        mono.setStyleHint(qenum(QFont, "StyleHint", "Monospace"))
        mono.setPointSize(8)
        self.txt_log.setFont(mono)
        log_lay.addWidget(self.txt_log)
        outer.addWidget(self.grp_log)

        # Live Summary Strip
        self.lbl_summary = QLabel()
        self.lbl_summary.setWordWrap(True)
        outer.addWidget(self.lbl_summary)

        # Footer Row
        foot = QHBoxLayout()
        foot.setSpacing(6)
        self.btn_help = QPushButton()
        self.btn_help.clicked.connect(self._open_help)
        self.btn_reset = QPushButton()
        self.btn_reset.clicked.connect(self._on_reset_defaults)
        foot.addWidget(self.btn_help)
        foot.addWidget(self.btn_reset)

        self.btn_footer_credit = QPushButton()
        self.btn_footer_credit.setFlat(True)
        self.btn_footer_credit.setCursor(qenum(Qt, "CursorShape", "PointingHandCursor"))
        f_cr = self.btn_footer_credit.font()
        f_cr.setUnderline(True)
        f_cr.setPointSize(max(8, f_cr.pointSize() - 1))
        self.btn_footer_credit.setFont(f_cr)
        self.btn_footer_credit.clicked.connect(self._jump_to_citations)
        foot.addWidget(self.btn_footer_credit, 1)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedWidth(130)
        self.progress_bar.setVisible(False)
        foot.addWidget(self.progress_bar)

        self.btn_run = QPushButton()
        self.btn_run.setStyleSheet("font-weight: 600; padding: 5px 14px;")
        self.btn_run.clicked.connect(self._on_run_or_cancel)
        self.btn_close = QPushButton()
        self.btn_close.clicked.connect(self.close)
        foot.addWidget(self.btn_run)
        foot.addWidget(self.btn_close)
        outer.addLayout(foot)

    def _wrap_scroll(self, widget: QWidget) -> QScrollArea:
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setHorizontalScrollBarPolicy(qenum(Qt, "ScrollBarPolicy", "ScrollBarAlwaysOff"))
        sc.setFrameShape(qenum(sc, "Shape", "NoFrame"))
        sc.setWidget(widget)
        return sc

    def _build_tab_data(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setSpacing(8)

        # Top action: Import from CDS API Request
        top_row = QHBoxLayout()
        self.btn_import_cds = QPushButton()
        self.btn_import_cds.setStyleSheet("font-weight: 600;")
        self.btn_import_cds.clicked.connect(self._open_import_modal)
        top_row.addWidget(self.btn_import_cds)
        top_row.addStretch(1)
        lay.addLayout(top_row)

        # 1. Datasets Checkboxes
        self.grp_datasets = QGroupBox()
        ds_grid = QGridLayout(self.grp_datasets)
        self.ds_checks: Dict[str, QCheckBox] = {}
        for idx, ds_key in enumerate(ALL_DATASET_ORDER):
            chk = QCheckBox()
            chk.setChecked(ds_key == "land")
            chk.toggled.connect(self._on_dataset_changed)
            self.ds_checks[ds_key] = chk
            ds_grid.addWidget(chk, idx // 2, idx % 2)
        lay.addWidget(self.grp_datasets)

        # 2. Temporal Mode & Period
        self.grp_temporal = QGroupBox()
        t_lay = QVBoxLayout(self.grp_temporal)

        mode_row = QHBoxLayout()
        self.lbl_mode = QLabel()
        self.cmb_mode = QComboBox()
        self.cmb_mode.addItem("", "daily")
        self.cmb_mode.addItem("", "hourly")
        self.cmb_mode.addItem("", "monthly")
        self.cmb_mode.currentIndexChanged.connect(self._on_mode_changed)
        mode_row.addWidget(self.lbl_mode)
        mode_row.addWidget(self.cmb_mode, 1)
        t_lay.addLayout(mode_row)

        date_row = QHBoxLayout()
        self.lbl_period = QLabel()
        today = datetime.date.today()
        default_end = today - datetime.timedelta(days=7)
        default_start = default_end - datetime.timedelta(days=2)
        self.dt_start = QDateEdit()
        self.dt_start.setCalendarPopup(True)
        self.dt_start.setDisplayFormat("yyyy-MM-dd")
        self.dt_start.setDate(date_to_qdate(QDate, default_start))
        self.dt_start.dateChanged.connect(self._revalidate)

        self.lbl_to = QLabel()
        self.dt_end = QDateEdit()
        self.dt_end.setCalendarPopup(True)
        self.dt_end.setDisplayFormat("yyyy-MM-dd")
        self.dt_end.setDate(date_to_qdate(QDate, default_end))
        self.dt_end.dateChanged.connect(self._revalidate)

        date_row.addWidget(self.lbl_period)
        date_row.addWidget(self.dt_start)
        date_row.addWidget(self.lbl_to)
        date_row.addWidget(self.dt_end)
        date_row.addStretch(1)
        t_lay.addLayout(date_row)

        self.lbl_monthly_hint = QLabel()
        self.lbl_monthly_hint.setWordWrap(True)
        self.lbl_monthly_hint.setVisible(False)
        t_lay.addWidget(self.lbl_monthly_hint)

        # Hourly 6x4 UTC grid (all 24 checked by default)
        self.hours_container = QWidget()
        h_outer = QVBoxLayout(self.hours_container)
        h_outer.setContentsMargins(0, 4, 0, 0)
        h_hdr = QHBoxLayout()
        self.lbl_hours = QLabel()
        self.btn_hr_all = QPushButton()
        self.btn_hr_clear = QPushButton()
        self.btn_hr_all.clicked.connect(lambda: self._set_all_hours(True))
        self.btn_hr_clear.clicked.connect(lambda: self._set_all_hours(False))
        h_hdr.addWidget(self.lbl_hours)
        h_hdr.addStretch(1)
        h_hdr.addWidget(self.btn_hr_all)
        h_hdr.addWidget(self.btn_hr_clear)
        h_outer.addLayout(h_hdr)
        h_grid = QGridLayout()
        h_grid.setSpacing(2)
        self.hour_checks: List[QCheckBox] = []
        for hr in range(24):
            cb = QCheckBox(f"{hr:02d}:00")
            cb.setChecked(True)
            cb.toggled.connect(self._revalidate)
            self.hour_checks.append(cb)
            h_grid.addWidget(cb, hr // 6, hr % 6)
        h_outer.addLayout(h_grid)
        t_lay.addWidget(self.hours_container)

        # Pressure levels selector
        self.pressure_container = QWidget()
        p_outer = QVBoxLayout(self.pressure_container)
        p_outer.setContentsMargins(0, 4, 0, 0)
        self.lbl_pressure = QLabel()
        p_outer.addWidget(self.lbl_pressure)
        p_grid = QGridLayout()
        p_grid.setSpacing(3)
        self.pressure_checks: Dict[str, QCheckBox] = {}
        for idx, lvl in enumerate(PRESSURE_LEVELS):
            cb = QCheckBox(f"{lvl}")
            cb.setChecked(lvl in ("1000", "850", "500"))
            cb.toggled.connect(self._revalidate)
            self.pressure_checks[lvl] = cb
            p_grid.addWidget(cb, idx // 7, idx % 7)
        p_outer.addLayout(p_grid)
        t_lay.addWidget(self.pressure_container)

        # Collapsible Advanced CDS Options
        self.grp_advanced = QgsCollapsibleGroupBox()
        self.grp_advanced.setCollapsed(True)
        adv_form = QFormLayout(self.grp_advanced)

        self.lbl_product_type = QLabel()
        self.cmb_product_type = QComboBox()
        self.cmb_product_type.currentIndexChanged.connect(self._revalidate)
        adv_form.addRow(self.lbl_product_type, self.cmb_product_type)

        self.lbl_daily_stat = QLabel()
        self.cmb_daily_stat = QComboBox()
        self.cmb_daily_stat.currentIndexChanged.connect(self._revalidate)
        adv_form.addRow(self.lbl_daily_stat, self.cmb_daily_stat)

        self.lbl_frequency = QLabel()
        self.cmb_frequency = QComboBox()
        self.cmb_frequency.currentIndexChanged.connect(self._revalidate)
        adv_form.addRow(self.lbl_frequency, self.cmb_frequency)

        self.lbl_time_zone = QLabel()
        tz_row = QHBoxLayout()
        self.cmb_tz = QComboBox()
        for tz in TIME_ZONES:
            self.cmb_tz.addItem(tz, tz)
        self.cmb_tz.setCurrentIndex(TIME_ZONES.index("UTC+00:00"))
        self.cmb_tz.currentIndexChanged.connect(self._revalidate)
        self.btn_auto_tz = QPushButton()
        self.btn_auto_tz.clicked.connect(self._on_auto_timezone)
        tz_row.addWidget(self.cmb_tz, 1)
        tz_row.addWidget(self.btn_auto_tz)
        adv_form.addRow(self.lbl_time_zone, tz_row)

        self.lbl_data_format = QLabel()
        fmt_row = QHBoxLayout()
        self.cmb_data_format = QComboBox()
        for fm in DATA_FORMATS:
            self.cmb_data_format.addItem(fm.upper(), fm)
        self.cmb_data_format.currentIndexChanged.connect(self._revalidate)
        self.lbl_archive_format = QLabel()
        self.cmb_download_format = QComboBox()
        for df in DOWNLOAD_FORMATS:
            self.cmb_download_format.addItem(df, df)
        self.cmb_download_format.currentIndexChanged.connect(self._revalidate)
        fmt_row.addWidget(self.cmb_data_format)
        fmt_row.addWidget(self.lbl_archive_format)
        fmt_row.addWidget(self.cmb_download_format)
        adv_form.addRow(self.lbl_data_format, fmt_row)

        t_lay.addWidget(self.grp_advanced)
        lay.addWidget(self.grp_temporal)

        # 3. Variables & Presets
        self.grp_vars = QGroupBox()
        v_lay = QVBoxLayout(self.grp_vars)

        p_row = QHBoxLayout()
        self.lbl_presets = QLabel()
        p_row.addWidget(self.lbl_presets)
        self.preset_buttons: Dict[str, QPushButton] = {}
        for p_code, _le, _li, _vars, _ds_hint in PRESETS:
            b = QPushButton()
            b.clicked.connect(lambda _c=False, code=p_code: self._apply_preset(code))
            self.preset_buttons[p_code] = b
            p_row.addWidget(b)
        p_row.addStretch(1)
        v_lay.addLayout(p_row)

        mode_p_row = QHBoxLayout()
        self.rad_replace = QRadioButton()
        self.rad_add = QRadioButton()
        self.rad_replace.setChecked(True)
        bg = QButtonGroup(self)
        bg.addButton(self.rad_replace)
        bg.addButton(self.rad_add)
        mode_p_row.addWidget(self.rad_replace)
        mode_p_row.addWidget(self.rad_add)
        mode_p_row.addStretch(1)
        v_lay.addLayout(mode_p_row)

        self.txt_var_search = QLineEdit()
        self.txt_var_search.setClearButtonEnabled(True)
        self.txt_var_search.textChanged.connect(self._populate_variable_list)
        v_lay.addWidget(self.txt_var_search)

        self.lst_vars = QListWidget()
        self.lst_vars.setMinimumHeight(155)
        self.lst_vars.itemChanged.connect(self._on_variable_item_changed)
        v_lay.addWidget(self.lst_vars)

        lay.addWidget(self.grp_vars)

        # 4. Unit Conversion
        self.grp_conv = QGroupBox()
        c_row = QHBoxLayout(self.grp_conv)
        self.chk_k2c = QCheckBox()
        self.chk_k2c.setChecked(True)
        self.chk_m2mm = QCheckBox()
        self.chk_m2mm.setChecked(True)
        self.chk_wind = QCheckBox()
        self.chk_wind.setChecked(False)
        for cb in (self.chk_k2c, self.chk_m2mm, self.chk_wind):
            cb.toggled.connect(self._revalidate)
            c_row.addWidget(cb)
        lay.addWidget(self.grp_conv)

        # Tab navigation button
        nav = QHBoxLayout()
        nav.addStretch(1)
        self.btn_next_spatial = QPushButton()
        self.btn_next_spatial.clicked.connect(lambda: self.tabs.setCurrentIndex(1))
        nav.addWidget(self.btn_next_spatial)
        lay.addLayout(nav)
        lay.addStretch(1)

        return self._wrap_scroll(page)

    def _build_tab_spatial(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setSpacing(8)

        # Parallel Group 1: Raster Area
        self.grp_raster_area = QGroupBox()
        ra_lay = QVBoxLayout(self.grp_raster_area)

        src_row = QHBoxLayout()
        self.lbl_aoi_source = QLabel()
        self.cmb_aoi_source = QComboBox()
        self.cmb_aoi_source.addItem("", "layer")
        self.cmb_aoi_source.addItem("", "canvas")
        self.cmb_aoi_source.addItem("", "manual")
        self.cmb_aoi_source.currentIndexChanged.connect(self._on_aoi_source_changed)
        src_row.addWidget(self.lbl_aoi_source)
        src_row.addWidget(self.cmb_aoi_source, 1)
        ra_lay.addLayout(src_row)

        lyr_row = QHBoxLayout()
        self.lbl_aoi_layer = QLabel()
        self.cmb_layer = QgsMapLayerComboBox()
        poly_filter = qenum(QgsMapLayerProxyModel, "Filter", "PolygonLayer")
        self.cmb_layer.setFilters(poly_filter)
        self.cmb_layer.setAllowEmptyLayer(True)
        self.cmb_layer.layerChanged.connect(self._on_aoi_layer_changed)
        lyr_row.addWidget(self.lbl_aoi_layer)
        lyr_row.addWidget(self.cmb_layer, 1)
        ra_lay.addLayout(lyr_row)

        self.chk_selected_only = QCheckBox()
        self.chk_selected_only.toggled.connect(self._on_aoi_layer_changed)
        ra_lay.addWidget(self.chk_selected_only)

        # Native QgsExtentGroupBox locked to EPSG:4326
        self.extent_box = QgsExtentGroupBox()
        wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
        try:
            self.extent_box.setOutputCrs(wgs84)
            if self.iface is not None and self.iface.mapCanvas() is not None:
                self.extent_box.setMapCanvas(self.iface.mapCanvas())
            default_rect = QgsRectangle(110.05, -8.22, 110.85, -7.55)
            self.extent_box.setOriginalExtent(default_rect, wgs84)
            self.extent_box.setOutputExtentFromUser(default_rect, wgs84)
        except Exception as exc:
            _ = exc
        if hasattr(self.extent_box, "extentChanged"):
            self.extent_box.extentChanged.connect(self._on_extent_changed)
        ra_lay.addWidget(self.extent_box)

        # Smart initial AOI source: layer if a polygon layer is loaded, else manual bbox
        self.cmb_aoi_source.blockSignals(True)
        self.cmb_aoi_source.setCurrentIndex(0 if self.cmb_layer.currentLayer() else 2)
        self.cmb_aoi_source.blockSignals(False)
        if self.cmb_aoi_source.currentIndex() == 0 and self.cmb_layer.currentLayer() is not None:
            lyr0 = self.cmb_layer.currentLayer()
            self._syncing_extent = True
            try:
                self.extent_box.setOriginalExtent(lyr0.extent(), lyr0.crs())
                self.extent_box.setOutputExtentFromOriginal()
            except Exception as exc:
                _ = exc
            finally:
                self._syncing_extent = False

        # Clipping options
        self.lbl_clip_mode = QLabel()
        ra_lay.addWidget(self.lbl_clip_mode)
        self.rad_clip_exact = QRadioButton()
        self.rad_clip_collar = QRadioButton()
        self.rad_clip_exact.setChecked(True)
        clip_bg = QButtonGroup(self)
        clip_bg.addButton(self.rad_clip_exact)
        clip_bg.addButton(self.rad_clip_collar)
        self.rad_clip_exact.toggled.connect(self._revalidate)
        self.rad_clip_collar.toggled.connect(self._revalidate)
        ra_lay.addWidget(self.rad_clip_exact)
        ra_lay.addWidget(self.rad_clip_collar)

        # Dynamic Coastal NoData Warning + Quick Fix
        self.coastal_box = QWidget()
        cw_lay = QHBoxLayout(self.coastal_box)
        cw_lay.setContentsMargins(6, 4, 6, 4)
        self.lbl_coastal_warn = QLabel()
        self.lbl_coastal_warn.setWordWrap(True)
        self.lbl_coastal_warn.setStyleSheet("color: #B26A00;")
        self.btn_add_single = QPushButton()
        self.btn_add_single.clicked.connect(lambda: self._on_quick_fix("add_single"))
        cw_lay.addWidget(self.lbl_coastal_warn, 1)
        cw_lay.addWidget(self.btn_add_single)
        ra_lay.addWidget(self.coastal_box)

        # Dynamic Indonesia TZ Hint + one-click Set Auto Timezone action
        self.tz_hint_box = QWidget()
        tz_h_lay = QHBoxLayout(self.tz_hint_box)
        tz_h_lay.setContentsMargins(6, 2, 6, 2)
        self.lbl_tz_hint = QLabel()
        self.lbl_tz_hint.setWordWrap(True)
        self.lbl_tz_hint.setStyleSheet("color: #1565C0;")
        self.btn_fix_tz = QPushButton()
        self.btn_fix_tz.clicked.connect(self._on_auto_timezone)
        tz_h_lay.addWidget(self.lbl_tz_hint, 1)
        tz_h_lay.addWidget(self.btn_fix_tz)
        self.tz_hint_box.setVisible(False)
        ra_lay.addWidget(self.tz_hint_box)

        lay.addWidget(self.grp_raster_area)

        # Parallel Group 2: Time-Series Point
        self.grp_point = QGroupBox()
        pt_lay = QHBoxLayout(self.grp_point)
        self.lbl_lat = QLabel()
        self.spn_lat = QDoubleSpinBox()
        self.spn_lat.setRange(-90.0, 90.0)
        self.spn_lat.setDecimals(4)
        self.spn_lat.setValue(-7.7956)
        self.spn_lat.valueChanged.connect(self._revalidate)

        self.lbl_lon = QLabel()
        self.spn_lon = QDoubleSpinBox()
        self.spn_lon.setRange(-180.0, 180.0)
        self.spn_lon.setDecimals(4)
        self.spn_lon.setValue(110.3695)
        self.spn_lon.valueChanged.connect(self._revalidate)

        pt_lay.addWidget(self.lbl_lat)
        pt_lay.addWidget(self.spn_lat)
        pt_lay.addSpacing(12)
        pt_lay.addWidget(self.lbl_lon)
        pt_lay.addWidget(self.spn_lon)
        pt_lay.addStretch(1)
        lay.addWidget(self.grp_point)

        # Group 3: Output & QGIS Loading
        self.grp_output = QGroupBox()
        out_lay = QVBoxLayout(self.grp_output)

        dir_row = QHBoxLayout()
        self.lbl_out_dir = QLabel()
        self.file_out_dir = QgsFileWidget()
        self.file_out_dir.setStorageMode(qenum(QgsFileWidget, "StorageMode", "GetDirectory"))
        default_dir = str(Path.home() / "Documents" / "ERA5_Studio_Output")
        self.file_out_dir.setFilePath(default_dir)
        self.file_out_dir.fileChanged.connect(self._on_out_dir_changed)
        dir_row.addWidget(self.lbl_out_dir)
        dir_row.addWidget(self.file_out_dir, 1)
        out_lay.addLayout(dir_row)

        self.chk_zonal = QCheckBox()
        self.chk_zonal.setChecked(True)
        self.chk_zonal.toggled.connect(self._revalidate)
        self.chk_autoload = QCheckBox()
        self.chk_autoload.setChecked(True)
        self.chk_autoload.toggled.connect(self._sync_ui_constraints)
        self.chk_day1_only = QCheckBox()
        self.chk_day1_only.setChecked(True)
        out_lay.addWidget(self.chk_zonal)
        out_lay.addWidget(self.chk_autoload)
        out_lay.addWidget(self.chk_day1_only)

        self.grp_planned = QGroupBox()
        pl_lay = QVBoxLayout(self.grp_planned)
        self.txt_planned = QPlainTextEdit()
        self.txt_planned.setReadOnly(True)
        self.txt_planned.setMaximumHeight(120)
        mono = QFont("Consolas")
        mono.setStyleHint(qenum(QFont, "StyleHint", "Monospace"))
        mono.setPointSize(8)
        self.txt_planned.setFont(mono)
        pl_lay.addWidget(self.txt_planned)
        out_lay.addWidget(self.grp_planned)

        lay.addWidget(self.grp_output)

        # Navigation row
        nav = QHBoxLayout()
        self.btn_back_data = QPushButton()
        self.btn_back_data.clicked.connect(lambda: self.tabs.setCurrentIndex(0))
        self.btn_next_settings = QPushButton()
        self.btn_next_settings.clicked.connect(lambda: self.tabs.setCurrentIndex(2))
        nav.addWidget(self.btn_back_data)
        nav.addStretch(1)
        nav.addWidget(self.btn_next_settings)
        lay.addLayout(nav)
        lay.addStretch(1)

        return self._wrap_scroll(page)

    def _build_tab_settings(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setSpacing(8)

        # 1. Credentials
        self.grp_creds = QGroupBox()
        cr_form = QFormLayout(self.grp_creds)

        rc_row = QHBoxLayout()
        self.chk_auto_rc = QCheckBox()
        self.chk_auto_rc.setChecked(True)
        self.chk_auto_rc.toggled.connect(self._on_auto_rc_toggled)
        self.lbl_rc_status = QLabel()
        rc_row.addWidget(self.chk_auto_rc)
        rc_row.addWidget(self.lbl_rc_status)
        rc_row.addStretch(1)
        cr_form.addRow("", rc_row)

        self.lbl_endpoint = QLabel()
        self.txt_endpoint = QLineEdit(CDS_DEFAULT_ENDPOINT)
        self.txt_endpoint.textChanged.connect(self._revalidate)
        cr_form.addRow(self.lbl_endpoint, self.txt_endpoint)

        self.lbl_apikey = QLabel()
        self.txt_apikey = QgsPasswordLineEdit()
        self.txt_apikey.textChanged.connect(self._revalidate)
        cr_form.addRow(self.lbl_apikey, self.txt_apikey)

        self.chk_cdsapi_fb = QCheckBox()
        self.chk_cdsapi_fb.setChecked(False)
        self.chk_cdsapi_fb.setEnabled(has_cdsapi_installed())
        cr_form.addRow("", self.chk_cdsapi_fb)

        test_row = QHBoxLayout()
        self.btn_test_conn = QPushButton()
        self.btn_test_conn.clicked.connect(self._on_test_connection)
        self.btn_cds_portal = QPushButton()
        self.btn_cds_portal.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(CDS_PORTAL_URL)))
        self.lbl_conn_result = QLabel()
        self.lbl_conn_result.setWordWrap(True)
        test_row.addWidget(self.btn_test_conn)
        test_row.addWidget(self.btn_cds_portal)
        test_row.addStretch(1)
        cr_form.addRow("", test_row)
        cr_form.addRow("", self.lbl_conn_result)

        lay.addWidget(self.grp_creds)

        # 2. Citations & Attribution
        self.grp_citations = QGroupBox()
        cit_lay = QVBoxLayout(self.grp_citations)

        self.lbl_disclaimer = QLabel()
        self.lbl_disclaimer.setWordWrap(True)
        self.lbl_disclaimer.setStyleSheet("border-left: 3px solid #2A4F78; padding: 6px;")
        cit_lay.addWidget(self.lbl_disclaimer)

        self.lbl_disclaimer_sub = QLabel()
        self.lbl_disclaimer_sub.setWordWrap(True)
        cit_lay.addWidget(self.lbl_disclaimer_sub)

        cit_hdr = QHBoxLayout()
        self.lbl_active_cit = QLabel()
        self.lbl_active_cit.setStyleSheet("font-weight: 600;")
        self.btn_copy_cit = QPushButton()
        self.btn_copy_cit.clicked.connect(self._copy_citations)
        self.btn_copy_credit = QPushButton()
        self.btn_copy_credit.clicked.connect(self._copy_credit)
        cit_hdr.addWidget(self.lbl_active_cit, 1)
        cit_hdr.addWidget(self.btn_copy_cit)
        cit_hdr.addWidget(self.btn_copy_credit)
        cit_lay.addLayout(cit_hdr)

        self.chk_arco = QCheckBox()
        self.chk_arco.toggled.connect(self._refresh_citations_box)
        cit_lay.addWidget(self.chk_arco)

        self.txt_citations = QPlainTextEdit()
        self.txt_citations.setReadOnly(True)
        self.txt_citations.setMinimumHeight(175)
        mono = QFont("Consolas")
        mono.setStyleHint(qenum(QFont, "StyleHint", "Monospace"))
        mono.setPointSize(8)
        self.txt_citations.setFont(mono)
        cit_lay.addWidget(self.txt_citations)

        lay.addWidget(self.grp_citations)

        # 3. Collapsible Diagnostics & Engine
        self.grp_diag = QgsCollapsibleGroupBox()
        self.grp_diag.setCollapsed(True)
        d_lay = QVBoxLayout(self.grp_diag)
        cdsapi_state = "installed (optional fallback)" if has_cdsapi_installed() else "not installed (using stdlib urllib)"
        diag_text = (
            f"Plugin: ERA5 Studio v{PLUGIN_VERSION} (Unofficial)\n"
            f"HTTP Engine: Python stdlib urllib (CDS REST v1) | cdsapi: {cdsapi_state}\n"
            f"GDAL: {gdal_version_string()} | Qt: {qt_version_string()} | QGIS: {Qgis.QGIS_VERSION}\n"
            f"Python: {sys.version.split()[0]}\n"
            f"GitHub: https://github.com/jariyan-arifudin"
        )
        self.lbl_diag = QLabel(diag_text)
        self.lbl_diag.setTextInteractionFlags(qenum(Qt, "TextInteractionFlag", "TextSelectableByMouse"))
        d_lay.addWidget(self.lbl_diag)
        lay.addWidget(self.grp_diag)

        nav = QHBoxLayout()
        self.btn_back_spatial = QPushButton()
        self.btn_back_spatial.clicked.connect(lambda: self.tabs.setCurrentIndex(1))
        nav.addWidget(self.btn_back_spatial)
        nav.addStretch(1)
        lay.addLayout(nav)
        lay.addStretch(1)

        return self._wrap_scroll(page)

    # ------------------------------------------------------------------
    # Localization & Settings Persistence
    # ------------------------------------------------------------------
    def _apply_language(self):
        self._updating_ui = True
        try:
            lg = self.lang
            year = datetime.date.today().year
            self.setWindowTitle(tr(lg, "window_title"))
            self.lbl_subtitle.setText(tr(lg, "subtitle"))
            self.lbl_unofficial.setText(tr(lg, "badge_unofficial"))
            self.lbl_unofficial.setToolTip(tr(lg, "badge_unofficial_tip"))
            self.btn_preview.setText(tr(lg, "btn_preview"))
            self.btn_lang.setText("EN | ID" if lg == "en" else "ID | EN")

            self.tabs.setTabText(0, tr(lg, "tab_data"))
            self.tabs.setTabText(1, tr(lg, "tab_spatial"))
            self.tabs.setTabText(2, tr(lg, "tab_settings"))

            self.btn_import_cds.setText(tr(lg, "btn_import_cds"))
            self.grp_datasets.setTitle(tr(lg, "grp_datasets"))
            for ds_key, chk in self.ds_checks.items():
                spec = DATASETS[ds_key]
                chk.setText(spec.label_id if lg == "id" else spec.label_en)

            self.grp_temporal.setTitle(tr(lg, "grp_temporal"))
            self.lbl_mode.setText(tr(lg, "lbl_mode"))
            cur_mode = self.cmb_mode.currentData()
            self.cmb_mode.setItemText(0, tr(lg, "mode_daily"))
            self.cmb_mode.setItemText(1, tr(lg, "mode_hourly"))
            self.cmb_mode.setItemText(2, tr(lg, "mode_monthly"))
            if cur_mode:
                idx = self.cmb_mode.findData(cur_mode)
                if idx >= 0:
                    self.cmb_mode.setCurrentIndex(idx)

            self.lbl_period.setText(tr(lg, "lbl_period"))
            self.lbl_to.setText(tr(lg, "lbl_to"))
            self.lbl_monthly_hint.setText(tr(lg, "monthly_hint"))
            self.lbl_hours.setText(tr(lg, "lbl_hours"))
            self.btn_hr_all.setText(tr(lg, "btn_select_all"))
            self.btn_hr_clear.setText(tr(lg, "btn_clear"))
            self.lbl_pressure.setText(tr(lg, "lbl_pressure"))

            self.grp_advanced.setTitle(tr(lg, "grp_advanced"))
            self.lbl_product_type.setText(tr(lg, "lbl_product_type"))
            self.lbl_daily_stat.setText(tr(lg, "lbl_daily_stat"))
            self.lbl_frequency.setText(tr(lg, "lbl_frequency"))
            self.lbl_time_zone.setText(tr(lg, "lbl_time_zone"))
            self.btn_auto_tz.setText(tr(lg, "btn_auto_tz"))
            self.lbl_data_format.setText(tr(lg, "lbl_data_format"))
            self.lbl_archive_format.setText(tr(lg, "lbl_archive_format"))

            self._reload_advanced_combos()

            self.grp_vars.setTitle(tr(lg, "grp_vars"))
            self.lbl_presets.setText(tr(lg, "lbl_presets"))
            for p_code, l_en, l_id, _v, _h in PRESETS:
                self.preset_buttons[p_code].setText(l_id if lg == "id" else l_en)
            self.rad_replace.setText(tr(lg, "rad_replace"))
            self.rad_add.setText(tr(lg, "rad_add"))
            self.txt_var_search.setPlaceholderText(tr(lg, "ph_var_search"))

            self.grp_conv.setTitle(tr(lg, "grp_conv"))
            self.chk_k2c.setText(tr(lg, "chk_k2c"))
            self.chk_m2mm.setText(tr(lg, "chk_m2mm"))
            self.chk_wind.setText(tr(lg, "chk_wind"))
            self.btn_next_spatial.setText(tr(lg, "btn_next_spatial"))

            self.grp_raster_area.setTitle(tr(lg, "grp_raster_area"))
            self.lbl_aoi_source.setText(tr(lg, "lbl_aoi_source"))
            self.cmb_aoi_source.setItemText(0, tr(lg, "src_layer"))
            self.cmb_aoi_source.setItemText(1, tr(lg, "src_canvas"))
            self.cmb_aoi_source.setItemText(2, tr(lg, "src_manual"))
            self.lbl_aoi_layer.setText(tr(lg, "lbl_aoi_layer"))
            if hasattr(self.extent_box, "setTitleBase"):
                self.extent_box.setTitleBase(tr(lg, "lbl_extent_title"))
            else:
                self.extent_box.setTitle(tr(lg, "lbl_extent_title"))
            self.lbl_clip_mode.setText(tr(lg, "lbl_clip_mode"))
            self.rad_clip_exact.setText(tr(lg, "rad_clip_exact"))
            self.rad_clip_collar.setText(tr(lg, "rad_clip_collar"))
            self.lbl_coastal_warn.setText(tr(lg, "coastal_warn"))
            self.lbl_tz_hint.setText(tr(lg, "tz_hint_id"))
            self.btn_add_single.setText(tr(lg, "btn_add_single"))

            self.grp_point.setTitle(tr(lg, "grp_point"))
            self.lbl_lat.setText(tr(lg, "lbl_lat"))
            self.lbl_lon.setText(tr(lg, "lbl_lon"))

            self.grp_output.setTitle(tr(lg, "grp_output"))
            self.lbl_out_dir.setText(tr(lg, "lbl_out_dir"))
            self.chk_zonal.setText(tr(lg, "chk_zonal"))
            self.chk_autoload.setText(tr(lg, "chk_autoload"))
            self.chk_day1_only.setText(tr(lg, "chk_day1_only"))
            self.grp_planned.setTitle(tr(lg, "grp_planned"))
            self.btn_back_data.setText(tr(lg, "btn_back_data"))
            self.btn_next_settings.setText(tr(lg, "btn_next_settings"))

            self.grp_creds.setTitle(tr(lg, "grp_creds"))
            self.chk_auto_rc.setText(tr(lg, "chk_auto_rc"))
            self.lbl_endpoint.setText(tr(lg, "lbl_endpoint"))
            self.lbl_apikey.setText(tr(lg, "lbl_cds_cred"))
            self.chk_cdsapi_fb.setText(tr(lg, "chk_cdsapi_fb"))
            self.btn_test_conn.setText(tr(lg, "btn_test_conn"))
            self.btn_cds_portal.setText(tr(lg, "btn_cds_portal"))

            self.grp_citations.setTitle(tr(lg, "grp_citations"))
            self.lbl_disclaimer.setText(tr(lg, "disclaimer_box", year=year))
            self.lbl_disclaimer_sub.setText(tr(lg, "disclaimer_sub"))
            self.lbl_active_cit.setText(tr(lg, "lbl_active_cit"))
            self.btn_copy_cit.setText(tr(lg, "btn_copy_cit"))
            self.btn_copy_credit.setText(tr(lg, "btn_copy_credit"))
            self.chk_arco.setText(tr(lg, "chk_arco"))
            self.grp_diag.setTitle(tr(lg, "grp_diag"))
            self.btn_back_spatial.setText(tr(lg, "btn_back_spatial"))

            self.grp_log.setTitle(tr(lg, "log_title"))
            self.btn_help.setText(tr(lg, "btn_help"))
            self.btn_reset.setText(tr(lg, "btn_reset"))
            self.btn_footer_credit.setText(tr(lg, "footer_credit", year=year))
            self.btn_close.setText(tr(lg, "btn_close"))
            self._update_run_button_label()
            self._populate_variable_list()
            self._refresh_selected_count_label()
            self._refresh_cdsapirc_status()
            self._refresh_citations_box()
        finally:
            self._updating_ui = False

    def _reload_advanced_combos(self):
        lg = self.lang
        mode = self.cmb_mode.currentData() or "daily"

        cur_pt = self.cmb_product_type.currentData()
        self.cmb_product_type.blockSignals(True)
        self.cmb_product_type.clear()
        src_pt = PRODUCT_TYPES_MONTHLY if mode == "monthly" else PRODUCT_TYPES_HOURLY
        for code, le, li in src_pt:
            self.cmb_product_type.addItem(li if lg == "id" else le, code)
        idx = self.cmb_product_type.findData(cur_pt)
        self.cmb_product_type.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_product_type.blockSignals(False)

        cur_ds = self.cmb_daily_stat.currentData()
        self.cmb_daily_stat.blockSignals(True)
        self.cmb_daily_stat.clear()
        for code, le, li in DAILY_STATISTICS:
            self.cmb_daily_stat.addItem(li if lg == "id" else le, code)
        idx = self.cmb_daily_stat.findData(cur_ds)
        self.cmb_daily_stat.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_daily_stat.blockSignals(False)

        cur_fr = self.cmb_frequency.currentData()
        self.cmb_frequency.blockSignals(True)
        self.cmb_frequency.clear()
        for code, le, li in FREQUENCIES:
            self.cmb_frequency.addItem(li if lg == "id" else le, code)
        idx = self.cmb_frequency.findData(cur_fr)
        self.cmb_frequency.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_frequency.blockSignals(False)

    def _load_persisted_settings(self):
        saved_dir = str(self.settings.value(SETTINGS_PREFIX + "out_dir", ""))
        if saved_dir:
            self.file_out_dir.setFilePath(saved_dir)
        else:
            proj_home = QgsProject.instance().homePath()
            if proj_home:
                self.file_out_dir.setFilePath(os.path.join(proj_home, "ERA5_Studio_Output"))

        self.chk_auto_rc.setChecked(str(self.settings.value(SETTINGS_PREFIX + "auto_rc", "true")).lower() == "true")
        ep = str(self.settings.value(SETTINGS_PREFIX + "endpoint", CDS_DEFAULT_ENDPOINT))
        if ep:
            self.txt_endpoint.setText(ep)
        self.chk_arco.setChecked(str(self.settings.value(SETTINGS_PREFIX + "include_arco", "false")).lower() == "true")
        self._refresh_cdsapirc_status()

    def _refresh_cdsapirc_status(self):
        found, rc_url, _rc_key = read_cdsapirc()
        self._cdsapirc_found = found
        auto = self.chk_auto_rc.isChecked()
        if found:
            self.lbl_rc_status.setText(f"<span style='color:#2E7D32;'>✓ {tr(self.lang, 'rc_detected')} ({rc_url})</span>")
        else:
            self.lbl_rc_status.setText(f"<span style='color:#B26A00;'>! {tr(self.lang, 'rc_missing')}</span>")

        # Lock manual credential fields when auto-read is checked and file exists
        lock_manual = auto and found
        self.txt_endpoint.setEnabled(not lock_manual)
        self.txt_apikey.setEnabled(not lock_manual)

    def refresh_layers_and_state(self):
        self._refresh_cdsapirc_status()
        self._refresh_selected_count_label()
        self._revalidate()

    # ------------------------------------------------------------------
    # State Helpers & Event Handlers
    # ------------------------------------------------------------------
    def _selected_datasets(self) -> Set[str]:
        return {k for k, cb in self.ds_checks.items() if cb.isChecked()}

    def _selected_hours(self) -> List[int]:
        return [idx for idx, cb in enumerate(self.hour_checks) if cb.isChecked()]

    def _selected_pressure_levels(self) -> List[str]:
        return [lvl for lvl, cb in self.pressure_checks.items() if cb.isChecked()]

    def _current_bbox(self) -> Optional[Tuple[float, float, float, float]]:
        try:
            rect = self.extent_box.outputExtent()
            if rect is None or rect.isEmpty() or rect.isNull():
                return None
            return (round(rect.yMaximum(), 4), round(rect.xMinimum(), 4), round(rect.yMinimum(), 4), round(rect.xMaximum(), 4))
        except Exception:
            return None

    def _set_bbox(self, bbox_nwse: Tuple[float, float, float, float]):
        n, w, s, e = bbox_nwse
        wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
        rect = QgsRectangle(w, s, e, n)
        self._syncing_extent = True
        try:
            self.extent_box.setOutputExtentFromUser(rect, wgs84)
        except Exception as exc:
            _ = exc
        finally:
            self._syncing_extent = False

    def _toggle_language(self):
        self.lang = "id" if self.lang == "en" else "en"
        self.settings.setValue(SETTINGS_PREFIX + "lang", self.lang)
        self._apply_language()
        self._revalidate()

    def _toggle_preview_panel(self, checked: bool):
        self.preview_panel.setVisible(checked)
        screen = QGuiApplication.primaryScreen()
        max_w = screen.availableGeometry().width() - 40 if screen else 1360
        if checked:
            self._base_width = self.width()
            target_w = min(self._base_width + self._preview_width + 20, max_w)
            self.resize(target_w, self.height())
            self.splitter.setSizes([max(640, target_w - self._preview_width), self._preview_width])
            self._refresh_preview(zoom=True)
        else:
            self.resize(min(self._base_width, max_w), self.height())

    def _on_dataset_changed(self):
        if self._updating_ui:
            return
        self._populate_variable_list()
        self._sync_ui_constraints()
        self._refresh_citations_box()
        self._revalidate()

    def _on_mode_changed(self):
        if self._updating_ui:
            return
        mode = self.cmb_mode.currentData() or "daily"
        fmt = "yyyy-MM" if mode == "monthly" else "yyyy-MM-dd"
        self.dt_start.setDisplayFormat(fmt)
        self.dt_end.setDisplayFormat(fmt)
        self.lbl_monthly_hint.setVisible(mode == "monthly")
        self._reload_advanced_combos()
        self._sync_ui_constraints()
        self._refresh_citations_box()
        self._revalidate()

    def _set_all_hours(self, val: bool):
        self._updating_ui = True
        for cb in self.hour_checks:
            cb.setChecked(val)
        self._updating_ui = False
        self._revalidate()

    def _populate_variable_list(self):
        query = self.txt_var_search.text().strip().lower()
        ds_set = self._selected_datasets()
        lg = self.lang

        self.lst_vars.blockSignals(True)
        self.lst_vars.clear()

        built_in_keys = {v.key for v in VARIABLE_CATALOG}
        for spec in VARIABLE_CATALOG:
            title = spec.label_id if lg == "id" else spec.label_en
            hay = f"{title} {spec.key} {spec.category}".lower()
            if query and query not in hay:
                continue
            allowed = variable_allowed_for_datasets(spec.key, ds_set) if ds_set else False
            item = QListWidgetItem(f"{title}  [{spec.key}]  ·  {spec.category}")
            item.setData(qenum(Qt, "ItemDataRole", "UserRole"), spec.key)
            flags = qenum(Qt, "ItemFlag", "ItemIsUserCheckable")
            if allowed:
                flags = flags | qenum(Qt, "ItemFlag", "ItemIsEnabled") | qenum(Qt, "ItemFlag", "ItemIsSelectable")
            item.setFlags(flags)
            chk_state = qenum(Qt, "CheckState", "Checked") if spec.key in self._selected_vars else qenum(Qt, "CheckState", "Unchecked")
            item.setCheckState(chk_state)
            self.lst_vars.addItem(item)

        # Include any custom variables imported via AST parser
        for custom_k in sorted(self._selected_vars - built_in_keys):
            if query and query not in custom_k.lower():
                continue
            item = QListWidgetItem(f"{custom_k}  [custom CDS key]")
            item.setData(qenum(Qt, "ItemDataRole", "UserRole"), custom_k)
            flags = (
                qenum(Qt, "ItemFlag", "ItemIsUserCheckable")
                | qenum(Qt, "ItemFlag", "ItemIsEnabled")
                | qenum(Qt, "ItemFlag", "ItemIsSelectable")
            )
            item.setFlags(flags)
            item.setCheckState(qenum(Qt, "CheckState", "Checked"))
            self.lst_vars.addItem(item)

        self.lst_vars.blockSignals(False)

    def _on_variable_item_changed(self, item: QListWidgetItem):
        key = str(item.data(qenum(Qt, "ItemDataRole", "UserRole")) or "")
        if not key:
            return
        is_checked = item.checkState() == qenum(Qt, "CheckState", "Checked")
        if is_checked:
            self._selected_vars.add(key)
        else:
            self._selected_vars.discard(key)
        self._sync_ui_constraints()
        self._revalidate()

    def _apply_preset(self, code: str):
        for p_code, _le, _li, v_keys, ds_hint in PRESETS:
            if p_code != code:
                continue
            if self.rad_replace.isChecked():
                self._selected_vars = set(v_keys)
            else:
                self._selected_vars.update(v_keys)
            if ds_hint and not self.ds_checks[ds_hint].isChecked():
                self.ds_checks[ds_hint].setChecked(True)
            self._populate_variable_list()
            self._sync_ui_constraints()
            self._revalidate()
            break

    def _sync_ui_constraints(self):
        ds_set = self._selected_datasets()
        mode = self.cmb_mode.currentData() or "daily"
        has_raster = bool(ds_set & {"land", "single", "pressure"})
        has_ts = "timeseries" in ds_set

        self.hours_container.setVisible(has_raster and mode == "hourly")
        self.pressure_container.setVisible("pressure" in ds_set)

        # Hide product_type when only ERA5-Land hourly/daily is selected
        show_pt = bool(ds_set & {"single", "pressure"}) or (mode == "monthly" and "land" in ds_set)
        self.lbl_product_type.setVisible(show_pt)
        self.cmb_product_type.setVisible(show_pt)

        # Show daily stats fields strictly in Daily mode
        is_daily = mode == "daily"
        for w in (self.lbl_daily_stat, self.cmb_daily_stat, self.lbl_frequency, self.cmb_frequency, self.lbl_time_zone, self.cmb_tz, self.btn_auto_tz):
            w.setVisible(is_daily)

        # Wind conversion only active when any u/v wind variable is selected
        has_wind = bool(self._selected_vars & WIND_KEYS)
        self.chk_wind.setEnabled(has_wind)
        if not has_wind:
            self.chk_wind.setChecked(False)

        # Parallel visibility for Raster Area & Time-series Point
        self.grp_raster_area.setVisible(has_raster or not has_ts)
        self.grp_point.setVisible(has_ts)

        # Coastal warning only when ERA5-Land is active without Single Levels
        self.coastal_box.setVisible("land" in ds_set and "single" not in ds_set)

        # Show Day 1 only linked to Auto-load checkbox
        self.chk_day1_only.setEnabled(self.chk_autoload.isChecked())

        # AOI source controls
        src = self.cmb_aoi_source.currentData() or "manual"
        is_lyr = src == "layer"
        self.lbl_aoi_layer.setEnabled(is_lyr)
        self.cmb_layer.setEnabled(is_lyr)
        lyr = self.cmb_layer.currentLayer()
        self.chk_selected_only.setEnabled(is_lyr and lyr is not None and lyr.selectedFeatureCount() > 0)

    def _on_aoi_source_changed(self):
        if self._updating_ui:
            return
        src = self.cmb_aoi_source.currentData() or "manual"
        if src == "canvas" and self.iface is not None and self.iface.mapCanvas() is not None:
            self._syncing_extent = True
            try:
                canvas = self.iface.mapCanvas()
                ext = canvas.extent()
                crs = canvas.mapSettings().destinationCrs()
                self.extent_box.setOutputExtentFromUser(ext, crs)
            except Exception as exc:
                _ = exc
            finally:
                self._syncing_extent = False
        elif src == "layer":
            self._on_aoi_layer_changed()
            return
        else:
            self.chk_selected_only.setChecked(False)
        self._sync_ui_constraints()
        self._revalidate()

    def _on_aoi_layer_changed(self):
        self._refresh_selected_count_label()
        lyr = self.cmb_layer.currentLayer()
        if lyr is not None and (self.cmb_aoi_source.currentData() == "layer"):
            self._syncing_extent = True
            try:
                ext = lyr.boundingBoxOfSelected() if (self.chk_selected_only.isChecked() and lyr.selectedFeatureCount() > 0) else lyr.extent()
                if not ext.isEmpty():
                    self.extent_box.setOriginalExtent(ext, lyr.crs())
                    self.extent_box.setOutputExtentFromOriginal()
            except Exception:
                try:
                    self.extent_box.setOutputExtentFromUser(ext, lyr.crs())
                except Exception as exc:
                    _ = exc
            finally:
                self._syncing_extent = False
        self._sync_ui_constraints()
        self._revalidate()

    def _on_extent_changed(self):
        if self._syncing_extent or self._updating_ui:
            return
        if self.cmb_aoi_source.currentData() == "layer":
            self.cmb_aoi_source.blockSignals(True)
            self.cmb_aoi_source.setCurrentIndex(self.cmb_aoi_source.findData("manual"))
            self.cmb_aoi_source.blockSignals(False)
            self.chk_selected_only.setChecked(False)
            self._sync_ui_constraints()
        self._revalidate()

    def _refresh_selected_count_label(self):
        lyr = self.cmb_layer.currentLayer()
        cnt = int(lyr.selectedFeatureCount()) if lyr is not None else 0
        self.chk_selected_only.setText(tr(self.lang, "chk_selected_only", n=cnt))
        if cnt == 0 and self.chk_selected_only.isChecked():
            self.chk_selected_only.setChecked(False)

    def _on_auto_timezone(self):
        bbox = self._current_bbox()
        if bbox is None:
            return
        mid_lon = (bbox[1] + bbox[3]) / 2.0
        tz = auto_timezone_from_lon(mid_lon)
        idx = self.cmb_tz.findData(tz)
        if idx >= 0:
            self.cmb_tz.setCurrentIndex(idx)
            self._log("info", f"Auto timezone set to {tz} (AOI center lon {mid_lon:.2f}°)")
        self._revalidate()

    def _on_out_dir_changed(self, path: str):
        if path:
            self.settings.setValue(SETTINGS_PREFIX + "out_dir", path)
        self._revalidate()

    def _on_auto_rc_toggled(self, checked: bool):
        self.settings.setValue(SETTINGS_PREFIX + "auto_rc", "true" if checked else "false")
        self._refresh_cdsapirc_status()
        self._revalidate()

    def _refresh_citations_box(self):
        self.settings.setValue(SETTINGS_PREFIX + "include_arco", "true" if self.chk_arco.isChecked() else "false")
        text = build_citations_text(
            datasets=self._selected_datasets(),
            temporal_mode=self.cmb_mode.currentData() or "daily",
            include_arco=self.chk_arco.isChecked(),
        )
        self.txt_citations.setPlainText(text)

    def _copy_citations(self):
        QApplication.clipboard().setText(self.txt_citations.toPlainText())
        self.msg_bar.pushSuccess("ERA5 Studio", tr(self.lang, "copied_cit"))

    def _copy_credit(self):
        QApplication.clipboard().setText(modified_data_credit())
        self.msg_bar.pushSuccess("ERA5 Studio", tr(self.lang, "copied_credit"))

    def _jump_to_citations(self):
        self.tabs.setCurrentIndex(2)
        self.grp_citations.setFocus()

    def _on_quick_fix(self, code: str):
        if code == "settings":
            self.tabs.setCurrentIndex(2)
        elif code == "tab1":
            self.tabs.setCurrentIndex(0)
        elif code == "tab2":
            self.tabs.setCurrentIndex(1)
        elif code == "focus_api_key":
            self.tabs.setCurrentIndex(2)
            if self.txt_apikey.isEnabled():
                self.txt_apikey.setFocus()
            else:
                self.chk_auto_rc.setFocus()
        elif code == "add_single":
            self.ds_checks["single"].setChecked(True)
            self._revalidate()

    # ------------------------------------------------------------------
    # Config & Validation
    # ------------------------------------------------------------------
    def _build_config(self, serialize_aoi: bool = False) -> BatchConfig:
        lyr = self.cmb_layer.currentLayer()
        has_lyr = lyr is not None
        sel_cnt = int(lyr.selectedFeatureCount()) if has_lyr else 0
        src = self.cmb_aoi_source.currentData() or "manual"
        mode = self.cmb_mode.currentData() or "daily"

        s_dt = qdate_to_date(self.dt_start.date())
        e_dt = qdate_to_date(self.dt_end.date())

        features_wkt: List[Tuple[str, str, str]] = []
        if serialize_aoi and src == "layer" and has_lyr:
            wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
            xform = None
            if lyr.crs() != wgs84:
                xform = QgsCoordinateTransform(lyr.crs(), wgs84, QgsProject.instance())
            feats = lyr.selectedFeatures() if (self.chk_selected_only.isChecked() and sel_cnt > 0) else lyr.getFeatures()
            name_fields = [f.name() for f in lyr.fields() if f.name().lower() in ("name", "nama", "wadmkc", "wadmkk", "kabupaten", "label", "id")]
            for ft in feats:
                geom = ft.geometry()
                if geom is None or geom.isEmpty():
                    continue
                if xform is not None:
                    geom.transform(xform)
                lbl = f"Feature_{ft.id()}"
                for nf in name_fields:
                    val = ft[nf]
                    if val is not None and str(val).strip():
                        lbl = str(val).strip()
                        break
                features_wkt.append((str(ft.id()), lbl, geom.asWkt()))

        auto_rc = self.chk_auto_rc.isChecked()
        found, rc_url, rc_key = read_cdsapirc() if auto_rc else (False, "", "")
        ep = rc_url if (auto_rc and found) else self.txt_endpoint.text().strip()
        key = rc_key if (auto_rc and found) else self.txt_apikey.text().strip()

        return BatchConfig(
            datasets=self._selected_datasets(),
            temporal_mode=mode,
            start_date=s_dt,
            end_date=e_dt,
            hours=self._selected_hours(),
            pressure_levels=self._selected_pressure_levels(),
            variables=sorted(self._selected_vars),
            product_type=self.cmb_product_type.currentData() or "reanalysis",
            daily_stat=self.cmb_daily_stat.currentData() or "daily_mean",
            daily_freq=self.cmb_frequency.currentData() or "1_hourly",
            time_zone=self.cmb_tz.currentData() or "UTC+00:00",
            data_format=self.cmb_data_format.currentData() or "netcdf",
            download_format=self.cmb_download_format.currentData() or "unarchived",
            conv_k2c=self.chk_k2c.isChecked(),
            conv_m2mm=self.chk_m2mm.isChecked(),
            conv_wind=self.chk_wind.isChecked() and self.chk_wind.isEnabled(),
            aoi_source=src,
            has_aoi_layer=has_lyr,
            aoi_layer_name=lyr.name() if has_lyr else "",
            aoi_selected_only=self.chk_selected_only.isChecked(),
            aoi_selected_count=sel_cnt,
            bbox=self._current_bbox(),
            clip_mode="collar" if self.rad_clip_collar.isChecked() else "exact",
            pt_lat=float(self.spn_lat.value()),
            pt_lon=float(self.spn_lon.value()),
            zonal_csv=self.chk_zonal.isChecked(),
            auto_load=self.chk_autoload.isChecked(),
            day1_only=self.chk_day1_only.isChecked(),
            include_arco=self.chk_arco.isChecked(),
            out_dir=self.file_out_dir.filePath().strip(),
            auto_rc=auto_rc,
            cdsapirc_found=found,
            endpoint=ep,
            api_key=key,
            use_cdsapi_fallback=self.chk_cdsapi_fb.isChecked(),
            aoi_features_wkt=features_wkt,
        )

    def _revalidate(self):
        if self._updating_ui:
            return
        cfg = self._build_config(serialize_aoi=False)
        val = validate_before_run(cfg, lang=self.lang)
        self._last_validation = val

        # Update API status badge
        creds_ok = (cfg.auto_rc and cfg.cdsapirc_found) or (bool(cfg.endpoint) and bool(cfg.api_key))
        if creds_ok:
            self.btn_api_badge.setText(f"● {tr(self.lang, 'api_ready')}")
            self.btn_api_badge.setStyleSheet("color: #2E7D32; font-weight: 600;")
        else:
            self.btn_api_badge.setText(f"○ {tr(self.lang, 'api_missing')}")
            self.btn_api_badge.setStyleSheet("color: #C62828; font-weight: 600;")

        # Tab error counts
        base_titles = [tr(self.lang, "tab_data"), tr(self.lang, "tab_spatial"), tr(self.lang, "tab_settings")]
        err_keys = ["data", "spatial", "settings"]
        for i, (bt, ek) in enumerate(zip(base_titles, err_keys)):
            cnt = val.tab_errors.get(ek, 0)
            self.tabs.setTabText(i, f"{bt} ({cnt}!)" if cnt > 0 else bt)

        # Indonesia TZ hint banner
        show_tz = (
            cfg.temporal_mode == "daily"
            and cfg.time_zone.upper() == "UTC+00:00"
            and cfg.bbox is not None
            and is_bbox_in_indonesia(cfg.bbox)
        )
        self.tz_hint_box.setVisible(show_tz)
        if show_tz and cfg.bbox is not None:
            mid_lon = (cfg.bbox[1] + cfg.bbox[3]) / 2.0
            sug_tz = auto_timezone_from_lon(mid_lon)
            self.btn_fix_tz.setText(tr(self.lang, "btn_set_auto_tz", tz=sug_tz))

        # Planned output files preview (single source of truth)
        preview_lines = [p.rel_path for p in val.planned_outputs[:25]]
        if len(val.planned_outputs) > 25:
            preview_lines.append(f"... (+{len(val.planned_outputs) - 25} more)")
        self.txt_planned.setPlainText("\n".join(preview_lines))

        self.preflight.set_validation(val, self.lang, current_tab=self.tabs.currentIndex())
        self.lbl_summary.setText(val.summary_text)
        self._update_run_button_label()
        self._refresh_preview()

    def _refresh_preview(self, zoom: bool = False):
        if not self.preview_panel.isVisible():
            return
        mode = self.cmb_aoi_source.currentData() or "manual"
        layer = self.cmb_layer.currentLayer() if mode == "layer" else None
        src_names = {
            "layer": f"Vector layer ({layer.name()})" if layer is not None else "Vector layer (none)",
            "canvas": "Current map canvas",
            "manual": "Manual bbox",
        }
        self.preview_panel.update_preview(
            lang=self.lang,
            datasets=self._selected_datasets(),
            bbox=self._current_bbox(),
            clip_mode="collar" if self.rad_clip_collar.isChecked() else "exact",
            pt_lat=float(self.spn_lat.value()),
            pt_lon=float(self.spn_lon.value()),
            source_label=src_names.get(mode, mode),
            aoi_layer=layer,
            selected_only=bool(self.chk_selected_only.isChecked()),
            zoom=zoom,
        )

    def _update_run_button_label(self):
        if self._active_task is not None:
            self.btn_run.setText(tr(self.lang, "btn_cancel"))
            self.btn_run.setEnabled(True)
        else:
            self.btn_run.setText(tr(self.lang, "btn_run"))
            valid = bool(self._last_validation and self._last_validation.is_valid)
            self.btn_run.setEnabled(valid)
            tip = (
                self._last_validation.errors[0]
                if (self._last_validation and self._last_validation.errors)
                else ""
            )
            self.btn_run.setToolTip(tip)

    def _log(self, level: str, text: str):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        tag = {"ok": "OK", "warn": "WARN", "err": "ERR"}.get(level, "INFO")
        self.txt_log.appendPlainText(f"[{ts}] [{tag}] {text}")

    # ------------------------------------------------------------------
    # Modal Actions: Import, Help, Reset, Test Connection
    # ------------------------------------------------------------------
    def _open_import_modal(self):
        state = {
            "datasets": sorted(self._selected_datasets()),
            "temporal_mode": self.cmb_mode.currentData(),
            "variables": sorted(self._selected_vars),
            "start_date": self.dt_start.date().toString("yyyy-MM-dd"),
            "end_date": self.dt_end.date().toString("yyyy-MM-dd"),
            "hours": self._selected_hours(),
            "pressure_levels": self._selected_pressure_levels(),
            "product_type": self.cmb_product_type.currentData(),
            "daily_stat": self.cmb_daily_stat.currentData(),
            "daily_freq": self.cmb_frequency.currentData(),
            "time_zone": self.cmb_tz.currentData(),
            "data_format": self.cmb_data_format.currentData(),
            "download_format": self.cmb_download_format.currentData(),
            "bbox": self._current_bbox(),
            "pt_lat": self.spn_lat.value(),
            "pt_lon": self.spn_lon.value(),
        }
        dlg = ImportCdsModal(state, lang=self.lang, parent=self)
        if exec_dialog(dlg) != qenum(QDialog, "DialogCode", "Accepted") or dlg.result_parsed is None:
            return

        m = dlg.result_parsed.mapped
        self._updating_ui = True
        try:
            if "dataset_key" in m and m["dataset_key"] in self.ds_checks:
                for k, cb in self.ds_checks.items():
                    cb.setChecked(k == m["dataset_key"])
            if "temporal_mode" in m:
                idx = self.cmb_mode.findData(m["temporal_mode"])
                if idx >= 0:
                    self.cmb_mode.setCurrentIndex(idx)
                    fmt = "yyyy-MM" if m["temporal_mode"] == "monthly" else "yyyy-MM-dd"
                    self.dt_start.setDisplayFormat(fmt)
                    self.dt_end.setDisplayFormat(fmt)
            if "start_date" in m and "end_date" in m:
                sd = datetime.date.fromisoformat(m["start_date"])
                ed = datetime.date.fromisoformat(m["end_date"])
                self.dt_start.setDate(date_to_qdate(QDate, sd))
                self.dt_end.setDate(date_to_qdate(QDate, ed))
            if "hours" in m:
                hr_set = set(m["hours"])
                for idx, cb in enumerate(self.hour_checks):
                    cb.setChecked(idx in hr_set)
            if "pressure_levels" in m:
                pl_set = set(m["pressure_levels"])
                for lvl, cb in self.pressure_checks.items():
                    cb.setChecked(lvl in pl_set)
            if "variables" in m:
                self._selected_vars = set(m["variables"])
            if "product_type" in m:
                self._reload_advanced_combos()
                idx = self.cmb_product_type.findData(m["product_type"])
                if idx >= 0:
                    self.cmb_product_type.setCurrentIndex(idx)
            if "daily_stat" in m:
                idx = self.cmb_daily_stat.findData(m["daily_stat"])
                if idx >= 0:
                    self.cmb_daily_stat.setCurrentIndex(idx)
            if "daily_freq" in m:
                idx = self.cmb_frequency.findData(m["daily_freq"])
                if idx >= 0:
                    self.cmb_frequency.setCurrentIndex(idx)
            if "time_zone" in m:
                idx = self.cmb_tz.findData(m["time_zone"])
                if idx >= 0:
                    self.cmb_tz.setCurrentIndex(idx)
            if "data_format" in m:
                idx = self.cmb_data_format.findData(m["data_format"])
                if idx >= 0:
                    self.cmb_data_format.setCurrentIndex(idx)
            if "download_format" in m:
                idx = self.cmb_download_format.findData(m["download_format"])
                if idx >= 0:
                    self.cmb_download_format.setCurrentIndex(idx)
            if "area" in m and dlg.use_cds_area():
                self.cmb_aoi_source.setCurrentIndex(self.cmb_aoi_source.findData("manual"))
                self._set_bbox(m["area"])
            if "pt_lat" in m and "pt_lon" in m:
                self.spn_lat.setValue(float(m["pt_lat"]))
                self.spn_lon.setValue(float(m["pt_lon"]))
        finally:
            self._updating_ui = False

        self._populate_variable_list()
        self._sync_ui_constraints()
        self._refresh_citations_box()
        self._revalidate()
        self.msg_bar.pushSuccess("ERA5 Studio", f"Imported CDS request ({dlg.result_parsed.dataset_id or 'custom'}).")
        self._log("ok", f"AST imported CDS request: {dlg.result_parsed.dataset_id or 'dict'}")

    def _open_help(self):
        dlg = HelpDialog(lang=self.lang, parent=self)
        exec_dialog(dlg)

    def _on_reset_defaults(self):
        yes_btn = qenum(QMessageBox, "StandardButton", "Yes")
        no_btn = qenum(QMessageBox, "StandardButton", "No")
        reply = QMessageBox.question(
            self,
            tr(self.lang, "reset_confirm_title"),
            tr(self.lang, "reset_confirm_body"),
            yes_btn | no_btn,
            no_btn,
        )
        if reply != yes_btn:
            return

        d = default_state_dict()
        self._updating_ui = True
        try:
            for k, cb in self.ds_checks.items():
                cb.setChecked(k in d["datasets"])
            self.cmb_mode.setCurrentIndex(self.cmb_mode.findData(d["temporal_mode"]))
            self.dt_start.setDisplayFormat("yyyy-MM-dd")
            self.dt_end.setDisplayFormat("yyyy-MM-dd")
            end_d = datetime.date.today() - datetime.timedelta(days=7)
            start_d = end_d - datetime.timedelta(days=2)
            self.dt_start.setDate(date_to_qdate(QDate, start_d))
            self.dt_end.setDate(date_to_qdate(QDate, end_d))
            for cb in self.hour_checks:
                cb.setChecked(True)
            for lvl, cb in self.pressure_checks.items():
                cb.setChecked(lvl in d["pressure_levels"])
            self._selected_vars = set(d["variables"])
            self.txt_var_search.clear()
            self.rad_replace.setChecked(True)
            self.chk_k2c.setChecked(d["conv_k2c"])
            self.chk_m2mm.setChecked(d["conv_m2mm"])
            self.chk_wind.setChecked(d["conv_wind"])
            self.cmb_tz.setCurrentIndex(TIME_ZONES.index("UTC+00:00"))
            self.cmb_data_format.setCurrentIndex(0)
            self.cmb_download_format.setCurrentIndex(0)
            self.cmb_aoi_source.setCurrentIndex(self.cmb_aoi_source.findData("manual"))
            self.chk_selected_only.setChecked(False)
            self.rad_clip_exact.setChecked(True)
            self._set_bbox(d["bbox"])
            self.spn_lat.setValue(d["pt_lat"])
            self.spn_lon.setValue(d["pt_lon"])
            self.chk_zonal.setChecked(d["zonal_csv"])
            self.chk_autoload.setChecked(d["auto_load"])
            self.chk_day1_only.setChecked(d["day1_only"])
            self.chk_arco.setChecked(d["include_arco"])
            self.txt_log.clear()
            self._reload_advanced_combos()
        finally:
            self._updating_ui = False

        self._populate_variable_list()
        self._sync_ui_constraints()
        self._refresh_citations_box()
        self._revalidate()

    def _on_test_connection(self):
        if self._conn_task is not None:
            return
        cfg = self._build_config(serialize_aoi=False)
        if not cfg.endpoint:
            self.lbl_conn_result.setText("<span style='color:#C62828;'>Endpoint URL is empty.</span>")
            return
        self.settings.setValue(SETTINGS_PREFIX + "endpoint", self.txt_endpoint.text().strip())
        self.btn_test_conn.setEnabled(False)
        self.lbl_conn_result.setText("Testing connection via QgsTask…")

        task = TestConnectionTask(cfg.endpoint, cfg.api_key)
        task.testFinished.connect(self._on_test_conn_finished)
        self._conn_task = task
        QgsApplication.taskManager().addTask(task)

    def _on_test_conn_finished(self, ok: bool, msg: str):
        self._conn_task = None
        self.btn_test_conn.setEnabled(True)
        color = "#2E7D32" if ok else "#C62828"
        prefix = "OK" if ok else "Failed"
        self.lbl_conn_result.setText(f"<span style='color:{color}; font-weight:600;'>{prefix}:</span> {msg}")
        self._log("ok" if ok else "err", f"CDS connection test: {msg}")

    # ------------------------------------------------------------------
    # Background QgsTask Batch Execution
    # ------------------------------------------------------------------
    def _on_run_or_cancel(self):
        if self._active_task is not None:
            self.cancel_active_task()
            return

        cfg = self._build_config(serialize_aoi=True)
        val = validate_before_run(cfg, lang=self.lang)
        self._last_validation = val
        if not val.is_valid:
            self.preflight.set_validation(val, self.lang, current_tab=self.tabs.currentIndex())
            self.msg_bar.pushWarning("ERA5 Studio", val.errors[0])
            return

        self.grp_log.setCollapsed(False)
        self._last_out_dir = cfg.out_dir
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self._log("info", tr(self.lang, "run_started", n=len(val.planned_outputs)))

        task = Era5BatchTask(cfg)
        task.logMessage.connect(self._log)
        task.progressChanged.connect(lambda pct: self.progress_bar.setValue(int(max(0, min(100, pct)))))
        task.taskCompleted.connect(self._on_batch_finished)
        self._active_task = task
        self._update_run_button_label()
        QgsApplication.taskManager().addTask(task)

    def cancel_active_task(self):
        if self._active_task is not None:
            self._log("warn", "Cancellation requested…")
            self._active_task.cancel()

    def _on_batch_finished(self, ok: bool, cancelled: bool, err_msg: str, raster_records: list, csv_paths: list):
        self._active_task = None
        self.progress_bar.setVisible(False)
        self.progress_bar.setValue(0)
        self._update_run_button_label()

        if cancelled:
            msg = tr(self.lang, "run_cancelled")
            self._log("warn", msg)
            self.msg_bar.pushInfo("ERA5 Studio", msg)
            return

        if not ok:
            msg = tr(self.lang, "run_failed", err=err_msg or "Unknown error")
            self._log("err", msg)
            self.msg_bar.pushCritical("ERA5 Studio", msg)
            return

        # Load outputs into QGIS on the main thread
        if self.chk_autoload.isChecked():
            try:
                loaded_n = load_outputs_to_qgis(
                    raster_records=raster_records,
                    csv_paths=csv_paths,
                    day1_only=self.chk_day1_only.isChecked(),
                )
                self._log("ok", f"Loaded {loaded_n} layer(s) into QGIS group 'ERA5_Studio_Output'.")
            except Exception as exc:
                self._log("warn", f"Output saved, but auto-load encountered an issue: {exc}")

        done_msg = tr(self.lang, "run_done", tif=len(raster_records), csv=len(csv_paths))
        self._log("ok", done_msg)

        # Success banner with clickable 'Open Output Folder' button
        widget = self.msg_bar.createMessage("ERA5 Studio", done_msg)
        btn_open = QPushButton(tr(self.lang, "btn_open_folder"))
        out_path = self._last_out_dir
        btn_open.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(out_path)))
        widget.layout().addWidget(btn_open)
        self.msg_bar.pushWidget(widget, qenum(Qgis, "MessageLevel", "Success"), 12)

    def closeEvent(self, event):
        if self._active_task is not None:
            self.cancel_active_task()
        if hasattr(self, "preview_panel") and self.preview_panel is not None:
            self.preview_panel.cleanup()
        super().closeEvent(event)
