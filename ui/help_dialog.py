# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""Bilingual Help & Quick Start dialog for ERA5 Studio."""

from __future__ import annotations

from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
)

from ..core.catalogs import CDS_PORTAL_URL, GITHUB_HOME, PLUGIN_VERSION


class HelpDialog(QDialog):
    """Simple palette-safe help viewer (no external assets)."""

    def __init__(self, lang: str = "en", parent=None):
        super().__init__(parent)
        self.setWindowTitle("ERA5 Studio — Help" if lang != "id" else "ERA5 Studio — Bantuan")
        self.resize(560, 480)

        lay = QVBoxLayout(self)
        browser = QTextBrowser(self)
        browser.setOpenExternalLinks(True)
        browser.setHtml(self._html_id() if lang == "id" else self._html_en())
        lay.addWidget(browser, 1)

        btns = QHBoxLayout()
        btn_cds = QPushButton("Copernicus CDS →")
        btn_cds.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(CDS_PORTAL_URL)))
        btn_gh = QPushButton("GitHub →")
        btn_gh.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(GITHUB_HOME)))
        btn_close = QPushButton("Close" if lang != "id" else "Tutup")
        btn_close.clicked.connect(self.accept)
        btns.addWidget(btn_cds)
        btns.addWidget(btn_gh)
        btns.addStretch(1)
        btns.addWidget(btn_close)
        lay.addLayout(btns)

    def _html_en(self) -> str:
        html = """
        <h3>ERA5 Studio v__VERSION__ (Unofficial QGIS Plugin)</h3>
        <p>Independent open-source plugin — <b>not</b> affiliated with or endorsed by ECMWF or Copernicus C3S.</p>
        <h4>Quick Start</h4>
        <ol>
          <li><b>Tab 3 (Settings):</b> Ensure <code>~/.cdsapirc</code> is detected or enter your CDS endpoint URL and API key, then click <i>Test CDS Connection</i>. Remember to accept each dataset's licence on the CDS portal.</li>
          <li><b>Tab 1 (Data &amp; Variables):</b> Select one or more datasets (<i>ERA5-Land</i> for 0.1° land-only, <i>ERA5 Single Levels</i> for 0.25° global land+ocean, <i>Pressure Levels</i> for hPa, or <i>Time-series</i> for point CSV), choose temporal mode &amp; period, and pick variables or presets. Optionally click <i>Import from CDS API Request…</i> to paste a snippet directly from CDS.</li>
          <li><b>Tab 2 (Area &amp; Output):</b> Choose a polygon AOI layer, current canvas, or manual bbox <code>[N, W, S, E]</code>. Select <i>Clip strictly to AOI</i> or <i>Expand +1 pixel</i> (tie-point collar for interpolation). Zonal statistics always stay strictly on the original AOI polygon.</li>
          <li>Check the <b>Pre-flight Validator</b> above the log, then click <b>Run Batch</b>.</li>
        </ol>
        <h4>Output File Layout (Native EPSG:4326, No Resampling)</h4>
        <ul>
          <li><b>Daily:</b> 1 single-band GeoTIFF per variable per day.</li>
          <li><b>Hourly:</b> 1 multi-band GeoTIFF per variable per day (24 bands when all UTC hours are selected).</li>
          <li><b>Monthly:</b> 1 single-band GeoTIFF per variable per month.</li>
          <li><b>Attribution:</b> <code>CITATIONS_AND_LICENSE.txt</code> is always written to the output root folder.</li>
        </ul>
        """
        return html.replace("__VERSION__", str(PLUGIN_VERSION))

    def _html_id(self) -> str:
        return f"""
        <h3>ERA5 Studio v{PLUGIN_VERSION} (Plugin QGIS Tidak Resmi)</h3>
        <p>Plugin independen sumber terbuka — <b>tidak</b> berafiliasi atau didukung oleh ECMWF maupun Copernicus C3S.</p>
        <h4>Panduan Cepat</h4>
        <ol>
          <li><b>Tab 3 (Pengaturan):</b> Pastikan file <code>~/.cdsapirc</code> terdeteksi atau masukkan Endpoint URL dan API Key CDS secara manual, lalu klik <i>Tes Koneksi CDS</i>. Pastikan Anda sudah menyetujui lisensi dataset di portal CDS.</li>
          <li><b>Tab 1 (Data &amp; Variabel):</b> Centang satu atau beberapa dataset (<i>ERA5-Land</i> 0,1° darat saja, <i>Single Levels</i> 0,25° darat+laut, <i>Pressure Levels</i> untuk level hPa, atau <i>Time-series</i> titik CSV), atur mode waktu &amp; periode, lalu pilih variabel atau preset. Anda juga bisa menempel snippet dari CDS lewat tombol <i>Import dari Request API CDS…</i>.</li>
          <li><b>Tab 2 (Area &amp; Output):</b> Pilih layer poligon AOI, extent kanvas, atau bbox manual <code>[N, W, S, E]</code>. Pilih <i>Potong pas AOI</i> atau <i>Tambah margin +1 piksel</i> (titik ikat interpolasi). Statistik zonal CSV selalu dihitung ketat pada poligon AOI asli.</li>
          <li>Periksa status <b>Pre-flight Validator</b> di atas log, lalu klik <b>Jalankan Batch</b>.</li>
        </ol>
        <h4>Struktur File Output (Grid Asli EPSG:4326, Tanpa Resampling)</h4>
        <ul>
          <li><b>Harian:</b> 1 GeoTIFF 1-band per variabel per hari.</li>
          <li><b>Per jam:</b> 1 GeoTIFF multi-band per variabel per hari (24 band jika semua jam UTC dipilih).</li>
          <li><b>Bulanan:</b> 1 GeoTIFF 1-band per variabel per bulan.</li>
          <li><b>Atribusi:</b> <code>CITATIONS_AND_LICENSE.txt</code> otomatis disimpan di folder output utama.</li>
        </ul>
        """
