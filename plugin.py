# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""Main QGIS plugin controller for ERA5 Studio."""

from __future__ import annotations

import os
from typing import Optional

from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction

from .ui.main_dialog import Era5StudioDialog


class Era5StudioPlugin:
    """Registers toolbar icon and Plugins menu entry for ERA5 Studio."""

    MENU_NAME = "ERA5 Studio"

    def __init__(self, iface):
        self.iface = iface
        self.plugin_dir = os.path.dirname(os.path.abspath(__file__))
        self.action: Optional[QAction] = None
        self.dialog: Optional[Era5StudioDialog] = None

    def initGui(self):
        icon_path = os.path.join(self.plugin_dir, "icon.png")
        icon = QIcon(icon_path) if os.path.exists(icon_path) else QIcon()

        self.action = QAction(icon, "ERA5 Studio", self.iface.mainWindow())
        self.action.setObjectName("era5StudioOpenAction")
        self.action.setToolTip(
            "ERA5 Studio — Unofficial Copernicus CDS global downloader & clipper"
        )
        self.action.triggered.connect(self.run)

        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu(self.MENU_NAME, self.action)

    def unload(self):
        if self.dialog is not None:
            try:
                self.dialog.cancel_active_task()
                if hasattr(self.dialog, "preview_panel") and self.dialog.preview_panel is not None:
                    self.dialog.preview_panel.cleanup()
                self.dialog.close()
                self.dialog.deleteLater()
            except Exception as exc:  # safe Qt teardown on unload
                _ = exc
            self.dialog = None

        if self.action is not None:
            self.iface.removePluginMenu(self.MENU_NAME, self.action)
            self.iface.removeToolBarIcon(self.action)
            self.action.deleteLater()
            self.action = None

    def run(self):
        if self.dialog is None:
            self.dialog = Era5StudioDialog(
                iface=self.iface,
                parent=self.iface.mainWindow(),
            )
        self.dialog.refresh_layers_and_state()
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()
