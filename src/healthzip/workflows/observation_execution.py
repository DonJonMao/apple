"""Read execution differences from the two originals and the intervening path."""

from zoneinfo import ZoneInfo

from healthzip.science.contracts import instant

from .report_reading import outcome_unit_label


def recorded_delta(before, after):
    """Arithmetic on identified actuals only. Never authorizes a trend or a retest."""
    from .observation_followup import _IDENTITY, _adjacent, _same_fields

    for point in (before, after):
        if (
            not point or not point.get("id") or not point.get("revision")
            or not point.get("comparison_eligible") or not point.get("session_exercise_id")
            or not point.get("exercise_id") or not point.get("set_position")
            or point.get("unit") != "repetitions" or point.get("value") is None
            or not point.get("occurred_at") or not point.get("condition")
        ):
            return None
    if (
        before["id"] == after["id"]
        or before.get("session_id") == after.get("session_id")
        or instant(before["occurred_at"]) >= instant(after["occurred_at"])
        or not _adjacent(before, after)
        or not _same_fields(before, after, _IDENTITY)
        or (before.get("exercise_position") is not None and after.get("exercise_position") is not None
            and before["exercise_position"] != after["exercise_position"])
    ):
        return None
    return after["value"] - before["value"]


def record_delta(before, after):
    delta = recorded_delta(before, after)
    if delta is None:
        return ""
    if not delta:
        return "记录值持平"
    return f"记录值{'增加' if delta > 0 else '减少'} {abs(delta):g} 次"


def _day(day):
    return f"{int(day[5:7])} 月 {int(day[-2:])} 日"


def _stamp(p, points, zone):
    day = _day(p["date"])
    if any(other["date"][:4] != p["date"][:4] for other in points):
        day = f"{p['date'][:4]} 年 " + day
    if sum(other["date"] == p["date"] for other in points) > 1:
        day += instant(p["occurred_at"]).astimezone(zone).strftime(" %H:%M")
    return day


def backfill_note(action, *, monthly):
    prior = action["prior_observation"]
    zone = ZoneInfo(prior.get("timezone") or "UTC")
    issued = prior.get("issued_at")
    additions = action.get("historical_additions") or ()
    if additions and (not issued or any(not p.get("available_at") or instant(p["available_at"]) <= instant(issued)
                                        for p in additions)):
        return "未确认训练晚于建议签发，仅作历史"
    if issued and len(additions) == 1 and additions[0].get("phase") == "in_period":
        point = additions[0]
        when = instant(issued).astimezone(zone)
        if instant(point["occurred_at"]) < when:
            added = (
                _day(instant(point["available_at"]).astimezone(zone).date().isoformat())
                if point.get("available_at")
                else ""
            )
            period = "本月" if monthly else "本周"
            return (
                f"{_day(point['date'])}这场计入{period}，{added}补录。"
                f"训练早于 {_day(when.date().isoformat())}的建议，不能用来验证这条建议"
            )
    return "只有旧训练补录，仅作历史"


def _change(change, unit):
    if change == 0:
        return "持平"
    return ("多" if change > 0 else "少") + f" {abs(change):g} {unit}"


def _values(points):
    return "→".join(f"{p['value']:g}" for p in points)


def comparison_note(action):
    """Use the last two actuals for direction. Keep the older baseline explicit."""
    pair = action["followup"]
    anchor = pair["from_ref"]
    points = [anchor, *pair["history"]]
    old, now = points[-2:]
    delta = now["value"] - old["value"]
    zone = ZoneInfo(action["prior_observation"].get("timezone") or "UTC")
    unit = outcome_unit_label(anchor["unit"])
    recent = pair["recent"]
    order_changed = {"exercise_position", "prior_completed_work_sets"}.intersection(
        action.get("followup_condition_changes", ())
    )
    if pair.get("missing_start") and len(recent) < 2:
        return (
            f"{_stamp(anchor, points, zone)}记录 {anchor['value']:g} {unit}，"
            f"{_stamp(now, points, zone)}记录 {now['value']:g} {unit}，前序训练量待核"
        )
    if order_changed and len(recent) < 2:
        return f"{_stamp(now, points, zone)}记录 {now['value']:g} {unit}，不同位置分开看"
    if len(recent) >= 3:
        tail = recent[-3:]
        label = f"最近 3 场（{_stamp(tail[0], points, zone)}至 {_stamp(now, points, zone)}）"
        label += _values(tail) + f" {unit}"
    else:
        label = f"{_stamp(old, points, zone)}到 {_stamp(now, points, zone)}，{_values([old, now])} {unit}"
    label += "，末次" + _change(delta, unit)
    if old is not anchor and not order_changed:
        label += f"。对照 {_stamp(anchor, points, zone)}的 {anchor['value']:g} {unit}，" + _change(
            now["value"] - anchor["value"], unit
        )
    return label


def _rest(p):
    if p.get("rest_seconds") is None:
        return "未填"
    method = p.get("rest_recorded_method")
    name = {
        "manual": "手记",
        "timer": "计时器",
        "stopwatch": "秒表",
        "手记": "手记",
        "计时器": "计时器",
        "秒表": "秒表",
    }.get(method, "其他记录方式" if method else "方式未注明")
    return f"{name} {p['rest_seconds']:g} 秒"


def rest_note(points, recent, pretraining, *, dated=False):
    old, now = points[-2:]
    a, b = old.get("rest_seconds"), now.get("rest_seconds")
    if a is None and b is None:
        protocol = (now.get("condition") or {}).get("protocol") or {}
        value = str(protocol.get("rest_protocol") or "")
        label = f"约定 {value[:-1]} 秒，" if value.endswith("s") and value[:-1].isdigit() else ""
        return label + "最近两次实际休息均未填，不能确定相同"
    if a == b and old.get("rest_recorded_method") == now.get("rest_recorded_method"):
        count = f"最近 {len(recent)} 场" if len(recent) >= 3 else "最近两次"
        return f"{count}实际休息均为{_rest(now)}"
    # Name repeated entries before an omission without treating the older
    # unknown as a value, or converting a clock interval into manual rest.
    preceding = 1
    for p in reversed(points[:-2]):
        if (p.get("rest_seconds"), p.get("rest_recorded_method")) != (
            a,
            old.get("rest_recorded_method"),
        ):
            break
        preceding += 1
    before, after = ("再前一次", "上次") if pretraining else ("上次", "本次")
    if dated:
        before, after = (_day(p["date"]) for p in (old, now))
    label = f"此前 {preceding} 场实际休息均为" if preceding > 1 else before + "实际休息"
    return f"{label}{_rest(old)}，{after}{_rest(now)}"


def _effort(p):
    if p.get("rir_interval") or p.get("rir_qualifier") not in (None, "exact"):
        return "范围值"
    return f"{p['rir']:g}" if p.get("rir") is not None else "未填"


def start_note(points, *, pretraining=False, dated=False):
    missing = [p for p in points if p.get("prior_completed_work_sets") is None]
    if len(missing) == len(points):
        subject = "两次都" if len(points) == 2 else "各次都"
    elif dated:
        subject = "、".join(_day(p["date"]) for p in missing)
    elif len(points) == 2:
        if pretraining:
            subject = "上次" if missing[-1] is points[-1] else "再前一次"
        else:
            subject = "本次" if missing[-1] is points[-1] else "上次"
    else:
        subject = "、".join(_day(p["date"]) for p in missing[-2:])
    return subject + "缺组开始时刻，组前已完成的训练量待核实"


def execution_note(action, *, detail=False, pretraining=False, dated=False):
    """Do not choose between reported effort and rest when both changed."""
    pair = action["followup"]
    anchor = pair["from_ref"]
    points = [anchor, *pair["history"]]
    recent = pair["recent"]
    changes = set(action.get("followup_condition_changes", ()))
    parts = []
    if "exercise_position" in changes:
        parts.append(
            "动作顺序待确认"
            if any(p.get("exercise_position") is None for p in points)
            else "动作顺序有变"
        )
    if "prior_completed_work_sets" in changes:
        parts.append(
            start_note(points, pretraining=pretraining, dated=dated)
            if pair.get("missing_start")
            else "此前完成的工作组数有变"
        )
    if (
        changes & {"rest_seconds", "rest_recorded_method"}
        or points[-1].get("rest_seconds") is not None
    ):
        if pair.get("missing_start"):
            protocol = (points[-1].get("condition") or {}).get("protocol") or {}
            value = str(protocol.get("rest_protocol") or "")
            if value.endswith("s") and value[:-1].isdigit():
                parts.append(f"约定休息 {value[:-1]} 秒")
        parts.append(rest_note(points, recent, pretraining, dated=dated))
        if len(points) > 2 and changes & {"rest_seconds", "rest_recorded_method"}:
            parts.append(f"{_day(anchor['date'])}原组休息{_rest(anchor)}")
        if "rest_recorded_method" in changes and all(
            p.get("rest_seconds") is not None for p in points
        ):
            parts.append(
                "休息记录方式不同"
                if all(p.get("rest_recorded_method") for p in points)
                else "休息记录方式待确认"
            )
        if (
            "rest_seconds" in changes
            and not pair.get("missing_start")
            and any(p.get("rest_seconds") is None for p in points)
        ):
            parts.append("与原组比较，休息待确认" if len(recent) >= 2 else "休息待确认")
    elif (
        changes
        or points[-2]["value"] != points[-1]["value"]
        or anchor["value"] != points[-1]["value"]
    ):
        parts.append(rest_note(points, recent, pretraining, dated=dated))
    if changes & {"rir", "rir_interval", "rir_qualifier"}:
        values = [_effort(p) for p in points]
        if len(values) > 2 and len(set(values[1:])) == 1:
            parts.append(f"原组自报余力 {values[0]}，之后 {len(values) - 1} 场均为 {values[-1]}")
        else:
            label = (
                "→".join(values)
                if len(values) <= 4
                else f"原组 {values[0]}，最近两次 {'→'.join(values[-2:])}"
            )
            parts.append(
                "自报余力 " + label + (" 次" if values[-1] not in {"未填", "范围值"} else "")
            )
    if changes:
        parts.append("不直接更新原条件走势" if detail else "不更新原判断")
    return "，".join(parts)


def next_check(action, *, pretraining=False):
    """Use the latest recorded execution to identify the next useful check."""
    pair = action["followup"]
    changes = set(action["followup_condition_changes"])
    old, now = [pair["from_ref"], *pair["history"]][-2:]
    if pair.get("missing_start"):
        return "下次留意做到这组前已完成哪些工作组，记不清无需补填"
    if changes & {"exercise_position", "prior_completed_work_sets"}:
        return "核对动作顺序和之前做过的组，只在同一位置对照"
    effort = "和自报余力" if changes & {"rir", "rir_interval", "rir_qualifier"} else ""
    delta = now["value"] - old["value"]
    if len(pair["recent"]) >= 2:
        check = "看能否回升" if delta < 0 else "看能否保持"
        return f"按最近的执行条件{check}，与早先原组分开看"
    if now.get("rest_seconds") is None and old.get("rest_seconds") is not None:
        check = "看回落是否重复" if delta < 0 else "看表现能否重现"
        if pretraining:
            return f"记下实际休息和自报余力，{check}"
        return f"记下实际休息和自报余力，{check}。本次休息记得准可补，记不清就留空"
    if now.get("rest_seconds") is not None:
        previous = "上次" if pretraining else "本次"
        return f"继续用同一方式记录实际休息{effort}，和{previous}对照"
    return "一起记录自报余力和实际休息，看变化是否重复"
