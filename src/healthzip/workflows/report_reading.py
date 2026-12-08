"""Reading labels preserve the exact meaning of frozen observations."""
from collections import defaultdict

from healthzip.science.contracts import canonical_hash, instant


def number(value):
    return f"{value:g}" if type(value) in (int, float) else str(value)


def _current_report_explanations(longitudinal, current_sessions, bounds):
    from zoneinfo import ZoneInfo

    def elapsed(pair):
        outcome = pair["outcome"]
        return (str(outcome.get("session_id")) in current_sessions
                and instant(bounds["start"]) <= instant(outcome["observed_at"]) < instant(bounds["observed_end"]))

    def effort(outcome):
        lower, upper = rir_bounds(outcome)
        if lower is None:
            return "RIR 未记录"
        if upper is None:
            return f"RIR 至少 {number(lower)}"
        return f"RIR {number(lower)}" if upper == lower else f"RIR {number(lower)}–{number(upper)}"

    def describe(pair):
        outcome, exposure = pair["outcome"], pair["exposure"]
        day = instant(outcome["observed_at"]).astimezone(ZoneInfo(bounds["timezone"])).date()
        unit = {"reps": "次", "s": "秒", "m": "米"}.get(outcome.get("unit"), outcome.get("unit") or "")
        when = "训练前已可见" if pair.get("available_before_outcome") else "训练前的可见时间未能核实"
        return f"{day} 睡眠 {number(exposure['value'])} 分钟，固定条件实际 {number(outcome['value'])} {unit}，{effort(outcome)}；{when}。"

    if not current_sessions:
        return []
    explanations = {row["candidate_id"]: row for row in longitudinal.get("competing_explanations", [])}
    lines = []
    sleep = explanations.get("sleep_before_strength") or {}
    if sleep.get("relationship_basis") == "time_ordered_pairs":
        support = next((pair for pair in sleep.get("supporting_observations", ()) if elapsed(pair)), None)
        if support:
            lines.append("先后观察中有一条与较短睡眠和较低次数同时出现的线索。" + describe(support))
        by_reason = {}
        for pair in sleep.get("contradictory_observations", ()):
            if elapsed(pair):
                by_reason.setdefault(pair.get("comparison_counterexample"), pair)
        for reason, wording in (("shorter_sleep_without_lower_performance", "反例记录了较短睡眠，同条件次数未减少。"),
                                ("lower_performance_with_same_sleep_duration", "反例记录了同条件次数减少，睡眠时长与上次相同。")):
            if pair := by_reason.get(reason):
                lines.append(wording + describe(pair))
    if not lines:
        lines.append("本期缺少足以解释次数变化的同条件睡眠对照。遗漏的 RIR、组前休息和顺序会影响比较。")
    elif any("未记录" in line or "至少" in line for line in lines):
        lines.append("RIR 缺失或只有范围的记录仍保留；实际努力程度能否比较有待核对。")
    return lines


def build_training_report_summary(calendar, windows, longitudinal, strength):
    """Freeze bounded reading lines and exact representative links at signing."""
    from .report_catalog import PERFORMANCE, TARGET_PERFORMANCE, performance_series_reading

    periods = calendar["periods"]
    current = periods[-1]
    counts = current["training"]
    current_records = set(map(str, counts["work_set_ids"]))
    current_sessions = set(map(str, counts["actual_session_ids"]))
    exposure = current["exposure"]
    denominator = exposure["coverage"]["eligible_completed_work_parent_sets"]
    lines = [f"本期实际力量训练 {counts['actual_session_count']} 场，分布于 {counts['actual_training_day_count']} 个训练日。"]
    if denominator and not exposure["profiles"]:
        lines.append(f"全局有 {denominator} 个合格工作父组，目标肌群的直接组和间接组尚无已审核定量记录。")
    for profile in exposure["profiles"][:4]:
        label, direct, indirect = (profile[key] for key in ("label", "direct_count", "indirect_count"))
        covered = profile["covered_parent_sets"]
        reviewed = profile.get("target_reviewed_parent_sets", covered)
        if direct is None:
            lines.append(f"{label}的直接组和间接组待核实，目标已审核 {reviewed} 组，全局合格工作父组 {denominator} 组。")
            continue
        direct_days = len(profile.get("direct_training_day_ids", ()))
        indirect_days = len(profile.get("indirect_training_day_ids", ()))
        lines.append(f"{label}直接组 {direct}，共 {len(profile['direct_session_ids'])} 场 / {direct_days} 个训练日；"
                     f"间接组 {indirect}，共 {len(profile['indirect_session_ids'])} 场 / {indirect_days} 个训练日。"
                     f"目标定量覆盖 {covered} / {reviewed} 个已审核父组，全局合格工作父组 {denominator} 组。")

    def in_current(action):
        return current_records.intersection(map(str, action["source_record_ids"]))

    actions = sorted((item for item in longitudinal["action_performance_profiles"] if in_current(item)),
                     key=lambda item: (-len(in_current(item)), item["exercise"], item["exercise_id"]))
    distinct = {}
    for action in actions:
        distinct.setdefault(action["exercise_id"], action)
    unique = list(distinct.values())
    included = [action for action in unique if action.get("outcome_series")]
    if unique:
        lines.append(f"本期共记录 {len(unique)} 个独立动作，其中 {len(included)} 个有可核对的参考轨迹。")
    for action in (included + [item for item in unique if not item.get("outcome_series")])[:3]:
        label = PERFORMANCE.get(action["state"], "分条件保留观察值")
        count = len(in_current(action))
        series = (action["outcome_series"] or [{}])[0]
        reading = performance_series_reading(series)
        scope = f"本期 {count} 个工作组，显示范围内 {action['observation_session_count']} 场有适用参考。"
        lines.append(f"{action['exercise']} · {label}。" + scope + ("" if not reading else "，".join(reading) + "。"))

    findings = []
    if unique:
        from healthzip.training.ontology import muscle_target_registry

        names = {row["target_id"]: row["label_zh"] for row in muscle_target_registry()["entities"]}
        ids_by_ref = defaultdict(list)
        for item in strength:
            for point in item["points"]:
                for ref in point.get("record_refs", ()):
                    if str(ref) in current_records:
                        ids_by_ref[str(ref)].append(item["series_id"])
        for target in longitudinal["user_intent_target_profiles"]:
            name = names.get(target.get("target_id"))
            members = [action for action in target["included_exercises"] if in_current(action)]
            if not name or not members:
                continue
            count = len({item["exercise_id"] for item in members})
            pattern = TARGET_PERFORMANCE.get(target["cross_exercise_pattern"], "查看各动作的观察值")
            if len(members) != len(target["included_exercises"]):
                pattern = "查看本期有记录的动作"
            statement = f"用户选定的{name}目标在显示范围内{pattern}，本期涉及 {count} 个可比动作。"
            lines.append(statement)
            identities = dict.fromkeys(sid for item in members[:4] for ref in sorted(in_current(item))
                                       for sid in ids_by_ref[ref][:2])
            if identities:
                findings.append({"statement": statement, "series_ids": list(identities)[:12], "current_window": current["window"]})
            if len(findings) == 3 or len(lines) >= 12:
                break

    monthly = []
    focus = None
    if calendar["period"] == "month":
        for period, bounds in zip(periods[-6:], windows[-6:]):
            c = period["training"]
            complete = "完整月" if bounds["complete"] else "未完月"
            monthly.append(f"{bounds['start'][:7]} · {complete}，可观察 {bounds['observable_days']} 天 · "
                           f"{c['work_set_count']} 个实际工作组 · {c['actual_session_count']} 场 / {c['actual_training_day_count']} 个训练日")
        previous = periods[-2]["fair_training"]
        if windows[-1]["observable_days"] and (counts["work_set_count"] or previous["work_set_count"]):
            current_fair = periods[-1]["fair_training"]
            baseline = periods[-2]["window"]["start"][:7]
            monthly.append(f"按相同已过日历长度比较 {baseline}，本期 {current_fair['work_set_count']} 对 {previous['work_set_count']} 个工作组，"
                           f"{current_fair['actual_session_count']} 对 {previous['actual_session_count']} 场，"
                           f"{current_fair['actual_training_day_count']} 对 {previous['actual_training_day_count']} 个训练日。"
                           "计数只覆盖实际记录。")
        if included:
            focus = f"本周期可从{included[0]['exercise']}的本期场次复核原负荷、结局单位、动作条件和 RIR 覆盖。"
    return {"version": "training-report-summary-1", "training": lines, "monthly": monthly, "focus": focus,
            "explanations": _current_report_explanations(longitudinal, current_sessions, current["window"]),
            "findings": findings}


def day_activity_label(row):
    """Summarize one frozen Workout in the everyday reading units."""
    from healthzip.analytics.workouts import activity_name

    fields = [activity_name(row.get("activity_type") or row.get("workout_type"))]
    duration = row.get("duration_seconds", row.get("duration_s"))
    distance = row.get("distance_m")
    if duration is not None:
        fields.append(f"{number(duration / 60)} 分钟" if duration >= 60 else f"{number(duration)} 秒")
    if distance is not None:
        fields.append(f"{number(distance / 1000)} 公里" if distance >= 1000 else f"{number(distance)} 米")
    return " · ".join(fields)


def pending_workout_label(rows):
    from healthzip.analytics.workouts import activity_name

    kinds = "、".join(dict.fromkeys(activity_name(row.get("activity_type")) for row in rows))
    return f"有疑似重复的{kinds}记录，次数待核对 · 原始条目 {len(rows)} 条"


def rir_bounds(point):
    interval = point.get("rir_interval") or {}
    if interval:
        return interval.get("lower"), interval.get("upper")
    value = point.get("rir")
    if point.get("rir_qualifier") == "at_least":
        return value, None
    return value, value


def history_comparability_label(history, row):
    """Explain the saved set-level decision with only known condition differences."""
    comparison = row.get("daily_comparability") or {}
    comparable = comparison.get("comparable")
    if comparable is True:
        return "可比历史组"
    if comparable is False:
        names = {"equipment_instance_id": "器械", "load_basis": "负荷口径", "reference_protocol": "训练协议",
                 "definition_version": "动作定义", "side": "侧别", "rom_protocol": "动作幅度",
                 "repetition_semantics": "次数口径", "settings": "器械设置", "measurement_mode": "测量方式"}
        differences = [names[item["field"]] for item in comparison.get("differences", ())
                       if item.get("field") in names and item.get("historical") is not None
                       and item.get("planned") is not None]
        reasons = comparison.get("reason_codes") or []
        if differences:
            return "同动作历史，" + "、".join(differences) + "不同"
        if "daily_physical_condition_changed" in reasons:
            return "同动作历史，训练条件不同"
        if "completed_measurable_work_set_required" in reasons:
            return "同动作历史，仅已完成且有可用读数的工作组可比"
        if any(reason.startswith("daily_missing_") or reason.endswith("_unknown") for reason in reasons):
            return "同动作历史，比较条件未完整记录"
        return "同动作历史，未列入可比组"
    comparable_ids = history.get("comparable_set_uuids")
    if isinstance(comparable_ids, (list, tuple)):
        return ("可比历史组" if row.get("set_uuid") in comparable_ids
                else "同动作历史，未列入可比组")
    return "同动作历史，可比性判定未保存"


def session_timing_lines(session, timezone_name):
    """Describe session revision and closing boundary on their own clocks."""
    from healthzip.analytics.display_format import local_timestamp

    states = {"in_progress": "当时进行中", "paused": "当时暂停", "completed": "已完成",
              "aborted": "已中止", "draft": "当时为草稿"}
    status = session.get("session_status")
    lines = [states.get(status, "状态未保存")]
    if status in {"completed", "aborted"}:
        end = session.get("ended_at")
        visible = session.get("available_at")
        if end and visible and instant(end) > instant(visible):
            lines.append("整场实际结束时间无法核实")
        elif end:
            lines.append(f"整场实际结束 {local_timestamp(end, timezone_name)}")
        else:
            lines.append("整场实际结束时间未记录")
    boundary = (session.get("binding") or {}).get("boundary") or {}
    kind = boundary.get("kind")
    if boundary.get("event_id") and boundary.get("set_uuid") and kind in {
        "recorded_work_set_start", "first_recorded_completed_work_set",
    }:
        if boundary.get("started_at"):
            lines.append(f"首组开始 {local_timestamp(boundary['started_at'], timezone_name)}")
        if kind == "first_recorded_completed_work_set" and boundary.get("ended_at"):
            lines.append(f"首组完成 {local_timestamp(boundary['ended_at'], timezone_name)}")
        if boundary.get("recorded_at"):
            lines.append(f"首组入账 {local_timestamp(boundary['recorded_at'], timezone_name)}")
    elif boundary.get("event_id") and kind == "session_ended_without_work_boundary" and boundary.get("recorded_at"):
        lines.append(f"场次关闭入账 {local_timestamp(boundary['recorded_at'], timezone_name)}")
    return lines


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


def sleep_confirmation_label(row, timezone_name):
    """Keep the observation clock distinct from an explicit user's save."""
    from healthzip.analytics.display_format import local_timestamp

    declaration = row.get("sleep_declaration") or {}
    if not declaration:
        return "未保存人工确认；主睡眠身份见原来源"
    timing = ("训练前确认" if row.get("sleep_confirmation_known_before_training") is True else
        "事后确认" if row.get("sleep_confirmation_known_before_training") is False else "确认先后未知")
    return timing + "；保存于 " + local_timestamp(declaration.get("saved_at"), timezone_name)


def sleep_declaration_label(audit, timezone_name):
    """Read the frozen validator receipt, without inferring status from prose."""
    from healthzip.analytics.display_format import local_timestamp

    prefix = str(audit.get("attribution_date") or "该晚") + " 主睡眠选择："
    at = local_timestamp(audit.get("saved_at"), timezone_name)
    if audit.get("status") == "withdrawn":
        return prefix + "已撤回（保存于 " + at + "），本次未沿用该人工声明。"
    if audit.get("accepted") is True:
        return prefix + "已确认并保存于 " + at + "；仅确认所选片段身份，完整性另看来源证据。"
    reasons = {
        "sleep_source_revisions_changed_reconfirmation_required": "来源记录版本已变化",
        "selected_sleep_source_unavailable": "所选来源当前不可用",
        "selected_main_episode_unavailable": "所选主睡眠片段不可用",
        "sleep_declaration_source_mismatch": "声明与所选来源不匹配",
        "sleep_declaration_after_analysis_cutoff": "声明晚于本次回顾截止",
        "sleep_declaration_outside_analysis_window": "所选片段超出本次分析范围",
        "sleep_declaration_endpoint_after_cutoff": "片段结束晚于本次回顾截止",
        "sleep_episode_declaration_required": "未保存可用片段声明",
        "overlapping_sleep_declarations_not_independent_episodes": "声明片段重叠",
    }
    labels = list(dict.fromkeys(reasons[code] for code in audit.get("reason_codes", []) if code in reasons))
    return prefix + "未沿用（原保存于 " + at + "）：" + "；".join(labels or ["当前声明校验未通过"]) + "，需重新确认。"


def action_key(series):
    key = [series.get("exercise_id"), series.get("condition_key"),
           series.get("load_basis"), series.get("load"), series.get("set_type")]
    if series.get("protocol"):
        # A group may contain several original positions under one protocol.
        key.append({name: value for name, value in series["protocol"].items() if name != "set_position"})
    return canonical_hash(key)


def strength_groups(series):
    """Group reading rows only when their frozen physical identities agree.

    Unknown conditions and ambiguous repeated instances retain their own table;
    presentation must not imply a pairing rejected by ordinary_review.
    """
    groups = {}
    for item in series:
        safe = (item.get("condition_known") is True and bool(item.get("condition_key"))
            and (item.get("load") is not None or item.get("load_basis") == "bodyweight_no_external")
            and bool(item.get("load_basis"))
            and bool(item.get("set_type"))
            and all(point.get("comparison_eligible") is True for point in item.get("points", [])))
        key = action_key(item) if safe else (action_key(item), item["series_id"])
        members = groups.setdefault(key, [])
        if any(member.get("position") == item.get("position") for member in members):
            groups[(key, item["series_id"])] = [item]
        else:
            members.append(item)
    return [sorted(items, key=lambda item: (item.get("position") or 0, item["series_id"]))
        for items in groups.values()]


def _strength_context(item):
    trajectory = item.get("trajectory") or {}
    code = trajectory.get("code")
    calendar = item.get("periods", [])
    periods = [period for period in calendar if period.get("value") is not None]
    counts = trajectory.get("transition_counts") or {}
    if not periods:
        return "条件或实际记录不足，方向未知。"
    values = [period["value"] for period in periods]
    if code in {"single_fall", "single_rise"}:
        prefix = next((i for i, value in enumerate(values) if value != values[0]), len(values))
        tail = len(values) - prefix
        if tail == 1:
            current = bool(calendar) and calendar[-1].get("value") is not None
            dates = sorted({str(record.get("date") or record.get("occurred_at") or "")[:10]
                for record in periods[-1].get("records", [])} - {""})
            date = dates[-1] if dates else periods[-1].get("start", "")[:10]
            when = "本期" if current else f"最近有记录的 {date} 对应期"
            text = f"前 {prefix} 期均 {number(values[0])} 次，{when}首次{'少' if code == 'single_fall' else '多'} {number(abs(values[-1]-values[0]))} 次；未见反复{'下降' if code == 'single_fall' else '上升'}。"
            return text if current else text + "本期缺少可比记录。"
        return f"只改变一次至 {number(values[-1])} 次，此后 {tail} 期同值。"
    stages = trajectory.get("stages") or []
    if len(stages) == 2 and all(stage.get("median") is not None for stage in stages) and code not in {"gapped", "sparse"}:
        a, b = stages
        relation = "高于" if b["median"] > a["median"] else "低于" if b["median"] < a["median"] else "等于"
        result = f"近 {b['effective_periods']} 期中位数 {number(b['median'])} 次，{relation}前 {a['effective_periods']} 期 {number(a['median'])} 次。"
        if code in {"stepwise_rising", "stepwise_falling"}:
            result += f"其中 {counts.get('level', 0)} 次持平，变化分步发生。"
        return result
    if code == "gapped":
        return "中间存在缺期，只比较有记录的日期，不推断连续走势。"
    return "完整实际日期、相邻变化和覆盖见逐组记录。"


def _current_comparable_points(item):
    periods = item.get("periods") or []
    if not periods:
        return []
    period = periods[-1]
    start, end = period["start"], period.get("observed_end") or period["end"]
    return [point for point in item.get("points", []) if point.get("comparison_eligible")
        and (instant(start) <= instant(point["occurred_at"]) < instant(end) if point.get("occurred_at")
            else start[:10] <= point["date"] <= end[:10])]


def strength_findings(series):
    """Pool presentation only; original set trajectories remain independent."""
    findings = []
    for items in strength_groups(series):
        first = items[0]
        exercise = first["exercise"]
        if tempo := (first.get("protocol") or {}).get("tempo"):
            exercise += f"（节奏 {tempo}）"
        changes = [(item.get("comparison") or {}).get("difference") for item in items]
        signs = {0 if value == 0 else 1 if value > 0 else -1 for value in changes if value is not None}
        changed = [(item, change) for item, change in zip(items, changes) if change not in (None, 0)]
        if (len(items) > 1 and len(changed) == 1 and all(value is not None for value in changes)):
            item, change = changed[0]
            unchanged = "、".join(str(member["position"]) for member in items if member is not item)
            prefix = (f"{exercise}只有第 {item['position']} 组{'多' if change > 0 else '少'}了 {number(abs(change))} 次，"
                f"第 {unchanged} 组持平。")
        elif len(signs) > 1:
            detail = "；".join(f"原第 {item['position']} 组" + (
                f"比上期{'增加' if change > 0 else '减少' if change < 0 else '持平'} {number(abs(change))} 次"
                if change is not None else "缺少上期可比记录") for item, change in zip(items, changes))
            prefix = exercise + "各组变化分化：" + detail + "。"
        elif len(items) > 1 and len(signs) == 1 and all(value is not None for value in changes):
            direction = {1: "增加", -1: "减少", 0: "持平"}[next(iter(signs))]
            prefix = f"{exercise}的 {len(items)} 个可比原组位次数均{direction}。"
        else:
            prefix = exercise + "。"
        latest = _current_comparable_points(first)[-1:]
        comparison = first.get("comparison") or {}
        current = comparison.get("current")
        change = comparison.get("difference")
        basis = {"plates_per_side_kg": "单边", "external_total_kg": "合计外重", "assistance_setting": "辅助负荷",
            "per_dumbbell_kg": "每只", "machine_setting": "器械刻度"}.get(first.get("load_basis"), first.get("load_basis") or "负荷口径未知")
        load_value = latest[0].get("recorded_load") if latest else None
        load_unit = latest[0].get("recorded_unit") if latest else None
        if load_value is None and latest:
            load_value, load_unit = latest[0].get("load", first.get("load")), latest[0].get("unit")
        load = ("徒手／无外加负荷，" if first.get("load_basis") == "bodyweight_no_external" else
            f"{basis} {number(load_value)} {load_unit or '单位未记录'}，" if load_value is not None else "")
        delta = f"（较上期{'+' if change > 0 else ''}{number(change)}）" if change is not None else "（缺少上期配对）"
        count = (first.get("periods") or [{}])[-1].get("session_count", 0)
        if latest and current is not None:
            if count == 1:
                actual = f"代表原第 {first['position']} 组：{load}RIR {rir_label(latest[0])}；本期 {number(current)} 次{delta}，记录 1 场。"
            else:
                actual = (f"代表原第 {first['position']} 组：{load}本期场次代表值 {number(current)} 次 / {count} 场{delta}；"
                    f"最近实际 {latest[0]['date']} 为 {number(latest[0]['value'])} 次、RIR {rir_label(latest[0])}。")
        else:
            actual = "本期缺少可唯一比较的原组；实际日期与原值仍保留。"
        findings.append(prefix + actual + _strength_context(first))
    return findings


def focus_from_facts(strength, body, context):
    clues = context.get("grouped_clues") or context.get("clues") or []
    relevant = sorted([clue for clue in clues if clue.get("extra_prior_work_count", 0) > 0], key=lambda clue: (-clue.get("extra_prior_work_count", 0),
        -clue.get("counterexample_count", 0), -clue.get("contrast_count", 0),
        tuple(sorted(clue.get("series_ids") or [clue.get("series_id", "")])),
        tuple(sorted(ref for pair in clue["contrasts"] for field in ("previous", "current") for ref in pair[field]))))
    if relevant:
        clue = relevant[0]
        contrasts = clue["contrasts"]
        text = (f"下次{clue['exercise']}时，核对相同负荷、原组位的次数、实际 RIR 及该组开始前全场已完成的工作组（含本动作较早组）。"
            f"已有 {clue['contrast_count']} 对相邻场次，{clue['extra_prior_work_count']} 次此前组数更多且次数较低，"
            f"另有 {clue['counterexample_count']} 次此前组数更多但次数未降。")
        return text, {"fact_id": clue["fact_id"], "kind": "joint_observation", "exercise": clue["exercise"],
            "series_ids": clue.get("series_ids", [clue["series_id"]]),
            "record_refs": list(dict.fromkeys(ref for pair in contrasts for name in ("previous", "current") for ref in pair[name])),
            "session_ids": list(dict.fromkeys(sid for pair in contrasts for sid in (pair["previous_session_id"], pair["session_id"]))) }
    if strength:
        item = sorted(strength, key=lambda item: (item.get("position") != 1, item["series_id"]))[0]
        return f"下次{item['exercise']}时，核对相同负荷与原组位的次数和实际 RIR；现有共同记录不足以提出更具体的线索。", {
            "fact_id": item["series_id"], "kind": "training_record", "series_ids": [item["series_id"]],
            "record_refs": [ref for point in item["points"] for ref in point["record_refs"]],
            "session_ids": list(dict.fromkeys(point["session_id"] for point in item["points"]))}
    if body:
        item = body[0]
        return f"下期核对{item['title']}的同来源日期、完整日覆盖与测量条件。", {
            "fact_id": item["series_id"], "kind": "body_record", "series_ids": [item["series_id"]], "session_ids": []}
    return "下期先核对当前范围与已导入记录日期，补充缺少的实际记录。", {"kind": "coverage_gap", "session_ids": []}
