"""Reading labels preserve the exact meaning of frozen observations."""
from collections import defaultdict
from zoneinfo import ZoneInfo

from healthzip.analytics.sleep_selection import confirmation_time
from healthzip.science.contracts import canonical_hash, instant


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
        unit = {"repetitions": "次", "reps": "次", "s": "秒", "m": "米"}.get(outcome.get("unit"), outcome.get("unit") or "")
        visibility = pair.get("available_before_outcome")
        when = ("训练前已可见" if visibility is True else "训练时尚不可见，现为回顾观测" if visibility is False
                else "训练前的可见时间未能核实")
        return f"{day} 睡眠 {number(exposure['value'])} 分钟，固定条件实际 {number(outcome['value'])} {unit}，{effort(outcome)}；{when}。"

    def compare(pair):
        previous = pair.get("comparison_previous")
        reference = pair.get("comparison_reference")
        earlier = "对照记录为 " + describe(previous) if previous else ""
        typical = (f"同条件下，{reference['typical_session_count']} 场通常睡眠的实际次数中位数为 "
                   f"{number(reference['median_repetitions'])} 次。" if reference else "")
        return describe(pair) + earlier + typical

    if not current_sessions:
        return []
    explanations = {row["candidate_id"]: row for row in longitudinal.get("competing_explanations", [])}
    lines = []
    sleep = explanations.get("sleep_before_strength") or {}
    if sleep.get("relationship_basis") == "time_ordered_pairs":
        support = next((pair for pair in sleep.get("supporting_observations", ()) if elapsed(pair)), None)
        if support:
            lines.append("一条观察记录了较短睡眠和较低次数。" + compare(support))
        by_reason = {}
        for pair in sleep.get("contradictory_observations", ()):
            if elapsed(pair):
                by_reason.setdefault(pair.get("comparison_counterexample"), pair)
        for reason, wording in (("shorter_sleep_without_lower_performance", "反例记录了较短睡眠，同条件次数未减少。"),
                                ("lower_performance_with_same_sleep_duration", "反例记录了两次睡眠时长相同，同条件次数减少。")):
            if pair := by_reason.get(reason):
                lines.append(wording + compare(pair))
    if not lines:
        lines.append("本期缺少足以解释次数变化的同条件睡眠对照。遗漏的 RIR、组前休息和顺序会影响比较。")
    elif any("未记录" in line or "至少" in line for line in lines):
        lines.append("RIR 缺失或只有范围的记录仍保留；实际努力程度能否比较有待核对。")
    fact = next((item for item in longitudinal.get("body_training_associations", ())
                 if item["relationship_id"] == "sleep_before_strength"), {})
    current = [pair for series in fact.get("series", ()) for pair in series.get("pairs", ()) if elapsed(pair)]
    paired = {str(p["outcome"]["session_id"]) for p in current if not p.get("review_only")}
    review = {str(p["outcome"]["session_id"]) for p in current if p.get("review_only")}
    if review:
        lines.append(f"另有 {len(review)} 场的睡眠记录或主睡眠身份在练前未能核实，仅供回看。")
    if paired:
        lines.insert(0, f"本期有 {len(paired)} 场同条件训练可核对前置睡眠。配对描述保留组前休息、动作顺序和努力程度的限制。")
    return lines


def _period_outcome_points(series, current_records, zone):
    points = [(instant(point["event_end"]), point) for point in series["points"]
              if str(point["record_id"]) in current_records and point.get("value") is not None]
    points.sort(key=lambda item: item[0])
    return [(at.astimezone(zone).date().isoformat(), point) for at, point in points]


def _period_comparison(points):
    dates = {day for day, _ in points}
    sessions = {point["session_id"] for _, point in points}
    return len(dates) >= 2 and len(sessions - {None}) >= 2


def _latest_tie(points):
    groups = defaultdict(list)
    for day, point in points:
        groups[instant(point["event_end"])].append((day, point))
    return next((group for group in reversed(groups.values()) if len(group) > 1), None)


def _parallel_values(records, unit):
    """Display values in numerical order, without implying a sequence."""
    values = sorted(p["value"] for p in records if p.get("value") is not None)
    return "、".join(f"{number(value)} {unit}" for value in values)


def _period_outcome_reading(exercise, series, points):
    from .report_catalog import performance_series_reading

    first_day, first = points[0]
    last_day, last = points[-1]
    recorded_loads = {(point.get("recorded_load"), point.get("recorded_load_unit")) for _, point in points}
    if series.get("load_basis") == "bodyweight_no_external":
        load_label = "无外加负荷"
    elif len(recorded_loads) == 1 and first.get("recorded_load") is not None:
        load_label = f"{number(first['recorded_load'])} {first.get('recorded_load_unit') or '单位未记录'}"
    else:
        load_label = f"{number(series['normalized_load'])} {series.get('normalized_unit') or '单位未记录'}"
    if series.get("load_basis") == "machine_setting" and first.get("recorded_load_unit") == "level" and len(recorded_loads) == 1:
        load_label = f"第 {number(first['recorded_load'])} 档"
    unit = outcome_unit_label(series["outcome_unit"])
    scope = f"{exercise} · 本期 {load_label} · 原第 {first['set_position']} 组 · "
    if group := _latest_tie(points):
        values = _parallel_values([p for _, p in group], unit)
        notice = f"{group[0][0]} 同刻记录 {values}，先后不明，不将整段连成走势。"
        if instant(group[0][1]["event_end"]) < instant(last["event_end"]):
            notice = f"末次 {last_day} 实记 {number(last['value'])} {unit}。" + notice
        return scope + notice
    if not _period_comparison(points):
        samples = "、".join(f"{day} {number(point['value'])} {unit}" for day, point in points[:3])
        if len(points) > 3:
            samples += f"等 {len(points)} 条"
        return scope + samples + "，可比日期或场次不足。"

    changes = {right["value"] - left["value"] for (_, left), (_, right) in zip(points, points[1:])}
    up, down = any(change > 0 for change in changes), any(change < 0 for change in changes)
    direction = ("观察值有升有降" if up and down else "观察值上升" if up else
                 "观察值下降" if down else "多次可比训练未见明确进步")
    compared_dates = f"{first_day} 至 {last_day}"
    if len(points) > 2:
        compared_dates += f"（{len(points)} 条记录，首末值）"
    value = f"{number(first['value'])}→{number(last['value'])} {unit}"
    reading = performance_series_reading(series)
    if len(points) == len(series["points"]) and reading:
        limitations = "，" + "，".join(reading[1:])
    elif series.get("reliability_status") != "applicable":
        limitations = "，缺少同协议误差依据"
    else:
        limitations = "，模型和误差界限另见标明完整范围的轨迹"
    return f"{scope}{compared_dates} · {value}，{direction}{limitations}。"


def build_training_report_summary(calendar, windows, longitudinal, strength):
    """Freeze bounded reading lines and exact representative links at signing."""
    from .report_catalog import TARGET_PERFORMANCE

    periods = calendar["periods"]
    current = periods[-1]
    counts = current["training"]
    current_records = set(map(str, counts["work_set_ids"]))
    current_sessions = set(map(str, counts["actual_session_ids"]))
    zone = ZoneInfo(current["window"]["timezone"])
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

    actions = defaultdict(list)
    for action in longitudinal["action_performance_profiles"]:
        if records := in_current(action):
            actions[action["exercise_id"]].append((action, records))
    unique = []
    for exercise_id, group in actions.items():
        tracks = [(series, points) for action, _ in group for series in action["outcome_series"]
                  if (points := _period_outcome_points(series, current_records, zone))]
        unique.append({"id": exercise_id, "name": min(action["exercise"] for action, _ in group),
                       "work_set_count": sum(len(refs) for _, refs in group), "tracks": tracks})
    unique.sort(key=lambda action: (-action["work_set_count"], action["name"], action["id"]))
    included = [action for action in unique if action["tracks"]]
    if unique:
        lines.append(f"本期共记录 {len(unique)} 个独立动作，其中 {len(included)} 个在本期有参考任务轨迹。此处只计参考任务，逐组实绩另列。")

    findings = []
    ids_by_ref = defaultdict(list)
    if unique:
        for item in strength:
            for point in item["points"]:
                for ref in point.get("record_refs", ()):
                    if str(ref) in current_records:
                        ids_by_ref[str(ref)].append((item["series_id"], point))
    for action in (included + [item for item in unique if not item["tracks"]])[:3]:
        name, count, selected = action["name"], action["work_set_count"], action["tracks"]
        if not selected:
            lines.append(f"{name} · 本期 {count} 个实际工作组，未纳入本期参考任务轨迹。")
            continue
        lines.append(f"{name} · 本期 {count} 个实际工作组，以下按相同条件分别列出。")
        ordered = sorted(selected, key=lambda row: (-len(row[1]), row[1][0][0], row[0]["outcome_series_id"]))
        for series, points in ordered[:3]:
            statement = _period_outcome_reading(name, series, points)
            lines.append(statement)
            tied = _latest_tie(points)
            at_end = tied and instant(tied[0][1]["event_end"]) == instant(points[-1][1]["event_end"])
            linked = tied if at_end else [*(tied or points[:1]), points[-1]]
            refs = list(dict.fromkeys(str(p["record_id"]) for _, p in linked))
            if destinations := ids_by_ref[refs[-1]]:
                sid, anchor = min(destinations, key=lambda row: row[0])
                location = {"date": anchor["date"], "session_id": anchor["session_id"], "record_ref": refs[-1]}
                if at_end:
                    location.update(session_id=None, record_ref=None, tied_refs=refs)
                findings.append({"statement": statement, "kind": "current_action", "series_ids": [sid],
                    "series_locations": {sid: location},
                    "outcome_series_id": series["outcome_series_id"],
                    "reference_group_ids": refs,
                    "current_window": current["window"]})
        if len(ordered) > 3:
            lines.append(f"{name}另有 {len(ordered) - 3} 条本期轨迹，可从完整轨迹核对。")

    if unique:
        from healthzip.training.ontology import muscle_target_registry

        names = {row["target_id"]: row["label_zh"] for row in muscle_target_registry()["entities"]}
        target_findings = []
        for target in longitudinal["user_intent_target_profiles"]:
            name = names.get(target.get("target_id"))
            members = [action for action in target["included_exercises"] if in_current(action)]
            if not name or not members:
                continue
            count = len({item["exercise_id"] for item in members})
            comparable = {item["exercise_id"] for item in members if any(
                _period_comparison(_period_outcome_points(series, current_records, zone)) for series in item["outcome_series"])}
            pattern = TARGET_PERFORMANCE.get(target["cross_exercise_pattern"], "查看各动作的观察值")
            statement = (f"用户选定的{name}目标在显示范围内{pattern}。"
                         f"本期涉及 {count} 个动作，其中 {len(comparable)} 个在同一参考任务下覆盖至少两日、两场。")
            lines.append(statement)
            identities = dict.fromkeys(sid for item in members[:4] for ref in sorted(in_current(item))
                                       for sid, _ in ids_by_ref[ref][:2])
            if identities:
                target_findings.append({"statement": statement, "series_ids": list(identities)[:12], "current_window": current["window"]})
            if len(target_findings) == 3:
                break
        findings.extend(target_findings)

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
            focus = f"本周期可从{included[0]['name']}的本期场次复核原负荷、结局单位、动作条件和 RIR 覆盖。"
    return {"version": "training-report-summary-2", "training": lines, "monthly": monthly, "focus": focus,
            "explanations": _current_report_explanations(longitudinal, current_sessions, current["window"]),
            "findings": findings}


def _brief_links(evidence, references):
    """Only the same series and both exact endpoints can support a brief pair."""
    index = defaultdict(list)
    for i, item in enumerate(evidence):
        if item["refs"]:
            key = (item["role"], item["series_id"])
            if item["role"] == "body":
                key += (item["metric"], *item["refs"])
            index[key].append(i)
    links = {}
    for role in ("finding", "body", "action"):
        matches = []
        for ref in references[role]:
            key = ((role, ref["series_id"], ref["metric"], ref["from_ref"], ref["to_ref"])
                   if role == "body" else (role, ref))
            matches.extend(index.get(key) or (index.get(("finding", ref), ()) if role == "action" else ()))
        links[role] = list(dict.fromkeys(matches))
    return links


def _finding_sources(claims, facts, primary):
    """Bind the original rendering to physical revisions before navigation is assigned."""
    # A target-specific series may later be exported under a shared physical ID.
    # Resolve it here, while the exact membership is still known.
    from .observation_prose import current_points

    series = {
        sid: {p["id"]: p["revision"] for p in current_points(facts[sid])}
        for sid in sorted(facts, key=lambda sid: sid != primary)
    }
    position = {sid: i for i, sid in enumerate(series)}
    for claim in claims:
        if claim["role"] != "finding":
            continue
        selected = series.keys() & set(claim["series_ids"])
        rows = {uid: rev for sid in sorted(selected, key=position.get)
                for uid, rev in series[sid].items()}
        refs = claim.get("run_refs") or rows
        if not rows.keys() >= set(refs):
            raise ValueError("monthly_fact_finding_source")
        yield (claim.get("kind", "observation"), claim["text"],
               tuple((uid, rows[uid]) for uid in refs))


def _claim_evidence(claim, evidence, links):
    """A recent run may start later than the full monthly series in the directory."""
    role = claim["role"]
    matches = [i for i in links[role] if not evidence[i].get("claim_only")
               and evidence[i]["series_id"] in claim["series_ids"]
               and (not claim.get("metric") or evidence[i].get("metric") == claim["metric"])]
    if not claim.get("run_refs"):
        return matches
    # A move may span more than one series. Retain all original rows for
    # the directory while linking the concise claim to its exact endpoints.
    refs = set(claim["run_refs"])
    selected = []
    for i in matches:
        source = evidence[i]
        cited = [r for r in source["refs"] if r in refs]
        if not cited:
            continue
        if cited == source["refs"]:
            selected.append(i)
        else:
            selected.append(len(evidence))
            links[role].append(len(evidence))
            evidence.append({**source, "text": claim["text"], "refs": cited, "claim_only": True})
        refs.difference_update(cited)
    if refs:
        raise ValueError("摘要引用缺少对应的原组")
    return selected


def _monthly_links(evidence, claims, facts, shared, focus):
    """Keep the month graph complete while linking the decision only to the tasks it describes."""
    roles = {claim["role"]: set(claim["series_ids"]) for claim in claims if claim["role"] != "finding"}
    links = {"finding": [], "body": [], "action": []}
    body = next((c for c in reversed(claims) if c["role"] == "body"), {})
    selected_pairs = {tuple(refs): n for n, refs in enumerate(body.get("sleep_pairs", ()))}
    seen_findings = set()
    for i, entry in enumerate(evidence):
        sid, role = entry["series_id"], entry["role"]
        if role == "finding":
            # Two targets may credit the very same physical sets. Keep both
            # directory entries but link this membership once in the brief.
            membership = sid, frozenset(entry["refs"])
            if membership in seen_findings:
                continue
            seen_findings.add(membership)
        if role != "finding" and sid not in roles.get(role, ()):
            continue
        if role == "body":
            if selected_pairs:
                # The title counts the entire primary sleep trajectory. Additional
                # positions contribute only named contrasts or execution changes.
                if entry["metric"] == "main_sleep_minutes":
                    if tuple(entry["refs"]) not in selected_pairs:
                        continue
                elif entry["metric"] != "resting_heart_rate_bpm" or not all(
                        ref in body["primary_refs"] for ref in entry["refs"]):
                    continue
            elif focus == "overall":
                if entry["metric"] != shared["metric"] or entry["body_refs"] != shared["body_refs"]:
                    continue
            else:
                fact = facts[sid]
                trail = {p["to_ref"] for p in fact["in_period"]["tail"]}
                sleep = fact["body"]["sleep"]
                items = [sleep, *fact["body"]["physiology"]]
                selected = next((p for p in items if p.get("metric", "main_sleep_minutes") == entry["metric"]), None)
                if not selected or entry["metric"] not in {"main_sleep_minutes", "resting_heart_rate_bpm"}:
                    continue
                # Keep the declining run and its counterexamples in focus.
                # A purely descriptive trajectory also needs its own originals.
                descriptive = (entry.get("sleep_outcome_direction") and
                               (not selected["counterexamples"] or not trail))
                if not descriptive and entry["refs"][-1] not in trail and not any(
                        p["to_ref"] == entry["refs"][-1]
                        for p in (*selected["support"], *selected["counterexamples"])):
                    continue
        links[role].append(i)
    if selected_pairs:
        # Use the original subject first, then contributing positions. Preserve
        # the existing priority of interleaved heart rate evidence.
        sleep = [i for i in links["body"] if evidence[i]["metric"] == "main_sleep_minutes"]
        ordered = iter(sorted(sleep, key=lambda i: selected_pairs[tuple(evidence[i]["refs"])]))
        links["body"] = [next(ordered) if evidence[i]["metric"] == "main_sleep_minutes" else i
                         for i in links["body"]]
    return links


def _record(p, display):
    return {**{k: p.get(k) for k in (
        "id", "revision", "date", "occurred_at", "local_time", "session_id", "session_exercise_id",
        "session_started_at", "side", "equipment_instance_id", "only_work_set",
        "exercise_id", "exercise", "exercise_position", "prior_completed_work_sets", "set_position",
        "body_mass_kg", "plan_revision", "planned_reps_min", "planned_reps_max",
        "planned_load", "planned_load_unit", "planned_load_basis",
        "set_started_at", "rest_inferred", "rest_planned", "rpe", "rpe_scale", "planned_work_sets",
        "value", "unit", "load", "load_unit", "load_basis", "rir", "rir_interval", "rir_qualifier", "rest_seconds", "rest_recorded_method", "sleep",
        "physiology", "comparison_eligible", "limitations", "late_body", "retrospective_sleep", "mode", "phase", "source_event_id",
        "available_at", "condition", "quality", "pain_flag", "series_id")}, "display_exercise": display,
        **{k: p[k] for k in ("previous_actual_ref", "previous_uncertain", "unclassified_sleep") if k in p}}


def _history_evidence(groups, records, evidence):
    """A history link is a signed original, even when there was never a signed question."""
    seen = set()
    for group in groups:
        for fact in group["descriptive_facts"]:
            sid = fact["series_id"]
            if sid in seen:
                continue
            seen.add(sid)
            points = list(reversed(fact["points"]))
            refs = []
            for point in points:
                records[point["id"]] = _record(point, point["exercise"])
                refs.append(point["id"])
            if refs:
                evidence.append({"role": "finding", "target_id": group["target_id"], "series_id": sid,
                                 "text": f"历史实绩 · {fact['exercise']}第 {fact['set_position']} 个工作组。",
                                 "refs": refs})


def _question_evidence(actions, inventory, records, evidence, primary_refs):
    """A prior group may have no current variant, or its only result may be under a new load."""
    findings = {(e["target_id"], e["series_id"]): e for e in evidence if e["role"] == "finding"}
    for action in actions:
        previous = action.get("prior_observation")
        if not previous:
            continue
        pair = action.get("followup") or {}
        points = [previous["baseline"], previous.get("preceding_record"), *previous.get("history", ()),
                  *(change["current"] for change in action.get("receipt_revisions", ())), pair.get("preceding_record"), pair.get("prior_higher_record"),
                  *pair.get("history", ()), *pair.get("points", ()), *action.get("new_actuals", ()), *action.get("historical_additions", ())]
        refs = {p["id"] for p in points if p and p["id"] in inventory}
        if not refs:
            continue
        primary_refs.update(refs)
        for ref in refs:
            if ref not in records:
                point = inventory[ref]
                records[ref] = _record(point, point["exercise"])
        key = action["target_id"], action["series_id"]
        finding = findings.get(key)
        if finding is None:
            finding = {"target_id": key[0], "series_id": key[1], "role": "finding",
                       "text": observation_action_reading(action), "refs": []}
            evidence.append(finding)
            findings[key] = finding
        finding["refs"] = sorted(refs.union(finding["refs"]),
                                 key=lambda ref: (instant(records[ref]["occurred_at"]), ref), reverse=True)


def _scoped_tracks(groups):
    """A task can be assigned for some sets only. Keep its subsets distinct
    during prose selection, then persist the physical series IDs on all links.
    Identical memberships across targets can still share a headline.
    """
    memberships, aliases = {}, {}
    scoped = []
    for group in groups:
        facts, mapping = [], {}
        for f in group["descriptive_facts"]:
            sid = f["series_id"]
            refs = tuple(p["id"] for p in f["points"])
            choices = memberships.setdefault(sid, {})
            if refs not in choices:
                key = f"{sid}:{len(choices)}" if choices else sid
                choices[refs] = key
                aliases[key] = sid
            mapping[sid] = choices[refs]
            facts.append({**f, "series_id": choices[refs]})
        actions = [{**action, "series_id": mapping.get(action["series_id"], action["series_id"])}
                   for action in group.get("observation_actions", ())]
        scoped.append({**group, "descriptive_facts": facts, "observation_actions": actions})
    return scoped, aliases


def build_observation_summary(cases, window, *, body_series=(), period="month", ordinary=None, plan_date=None, attempts=(), defer_checks=False):
    """Freeze a readable projection of the same full facts sent for explanation."""
    from healthzip.analytics.cross_target_report import cross_target_review
    from healthzip.analytics.display_format import format_measurement
    from healthzip.analytics.report_observations import (
        body_reading,
        fact_reading,
        sleep_pair_reading,
    )

    from .observation_prose import (
        _body_priority,
        brief_reading,
        current_points,
        label_tracks,
        target_reading,
        title_groups,
    )
    from .weekly_reading import (
        bind_level_readings,
        priority,
        target_week,
        week_brief,
        week_details,
        week_label,
        week_primary_refs,
        week_refs,
    )

    weekly = period == "week"

    cases = tuple(cases)
    overall = cross_target_review(cases)
    # Ordinary actions share the reader, never the target or model population.
    groups = list(cases)
    if ordinary:
        groups.append({**ordinary, "target_id": None, "target_label": "按动作看"})
    groups, sources = _scoped_tracks(groups)
    inventory = {p["id"]: p for case in groups for f in case["descriptive_facts"] for p in f["points"]}
    historical = [f["exercise"] for case in groups for f in case["descriptive_facts"] if f["reference"]["records"]]
    claims, primary_refs = [], set()
    overview = []
    if weekly:
        for series in body_series:
            value = (series.get("periods") or [{}])[-1].get("value")
            if value is not None:
                measured = format_measurement(value, series["unit"], kind=series["metric"])
                overview.append(f"本周{series['title']}代表值 {measured}（{series['source']}）。")
    targets, body, records, evidence, sleep_nights = [], [], {}, [], set()
    body_scopes, actions, all_facts = defaultdict(list), {}, {}
    for case in groups:
        current = [dict(f) for f in case.get("descriptive_facts", ()) if f["in_period"]["records"]]
        # Presentation follows scope and execution, then the recorded order.
        current.sort(key=lambda f: (
            f["in_period"]["pattern"] in ("recorded_equal", "insufficient"),
            not f["order_changed"], not any(p.get("is_reference") for p in current_points(f)),
            instant(current_points(f)[0]["occurred_at"]), f["set_position"] or 0))
        if weekly:
            planned = {a["series_id"] for a in case.get("observation_actions", ())
                       if a["plan_status"] in {"selected", "conditions_changed"}}
            questions = {a["series_id"]: a for a in case.get("observation_actions", ()) if a.get("prior_observation")}
            for f in current:
                f["planned"] = f["series_id"] in planned
                prior = questions.get(f["series_id"])
                if prior and (prior.get("historical_additions") or prior["status"] in {
                        "observed_under_changed_conditions", "descriptive_difference"}):
                    f["descriptive_only"] = True
            bind_level_readings(current, inventory)
            current.sort(key=priority)
        label_tracks(current)
        tid = case["target_id"]
        if current:
            segments = []
            conclusion, issue = target_week(current, inventory, claims=claims) if weekly else target_reading(current, claims=segments)
            points = [p for f in current for p in current_points(f)]
            limitation = "以上是动作实绩。缺少可靠的局部测量，不能据此判断肌肉增长、流失或局部恢复。"
            if any(p.get("rest_seconds") is None and (weekly or p.get("set_position") != 1)
                   for p in points):
                limitation += "缺少实际休息记录，无法确认休息是否相同。"
            if any(p.get("rir") is not None for p in points):
                limitation += "RIR 是自报还能做几次，不能排除实际努力波动。"
            representatives = list(dict.fromkeys(p["exercise"] for p in points if p.get("is_reference")))
            if representatives:
                limitation += "已标记参考组的动作有" + "、".join(representatives) + "，不能代替其他动作。"
            findings = [week_details(f, inventory) if weekly else fact_reading(f) for f in current]
            targets.append({"target_id": tid, "label": case["target_label"], "conclusion": conclusion,
                            "priority": issue, "series_ids": [f["series_id"] for f in current],
                            "findings": findings, "limitation": limitation})
            if not weekly:
                targets[-1]["_parts"] = segments
        for fact, line in zip(current, findings if current else (), strict=True):
            sid = fact["series_id"]
            points = current_points(fact)
            name = fact["display_exercise"]
            if f"第 {fact['set_position']} 组" not in name:
                name += f"第 {fact['set_position']} 个工作组"
            refs = week_refs(fact) if weekly else [p["id"] for p in points]
            if weekly:
                primary_refs.update(week_primary_refs(fact))
                refs.sort(key=lambda ref: instant(inventory[ref]["occurred_at"]), reverse=True)
            finding = {"target_id": tid, "series_id": sid, "role": "finding", "text": line, "refs": refs}
            evidence.append(finding)
            paired = fact["body"]
            if weekly:
                previous = fact["week"]["body"]
                if fact["week"]["pair"] and not fact["week"]["pair"]["within_week"]:
                    paired = previous
            if sid not in all_facts:
                for line in body_reading({**fact, "body": paired}):
                    body_scopes[line].append((sid, name))
                all_facts[sid] = fact
            for item in (paired["sleep"], *paired["physiology"]):
                metric = item.get("metric", "main_sleep_minutes")
                label = {"main_sleep_minutes": "主睡眠", "resting_heart_rate_bpm": "静息心率",
                         "hrv_sdnn_ms": "SDNN"}.get(metric, "身体记录")
                unit = {"main_sleep_minutes": "分钟", "resting_heart_rate_bpm": "bpm", "hrv_sdnn_ms": "ms"}.get(metric, "")
                for pair in item["pairs"]:
                    relation = "反例" if pair in item["counterexamples"] else "共同变化" if pair in item["support"] else "对照"
                    values = f"{number(pair['body_before'])}→{number(pair['body_after'])} {unit}".rstrip()
                    entry = {**finding, "role": "body", "metric": metric, "body_revisions": pair["body_revisions"],
                             "refs": [pair["from_ref"], pair["to_ref"]], "body_refs": pair["body_refs"]}
                    if direction := pair.get("sleep_outcome_direction"):
                        entry["sleep_outcome_direction"] = direction
                        values = sleep_pair_reading(pair)
                    entry["text"] = f"{name} · {label}{relation} · {pair['from_date']} 至 {pair['to_date']}，{values}"
                    evidence.append(entry)
            for ref in refs:
                p = inventory[ref]
                sleep_nights.update(instant(s["ended_at"]).astimezone(ZoneInfo(window["timezone"])).date().isoformat()
                                    for s in p.get("sleep") or () if p["phase"] == "in_period" and s.get("ended_at"))
                physical = sources[sid]
                records[p["id"]] = _record(p, fact["display_exercise"] if p["series_id"] == physical else p["exercise"])
        for action in case.get("observation_actions", ()):
            actions.setdefault(action["id"], {**action, "reading_version": 3, "target_id": tid})
    targets.sort(key=lambda t: (not t["priority"], not any(
        all_facts[sid]["in_period"]["recent_direction"] == "fall" for sid in t["series_ids"]),
        not any(p.get("is_reference") for sid in t["series_ids"] for p in current_points(all_facts[sid])),
        min(instant(current_points(all_facts[sid])[0]["occurred_at"]) for sid in t["series_ids"])))
    if weekly:
        targets.sort(key=lambda t: priority(all_facts[t["series_ids"][0]]))
        body.extend(overview)
    title_groups(targets, all_facts, period=period)
    for line, entries in body_scopes.items():
        names = [name for _, name in entries]
        # A shared absence of paired records needs one subject per exercise.
        # Keep the full task labels whenever only some slots lack evidence.
        if not weekly and {sid for sid, _ in entries} == all_facts.keys() and all(
            not f["body"]["sleep"]["pairs"] and not f["body"]["physiology"]
            for f in all_facts.values()
        ):
            names = [all_facts[sid]["exercise"] for sid, _ in entries]
        body.append("、".join(dict.fromkeys(names)) + "：" + line)
    for series in body_series:
        if series.get("metric") not in {"body_mass_kg", "body_fat_fraction", "lean_body_mass_kg"}:
            continue
        current = (series.get("periods") or [{}])[-1]
        if current.get("value") is not None:
            measured = format_measurement(current["value"], series["unit"], kind=series["metric"])
            body.append(f"本期{series['title']}期间代表值 {measured}（来源：{series['source']}）。"
                        "测量时段和水分状态会影响对照。体重或体组成记录不能拆成某块肌肉的增长或流失，瘦体重也包含水分等非脂肪组织。")
    body = list(dict.fromkeys(body))
    if body:
        body.append("身体与表现的共同变化不证明原因。睡眠质量、未测生活因素和实际努力仍可能影响解释。")
    dates = sorted({p["date"] for p in records.values()})
    training = window.get("training") or {}
    actions = list(actions.values())
    # A stopped attempt is real activity but never a completed follow-up.
    # Keep its identity on the local reading without changing the signed baseline.
    if attempts:
        for action in actions:
            prior = action.get("prior_observation") or {}
            if action["status"] != "awaiting_observation" or not prior.get("cutoff_time"):
                continue
            condition = action.get("comparison_condition") or {}
            stopped = [p["id"] for p in attempts
                       if p["exercise_id"] == action["exercise_id"]
                       and p["set_position"] == action["set_position"]
                       and instant(p["occurred_at"]) > instant(prior["cutoff_time"])
                       and all(not condition.get(k) or condition[k] == p.get(k)
                               for k in ("side", "equipment_instance_id"))]
            if stopped:
                action["stopped_refs"] = stopped
    # Follow the same question as the brief. Keep the actual chronology in
    # records and findings. Only the entry point of each drill-down differs.
    shared = overall["pairs"][-1] if overall["pairs"] else {}
    primary = ({task["series_id"] for task in shared.get("supports", ())} or
               (set(targets[0]["series_ids"]) if targets else set()))

    def action_order(action):
        status = action["status"]
        sid = action["series_id"]
        falling = (all_facts.get(sid) or {}).get("in_period", {}).get("recent_direction") == "fall"
        return (not action.get("prior_observation"), status == "awaiting_observation",
                status not in {"baseline_ineligible", "baseline_not_in_current_evidence"},
                status != "observed_fall", sid not in primary, not falling, not action.get("order_changed"),
                action["baseline"].get("exercise_position") or 0, action["set_position"] or 0)

    actions.sort(key=action_order)
    if weekly:
        actions.sort(key=lambda a: (a["series_id"] not in all_facts,
            priority(all_facts[a["series_id"]]) if a["series_id"] in all_facts else ()))
        focus, brief = week_brief(targets, actions, overall, all_facts, training, historical, next(iter(overview), ""),
                                  plan_date=plan_date, claims=claims)
        references = brief.pop("references")
        primary_action = next(iter(references["action"]), None)
        if primary_action in references["finding"]:
            references["finding"].sort(key=lambda sid: sid != primary_action)
        if not targets and historical and not training.get("completed_work_sets"):
            _history_evidence(groups, records, evidence)
            if not references["finding"]:
                references["finding"] = [item["series_id"] for item in evidence]
    else:
        focus, brief = brief_reading(targets, actions, overall, all_facts, training, claims=claims)
    if weekly:
        _question_evidence(actions, inventory, records, evidence, primary_refs)
    action_ids = [a["series_id"] for a in actions if a["series_id"] in all_facts]
    first = action_ids[0] if action_ids else None
    preferred_metric = (shared.get("metric") if focus == "overall" else
                        {"sleep": "main_sleep_minutes", "heart_rate": "resting_heart_rate_bpm"}.get(focus))

    def pair_order(item):
        if item["role"] != "body":
            return (False, item["series_id"] != first)
        return (True, item["series_id"] != first, bool(preferred_metric and item["metric"] != preferred_metric),
                item["metric"] not in {"main_sleep_minutes", "resting_heart_rate_bpm"},
                -instant(records[item["refs"][-1]]["occurred_at"]).timestamp())

    evidence.sort(key=pair_order)
    if weekly:
        matched = set(_brief_links(evidence, references)["body"])
        evidence = [item for _, item in sorted(enumerate(evidence), key=lambda row: (
            row[1]["role"] == "body", row[1]["role"] == "body" and row[0] not in matched))]
    for action in actions:
        sid = action["series_id"]
        fact = all_facts.get(sid)
        if fact:
            action["display_exercise"] = fact["display_exercise"]
            action["review_focus"] = ("followup" if action.get("prior_observation") else
                                      "order" if fact["order_note"] else "conditions" if fact["condition_split"] else
                                      _body_priority([fact])[0])
            action["body_evidence"] = [i for i, item in enumerate(evidence)
                                       if item["series_id"] == sid and item["role"] == "body"
                                       and item["target_id"] == action["target_id"]]
            if weekly:
                action["review_focus"] = focus if sid == first else action["review_focus"]
            evidence.append({"target_id": action["target_id"], "series_id": sid, "role": "action",
                             "text": observation_action_reading(action),
                             "refs": [p["id"] for p in reversed(current_points(fact))]})
            if weekly:
                evidence[-1]["refs"] = sorted(week_refs(fact), key=lambda ref: instant(records[ref]["occurred_at"]), reverse=True)
    sessions = training.get("completed_sessions", len({p["session_id"] for p in records.values()}))
    last_date = (training.get("actual_training_dates") or dates or [None])[-1]
    # Both periods describe completed work, even if the enclosing session
    # finishes at or after the exclusive end of the observation window.
    sessions = training.get("work_sessions", sessions)
    if "work_dates" in training:
        last_date = (training["work_dates"] or [None])[-1]
    extra = {}
    ordered = sorted(records.values(), key=lambda p: (
        instant(p["occurred_at"]), p["exercise_position"] or 0, p["set_position"] or 0))
    from .report_graph import project
    graph = project(targets, all_facts, inventory, actions, weekly, focus,
                    preferred=references["action"] if weekly else ())
    if graph and not weekly:
        # Pending observations can refer to an older, no longer active series.
        # Keep its signed reference apart from this month's work denominator.
        extra["reference_records"] = [
            _record(inventory[i], inventory[i]["exercise"]) for i in graph["marks"]
            if i not in records and inventory[i]["phase"] != "in_period"
        ]
    if graph and not weekly and len(graph["scopes"]) == 1:
        scope = graph["scopes"][0]
        highlight = scope.get("highlight")
        order = scope.get("order")
        series = (order.get("series_ids") or [order["series_id"]]) if order else []
        if order and focus == "order" and all(a["plan_status"] in {"not_selected", "selected"} for a in actions):
            subject = order.get("subject", "")
            check = subject + "先" + order["check"] if subject else order["check"]
            action = f"沿用新位置时，{check}。计划允许时可按原顺序对照，两个位置分开记录。"
            if not any(a["plan_status"] == "selected" for a in actions):
                action = "先确认计划，不直接沿用历史负荷。" + action
            brief.update(action=action, update="同位置复测才能更新方向，换序本身不能说明原因。")
            scope["guide"].update(next=action, change=brief["update"])
            for claim in claims:
                if claim["role"] == "action":
                    claim.update(text=action, series_ids=series)
        if (highlight and focus in {"missing", "execution", "divergent"}
                and all(a["plan_status"] in {"not_selected", "selected"} for a in actions)):
            fact = all_facts[highlight["series_id"]]
            prior = current_points(fact)[-1].get("prior_completed_work_sets")
            name, slot = fact["exercise"], fact["set_position"]
            action = f"下次按安排记录{name}第 {slot} 组的实际休息和动作执行。"
            if prior and slot == 1:
                action = f"上次做到{name}前，已完成 {prior} 个工作组。下次按安排记录第 {slot} 组的实际休息和动作执行。"
            elif prior:
                action += f"上次到这组前已完成 {prior} 个工作组。"
            if not any(a["plan_status"] == "selected" for a in actions):
                action = "先确认计划，不直接沿用历史负荷。" + action
            brief.update(action=action, update="同条件回升会削弱持续下降的判断。未复测的组仍待核对。")
            scope["guide"].update(next=action, change=brief["update"])
            for claim in claims:
                if claim["role"] == "action":
                    claim.update(text=action, series_ids=[highlight["series_id"]])
        if highlight or (order and focus == "order" and order["extended"]):
            from .observation_handoff import handoff
            from .work_inventory import local_findings

            local = list(local_findings(scope, include_note=False))
            main = "".join(c["text"] for c in local)
            claims = [c for c in claims if c["role"] != "finding"]
            claims.extend(local)
            # As in brief_reading, group the original task names before the
            # per-action display label adds the set position a second time.
            followups = [dict(a, display_exercise=None) for a in actions if a.get("prior_observation")]
            brief["finding"] = main + handoff(followups, monthly=True, claims=claims)
    if graph and len(graph["scopes"]) == 1:
        from .report_synthesis import bind_summary, compact_retest

        scope = graph["scopes"][0]
        bind_summary(scope, brief, claims, references if weekly else None)
        compact_retest(scope, brief, claims, actions, graph["marks"], weekly)
        if weekly and not references["body"] and (scope.get("followup_focus") or scope.get("raw_series")):
            endpoints = [inventory[ref] for ref in scope["action_refs"]]
            if scope.get("raw_series"):
                row = all_facts[scope["raw_series"][0]]
                brief["body"] = (f"{row['exercise']}第 {row['set_position']} 组缺少可比的练前身体配对，"
                                 "不能据此判断恢复。")
            if (len(endpoints) == 2 and all(len(p.get("sleep") or []) == 1 for p in endpoints)
                    and any(p.get("prior_completed_work_sets") is None for p in endpoints)
                    and any(r["last"]["delta"] is None and r["last"]["refs"] == scope["action_refs"]
                            for r in scope["rows"])):
                brief["body"] = "两次练前都有睡眠记录。组前完成量待核对，不能把睡眠与同条件表现变化配对，也不能判断恢复。"
        if scope.get("synthesis") == "distribution":
            from .observation_handoff import handoff

            prior = [dict(a, display_exercise=None) for a in actions if a.get("prior_observation")]
            brief["finding"] += handoff(prior, monthly=True, claims=claims)
    if graph and not weekly:
        from .work_inventory import summarize_tasks

        summarize_tasks(graph["scopes"], brief, claims, actions, focus, ordered)
    if not weekly and graph:
        from .monthly_actions import choose

        scopes = graph["scopes"]
        extra["next_checks"] = choose(brief, claims, scopes, inventory)
        if len(scopes) > 1:
            for scope, target in zip(scopes, targets, strict=True):
                selected = [a for a in actions if a["target_id"] == target["target_id"] and
                            (a["target_id"] is not None or a["series_id"] in target["series_ids"])]
                local_claims = []
                local_focus, local = brief_reading([target], selected, {"pairs": []}, all_facts,
                                                   training, claims=local_claims)
                choose(local, local_claims, [scope], inventory, local=True)
                scope["brief"] = {k: local[k] for k in ("action", "safety", "body", "update")}
                # Each area has a separate body statement. Its contributing comparisons
                # can differ from those selected for the full month's opening.
                local_links = _monthly_links(evidence, local_claims, all_facts, {}, local_focus)
                local_body = next(c for c in reversed(local_claims) if c["role"] == "body")
                scope["local_body"] = {
                    **local_body,
                    "series_ids": [sources.get(sid, sid) for sid in local_body["series_ids"]],
                    "evidence": [i for i in local_links["body"]
                                 if evidence[i]["target_id"] == target["target_id"]],
                }
        claims = [c for c in claims if c["role"] != "action"]
    if not weekly:
        included = {id(c) for c in claims if c["role"]=="finding"}
        for target in targets:
            parts = target.pop("_parts")
            target["conclusion_in_brief"] = bool(parts) and all(id(c) in included for c in parts)
    if weekly or targets:
        if weekly:
            from .monthly_actions import week_checks

            extra["next_checks"] = week_checks(brief, claims, (graph or {}).get("scopes", []), inventory, evidence)
            claims = [c for c in claims if c["role"] != "action"]
            links = _brief_links(evidence, {**references, "action": []})
        else:
            links = _monthly_links(evidence, claims, all_facts, shared, focus)
        bound_claims = []
        if not weekly:
            # Monthly actions are exported after the last pending safety check.
            parts = [c for c in claims if c["role"] == "finding"]
            for role in ("body",):
                last = next((c for c in reversed(claims) if c["role"] == role), None)
                if last:
                    parts.append({**last, "text": brief[role]})
            claims = parts
            if defer_checks:
                extra["_finding_sources"] = tuple(_finding_sources(claims, all_facts, first))
        for claim in claims:
            matches = _claim_evidence(claim, evidence, links)
            bound_claims.append({**claim, "evidence": matches})
        extra.update(brief_links=links, brief_claims=bound_claims)
    if graph:
        if weekly and len(graph["scopes"]) > 1:
            for scope, target in zip(graph["scopes"], targets, strict=True):
                selected = [a for a in actions if a["target_id"] == target["target_id"] and
                            (a["target_id"] is not None or a["series_id"] in target["series_ids"])]
                args = ([target], selected, {"pairs": []}, all_facts, training)
                local_claims = []
                _, local = week_brief(*args, [], "", plan_date=plan_date, claims=local_claims)
                week_checks(local, local_claims, [scope], inventory, evidence)
                scope["brief"] = {k: local[k] for k in ("action", "safety", "body", "update")}
        from .report_graph import bind_evidence

        bind_evidence(graph, evidence, links, weekly)
        if not weekly:
            from .report_synthesis import bind_month_context

            bind_month_context(graph, brief)
            # The fatigue qualifier comes from a mark already selected by both
            # the main question and the body evidence. Keep it on the claim.
            for claim in extra.get("brief_claims", ()):
                if claim["role"] == "body":
                    claim["text"] = brief["body"]
        extra["graph"] = graph
    if weekly:
        pair_dates = {instant(sleep["ended_at"]).astimezone(ZoneInfo(window["timezone"])).date()
                      for i in links["body"] if evidence[i]["metric"] == "main_sleep_minutes"
                      for ref in evidence[i]["refs"] for sleep in records[ref].get("sleep") or ()
                      if sleep.get("ended_at")}
        for p in ordered:
            p["record_group"] = ("current" if p["phase"] == "in_period" else
                                 "comparison" if p["id"] in primary_refs else "context")
        ordered.sort(key=lambda p: ("current", "comparison", "context").index(p["record_group"]))
    if not weekly and groups:
        from .month_body_review import bind_body_review

        extra["body_review"] = bind_body_review(graph, ordered, brief, body, evidence, all_facts, sources)
    if weekly or targets:
        for item in [*evidence, *actions]:
            item["series_id"] = sources.get(item["series_id"], item["series_id"])
        for item in [*targets, *bound_claims]:
            item["series_ids"] = [sources.get(sid, sid) for sid in item["series_ids"]]
    if weekly:
        extra.update(period_label=week_label(window, sessions, last_date), comparison_sleep_nights=len(pair_dates))
    if weekly or ordinary:
        extra["action_groups"] = [t for t in targets if t["target_id"] is None]
        targets = [t for t in targets if t["target_id"] is not None]
    from .report_versions import OBSERVATION_VERSION

    result = {"version": OBSERVATION_VERSION if graph or not weekly else "observation-reading-13", "period": period, "window": window, "targets": targets,
            **extra, "brief": brief, "review_focus": focus, "evidence": evidence,
            "body": body, "actions": actions, "records": ordered,
            "overall_review": overall,
            "last_training_date": last_date,
            "coverage": {"sessions": sessions,
                         "recorded_work_sets": training.get("completed_work_sets", len(records)),
                         "distinct_main_sleep_nights": len(sleep_nights)}}
    if not weekly:
        from .month_body_facts import bind_pairs

        bind_pairs(result, all_facts, sources)
    elif not defer_checks:
        from .monthly_actions import bind_checks

        bind_checks(result)
    return result


_NO_PLAN = "未选择适用的当前计划，先核对下一次安排。"


def observation_action_reading(action, *, shared_plan_note=False):
    from .observation_followup import followup_reading

    if action.get("reading_version") != 3 and "occurred_at" not in action["baseline"]:
        return _legacy_action_reading(action)
    baseline = action["baseline"]
    unit = outcome_unit_label(baseline.get("unit", "repetitions"))
    text = followup_reading(action)
    if not text:
        name = action.get("display_exercise") or action["exercise"]
        value = number(baseline["value"]) + " " + unit if baseline.get("value") is not None else "未填实际值"
        text = f"{name}第 {action['set_position']} 个工作组，{baseline['date']} 实际记录为 {value}。"
        if baseline.get("comparison_eligible") is False:
            text += "这条记录不用于判断升降，先核对动作质量与条件。"
        if action["order_changed"]:
            text += "先核对实际顺序和此前做过哪些组。"
    status = action.get("plan_status")
    plan = action.get("plan")
    if plan:
        sets = (plan.get("targets") or {}).get("sets") or []
        position = action["set_position"]
        target = sets[position-1] if position and position <= len(sets) else {}
        if target.get("reps_min") is not None and target.get("reps_max") is not None:
            text += f"已有计划为 {number(target['reps_min'])}–{number(target['reps_max'])} 次。"
        if status == "conditions_changed":
            text += "计划条件已改，按新条件单独记录。"
    elif status == "ambiguous_instances":
        text += "计划中有多个同名动作，先核对对应项。"
    elif status in {"not_scheduled", "group_not_scheduled"}:
        text += "本场不安排此动作或组位，不额外加练。"
    elif not shared_plan_note:
        text += _NO_PLAN
    return text


def _legacy_action_reading(action):
    baseline = action["baseline"]
    unit = outcome_unit_label(baseline.get("unit", "repetitions"))
    first = (f"{action['exercise']}第 {action['set_position']} 个工作组：以 {baseline['date']} 的实际 "
             f"{number(baseline['value'])} {unit}为最近观察基线。")
    if action["status"] == "baseline_not_in_current_evidence":
        first = f"{action['exercise']}第 {action['set_position']} 个工作组：本版需重新核对可用观察基线。"
    if action.get("plan"):
        plan = action["plan"]
        targets = plan.get("targets") or {}
        sets = targets.get("sets") or []
        selected = next((s for i, s in enumerate(sets, 1) if i == action["set_position"]), {})
        planned = ""
        if selected.get("reps_min") is not None and selected.get("reps_max") is not None:
            planned = f"，已有次数区间 {number(selected['reps_min'])}–{number(selected['reps_max'])}"
        first += f"参考已选择的未完成计划会话{planned}；实际 RIR 和历史最高值不新增为计划目标。"
        if action.get("plan_status") == "conditions_changed":
            first += "现计划的器械、负荷或其他条件已改变，不能直接沿用这条轨迹判升降，应保留新条件。"
    else:
        first += "未选择适用的当前计划；先核对下一次安排，不直接套用历史负荷或新增训练。"
        if action.get("plan_status") == "ambiguous_instances":
            first += "该动作在计划中有多个实例，需要先确认对应实例。"
    if action.get("order_changed"):
        first += "已记录顺序变化，计划允许且当天适合时优先核对原顺序下的表现，不据此认定原因。"
    if action.get("baseline_revision_change"):
        first += "此前观察基线的原组已订正，本版使用核对后的修订；订正不算新增训练，旧报告仍保留旧修订。"
    followup = action.get("followup")
    if followup:
        labels = {"observed_rise": "新增回升记录", "observed_fall": "新增减少记录", "observed_level": "未继续减少，仍需对照此前记录水平"}
        reading = ("顺序、前序负担或其他已记录执行条件改变，只保留新条件下的记录，不直接更新原条件走势" if
                   action["status"] == "observed_under_changed_conditions" else labels.get(action["status"], "分别核对"))
        higher = followup.get("prior_higher_record")
        if action["status"] == "observed_level" and higher and followup["after"] < higher["value"]:
            reading = (f"未继续减少，在已记录条件下仍低于 {higher['date']} 原组的实际 "
                       f"{number(higher['value'])} {outcome_unit_label(higher['unit'])}；"
                       "该较高原组仅作历史参照，不是恢复门槛或计划目标")
        first += (f" 后续 {followup['to_date']}：{number(followup['before'])}→{number(followup['after'])}，"
                  f"{reading}，单次变化不确定原因。")
    elif action["status"] == "incompatible_conditions":
        first += "新记录条件不同，不能直接更新这条观察。"
    elif action["status"] == "baseline_not_in_current_evidence":
        first += "原观察基线不在本版有效证据中，不能继续用旧基线判升降；须核对当前原组与适用范围。"
    else:
        first += "仍待下一次相关实际记录。"
    return first


def observation_load_label(row):
    from healthzip.analytics.report_observations import load_label

    return load_label(row.get("load"), row.get("load_unit"), row.get("load_basis"))


def record_sections(records):
    """An ordered, reversible partition. The source row numbers use the same order."""
    from itertools import groupby

    sections = {"current": "本周实绩", "comparison": "本周判断用到的历史", "context": "其余历史记录"}
    for group, rows in groupby(records, key=lambda p: p.get("record_group")):
        yield sections.get(group, "关键记录"), list(rows)


def _record_table(summary):
    lines = []
    count = 0
    for label, rows in record_sections(summary["records"]):
        if label == "其余历史记录":
            lines += ["", "<details><summary>其余历史记录</summary>"]
        lines += ["", "### " + label, "", "|行|日期与时刻|动作／工作组位|负荷原值|实际值|自报 RIR|",
                  "|---|---|---|---|---|---|"]
        for p in rows:
            count += 1
            when = p["date"] + " " + p["local_time"]
            actual = (number(p["value"]) + " " + outcome_unit_label(p["unit"])
                      if p["value"] is not None else "未记录")
            name = p["display_exercise"].replace("|", r"\|").replace("\n", " ")
            lines.append(f"|{count}|{when}|{name}／{p['set_position']}|{observation_load_label(p)}|"
                         f"{actual}|{rir_label(p)}|")
        lines.append("")
        if label == "其余历史记录":
            lines += ["</details>", ""]
    return lines


def observation_summary_lines(summary):
    """The signed brief is also the opening of the standalone download."""
    if not summary.get("brief"):
        return _legacy_summary_lines(summary)
    brief, coverage = summary["brief"], summary["coverage"]
    opening = "## 本周判断 · " + summary["period_label"] if summary.get("period") == "week" else "## 本月判断"
    weekly = summary.get("period") == "week"
    groups = [*summary["targets"], *summary.get("action_groups", ())]
    if weekly and not groups and not summary["actions"]:
        return ["### " + opening[3:], "", brief["finding"], brief["body"], "",
                "### 下一步", "", brief["action"], brief["safety"], brief["update"],
                *("- " + item for item in summary["body"] if item != brief["body"]), *_record_table(summary)]
    from .work_inventory import inventory_lines, progress_lines

    lines = [opening, "", *inventory_lines(summary), "", brief["finding"], "", brief["body"], "",
             "## 下一步", "", brief["action"], brief["safety"], brief["update"], ""]
    if not summary["targets"]:
        # The five existing report sections remain intact for ordinary records.
        lines = ["#" + line if line.startswith("## ") else line for line in lines]
    if weekly:
        if nights := coverage.get("distinct_main_sleep_nights"):
            lines.append(f"本周实绩涉及 {nights} 个不同主睡眠夜。")
        if paired := summary.get("comparison_sleep_nights"):
            lines.append(f"首屏对照共用 {paired} 个不同主睡眠夜，多个动作同晚只计一次。")
    lines.extend((summary.get("overall_review") or {}).get("reading", ()))
    lines += ["", "<details>", "<summary>各组下一步与逐项限制</summary>", ""]
    if summary["actions"]:
        # Pending anchors already covered in the opening stay in the appendix.
        actions = [a for a in summary["actions"] if not (
            not weekly and a.get("prior_observation") and a["status"] == "awaiting_observation"
            and a.get("plan_status") == "not_selected" and not a.get("baseline_revision_change")
            and not a.get("historical_additions") and not a.get("receipt_revisions")
            and not a["prior_observation"].get("separate_actual"))]
        scopes = (summary.get("graph") or {}).get("scopes", ())
        primary = scopes[0].get("highlight") if not weekly and len(scopes) == 1 else None
        if primary:
            # Reorder the download only. Signed action and evidence indexes
            # remain in their original order for the other reading surfaces.
            actions.sort(key=lambda a: a["series_id"] != primary["series_id"])
        shared = bool(len(actions) > 1 and all(
            a.get("plan_status") == "not_selected" and not a.get("plan") for a in actions))
        if shared:
            lines.extend([_NO_PLAN, ""])
        for action in actions:
            if action.get("display_exercise") == f"{action['exercise']}（第 {action['set_position']} 组）":
                action = dict(action, display_exercise=None)
            lines.append("- " + observation_action_reading(action, shared_plan_note=shared))
        lines.append("历史高点和自报余力不自动成为计划目标。未安排的动作不额外加练。")
    lines += ["", "</details>", ""]
    if summary["targets"]:
        lines += ["", "## 任务表现与训练负担", "",
                  f"本期 {coverage['sessions']} 场、{coverage['recorded_work_sets']} 个已记录工作组。"
                  "工作组数不等于局部有效组数，也不能单独说明耐受情况。"]
    lines += ["", *progress_lines(summary)]
    scopes = (summary.get("graph") or {}).get("scopes", ())
    compact = {scope["target_id"] for scope in scopes
               if not weekly and scope.get("progress") and (
                   scope.get("composed") or scope.get("synthesis") == "progress" and (
                       all(item["missing"] for item in scope["progress"])
                       or all(item["kind"] in {"load", "slots"} for item in scope["progress"])
                       or all(len(row["refs"]) == 1 for row in scope["rows"])))}
    limits = defaultdict(list)
    for target in groups:
        if target["target_id"] in compact:
            # Original per-set values and evidence follow in the appendix.
            # Composed tasks above already name the affected positions and limitations.
            limits[target["limitation"]].append(target["label"])
            continue
        lines += ["", "### " + (target["label"] if weekly else target.get("headline", target["label"])), ""]
        if not (target["conclusion"] in brief["finding"] if weekly else target.get("conclusion_in_brief")):
            lines.append(target["conclusion"])
        lines += [*("- " + line for line in target["findings"]), target["limitation"]]
    for text, affected in limits.items():
        lines += ["", ("、".join(affected) + " · " if len(groups) > 1 else "") + text]
    if summary["body"]:
        lines += ["", "### 身体背景" if not summary["targets"] else "## 身体背景",
                  "", *("- " + s for s in summary["body"])]
    lines += ["", "<details>", "<summary>逐组事实与原值</summary>", ""]
    if weekly:
        return [*lines, *_record_table(summary), "", "</details>"]
    if nights := coverage.get("distinct_main_sleep_nights"):
        lines.append(f"共 {nights} 个不同主睡眠夜。关联多个动作不增加独立夜晚数。")
    if summary.get("action_groups"):
        return [*lines, *_record_table(summary), "", "</details>"]
    lines += ["", "## 关键记录", "", "|日期|动作／工作组位|负荷原值|实际值|自报 RIR|", "|---|---|---|---|---|"]
    for p in summary["records"]:
        when = p["date"] + " " + p["local_time"]
        actual = number(p["value"]) if p["value"] is not None else "未记录"
        if p["unit"] != "repetitions":
            actual += " " + outcome_unit_label(p["unit"])
        lines.append(f"|{when}|{p['display_exercise']}／{p['set_position']}|{observation_load_label(p)}|"
                     f"{actual}|{rir_label(p)}|")
    return [*lines, "", "</details>"]


def observation_reference_lines(summary):
    """Keep revisions and paired evidence independently locatable offline."""
    from .report_attempts import restriction

    if not summary.get("brief"):
        return []
    lines = ["### 关键记录来源（按表中顺序）", ""] if summary["records"] else []
    index = {}
    sources = {}
    for attempt in summary.get("stopped_sets", ()):
        lines.append(
            f"- 中止组 · {attempt['occurred_at']} · 原组 {attempt['set_uuid']} · 修订 {attempt['revision']}"
            f" · {attempt['actual_label']} · {observation_load_label(attempt)} · {attempt['status']}"
            f" · 原因代码 {attempt.get('raw_stop_reason') or 'unknown'} · 自报 RIR {rir_label(attempt)}"
        )
    for i, p in enumerate(summary["records"], 1):
        index[p["id"]] = i
        rest = "休息未记录" if p["rest_seconds"] is None else f"休息 {number(p['rest_seconds'])} 秒"
        status = restriction(p)
        lines.append(f"- {i} · {p['occurred_at']} · 原组 {p['id']} · 修订 {p['revision']} · {rest}"
                     + (f" · {status}" if status else "")
                     + (" · 比较受限" if not p["comparison_eligible"] else ""))
        for obs in [*(p["sleep"] or []), *(p["physiology"] or [])]:
            refs = tuple(obs.get("record_refs") or [obs.get("record_ref")])
            sources.setdefault(refs, obs)
    review = summary.get("body_review", {})
    late = defaultdict(list)
    for ref, mark in (summary.get("graph") or {}).get("marks", {}).items():
        for note in mark.get("late_observations", ()):
            late[note].append(str(index[ref]))
    for note, rows in late.items():
        lines.append(f"- 第 {'、'.join(rows)} 行 · {note}")
    for item in [*review.get("retrospective", ()), *review.get("other_sleep", ())]:
        positions = "、".join(str(index[ref]) for ref in item["refs"])
        lines.append(f"- 第 {positions} 行 · {item['reading']} · " + " · ".join(item["sources"]))
    from .report_graph import graph_lines
    lines.extend(graph_lines(summary.get("graph"), summary.get("period")=="week"))
    publications = {}
    for action in summary["actions"]:
        prior = action.get("prior_observation")
        if not prior:
            continue
        followup = action.get("followup") or {}
        revision = action.get("baseline_revision_change") or {}
        new = action.get("new_actuals") or followup.get("points") or []
        old_path=[pt for pt in followup.get("history", prior.get("history", ())) if pt["id"] not in {p["id"] for p in new}]
        source = prior["source_id"], prior["cutoff_time"], prior.get("signed_at"), prior.get("observed_end")
        is_new = source not in publications
        number_id = publications.setdefault(source, len(publications) + 1)
        lines += ["", f"### {action['exercise']}第 {action['set_position']} 个工作组 · 跨期核对（签发 {number_id}）", ""]
        if is_new:
            lines.append(f"上次签发 {prior['source_id']} · 资料截止 {prior['cutoff_time']}")
            if prior.get("signed_at"):
                lines.append(f"上次实际签发 {prior['signed_at']} · 统计观察截至 {prior.get('observed_end') or '未载明'}")
        origin = prior.get("origin") or {}
        if origin:
            lines.append(f"最初关注 {origin['source_id']} · 签发 {origin.get('issued_at') or '未载明'} · 截止 {origin['cutoff_time']}")
        for role, point in [("原问题前值", origin.get("preceding_record")), ("原问题起点", origin.get("baseline")),
                            *((label, c[k]) for c in action.get("receipt_revisions", ())
                              for k, label in (("previous", "后续实绩原版"), ("current", "后续实绩订正"))),
                            ("上次依据", prior["baseline"]), ("已停用", prior.get("retired_baseline")),
                            ("本次订正", revision.get("current")), ("此前高点", followup.get("prior_higher_record")),
                            ("上次之前", followup.get("preceding_record")), *(("此前已见", p) for p in old_path),
                            *(("新增实绩", p) for p in new)]:
            if point:
                actual = ("未记录" if point.get("value") is None else
                          f"{number(point['value'])} {outcome_unit_label(point.get('unit') or 'repetitions')}")
                lines.append(f"- {role} · {point.get('occurred_at') or point['date']} · {actual} · "
                             f"原组 {point['id']} · 修订 {point['revision']}"
                             + (f" · 此版可见 {point['available_at']}" if point.get("available_at") else ""))
    if sources:
        lines += ["", "### 身体记录来源与配对", ""]
        for refs, obs in sources.items():
            protocol = obs.get("protocol") or obs.get("source_protocol") or []
            source = " / ".join(str(x) if x else "未记录" for x in protocol) or "量表与协议待核对"
            revision = obs.get("revision") or "、".join(r.get("revision_sha256", "") for r in obs.get("revisions", []))
            lines.append(f"- {'、'.join(map(str, refs))} · {source} · 修订 {revision or '未记录'} · "
                         f"观测 {obs.get('ended_at') or obs.get('observed_at')} · 到达 {obs.get('available_at') or '未知'}")
        for item in summary["evidence"]:
            if item["role"] == "body":
                refs = " → ".join("、".join(map(str, group)) for group in item["body_refs"])
                left, right = item["refs"]
                lines.append(f"- {item['text']} · 第 {index[left]} → {index[right]} 行 · {refs}")
    return lines


def _legacy_load_label(row):
    if row.get("load_basis") == "bodyweight_no_external":
        return "徒手／无外加负荷"
    if row.get("load") is None:
        return "负荷未记录"
    basis = {"external_total_kg": "合计外重", "per_dumbbell_kg": "每只", "plates_per_side_kg": "每侧片重",
             "machine_setting": "器械刻度", "assistance_setting": "助力刻度"}.get(row.get("load_basis"), "")
    return f"{basis}{number(row['load'])} {row.get('load_unit') or '单位未记录'}"


def _legacy_summary_lines(summary):
    """Shared brief export/UI prose; full references stay in the frozen summary."""
    lines = ["## 本月判断", ""]
    if summary.get("last_training_date"):
        lines.append(f"实际训练记录截至 {summary['last_training_date']}；统计窗口完整不表示每天都有记录。")
    coverage = summary["coverage"]
    lines.append(f"本期 {coverage['sessions']} 场、{coverage['recorded_work_sets']} 个已记录工作组；不换算为局部肌肉有效组。")
    for target in summary["targets"]:
        lines += ["", f"### {target['label']}", "", "- " + target["findings"][0]]
        folded = len(summary["targets"]) > 1 and len(target["findings"]) > 1
        if folded:
            lines += ["", "<details>", f"<summary>{target['label']}的其他动作变化与范围</summary>", ""]
        lines += [*("- " + s for s in target["findings"][1:]), target["limitation"]]
        if folded:
            lines += ["", "</details>"]
    lines += ["", "## 身体背景", "", *("- " + s for s in summary["body"])]
    if not summary["body"]:
        lines.append("本期没有足以配对的身体记录；缺失不等于状态正常。")
    lines += ["", "## 下一步", "", *("- " + line for line in (summary.get("overall_review") or {}).get("reading", ())),
              *("- " + observation_action_reading(a) for a in summary["actions"])]
    if summary["actions"]:
        lines += ["", "训练当天感受接近平常、无相关不适且热身无明显异常时，在已有计划和规则内观察；"
                  "明显疲劳或热身异常时按已有调整规则处理，没有合法数值候选就不给减量比例；"
                  "动作不适时不为复测继续该任务。状态未知先核对，本场未安排相关动作则保留待观察。",
                  "分别更新各动作：回升增加回升事实，持平不等于恢复，继续减少增加下行记录；"
                  "只记录一项只更新一项，条件改变后回升不能单独证明调整有效。"]
    lines += [f"身体配对包含 {coverage.get('distinct_main_sleep_nights', 0)} 个不同主睡眠夜，关联多个动作不增加独立夜晚数。"]
    lines += ["", "## 关键记录", "", "|日期|动作／工作组位|负荷原值|实际值|自报 RIR|", "|---|---|---|---|---|"]
    for p in summary["records"]:
        lines.append(f"|{p['date']}|{p['exercise']}／{p['set_position']}|{_legacy_load_label(p)}|"
                     f"{number(p['value'])}|{rir_label(p)}|")
    return lines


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


def sleep_window_label(row):
    """Keep pretraining availability separate from the issued retrospective total."""
    total = row.get("sleep_24h_observed_minutes")
    if total is None:
        return "未单列总量"
    known = row.get("sleep_24h_known_minutes")
    timing = f"练前已知 {known:g} 分钟" if known is not None else "练前已知量无法核实"
    timing += f"。截止回看 {total:g} 分钟（同来源，含所选片段）"
    if row.get("sleep_24h_timing_unknown"):
        timing += "，部分记录的可见时点未知"
    elif known is not None and total != known:
        before = {r["revision_sha256"] for r in row["sleep_24h_known_revisions"]}
        after = {r["revision_sha256"] for r in row["sleep_24h_observed_revisions"]}
        difference = total - known
        timing += (f"，含事后补入 {difference:g} 分钟" if difference > 0 and before < after
                   else f"，事后修订净变化 {difference:+g} 分钟")
    return timing


def sleep_confirmation_label(row, timezone_name):
    """Keep the observation clock distinct from an explicit user's save."""
    from healthzip.analytics.display_format import local_timestamp

    declaration = row.get("sleep_declaration") or {}
    if not declaration:
        return "未保存人工确认；主睡眠身份见原来源"
    timing = ("训练前确认" if row.get("sleep_confirmation_known_before_training") is True else
        "事后确认" if row.get("sleep_confirmation_known_before_training") is False else "确认先后未知")
    return timing + "；保存于 " + local_timestamp(confirmation_time(declaration), timezone_name)


def sleep_declaration_label(audit, timezone_name):
    """Read the frozen validator receipt, without inferring status from prose."""
    from healthzip.analytics.display_format import local_timestamp

    prefix = str(audit.get("attribution_date") or "该晚") + " 主睡眠选择："
    at = local_timestamp(confirmation_time(audit), timezone_name)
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
    if item.get("measurement_mode", "repetitions") != "repetitions":
        return within_period_outcome(_current_comparable_points(item), item.get("unit"))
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


def _current_comparable_points(item, *, include_ties=False):
    periods = item.get("periods") or []
    if not periods:
        return []
    period = periods[-1]
    start, end = period["start"], period.get("observed_end") or period["end"]
    return [point for point in item.get("points", [])
        if (point.get("comparison_eligible")
            or (include_ties and "ambiguous_time" in point.get("comparison_limitations", ())))
        and (instant(start) <= instant(point["occurred_at"]) < instant(end) if point.get("occurred_at")
            else start[:10] <= point["date"] <= end[:10])]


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


def strength_findings(series):
    """Pool presentation only; original set trajectories remain independent."""
    findings = []
    for items in strength_groups(series):
        first = items[0]
        exercise = first["exercise"]
        unit = outcome_unit_label(first.get("unit") or "次")
        outcome = {"s": "时长", "m": "距离"}.get(first.get("unit"), "次数")
        if tempo := (first.get("protocol") or {}).get("tempo"):
            exercise += f"（节奏 {tempo}）"
        changes = [(item.get("comparison") or {}).get("difference") for item in items]
        signs = {0 if value == 0 else 1 if value > 0 else -1 for value in changes if value is not None}
        changed = [(item, change) for item, change in zip(items, changes) if change not in (None, 0)]
        if (len(items) > 1 and len(changed) == 1 and all(value is not None for value in changes)):
            item, change = changed[0]
            unchanged = "、".join(str(member["position"]) for member in items if member is not item)
            prefix = (f"{exercise}只有第 {item['position']} 组{'多' if change > 0 else '少'}了 {number(abs(change))} {unit}，"
                f"第 {unchanged} 组持平。")
        elif len(signs) > 1:
            detail = "；".join(f"原第 {item['position']} 组" + (
                f"比上期{'增加' if change > 0 else '减少' if change < 0 else '持平'} {number(abs(change))} {unit}"
                if change is not None else "缺少上期可比记录") for item, change in zip(items, changes))
            prefix = exercise + "各组变化分化：" + detail + "。"
        elif len(items) > 1 and len(signs) == 1 and all(value is not None for value in changes):
            direction = {1: "增加", -1: "减少", 0: "持平"}[next(iter(signs))]
            prefix = f"{exercise}的 {len(items)} 个可比原组位{outcome}均{direction}。"
        else:
            prefix = exercise + "。"
        if signs:
            prefix = "按同期代表值，" + prefix + "数值变化不代表同等执行条件下的表现变化。"
        candidates = _current_comparable_points(first, include_ties=True)
        if candidates and all(p.get("occurred_at") for p in candidates):
            candidates.sort(key=lambda p: instant(p["occurred_at"]))
        latest = candidates[-1:]
        if latest and latest[0].get("occurred_at"):
            at = instant(latest[0]["occurred_at"])
            latest = [p for p in candidates if p.get("occurred_at") and instant(p["occurred_at"]) == at]
        comparison = first.get("comparison") or {}
        current = comparison.get("current")
        change = comparison.get("difference")
        basis = load_basis_text(first.get("load_basis"), compact=True)
        load_value = latest[0].get("recorded_load") if latest else None
        load_unit = latest[0].get("recorded_unit") if latest else None
        if load_value is None and latest:
            load_value, load_unit = latest[0].get("load", first.get("load")), latest[0].get("unit")
        load = ("徒手／无外加负荷，" if first.get("load_basis") == "bodyweight_no_external" else
            f"{basis} {number(load_value)} {load_unit or '单位未记录'}，" if load_value is not None else "")
        if first.get("load_basis") == "machine_setting" and load_unit == "level" and load_value is not None:
            load = f"第 {number(load_value)} 档，"
        delta = f"（较上期{'+' if change > 0 else ''}{number(change)}）" if change is not None else "（缺少上期配对）"
        count = (first.get("periods") or [{}])[-1].get("session_count", 0)
        if latest and (len(latest) > 1 or "ambiguous_time" in latest[0].get("comparison_limitations", ())):
            values = _parallel_values(latest, unit)
            description = f"同刻记录 {values}" if len(latest) > 1 else f"记录 {values}，同刻另有其他负荷记录"
            actual = (f"原第 {first['position']} 组：{load}{latest[0]['date']} {description}，"
                      "先后不明，不能指定唯一末次。")
            findings.append(prefix + actual)
            continue
        if latest and current is not None:
            if count == 1:
                actual = f"代表原第 {first['position']} 组：{load}RIR {rir_label(latest[0])}；本期 {number(current)} {unit}{delta}，记录 1 场。"
            else:
                actual = (f"代表原第 {first['position']} 组：{load}本期场次代表值 {number(current)} {unit} / {count} 场{delta}；"
                    f"最近实际 {latest[0]['date']} 为 {number(latest[0]['value'])} {unit}、RIR {rir_label(latest[0])}。")
        else:
            actual = "本期缺少可唯一比较的原组；实际日期与原值仍保留。"
        earlier_ties = [p for p in candidates if "ambiguous_time" in p.get("comparison_limitations", ())]
        if latest and earlier_ties:
            tied_at = instant(earlier_ties[-1]["occurred_at"])
            tied = [p for p in earlier_ties if instant(p["occurred_at"]) == tied_at]
            history = f"{tied[0]['date']} 同刻记录 {_parallel_values(tied, unit)}，先后不明"
            actual = (f"原第 {first['position']} 组，{load}最近实际 {latest[0]['date']} 为 "
                      f"{number(latest[0]['value'])} {unit}。{history}，不能跨过并列记录推断末次变化。")
            findings.append(prefix + actual)
            continue
        findings.append(prefix + actual + _strength_context(first))
    return findings


def strength_record_order(series):
    """Break reading ties by actual time before using a store-specific identity."""
    times = (instant(point["occurred_at"]) for point in series["points"] if point.get("occurred_at"))
    first = min(times, default=None)
    return (first is None, first, series.get("exercise_id") or "", series.get("position") or 0,
            str(series.get("load")), series["series_id"])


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
        item = min(strength, key=lambda row: (row.get("position") != 1, strength_record_order(row)))
        outcome = {"s": "时长", "m": "距离"}.get(item.get("unit"), "次数和实际 RIR")
        return f"下次{item['exercise']}时，核对相同负荷与原组位的{outcome}；现有共同记录不足以提出更具体的线索。", {
            "fact_id": item["series_id"], "kind": "training_record", "series_ids": [item["series_id"]],
            "record_refs": [ref for point in item["points"] for ref in point["record_refs"]],
            "session_ids": list(dict.fromkeys(point["session_id"] for point in item["points"]))}
    if body:
        item = body[0]
        return f"下期核对{item['title']}的同来源日期、完整日覆盖与测量条件。", {
            "fact_id": item["series_id"], "kind": "body_record", "series_ids": [item["series_id"]], "session_ids": []}
    return "下期先核对当前范围与已导入记录日期，补充缺少的实际记录。", {"kind": "coverage_gap", "session_ids": []}
