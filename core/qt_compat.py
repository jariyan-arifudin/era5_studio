# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compatibility shims for PyQt5/PyQt6 (QGIS 3.x and QGIS 4.x)."""

from __future__ import annotations

import datetime
from typing import Any


def qenum(cls: Any, scoped_group: str, member: str) -> Any:
    """Resolve Qt5 unscoped or Qt6 scoped enum members safely."""
    group = getattr(cls, scoped_group, None)
    if group is not None and hasattr(group, member):
        return getattr(group, member)
    if hasattr(cls, member):
        return getattr(cls, member)
    raise AttributeError(f"Enum {cls.__name__} has neither {scoped_group}.{member} nor {member}")


def exec_dialog(dialog: Any) -> int:
    """Execute a QDialog compatibly across PyQt5 and PyQt6."""
    fn = getattr(dialog, "exec", None)
    if fn is None:
        fn = getattr(dialog, "exec_")
    return int(fn())


def qdate_to_date(qdate: Any) -> datetime.date:
    """Convert QDate to Python datetime.date without relying on deprecated helpers."""
    return datetime.date(int(qdate.year()), int(qdate.month()), int(qdate.day()))


def date_to_qdate(qdate_cls: Any, dt: datetime.date) -> Any:
    """Convert Python datetime.date to QDate."""
    return qdate_cls(dt.year, dt.month, dt.day)


def qt_version_string() -> str:
    """Return detected Qt runtime version string."""
    try:
        from qgis.PyQt.QtCore import QT_VERSION_STR
        return str(QT_VERSION_STR)
    except Exception:
        return "unknown"
