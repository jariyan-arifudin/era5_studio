# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""Modal dialog for safely importing Copernicus CDS API request snippets via AST."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from qgis.PyQt.QtGui import QFont
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
)

from ..core.ast_parser import (
    EXAMPLE_LAND_MODERN,
    EXAMPLE_SINGLE_INLINE,
    ParseResult,
    parse_cds_snippet,
)
from ..core.i18n import tr
from ..core.qt_compat import qenum


class ImportCdsModal(QDialog):
    """Parses CDS snippets strictly with ast.parse and previews changes before applying."""

    def __init__(self, current_state: Dict[str, Any], lang: str = "en", parent=None):
        super().__init__(parent)
        self.lang = lang
        self.current_state = current_state
        self.result_parsed: Optional[ParseResult] = None
        self._last_cleared_text = ""

        self.setWindowTitle(tr(lang, "import_title"))
        self.resize(640, 520)
        self._build_ui()

    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setSpacing(6)

        lbl_info = QLabel(tr(self.lang, "import_instr"))
        lbl_info.setWordWrap(True)
        lay.addWidget(lbl_info)

        self.txt_snippet = QTextEdit()
        mono = QFont("Consolas")
        mono.setStyleHint(qenum(QFont, "StyleHint", "Monospace"))
        mono.setPointSize(9)
        self.txt_snippet.setFont(mono)
        self.txt_snippet.setPlaceholderText(EXAMPLE_LAND_MODERN.strip())
        lay.addWidget(self.txt_snippet, 2)

        btn_row = QHBoxLayout()
        self.btn_parse = QPushButton(tr(self.lang, "btn_parse"))
        self.btn_parse.setStyleSheet("font-weight: 600;")
        self.btn_ex_land = QPushButton(tr(self.lang, "btn_ex_land"))
        self.btn_ex_single = QPushButton(tr(self.lang, "btn_ex_single"))
        self.btn_clear = QPushButton(tr(self.lang, "btn_clear"))
        self.btn_undo = QPushButton(tr(self.lang, "btn_undo_clear"))
        self.btn_undo.setEnabled(False)
        btn_row.addWidget(self.btn_parse)
        btn_row.addWidget(self.btn_ex_land)
        btn_row.addWidget(self.btn_ex_single)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_clear)
        btn_row.addWidget(self.btn_undo)
        lay.addLayout(btn_row)

        self.lbl_status = QLabel("")
        self.lbl_status.setWordWrap(True)
        lay.addWidget(self.lbl_status)

        self.tbl_diff = QTableWidget(0, 3)
        self.tbl_diff.setHorizontalHeaderLabels([
            tr(self.lang, "col_key"),
            tr(self.lang, "col_curr"),
            tr(self.lang, "col_new"),
        ])
        hdr = self.tbl_diff.horizontalHeader()
        hdr.setSectionResizeMode(qenum(QHeaderView, "ResizeMode", "Stretch"))
        self.tbl_diff.setEditTriggers(qenum(QAbstractItemView, "EditTrigger", "NoEditTriggers"))
        lay.addWidget(self.tbl_diff, 1)

        self.chk_use_area = QCheckBox(tr(self.lang, "chk_use_cds_area"))
        self.chk_use_area.setChecked(True)
        lay.addWidget(self.chk_use_area)

        foot = QHBoxLayout()
        foot.addStretch(1)
        self.btn_apply = QPushButton(tr(self.lang, "btn_apply_import"))
        self.btn_apply.setEnabled(False)
        self.btn_apply.setStyleSheet("font-weight: 600;")
        self.btn_cancel = QPushButton(tr(self.lang, "btn_cancel"))
        foot.addWidget(self.btn_apply)
        foot.addWidget(self.btn_cancel)
        lay.addLayout(foot)

        self.btn_parse.clicked.connect(self._on_parse)
        self.btn_ex_land.clicked.connect(lambda: self._load_example(EXAMPLE_LAND_MODERN))
        self.btn_ex_single.clicked.connect(lambda: self._load_example(EXAMPLE_SINGLE_INLINE))
        self.btn_clear.clicked.connect(self._on_clear)
        self.btn_undo.clicked.connect(self._on_undo)
        self.btn_apply.clicked.connect(self.accept)
        self.btn_cancel.clicked.connect(self.reject)

    def _load_example(self, text: str):
        self.txt_snippet.setPlainText(text.strip())
        self._on_parse()

    def _on_clear(self):
        cur = self.txt_snippet.toPlainText()
        if cur:
            self._last_cleared_text = cur
            self.btn_undo.setEnabled(True)
        self.txt_snippet.clear()
        self.tbl_diff.setRowCount(0)
        self.result_parsed = None
        self.btn_apply.setEnabled(False)
        self.lbl_status.setText("")

    def _on_undo(self):
        if self._last_cleared_text:
            self.txt_snippet.setPlainText(self._last_cleared_text)
            self._last_cleared_text = ""
            self.btn_undo.setEnabled(False)

    def _fmt(self, val: Any) -> str:
        if isinstance(val, (list, tuple, set)):
            items = [str(x) for x in val]
            if len(items) > 6:
                return f"{', '.join(items[:5])}, … ({len(items)})"
            return ", ".join(items)
        return str(val)

    def _on_parse(self):
        res = parse_cds_snippet(self.txt_snippet.toPlainText())
        self.tbl_diff.setRowCount(0)
        self.result_parsed = None
        self.btn_apply.setEnabled(False)

        if res.status == "error":
            err_txt = "; ".join(res.errors)
            self.lbl_status.setText(f"<span style='color:#C62828; font-weight:600;'>Failed:</span> {err_txt}")
            return

        rows: List[tuple] = []
        if res.dataset_id:
            rows.append(("dataset (CDS)", self._fmt(self.current_state.get("datasets", [])), f"{res.dataset_id} → {res.mapped.get('dataset_key', '?')}"))
        if "temporal_mode" in res.mapped:
            rows.append(("temporal_mode", str(self.current_state.get("temporal_mode", "")), res.mapped["temporal_mode"]))
        if "variables" in res.mapped:
            rows.append(("variable", self._fmt(self.current_state.get("variables", [])), self._fmt(res.mapped["variables"])))
        if "start_date" in res.mapped:
            rows.append(("period", f"{self.current_state.get('start_date')} → {self.current_state.get('end_date')}", f"{res.mapped['start_date']} → {res.mapped['end_date']}"))
        if "hours" in res.mapped:
            rows.append(("time (hours)", f"{len(self.current_state.get('hours', []))} hrs", f"{len(res.mapped['hours'])} hrs"))
        if "pressure_levels" in res.mapped:
            rows.append(("pressure_level", self._fmt(self.current_state.get("pressure_levels", [])), self._fmt(res.mapped["pressure_levels"])))
        if "product_type" in res.mapped:
            rows.append(("product_type", str(self.current_state.get("product_type", "")), res.mapped["product_type"]))
        if "daily_stat" in res.mapped:
            rows.append(("daily_statistic", str(self.current_state.get("daily_stat", "")), res.mapped["daily_stat"]))
        if "daily_freq" in res.mapped:
            rows.append(("frequency", str(self.current_state.get("daily_freq", "")), res.mapped["daily_freq"]))
        if "time_zone" in res.mapped:
            rows.append(("time_zone", str(self.current_state.get("time_zone", "")), res.mapped["time_zone"]))
        if "data_format" in res.mapped:
            rows.append(("data_format", str(self.current_state.get("data_format", "")), res.mapped["data_format"]))
        if "download_format" in res.mapped:
            rows.append(("download_format", str(self.current_state.get("download_format", "")), res.mapped["download_format"]))
        if "area" in res.mapped:
            rows.append(("area [N,W,S,E]", self._fmt(self.current_state.get("bbox", "")), self._fmt(res.mapped["area"])))
        if "pt_lat" in res.mapped:
            rows.append(("location (lat, lon)", f"{self.current_state.get('pt_lat')}, {self.current_state.get('pt_lon')}", f"{res.mapped['pt_lat']}, {res.mapped['pt_lon']}"))

        self.tbl_diff.setRowCount(len(rows))
        for r_idx, (k, old_v, new_v) in enumerate(rows):
            self.tbl_diff.setItem(r_idx, 0, QTableWidgetItem(k))
            self.tbl_diff.setItem(r_idx, 1, QTableWidgetItem(old_v))
            self.tbl_diff.setItem(r_idx, 2, QTableWidgetItem(new_v))

        if res.status == "partial":
            warn_txt = " | ".join(res.warnings)
            self.lbl_status.setText(f"<span style='color:#B26A00; font-weight:600;'>Partial:</span> {warn_txt}")
        else:
            self.lbl_status.setText(f"<span style='color:#2E7D32; font-weight:600;'>Parsed OK:</span> {len(rows)} field(s) mapped safely via AST.")

        self.result_parsed = res
        self.btn_apply.setEnabled(True)

    def use_cds_area(self) -> bool:
        return self.chk_use_area.isChecked()
