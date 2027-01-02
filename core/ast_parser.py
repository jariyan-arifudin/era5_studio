# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""Safe AST-only parser for Copernicus CDS API request snippets.

Uses Python's stdlib ``ast.parse`` and ``ast.literal_eval`` exclusively.
Never calls ``eval()``, ``exec()``, ``compile()``, or executes pasted code.

Supports:
1. Modern separated CDS style:
   dataset = "reanalysis-era5-land"
   request = {...}
   client = cdsapi.Client()
   client.retrieve(dataset, request).download()
2. Legacy inline style:
   c.retrieve("reanalysis-era5-single-levels", {...}, "output.nc")
3. Raw Python dictionary literal or JSON object.
"""

from __future__ import annotations

import ast
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .catalogs import CDS_DATASET_LOOKUP


EXAMPLE_LAND_MODERN = '''import cdsapi

dataset = "reanalysis-era5-land"
request = {
    "variable": ["total_precipitation"],
    "year": "2025",
    "month": "01",
    "day": ["14", "15", "16", "17"],
    "time": [
        "00:00", "01:00", "02:00", "03:00", "04:00", "05:00",
        "06:00", "07:00", "08:00", "09:00", "10:00", "11:00",
        "12:00", "13:00", "14:00", "15:00", "16:00", "17:00",
        "18:00", "19:00", "20:00", "21:00", "22:00", "23:00",
    ],
    "data_format": "netcdf",
    "download_format": "unarchived",
    "area": [-0.6, 101.0, -2.9, 104.7],
}

client = cdsapi.Client()
client.retrieve(dataset, request).download()
'''

EXAMPLE_SINGLE_INLINE = '''import cdsapi

c = cdsapi.Client()
c.retrieve(
    "reanalysis-era5-single-levels",
    {
        "product_type": ["reanalysis"],
        "variable": ["2m_temperature", "10m_u_component_of_wind", "10m_v_component_of_wind"],
        "year": ["2026"],
        "month": ["08"],
        "day": ["01", "02", "03", "04", "05"],
        "time": ["00:00", "06:00", "12:00", "18:00"],
        "area": [-7.50, 109.95, -8.30, 110.90],
        "data_format": "netcdf",
    },
    "download.nc",
)
'''


@dataclass
class ParseResult:
    status: str  # "ok" | "partial" | "error"
    dataset_id: str = ""
    dataset_key: str = ""
    temporal_mode: str = ""
    request: Dict[str, Any] = field(default_factory=dict)
    mapped: Dict[str, Any] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)


def _safe_eval_node(node: ast.AST, env: Dict[str, Any]) -> Tuple[bool, Any]:
    """Safely resolve literal expressions or previously bound literal variable names."""
    if isinstance(node, ast.Name):
        if node.id in env:
            return True, env[node.id]
        return False, None
    try:
        return True, ast.literal_eval(node)
    except Exception:
        return False, None


def _as_str_list(val: Any) -> List[str]:
    if val is None:
        return []
    if isinstance(val, (list, tuple, set)):
        return [str(x).strip() for x in val if str(x).strip()]
    s = str(val).strip()
    return [s] if s else []


def _parse_dates_from_request(req: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    years = sorted(set(int(y) for y in _as_str_list(req.get("year")) if y.isdigit()))
    months = sorted(set(int(m) for m in _as_str_list(req.get("month")) if m.isdigit() and 1 <= int(m) <= 12))
    days = sorted(set(int(d) for d in _as_str_list(req.get("day")) if d.isdigit() and 1 <= int(d) <= 31))

    if not years:
        return None, None
    y0, y1 = years[0], years[-1]
    m0 = months[0] if months else 1
    m1 = months[-1] if months else 12
    d0 = days[0] if days else 1
    d1 = days[-1] if days else 28
    # Clamp end day safely per month
    import calendar
    max_d0 = calendar.monthrange(y0, m0)[1]
    max_d1 = calendar.monthrange(y1, m1)[1]
    d0 = min(d0, max_d0)
    d1 = min(d1, max_d1)
    start = f"{y0:04d}-{m0:02d}-{d0:02d}"
    end = f"{y1:04d}-{m1:02d}-{d1:02d}"
    return start, end


def parse_cds_snippet(raw_text: str) -> ParseResult:
    """Parse a pasted CDS API snippet strictly using AST or JSON literal parsing."""
    text = (raw_text or "").strip()
    if not text:
        return ParseResult(status="error", errors=["Snippet is empty. Paste a CDS API request first."])

    dataset_id = ""
    request_dict: Optional[Dict[str, Any]] = None
    warnings: List[str] = []

    # Fast path: JSON object pasted directly
    if text.startswith("{") and text.endswith("}"):
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                request_dict = obj
                warnings.append("Parsed as raw JSON request dictionary (no dataset name found).")
        except Exception:
            request_dict = None

    if request_dict is None:
        try:
            tree = ast.parse(text, mode="exec")
        except SyntaxError as exc:
            line = exc.lineno or "?"
            msg = exc.msg or "syntax error"
            return ParseResult(
                status="error",
                errors=[f"Invalid Python syntax on line {line}: {msg}"],
            )

        literal_env: Dict[str, Any] = {}
        retrieve_calls: List[ast.Call] = []

        # Collect literal assignments in order (e.g., dataset = "...", request = {...})
        for stmt in tree.body:
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                name = stmt.targets[0].id
                ok, val = _safe_eval_node(stmt.value, literal_env)
                if ok:
                    literal_env[name] = val
            elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.value is not None:
                ok, val = _safe_eval_node(stmt.value, literal_env)
                if ok:
                    literal_env[stmt.target.id] = val

        # Locate retrieve(...) call anywhere in the AST
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Attribute) and func.attr == "retrieve":
                    retrieve_calls.append(node)
                elif isinstance(func, ast.Name) and func.id == "retrieve":
                    retrieve_calls.append(node)

        if retrieve_calls:
            call = retrieve_calls[0]
            if len(call.args) >= 1:
                ok_ds, val_ds = _safe_eval_node(call.args[0], literal_env)
                if ok_ds and isinstance(val_ds, str):
                    dataset_id = val_ds.strip()
            if len(call.args) >= 2:
                ok_req, val_req = _safe_eval_node(call.args[1], literal_env)
                if ok_req and isinstance(val_req, dict):
                    request_dict = val_req
            # Keyword fallback (name=..., request=...)
            for kw in call.keywords:
                if kw.arg in ("name", "dataset") and not dataset_id:
                    ok_k, val_k = _safe_eval_node(kw.value, literal_env)
                    if ok_k and isinstance(val_k, str):
                        dataset_id = val_k.strip()
                elif kw.arg == "request" and request_dict is None:
                    ok_k, val_k = _safe_eval_node(kw.value, literal_env)
                    if ok_k and isinstance(val_k, dict):
                        request_dict = val_k

        # Fallback if user pasted dataset=/request= lines without retrieve()
        if not dataset_id:
            for candidate in ("dataset", "collection", "name"):
                if isinstance(literal_env.get(candidate), str):
                    dataset_id = literal_env[candidate].strip()
                    break

        if request_dict is None:
            for candidate in ("request", "params", "payload"):
                if isinstance(literal_env.get(candidate), dict):
                    request_dict = literal_env[candidate]
                    break

        # Final fallback: snippet is a bare Python dict literal
        if request_dict is None:
            try:
                maybe_dict = ast.literal_eval(text)
                if isinstance(maybe_dict, dict):
                    request_dict = maybe_dict
                    warnings.append("Parsed as raw Python dictionary (no dataset name found).")
            except (SyntaxError, ValueError, TypeError) as exc:
                warnings.append(f"Ignored non-dict snippet: {exc}")

    if request_dict is None:
        return ParseResult(
            status="error",
            errors=[
                "Could not locate a valid literal request dictionary (check braces or variable assignment)."
            ],
        )

    # Map CDS dataset name -> ERA5 Studio dataset key & temporal mode
    ds_key, mode_hint = "", ""
    if dataset_id:
        if dataset_id in CDS_DATASET_LOOKUP:
            ds_key, mode_hint = CDS_DATASET_LOOKUP[dataset_id]
        else:
            # Heuristic mapping for related ERA5 ids
            low = dataset_id.lower()
            if "timeseries" in low:
                ds_key, mode_hint = "timeseries", "hourly"
            elif "era5-land" in low:
                ds_key = "land"
                mode_hint = "monthly" if "monthly" in low else ("daily" if "daily" in low else "hourly")
            elif "pressure" in low:
                ds_key = "pressure"
                mode_hint = "monthly" if "monthly" in low else ("daily" if "daily" in low else "hourly")
            elif "single" in low:
                ds_key = "single"
                mode_hint = "monthly" if "monthly" in low else ("daily" if "daily" in low else "hourly")
            else:
                warnings.append(f"Dataset '{dataset_id}' is not in the built-in catalog; review selection manually.")
    else:
        warnings.append("No dataset name detected in snippet; current dataset selection will be kept.")

    # Normalize mapped fields
    mapped: Dict[str, Any] = {}
    if ds_key:
        mapped["dataset_key"] = ds_key
    if mode_hint:
        mapped["temporal_mode"] = mode_hint

    # Variables
    vars_list = _as_str_list(request_dict.get("variable"))
    if vars_list:
        mapped["variables"] = vars_list
    else:
        warnings.append("No 'variable' key found in request.")

    # Dates
    start_s, end_s = _parse_dates_from_request(request_dict)
    if start_s and end_s:
        mapped["start_date"] = start_s
        mapped["end_date"] = end_s

    # Time (hours)
    times = _as_str_list(request_dict.get("time"))
    if times:
        hours: List[int] = []
        for t in times:
            part = t.split(":")[0]
            if part.isdigit():
                h = int(part)
                if 0 <= h <= 23:
                    hours.append(h)
        if hours:
            mapped["hours"] = sorted(set(hours))

    # Product type
    pt = _as_str_list(request_dict.get("product_type"))
    if pt:
        mapped["product_type"] = pt[0]

    # Daily stats params
    ds_stat = _as_str_list(request_dict.get("daily_statistic"))
    if ds_stat:
        mapped["daily_stat"] = ds_stat[0]
        mapped["temporal_mode"] = "daily"
    freq = _as_str_list(request_dict.get("frequency"))
    if freq:
        mapped["daily_freq"] = freq[0]
    tz = _as_str_list(request_dict.get("time_zone"))
    if tz:
        raw_tz = tz[0].upper()
        mapped["time_zone"] = raw_tz if raw_tz.startswith("UTC") else "UTC+00:00"

    # Pressure levels
    pl = _as_str_list(request_dict.get("pressure_level"))
    if pl:
        mapped["pressure_levels"] = pl
        if not ds_key:
            mapped["dataset_key"] = "pressure"

    # Format (support both legacy 'format' and new 'data_format')
    fmt = _as_str_list(request_dict.get("data_format") or request_dict.get("format"))
    if fmt:
        f0 = fmt[0].lower()
        if f0 in ("netcdf", "grib"):
            mapped["data_format"] = f0
    dl_fmt = _as_str_list(request_dict.get("download_format"))
    if dl_fmt:
        df0 = dl_fmt[0].lower()
        if df0 in ("unarchived", "zip"):
            mapped["download_format"] = df0

    # Area [N, W, S, E]
    area = request_dict.get("area")
    if isinstance(area, (list, tuple)) and len(area) == 4:
        try:
            mapped["area"] = tuple(float(v) for v in area)
        except Exception:
            warnings.append("Could not parse numeric 'area' values [N, W, S, E].")

    # Point time-series coordinates if present
    if "location" in request_dict and isinstance(request_dict["location"], dict):
        loc = request_dict["location"]
        if "latitude" in loc and "longitude" in loc:
            try:
                mapped["pt_lat"] = float(loc["latitude"])
                mapped["pt_lon"] = float(loc["longitude"])
            except Exception:
                warnings.append("Could not parse 'location' latitude/longitude.")

    status = "partial" if warnings else "ok"
    return ParseResult(
        status=status,
        dataset_id=dataset_id,
        dataset_key=ds_key,
        temporal_mode=mapped.get("temporal_mode", ""),
        request=request_dict,
        mapped=mapped,
        warnings=warnings,
    )
