"""Display-only precision and units; never feed formatted values into analysis."""
from __future__ import annotations

from healthzip.normalize import SLEEP_VALUES, STAND_HOUR_VALUES, TYPE_MAP
from healthzip.science.contracts import canonical_hash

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


def number(value):
    return f"{value:g}" if type(value) in (int, float) else str(value)


def load_basis_text(basis, *, compact=False):
    return {
        "plates_per_side_kg": "单边" if compact else "单边片重", "external_total_kg": "合计外重",
        "assistance_setting": "辅助负荷", "added_load_kg": "附重",
        "per_dumbbell_kg": "每只", "per_hand_kg": "每只", "dumbbells_total_kg": "哑铃合计",
        "single_implement_kg": "单件重量", "machine_setting": "器械刻度",
        "bodyweight_no_external": "徒手／无外加负荷", "band_configuration": "弹力带配置",
    }.get(basis, "负荷口径未知")


def _parallel_values(records, unit):
    """Display values in numerical order, without implying a sequence."""
    values = sorted(p["value"] for p in records if p.get("value") is not None)
    return "、".join(f"{number(value)} {unit}" for value in values)


def rir_bounds(point):
    interval = point.get("rir_interval") or {}
    if interval:
        return interval.get("lower"), interval.get("upper")
    value = point.get("rir")
    if point.get("rir_qualifier") == "at_least":
        return value, None
    return value, value


def rir_present(point):
    return any(value is not None for value in rir_bounds(point))


def rir_label(point):
    low, high = rir_bounds(point)
    if low is not None and low == high:
        return number(low)
    if low is not None and high is None:
        return "≥" + number(low)
    if low is None and high is not None:
        return "≤" + number(high)
    if low is not None and high is not None:
        return number(low) + "–" + number(high)
    return "未填"


def action_key(series):
    key = [series.get("exercise_id"), series.get("condition_key"),
           series.get("load_basis"), series.get("load"), series.get("set_type")]
    if series.get("protocol"):
        # A group may contain several original positions under one protocol.
        key.append({name: value for name, value in series["protocol"].items() if name != "set_position"})
    return canonical_hash(key)


def outcome_unit_label(unit):
    return {"repetitions": "次", "s": "秒", "m": "米"}.get(unit, unit or "")


def within_period_outcome(points, unit):
    """Report direction for actual comparable dates within the current period."""
    observed = [point for point in points if point.get("value") is not None]
    if len({point["date"] for point in observed}) < 2:
        return "本期缺少不同日期的同条件可比观测。"
    directions = {1 if right["value"] > left["value"] else -1
                  for left, right in zip(observed, observed[1:]) if right["value"] != left["value"]}
    direction = {frozenset({1}): "上升", frozenset({-1}): "下降", frozenset({1, -1}): "有升有降"}.get(
        frozenset(directions), "持平")
    first, last = observed[0], observed[-1]
    return (f"本期同条件观察值{direction}。{first['date']} 至 {last['date']}，"
            f"{number(first['value'])} → {number(last['value'])} {outcome_unit_label(unit)}。")
