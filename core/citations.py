# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""Dynamic Copernicus C3S attribution and citation builder."""

from __future__ import annotations

import datetime
from typing import Iterable, List, Set

CURRENT_CREDIT_TEMPLATE = (
    "Contains modified Copernicus Climate Change Service information [{year}]. "
    "Neither the European Commission nor ECMWF is responsible for any use "
    "that may be made of the Copernicus information or data it contains."
)


def modified_data_credit(year: int | None = None) -> str:
    y = year if year is not None else datetime.date.today().year
    return CURRENT_CREDIT_TEMPLATE.format(year=y)


def build_citations_text(
    datasets: Iterable[str],
    temporal_mode: str,
    include_arco: bool = False,
    access_date: str | None = None,
) -> str:
    """Build complete dynamic citations block matching active selection."""
    ds_set: Set[str] = set(datasets)
    today = datetime.date.today()
    accessed = access_date or today.isoformat()
    year = today.year

    lines: List[str] = [
        modified_data_credit(year),
        "",
        "Plugin:",
        (
            f"- ERA5 Studio v1.2.0 (Unofficial QGIS Plugin). Jariyan Arifudin (2027). "
            f"https://github.com/jariyan-arifudin (Accessed {accessed})."
        ),
        (
            f"- Reference workflow noted: Tran, T-N-D., et al. (2026). "
            f"ERA5 Data Downloader. https://era5downloader.org/ (Accessed {accessed})."
        ),
        "",
        "Data Sources (active selection):",
    ]

    added_any = False

    if "land" in ds_set and temporal_mode in ("hourly", "daily"):
        added_any = True
        lines.extend([
            f"- Copernicus Climate Change Service (2019). ERA5-Land hourly data from 1950 to present. CDS. DOI: 10.24381/cds.e2161bac (Accessed {accessed}).",
            f"- Muñoz Sabater, J. (2019). ERA5-Land hourly data from 1950 to present. CDS. DOI: 10.24381/cds.e2161bac (Accessed {accessed}).",
        ])

    if "land" in ds_set and temporal_mode == "monthly":
        added_any = True
        lines.extend([
            f"- Copernicus Climate Change Service (2022). ERA5-Land monthly averaged data from 1950 to present. CDS. DOI: 10.24381/cds.68d2bb30 (Accessed {accessed}).",
            f"- Muñoz Sabater, J. (2019). ERA5-Land monthly averaged data from 1950 to present. CDS. DOI: 10.24381/cds.68d2bb30 (Accessed {accessed}).",
        ])

    if ("single" in ds_set or "timeseries" in ds_set) and temporal_mode == "hourly":
        added_any = True
        lines.extend([
            f"- Copernicus Climate Change Service (2023). ERA5 hourly data on single levels from 1940 to present. CDS. DOI: 10.24381/cds.adbb2d47 (Accessed {accessed}).",
            f"- Hersbach, H., et al. (2023). ERA5 hourly data on single levels from 1940 to present. CDS. DOI: 10.24381/cds.adbb2d47 (Accessed {accessed}).",
        ])

    if ("single" in ds_set or "timeseries" in ds_set) and temporal_mode in ("daily", "monthly"):
        added_any = True
        lines.append(
            f"- Copernicus Climate Change Service, Climate Data Store (2024). ERA5 post-processed daily statistics on single levels from 1940 to present. CDS. DOI: 10.24381/cds.4991cf48 (Accessed {accessed})."
        )

    if "pressure" in ds_set:
        added_any = True
        lines.extend([
            f"- Hersbach, H., et al. (2017). Complete ERA5 from 1940: Fifth generation of ECMWF atmospheric reanalyses of the global climate. CDS. DOI: 10.24381/cds.143582cf (Accessed {accessed}).",
            f"- Copernicus Climate Change Service (2023). Complete ERA5 global atmospheric reanalysis. CDS. DOI: 10.24381/cds.143582cf (Accessed {accessed}).",
        ])

    if not added_any:
        lines.append("- (Select at least one dataset to populate dataset-specific DOIs.)")

    if include_arco:
        lines.extend([
            "",
            "Cloud-Optimized Reference:",
            "- Carver, R. W., & Merose, A. (2023). ARCO-ERA5: An Analysis-Ready Cloud-Optimized Reanalysis Dataset. 22nd Conference on AI for Environmental Science, AMS, 4A.1.",
        ])

    lines.extend([
        "",
        "Key Publications:",
        "- Hersbach, H., et al. (2020). The ERA5 global reanalysis. Quarterly Journal of the Royal Meteorological Society, 146, 1999–2049. DOI: 10.1002/qj.3803",
        "- Muñoz-Sabater, J., et al. (2021). ERA5-Land: a state-of-the-art global reanalysis dataset for land applications. Earth System Science Data, 13, 4349–4383. DOI: 10.5194/essd-13-4349-2021",
        "- Raoult, B., Bergeron, C., López Alós, A., Thépaut, J.-N., & Dee, D. (2017). Climate service develops user-friendly data store. ECMWF Newsletter, 151, 22–27. DOI: 10.21957/p3c285",
    ])
    return "\n".join(lines) + "\n"
