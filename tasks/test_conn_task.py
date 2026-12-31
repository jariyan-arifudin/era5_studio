# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""Non-blocking QgsTask to verify Copernicus CDS API connectivity and token."""

from __future__ import annotations

from qgis.PyQt.QtCore import pyqtSignal
from qgis.core import QgsTask

from ..core.qt_compat import qenum
from ..io.cds_client import CdsRestClient


class TestConnectionTask(QgsTask):
    testFinished = pyqtSignal(bool, str)

    def __init__(self, endpoint: str, api_key: str):
        can_cancel = qenum(QgsTask, "Flag", "CanCancel")
        super().__init__("ERA5 Studio: Test CDS Connection", can_cancel)
        self.endpoint = endpoint
        self.api_key = api_key
        self._ok = False
        self._message = ""

    def run(self) -> bool:
        try:
            client = CdsRestClient(self.endpoint, self.api_key, timeout=20)
            self._ok, self._message = client.test_connection()
            return True
        except Exception as exc:
            self._ok = False
            self._message = str(exc)
            return True

    def finished(self, result: bool):
        self.testFinished.emit(self._ok, self._message)
