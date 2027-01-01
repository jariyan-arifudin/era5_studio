# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""Real-time Pre-flight Validator widget with contextual Quick Fix actions."""

from __future__ import annotations

from typing import List

from qgis.PyQt.QtCore import pyqtSignal
from qgis.PyQt.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..core.i18n import tr
from ..core.planner import PreflightItem, ValidationResult


class PreflightValidatorWidget(QFrame):
    """Compact real-time validation strip placed above the Execution Log."""

    quickFixRequested = pyqtSignal(str)  # "settings" | "focus_api_key" | "tab1" | "tab2" | "add_single"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("preflightBox")
        self.setFrameShape(QFrame.Shape.StyledPanel if hasattr(QFrame, "Shape") else QFrame.StyledPanel)
        self._lang = "en"
        self._expanded = False
        self._last_result: ValidationResult | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 5, 8, 5)
        root.setSpacing(4)

        hdr = QHBoxLayout()
        hdr.setSpacing(6)
        self.lbl_summary = QLabel()
        self.lbl_summary.setWordWrap(False)
        hdr.addWidget(self.lbl_summary, 1)

        self.actions_container = QWidget(self)
        self.actions_lay = QHBoxLayout(self.actions_container)
        self.actions_lay.setContentsMargins(0, 0, 0, 0)
        self.actions_lay.setSpacing(4)
        hdr.addWidget(self.actions_container)

        self.btn_toggle = QPushButton()
        self.btn_toggle.clicked.connect(self._toggle_details)
        hdr.addWidget(self.btn_toggle)
        root.addLayout(hdr)

        self.lbl_details = QLabel()
        self.lbl_details.setWordWrap(True)
        self.lbl_details.setVisible(False)
        root.addWidget(self.lbl_details)

    def _clear_action_buttons(self):
        while self.actions_lay.count():
            item = self.actions_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _toggle_details(self):
        self._expanded = not self._expanded
        self.lbl_details.setVisible(self._expanded)
        self.btn_toggle.setText(tr(self._lang, "btn_hide" if self._expanded else "btn_details"))

    def set_validation(self, val: ValidationResult, lang: str = "en", current_tab: int = 0):
        self._lang = lang
        self._last_result = val
        self.btn_toggle.setText(tr(lang, "btn_hide" if self._expanded else "btn_details"))

        # Summary header using palette-safe semantic colors readable in Light & Dark modes
        n_err = len(val.errors)
        n_warn = len(val.warnings)
        if n_err == 0 and n_warn == 0:
            self.lbl_summary.setText(f"<span style='color:#2E7D32; font-weight:600;'>{tr(lang, 'preflight_ok')}</span>")
        elif n_err == 0:
            self.lbl_summary.setText(
                f"<span style='color:#B26A00; font-weight:600;'>{tr(lang, 'preflight_warn', n=n_warn)}</span>"
            )
        else:
            self.lbl_summary.setText(
                f"<span style='color:#C62828; font-weight:600;'>{tr(lang, 'preflight_err', n=n_err)}</span>"
            )

        # Quick Fix buttons (up to 2 highest-priority fixes)
        self._clear_action_buttons()
        seen_fixes: List[str] = []
        for it in val.items:
            if it.level == "err" and it.fix_action and it.fix_action not in seen_fixes:
                seen_fixes.append(it.fix_action)
        if not seen_fixes:
            for it in val.items:
                if it.level == "warn" and it.fix_action and it.fix_action not in seen_fixes:
                    seen_fixes.append(it.fix_action)

        # Contextual Quick Fix: never show "Go to Settings" while already on Tab 3
        label_map = {
            "settings": tr(lang, "btn_fix_settings"),
            "focus_api_key": tr(lang, "btn_fix_apikey"),
            "tab1": tr(lang, "btn_fix_tab1"),
            "tab2": tr(lang, "btn_fix_tab2"),
            "add_single": tr(lang, "btn_add_single"),
        }
        contextual_fixes = []
        for fix_code in seen_fixes:
            if fix_code == "settings" and current_tab == 2:
                fix_code = "focus_api_key"
            elif fix_code == "tab1" and current_tab == 0:
                continue
            elif fix_code == "tab2" and current_tab == 1:
                continue
            contextual_fixes.append((fix_code, label_map.get(fix_code, fix_code)))

        for fix_code, btn_label in contextual_fixes[:1]:
            btn = QPushButton(btn_label)
            btn.clicked.connect(lambda _checked=False, code=fix_code: self.quickFixRequested.emit(code))
            self.actions_lay.addWidget(btn)

        # Build detailed checklist HTML
        lines: List[str] = []
        for it in val.items:
            if it.level == "ok":
                lines.append(f"<span style='color:#2E7D32;'>[✓]</span> <b>{it.label}:</b> {it.detail}")
            elif it.level == "warn":
                lines.append(f"<span style='color:#B26A00;'>[!]</span> <b>{it.label}:</b> {it.detail}")
            else:
                lines.append(f"<span style='color:#C62828;'>[✕]</span> <b>{it.label}:</b> {it.detail}")

        self.lbl_details.setText("<br>".join(lines))
        self.lbl_details.setVisible(self._expanded)
