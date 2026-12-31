# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""QGIS plugin entry point for ERA5 Studio."""


def classFactory(iface):
    """Instantiate the ERA5 Studio plugin class.

    :param iface: QGIS interface instance.
    :type iface: QgsInterface
    """
    from .plugin import Era5StudioPlugin

    return Era5StudioPlugin(iface)
