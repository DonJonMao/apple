"""Compact, versioned reading of the facts and signed choices in a frozen report."""
from __future__ import annotations

from collections import defaultdict
from urllib.parse import urlencode

from healthzip.analytics.body_deviations import POLICIES
from healthzip.science.contracts import instant

from .muscle_judgment_reading import _text, priority_entries, step_reading, unavailable_message
from .report_body import unchanged_sleep_duration_reading
from .report_reading import number

VERSION = "coach-summary-4"
_DIRECTIONS = {"improving": "进步", "stable": "大致持平", "declining": "退步", "indeterminate": "暂难判断"}


def _unique_sessions(points):
    sessions = defaultdict(list)
    for point in points:
        sessions[point.get("session_id")].append(point)
    return [values[0] for session, values in sessions.items() if session is not None and len(values) == 1]


def _observations(multi, entry=None):
    only_attributed = entry is not None
    entry = entry or {}
    originals = entry.get("personal_refs") or {}
    original_ids = {row.get("id") for row in (entry.get("input_record_refs") or {}).values()} - {None}
    allowed = {point.get("series_id") for point in originals.values() if point.get("record_kind") != "body"}
    examined = entry.get("examined_actions") or ()
    original_ids.update(point["id"] for row in examined for point in row.get("originals", ()))
    allowed.discard(None)
    period = (multi.get("periods") or [{}])[-1]
    lower = instant(period["start"]) if period.get("start") else None
    stop = period.get("observed_end") or period.get("end")
    upper = instant(stop) if stop else None

    def in_period(point):
        if not (point.get("occurred_at") and lower and upper):
            return point.get("period") == "current"
        return lower <= instant(point["occurred_at"]) < upper

    by_action = {}
    for series in multi.get("strength", ()):
        exercise_id = series.get("exercise_id")
        points = sorted(_unique_sessions(
            point for point in series.get("points", ()) if in_period(point)
            and point.get("value") is not None
            and (not only_attributed or point.get("record_id") in original_ids
                 or (not original_ids and series["series_id"] in allowed))
        ), key=lambda point: (point["date"], point.get("occurred_at") or ""))
        if not points:
            continue
        candidate = {
            "exercise": series["exercise"], "exercise_id": exercise_id, "series_id": series["series_id"],
            "unit": series.get("unit") or "", "position": series.get("position"),
            "predeclared_reference": any(point.get("reference_set") for point in points),
            "load": series.get("load"), "load_basis": series.get("load_basis"),
            "load_unit": points[-1].get("recorded_unit") or points[-1].get("unit"),
            "values": [point["value"] for point in points],
            "originals": [(point.get("record_id"), point.get("revision")) for point in points],
            "record": {key: points[-1].get(key) for key in ("date", "session_id", "record_id", "revision")},
        }
        selected = by_action.get(exercise_id or series["exercise"])
        if selected is None or len(candidate["values"]) > len(selected["values"]):
            by_action[exercise_id or series["exercise"]] = candidate
    return sorted(by_action.values(), key=lambda row: (not row["predeclared_reference"], -len(row["values"]),
                                                       row["exercise"]))


def _observation_text(row):
    unit = row["unit"]
    load = row["load"]
    label = row["exercise"]
    if load is not None and row.get("load_unit") in {"kg", "lb"}:
        basis = "每只 " if row["load_basis"] == "per_dumbbell_kg" else ""
        label += f"（{basis}{number(load)} {row['load_unit']}）"
    values = row["values"]
    if len(values) > 1 and len(set(values)) == 1:
        return f"{label} {len(values)} 场均为 {number(values[0])} {unit}"
    shown = "→".join(number(value) for value in values)
    if len(values) > 5:
        shown = f"{number(values[0])}→{number(values[-1])}（{len(values)} 场首末值）"
    return f"{label} {shown} {unit}".rstrip()


def _target_reading(entry, observations):
    target = entry.get("target_label") or "训练部位"
    coverage = (entry.get("coverage") or {}).get("in_period") or {}
    no_current = coverage.get("sessions") == 0
    originals = entry.get("personal_refs") or {}
    support = [originals[ref] for row in entry.get("support", ())
               for ref in row.get("records", ()) if ref in originals and originals[ref].get("exercise")]
    scope = entry.get("judgment_scope")
    assessment = entry.get("target_assessment") or {}
    settled = entry.get("status") == "completed" and not no_current
    body_direction = (assessment.get("direction") or entry.get("direction")) if scope == "target_tasks" else None
    direction = _DIRECTIONS["indeterminate"]
    scope_line = ""
    if no_current or assessment.get("status") == "no_record":
        direction = "本期缺记录"
        scope_line = "本期缺少该目标的实际工作组。"
    elif assessment.get("status") == "exposure_only":
        scope_line = "本期仅有间接参与的训练记录。"
    elif not settled:
        scope_line = unavailable_message(entry) + "。"
    elif scope == "single_action" and support and entry.get("direction") != "indeterminate":
        scope_line = f"目前只对{support[0]['exercise']}得出{_DIRECTIONS[entry['direction']]}结论。"
    elif scope == "task_class" and entry.get("direction") != "indeterminate":
        family = entry.get("scope_label") or assessment.get("scope_label")
        if family:
            scope_line = f"{family}{_DIRECTIONS[entry['direction']]}。"
    elif body_direction:
        direction = _DIRECTIONS[body_direction]
        scope_line = "范围为本期记录覆盖的目标任务。"
    if assessment.get("reason") and settled:
        scope_line += assessment["reason"]
    if support:
        supported_ids = {point.get("exercise_id") for point in support}
        observations.sort(key=lambda row: row["exercise_id"] not in supported_ids)
    shown = observations[:3]
    facts = "；".join(_observation_text(row) for row in shown)
    if facts:
        facts += "。"
    if direction == _DIRECTIONS["indeterminate"]:
        headline = f"{target}整体暂难判断是进步、持平还是退步"
    elif direction == "本期缺记录":
        headline = f"{target}本期缺记录"
    else:
        headline = f"{target}整体表现{direction}"
    return {"target_id": entry["target_id"], "target": target, "direction": direction, "headline": headline,
            "scope": scope_line,
            "facts": facts, "tracks": [row["series_id"] for row in observations], "omitted_actions": len(observations) - len(shown),
            "signed": settled, "exportable": False, "independent_scope": "本次未签发可导出的研判。"}


def _signed_action(entry, observations):
    step = entry.get("next_step")
    if entry["status"] != "completed" or not step or (entry.get("coverage") or {}).get("in_period", {}).get("sessions") == 0:
        return None
    exercise = step.get("exercise") or {}
    reading = step_reading(step)
    signed_original = (entry.get("personal_refs") or {}).get(step.get("baseline_record_ref"), {})
    chosen = next((row for row in observations if row["series_id"] == signed_original.get("series_id")), {})
    if not chosen:
        chosen = next((row for row in observations if row["exercise_id"] == exercise.get("exercise_id")), {})
    original = ({key: signed_original.get(key) for key in ("date", "session_id", "revision")}
                | {"record_id": signed_original["id"]}) if signed_original.get("id") else chosen.get("record")
    condition = reading["condition"]
    record = reading["record"]
    if step.get("kind") == "repeat_original_conditions":
        if ("器械" in condition and "组位" in condition
                and (signed_original.get("load_unit") or chosen.get("load_unit")) in {"kg", "lb"}):
            condition = "按当日计划和安全条件，沿用可比记录的器械、负荷和组位复测"
        if "休息" not in record and any(point.get("rest_seconds") is None for point in
                                        (entry.get("personal_refs") or {}).values()
                                        if point.get("exercise_id") == exercise.get("exercise_id")):
            record += "、组前休息"
    alternative = reading.get("alternative")
    if alternative and alternative.startswith("备选为"):
        alternative = alternative.partition("。")[0] + "。"
    return {"role": "signed", "target_id": entry["target_id"], "exercise": reading["exercise"],
            "exercise_id": exercise.get("exercise_id"), "kind": step.get("kind"), "condition": condition, "record": record,
            "would_support": reading["would_support"], "would_weaken": reading["would_weaken"],
            "baseline_record_ref": step.get("baseline_record_ref"), "original": original,
            "series_id": signed_original.get("series_id") or chosen.get("series_id"), "alternative": alternative}


def _sleep_original(row):
    refs = row.get("record_refs") or ()
    if len(refs) != 1 or not refs[0] or row.get("revision") is None:
        return None
    return str(refs[0]).removeprefix("strength_set:"), row["revision"]


def _sleep_group_fact(groups, relationship):
    pairs = {(str(row["record_ref"]).removeprefix("strength_set:"), row["revision"], row["exposure_id"])
             for row in relationship.get("pairs", ()) if row.get("record_ref") and row.get("exposure_id")}
    if pairs:
        for group in groups:
            if group.get("series_id") != relationship.get("series_id"):
                continue
            originals = {(*ref, row.get("sleep_episode_id")) for row in group.get("rows", ())
                         if (ref := _sleep_original(row))}
            if pairs <= originals:
                return group.get("fact_id")
    return None


def _sleep_counterexample(multi, observations, preferred_series=None):
    """Project equality only from complete, already-known and uniquely paired nights."""
    by_series = {row["series_id"]: row for row in observations}
    preferred = {row["series_id"]: i for i, row in enumerate(observations)}
    groups = (multi.get("sleep_strength_current") or {}).get("value") or {}
    for group in sorted(groups.get("groups", ()), key=lambda row: (
            preferred_series is not None and row.get("series_id") != preferred_series,
            preferred.get(row.get("series_id"), len(preferred)), -row.get("paired_session_count", 0))):
        track = by_series.get(group.get("series_id"))
        if not track or len(track["values"]) < 2 or track["values"][0] <= track["values"][-1]:
            continue
        rows = _unique_sessions(
            row for row in group.get("rows", ())
            if row.get("known_before_training") is True
            and row.get("sleep_confirmation_known_before_training") is not False
            and row.get("sleep_episode_complete") is True and row.get("sleep_classification") == "main"
            and row.get("sleep_end") and row.get("training_started_at")
            and instant(row["sleep_end"]) < instant(row["training_started_at"])
        )
        nights = {row.get("sleep_date") for row in rows}
        minutes = {row.get("sleep_minutes") for row in rows}
        protocols = {tuple(row.get("sleep_protocol") or ()) for row in rows}
        if (len(rows) != len(track["values"]) or len(nights) != len(rows) or None in nights
                or len(minutes) != 1 or None in minutes or len(protocols) != 1):
            continue
        original_values = {(str(ref).removeprefix("strength_set:"), revision): value
                           for (ref, revision), value in zip(track["originals"], track["values"], strict=True)
                           if ref and revision is not None}
        matched_values = {_sleep_original(row): row.get("reps") for row in rows}
        if original_values != matched_values or len(original_values) != len(rows) or track["unit"] != "次":
            continue
        line = unchanged_sleep_duration_reading(len(rows), len(nights), next(iter(minutes)), track["exercise"],
                                               track["values"][0], track["values"][-1])
        return {"metric": "sleep", "statement": line, "series_id": track["series_id"],
                "sleep_fact_id": group.get("fact_id"), "night_count": len(nights)}
    return None


def body_signal_readings(deviations, *, collapse_by_metric=True):
    signals = deviations.get("signals", ())
    by_id = {row["fact_id"]: row for row in signals}
    readings, shown = [], set()
    for signal in sorted(signals, key=lambda row: (row["kind"] == "simultaneous", row["kind"] == "repeated",
                                                   row["date"]), reverse=True):
        simultaneous = signal["kind"] == "simultaneous"
        if simultaneous and signal.get("members"):
            items = [{**by_id[member["signal_fact_id"]], "current": member["current"],
                      "daily_fact_ids": [member["daily_fact_id"]]} for member in signal["members"]]
        else:
            items = [by_id[ref] for ref in signal["signal_fact_ids"]] if simultaneous else [signal]
        metrics = {item["metric"] for item in items}
        if collapse_by_metric and metrics & shown:
            continue
        shown.update(metrics)
        lines = []
        for item in items:
            data = item["current"]
            label = deviations["metrics"][item["metric"]]["label"]
            unit = "分钟" if data["unit"] == "min" else data["unit"]
            start, end = data["reference_interval"]
            difference = data["difference_from_reference_center"]
            direction = "高" if difference > 0 else "低"
            cadence = (f"{item['elapsed_local_days']} 天内有 {item['outlying_days']} 天偏离"
                       if item["kind"] == "repeated" else "单次偏离")
            lines.append(f"{label} {number(data['value'])} {unit}，比个人参照中位数{direction} "
                         f"{number(abs(difference))} {unit}。通常范围 {number(start)}–{number(end)} {unit}"
                         f"（前序 {data['reference_valid_days']} 个有效日），{cadence}。")
        prefix = f"{signal['date']} 多项指标同时偏离。 " if signal["kind"] == "simultaneous" else ""
        steps = signal.get("next_step") or ""
        readings.append({"statement": prefix + " ".join(lines) + steps, "fact_id": signal["fact_id"],
                         "daily_fact_ids": list(dict.fromkeys(ref for item in items for ref in item["daily_fact_ids"]))})
    return readings


def _record_key(record_id, revision):
    return str(record_id).removeprefix("strength_set:"), revision


def _track_values(track):
    return {_record_key(ref, revision): value for (ref, revision), value in
            zip(track["originals"], track["values"], strict=True) if ref and revision is not None}


def _body_pairs(fact, values):
    return {pair["pair_id"]: pair for pair in fact.get("pairs", ())
            if pair["timing"] == "before_training"
            and values.get(_record_key(pair["record_ref"], pair["revision"])) == pair["outcome"]}


def _body_reading(multi, fact):
    reading = {key: fact[key] for key in ("metric", "statement", "series_id", "fact_id", "status", "target_id") if key in fact}
    if fact["metric"] == "sleep_stage":
        sleep = (multi.get("sleep_strength_current") or {}).get("value") or {}
        reading.update(metric="sleep", night_count=fact.get("observation_count", 0),
                       sleep_fact_id=_sleep_group_fact(sleep.get("groups", ()), fact))
    return reading


def _decline_match(fact, pairs, reading):
    matches = [(before, after) for row in fact.get("supporting", ())
               if (before := pairs.get(row["previous"])) and (after := pairs.get(row["current"]))
               and before["outcome"] > after["outcome"]]
    if not matches:
        return None
    before, after = matches[-1]
    if reading["metric"] != "sleep":
        label = POLICIES[fact["metric"]].label
        statement = f"{after['date']} 练前{label}偏离个人通常范围。"
        if limits := fact.get("personal_ranges", {}).get(after["pair_id"]):
            lo, hi = limits["reference_interval"]
            value = limits["daily_value"]
            direction = "高于" if value > hi else "低于"
            unit = "次/分" if after["unit"] == "count/min" else after["unit"]
            statement = (f"{after['date']} 练前{label}汇总值为 {number(value)} {unit}，"
                         f"{direction}个人通常范围（{number(lo)}–{number(hi)} {unit}，"
                         f"前序 {limits['reference_valid_days']} 个有效日）。")
            reading = {**reading, "daily_fact_id": limits["daily_fact_id"]}
        statement += (f"同条件下，{after['exercise']}从 {number(before['outcome'])} 次降到 "
                      f"{number(after['outcome'])} 次。")
        if fact.get("counterexamples"):
            statement += "也有指标偏离但次数保持的场次。"
        reading = {**reading, "statement": statement}
    return {**reading, "status": "cooccurs_with_decline", "pair_ids": [before["pair_id"], after["pair_id"]]}


def _decline_body(multi, tracks, facts, primary):
    declined = {row["series_id"]: _track_values(row) for row in tracks
                if len(row["values"]) > 1 and row["values"][0] > row["values"][-1] and row["unit"] == "次"}
    preferred_series = (primary or {}).get("series_id")
    track_rank = {row["series_id"]: index for index, row in enumerate(tracks)}
    matched, details, assessed, within, outside = {}, {}, set(), {}, set()
    for fact in sorted(facts.values(), key=lambda row: (
            row.get("series_id") != preferred_series, track_rank.get(row.get("series_id"), len(track_rank)),
            -row["session_count"])):
        if fact["status"] == "insufficient" or not fact.get("pairs"):
            continue
        reading = _body_reading(multi, fact)
        metric, series = reading["metric"], reading["series_id"]
        details.setdefault(metric, reading)
        if series not in declined or not (pairs := _body_pairs(fact, declined[series])):
            continue
        if match := _decline_match(fact, pairs, reading):
            matched.setdefault(metric, match)
        if metric != "sleep":
            if len(pairs) >= 2:
                assessed.add(metric)
            ranges = {key: row for key, row in fact.get("personal_ranges", {}).items() if key in pairs}
            if any(row["outside"] for row in ranges.values()):
                outside.add(metric)
            elif {_record_key(pairs[key]["record_ref"], pairs[key]["revision"]) for key in ranges} == declined[series].keys():
                within[metric] = POLICIES[metric].label
    if declined and not details.get("sleep", {}).get("sleep_fact_id"):
        if sleep := _sleep_counterexample(multi, tracks, preferred_series):
            details["sleep"] = sleep
    body = sorted(matched.values(), key=lambda row: row["metric"] == "sleep")[:2]
    for reading in body:
        metric = reading["metric"]
        if reading.get("fact_id") == details.get(metric, {}).get("fact_id"):
            details.pop(metric)
    if declined and not body:
        statement = "现有记录未找到与这次退步相符的身体线索。"
        usual = "、".join(label for metric, label in within.items() if metric not in outside)
        if usual:
            statement += f"可评估的{usual}在个人通常范围内。"
        elif not assessed:
            statement += "同期缺少可比的静息心率和 HRV 记录。"
        body = [{"status": "no_link" if assessed or details else "insufficient", "statement": statement}]
    return body, list(details.values()), bool(declined and not matched)


def build_coach_summary(report):
    from healthzip.ai.muscle_judgment import judgment_exportable

    multi = report["multi_period"]
    calendar = (report.get("calendar_facts") or {}).get("periods") or [{}]
    training = calendar[-1].get("training") or (multi.get("periods") or [{}])[-1].get("training") or {}
    parts, primary, tracks, facts = [], None, {}, {}
    for entry in priority_entries(report.get("muscle_judgments")):
        observations = _observations(multi, entry)
        part = _target_reading(entry, observations)
        part["exportable"] = judgment_exportable(entry)
        parts.append(part)
        if primary is None:
            primary = _signed_action(entry, observations)
        for row in observations:
            tracks.setdefault(row["series_id"], row)
        for row in [*(entry.get("body_relationships") or ()), *(entry.get("body_observations") or ())]:
            facts.setdefault(row["fact_id"], {**row, "target_id": entry["target_id"]})
    body, body_details, self_regulate = _decline_body(multi, list(tracks.values()), facts, primary)
    if primary and primary["kind"] == "repeat_original_conditions":
        primary["title"] = f"下次先复测{primary['exercise']}"
    if primary is None:
        focus = multi.get("focus_fact") or {}
        if focus.get("series_ids"):
            primary = {"role": "fact_followup", "condition": "在下次同条件记录中核对本期观察是否重现。",
                       "series_id": focus["series_ids"][0]}
    if primary and self_regulate:
        primary["body_guidance"] = "身体状态按当天感受自行调整。"
    unattributed = _observations(multi)[:3] if not parts else []
    declaration = report.get("declaration") or {}
    return {"version": VERSION, "sessions": training.get("actual_session_count", training.get("completed_sessions", 0)),
            "period": report["period"], "start": (calendar[-1].get("window") or (multi.get("periods") or [{}])[-1]).get("start"),
            "parts": parts, "body": body, "body_details": body_details,
            "body_signals": body_signal_readings(multi.get("body_deviations") or {})[:2],
            "unattributed_facts": [_observation_text(row) for row in unattributed], "primary_action": primary,
            "declaration_limitation": declaration.get("limitation") if declaration.get("status") else None}


def coach_summary_for_report(repo, report):
    """Use a frozen summary or derive it from immutable members of a legacy report."""
    if "coach_summary" in report:
        return report["coach_summary"]
    if report.get("period") not in {"week", "month"} or not report.get("muscle_judgments"):
        return None
    from .report_objects import read_multi_period, read_muscle_judgment

    fields = {"strength", "body_deviations", "periods", "focus_fact", "sleep_strength_current"}
    summary = build_coach_summary({
        **report, "multi_period": read_multi_period(repo, report, fields=fields),
        "muscle_judgments": [read_muscle_judgment(repo, report, row["target_id"]) for row in report["muscle_judgments"]],
    })
    return {**summary, "derived_from_legacy": True}


def summary_title(summary):
    sessions = summary["sessions"]
    count = (f"已记 {sessions} 场" if summary.get("version") in {"coach-summary-2", "coach-summary-3", VERSION}
             else f"记录 {sessions} 场训练")
    if summary["period"] == "week":
        return f"本周力量周报｜{count}"
    start = summary.get("start")
    month = f"{int(start[5:7])} 月" if start else ""
    return f"{month}力量月报｜{count}"


def target_headline(part):
    return part.get("headline") or f"{part['target']} · {part['direction']}"


def action_lines(action):
    if action["role"] == "fact_followup":
        return "下次核对", [action["condition"], *([action["body_guidance"]] if action.get("body_guidance") else [])]
    verb = {"retain_plan": "继续按计划练习", "review_existing_candidate": "先核对已签发选项",
            "record_missing_condition": "先补记条件"}.get(action.get("kind"), "先核对")
    title = action.get("title") or f"下次{verb}{action['exercise']}"
    condition = action["condition"].rstrip("。") + "。"
    details = f"记录{action['record']}。" if action.get("record") else ""
    outcomes = (f"支持当前观察 · {action['would_support']}。"
                f"削弱当前观察 · {action['would_weaken']}。")
    if preparation := action.get("body_preparation"):
        return f"下次先复测{action['exercise']}", [preparation, condition + details, outcomes]
    if guidance := action.get("body_guidance"):
        return title, [condition + details, guidance, outcomes]
    return title, [condition + details, outcomes]


def body_sections(summary):
    signals, body = summary.get("body_signals", ()), summary["body"]
    if "body_details" in summary:
        linked_days = {row["daily_fact_id"] for row in body if row.get("daily_fact_id")}
        independent = [row for row in signals if set(row["daily_fact_ids"]) - linked_days]
        return [("身体线索", body), ("身体指标偏离", independent)]
    return [("身体线索", [*signals, *body])]


def body_navigation(summary):
    readings = [*summary.get("body_details", ()), *summary["body"]]
    sleep = next((row["sleep_fact_id"] for row in readings if row.get("sleep_fact_id")), None)
    return {"panel": "身体", "coach_sleep": sleep}


def summary_markdown(summary, report_id):
    """Export the same summary with the export scope enforced for signed material."""
    lines = ["# " + summary_title(summary), ""]
    parts = summary["parts"]
    if len(parts) > 1:
        lines += ["| 部位 | 本期状态 | 决定性事实 |", "| --- | --- | --- |"]
    for part in parts:
        allowed = not part["signed"] or part["exportable"]
        direction = part["direction"] if allowed else _DIRECTIONS["indeterminate"]
        scope = part["scope"] if allowed else part["independent_scope"]
        if len(parts) > 1:
            fields = (part["target"], direction, scope + part["facts"])
            lines.append("| " + " | ".join(_text(value).replace("|", "｜") for value in fields) + " |")
        else:
            headline = target_headline(part) if allowed else f"{part['target']} · {direction}"
            lines.extend(["## " + _text(headline), "", _text(scope + part["facts"])])
    if summary.get("derived_from_legacy"):
        lines.extend(["", "根据已冻结报告整理。"])
    if limitation := summary.get("declaration_limitation"):
        lines.extend(["", _text(limitation)])
    if not parts:
        lines.append("本期缺少可明确归属的部位表现记录。")
        lines.extend(f"- {_text(item)}" for item in summary.get("unattributed_facts", ()))
    for heading, readings in body_sections(summary):
        if readings:
            lines += ["", "## " + heading, "", *[_text(row["statement"]) for row in readings]]
    action = summary["primary_action"]
    if action and (action["role"] != "signed" or any(
            part["target_id"] == action["target_id"] and part["exportable"] for part in parts)):
        title, detail = action_lines(action)
        lines += ["", "## " + _text(title), ""]
        if action.get("body_preparation") or action.get("body_guidance"):
            lines.append("\n\n".join(map(_text, detail)))
        else:
            lines += list(map(_text, detail))
        if action.get("alternative"):
            lines += ["", _text(action["alternative"])]
    if report_id:
        base = {"workspace": "review", "report": report_id}
        query = "?" + urlencode(base)
        links = [f"[在 HealthZIP 打开冻结报告]({query})"]
        if "body_details" in summary and (summary["body_details"] or summary["body"] or summary.get("body_signals")):
            links.append("[查看身体记录与配对](?" + urlencode({**base, "body": "1"}) + ")")
        if action and action.get("series_id") and (original := action.get("original")) and original.get("record_id"):
            links.append("[查看首选动作的原组](" + "?" + urlencode({**base, "series": action["series_id"],
                         "series_day": original["date"], "session": original["session_id"],
                         "record": original["record_id"]}) + ")")
        lines += ["", " · ".join(links)]
    return "\n".join(lines) + "\n"
