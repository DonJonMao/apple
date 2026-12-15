"""Display-only precision and units; never feed formatted values into analysis."""
from __future__ import annotations

from healthzip.normalize import SLEEP_VALUES, STAND_HOUR_VALUES, TYPE_MAP

_CATEGORY_METRICS = {metric for metric, unit in TYPE_MAP.values() if unit == "category"}
_SLEEP_LABELS = {"asleep": "睡着", "core": "核心睡眠", "deep": "深睡", "rem": "快速眼动睡眠",
                 "awake": "清醒", "in_bed": "卧床", "HKCategoryValueSleepAnalysisAsleepUnspecified": "睡着（未细分）"}
_STAND_LABELS = {"stood": "站立达标", "idle": "站立未达标"}


def body_record_unit(row):
    return row.get("unit") or row.get("normalized_unit") or row.get("raw_unit")


def is_body_category(row):
    kind = row.get("canonical_type") or row.get("metric_type")
    unit = body_record_unit(row)
    return (str(row.get("raw_type") or "").startswith("HKCategoryTypeIdentifier") or unit == "category"
            or (unit is None and kind in _CATEGORY_METRICS))


def body_record_value(row, *fields):
    return next((row[field] for field in fields if row.get(field) is not None and row[field] != ""), None)


def body_record_reading(row):
    """Read a frozen original without promoting category codes to measurements."""
    kind = row.get("canonical_type") or row.get("metric_type")
    if is_body_category(row):
        code = body_record_value(row, "category_value", "raw_value", "category", "value", "normalized_value")
        if code is None:
            return "读数未记录", None
        raw = str(code)
        label = None
        if kind == "sleep_stage":
            label = _SLEEP_LABELS.get(SLEEP_VALUES.get(raw, raw))
        elif kind == "stand_hour":
            label = _STAND_LABELS.get(STAND_HOUR_VALUES.get(raw))
        original = body_record_value(row, "raw_value")
        return label or f"{raw}（类别尚未映射）", str(original) if original is not None else raw

    value = body_record_value(row, "value", "normalized_value", "raw_value")
    unit = body_record_unit(row)
    if type(value) in (int, float):
        return format_measurement(value, unit), None
    if value is not None:
        return str(value) + (f" {unit}" if unit else ""), None
    return "读数未记录", None


def local_timestamp(value, timezone_name, *, date_only=False):
    """Display one instant in the analysis zone; the original value stays frozen."""
    from zoneinfo import ZoneInfo

    from healthzip.science.contracts import instant
    if not value:
        return "未记录"
    at = instant(value).astimezone(ZoneInfo(timezone_name))
    return at.strftime("%Y-%m-%d" if date_only else "%Y-%m-%d %H:%M")


def display_unit(unit, kind=None):
    if kind == "steps" and unit == "count":
        return "步"
    if unit == "min" and (kind == "sleep_stage" or str(kind).startswith("STATE-SLEEP")):
        return "小时"
    return {"count/min": "次/分" if kind == "respiratory_rate_bpm" else "bpm",
            "fraction": "%", "degC": "℃", "count": "次", "min": "分钟",
            "count/hr": "次/小时"}.get(unit, unit or "")


def display_value(value, unit, kind=None):
    if value is None:
        return None
    if unit == "fraction":
        return value * 100
    if unit == "min" and (kind == "sleep_stage" or str(kind).startswith("STATE-SLEEP")):
        return value / 60
    return value


def display_precision(unit, kind=None):
    if unit in {"count", "次", "场", "组"}:
        return 0
    if unit in {"m/s", "m"} and kind not in {"six_minute_walk_m"}:
        return 2
    if unit == "degC":
        return 2
    return 1


def format_measurement(value, unit, *, kind=None, signed=False):
    if value is None:
        return "未知"
    value = display_value(value, unit, kind)
    # Avoid showing a minus sign on display-rounded zero. Raw values retain it.
    precision = display_precision(unit, kind)
    if round(value, precision) == 0:
        value = 0.0
    number = format(value, ("+" if signed else "") + f",.{precision}f")
    return f"{number} {display_unit(unit, kind)}".strip()
