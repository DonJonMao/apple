"""Short, frozen local readings. Raw values never grant plan or candidate authority."""

from collections import Counter, defaultdict

from healthzip.analytics.report_observations import load_label
from healthzip.science.contracts import instant

from .ontology import muscle_target_registry

VERSION = "pretraining-reading-1"
_UNITS = {"repetitions": "次", "s": "秒", "m": "米"}
_SIDE = {"left": "左侧", "right": "右侧"}


def _unit(key):
    return _UNITS.get(key, key or "")


def _track_phrase(track):
    """Use the shared run boundaries, including a flat end or a reversal."""
    if track["direction"] == "insufficient":
        return "暂不可比"
    summary = track["qualified_segment"]
    last = summary["recent_direction"]
    ordinary_reps = track["measurement_mode"] == "repetitions" and track["load_basis"] != "assistance_setting"
    if last == "level":
        return "持平" if summary["pattern"] == "recorded_equal" else "末两次持平"
    if not ordinary_reps:
        quantity = {"s": "时长", "m": "距离"}.get(track["unit"], "次数")
        return quantity + ("末次增加" if last == "rise" else "末次减少")
    if summary["records"] == 2:
        return "较上次同条件多" if last == "rise" else "较上次同条件少"
    if summary["pattern"] == "fluctuating":
        turns = [run["direction"] for run in summary["runs"] if run["direction"] != "level"]
        if len(turns) == 2:
            return "先升后回落" if last == "fall" else "先降后回升"
        return "波动后末次回落" if last == "fall" else "波动后末次回升"
    if len(summary["recent"]) == 1:
        return "末次回落" if last == "fall" else "末次增加"
    return "提高" if last == "rise" else "回落"


def _exercise_phrase(tracks):
    eligible = [t for t in tracks if t["direction"] != "insufficient"]
    if not eligible:
        return "暂不可比"
    phrases = {_track_phrase(t) for t in eligible}
    if len(phrases) > 1:
        return "组位分化" if len({t["position"] for t in eligible}) > 1 else "不同条件表现分化"
    phrase, = phrases
    if len(eligible) < len(tracks):
        return "部分条件下" + phrase
    return phrase


def _primary(tracks):
    """Prefer the declining position, then the earliest work position in the plan."""
    candidates = [t for t in tracks if t["direction"] != "insufficient"]
    if not candidates:
        candidates = [t for t in tracks if "review_physical_condition_incompatible" not in t["comparison_limitations"]] or tracks
    falling = [t for t in candidates if t["qualified_segment"]["recent_direction"] == "fall"]
    return min(falling or candidates, key=lambda t: (t["position"], -instant(t["points"][-1]["occurred_at"]).timestamp()),
               default=None)


def _sequence(track):
    if not track:
        return "尚无工作组记录"
    points = track["points"]
    if points[-1].get("target_change"):
        return "末次归属已更正，不再用于这个部位的比较"
    if any(p.get("ambiguous") for p in points[-3:]):
        return "同时记录或同场实例无法区分，先核对原组"
    strict = track["direction"] != "insufficient"
    recent = (points[track["qualified_start"]:] if strict else points)[-3:]
    same_day = len({p["date"] for p in recent}) < len(recent)
    values = []
    for point in recent:
        value = f"{point['value']:g}" if point["value"] is not None else "未记录"
        when = point["date"][5:] + " " + point["local_time"] + " " if same_day else ""
        values.append(when + value)
    text = _SIDE.get(points[-1].get("side"), "") + "、".join(values) + " " + _unit(track["unit"])
    if same_day:
        text += "（含同日不同场）"
    if not strict:
        reasons = track["comparison_limitations"]
        if "outcome_series_observation_restricted" in reasons:
            return text + "，有不适或质量限制，不作严格对照"
        if "review_training_protocol_incompatible" in reasons or "review_physical_condition_incompatible" in reasons:
            return text + "，尚未确认执行条件一致"
        if "review_interrupted_sequence" in reasons:
            return text + "，顺序或前序条件改变，分开核对"
        return text + "，可比训练日不足"
    if track["qualified_start"]:
        return text + "，仅看最近可比段"
    return text


def _exercise_reading(tracks):
    primary = _primary(tracks)
    phrase = _exercise_phrase(tracks)
    if primary and "分化" not in phrase:
        variants = [t for t in tracks if t["position"] == primary["position"]
                    and t["points"][-1]["side"] == primary["points"][-1]["side"]]
        if len(variants) > 1:
            ordered = sorted(((p, t) for t in variants for p in t["points"]), key=lambda pair: instant(pair[0]["occurred_at"]))
            if any(p.get("ambiguous") for p, _ in ordered[-3:]):
                return "暂不可比", "同时记录或同场实例无法区分，先核对原组"
            details = []
            for p, track in ordered[-3:]:
                load = load_label(p["recorded_load"], p["recorded_unit"], track["load_basis"])
                value = f"{p['value']:g} {_unit(track['unit'])}" if p["value"] is not None else "未记录"
                details.append(f"{load} {value}")
            last_track = ordered[-1][1]
            latest = _track_phrase(last_track)
            return "条件有变，" + latest, "、".join(details) + "，只对照相邻同条件原组"
    if "分化" in phrase:
        groups = [t for t in tracks if t["direction"] != "insufficient"]
        details = []
        for track in sorted(groups, key=lambda t: t["position"]):
            point = track["points"][-1]
            label = f"第 {track['position']} 组" if phrase == "组位分化" else load_label(
                point["recorded_load"], point["recorded_unit"], track["load_basis"])
            details.append(f"{label} {_sequence(track)}")
        return phrase, "，".join(details)
    return phrase, _sequence(primary)


def _recent_reading(action, repeated):
    tracks = action["comparison_trajectories"]
    side = action["condition"].get("side")
    if side in _SIDE:
        tracks = [t for t in tracks if t["points"][-1].get("side") == side]
    if repeated:
        direct = [t for t in tracks if "review_physical_condition_incompatible" not in t["comparison_limitations"]]
        matching = [t for t in direct if t["training_protocol"] == (action["condition"].get("reference_protocol") or {})]
        tracks = matching or direct
    primary = _primary(tracks)
    phrase, detail = _exercise_reading(tracks)
    if primary and "分化" not in phrase and "条件有变" not in phrase:
        latest = primary["points"][-1]
        load = load_label(latest["recorded_load"], latest["recorded_unit"], primary["load_basis"])
        detail = f"{load}，第 {primary['position']} 组，{detail}"
    # When the plan repeats an exercise with different equipment or tempo,
    # each instance gets its own compatible records. Other conditions remain
    # available under the full signed comparison tracks.
    matched = [t for t in tracks if not {"review_training_protocol_incompatible",
               "review_physical_condition_incompatible"}.intersection(t["comparison_limitations"])]
    records = sorted(({**p, "load_basis": t["load_basis"], "series_id": t["series_id"],
                       "equipment_instance_id": t["equipment_instance_id"]}
                      for t in matched or tracks for p in t["points"]), key=lambda p: instant(p["occurred_at"]))
    return {"headline": f"{action['exercise_name']}｜{phrase}", "brief": detail,
            "instance_id": action["instance_id"], "target_ids": action["goals"]["muscle_target_ids"],
            "focus_position": primary["position"] if primary else None, "records": records,
            "recent_direction": primary["qualified_segment"]["recent_direction"] if primary else None}


def _target_reading(target, label):
    rows = target["exercises"]
    total, count = len(rows), target["comparable_exercise_count"]
    directions = {exercise["direction"] for exercise in rows} - {"insufficient"}
    direction = next(iter(directions)) if len(directions) == 1 else "mixed" if directions else "insufficient"
    texts, phrases = defaultdict(list), defaultdict(list)
    for row in rows:
        phrase, detail = _exercise_reading(row["tracks"])
        planned = set(row["planned_sides"]) & _SIDE.keys()
        measured = {t["points"][-1].get("side") for t in row["tracks"]} & planned
        if len(planned) > 1 and len(measured) == 1:
            phrase = _SIDE[next(iter(measured))] + phrase + "，" + _SIDE[next(iter(planned - measured))] + "未测"
        texts[detail].append(row["exercise_name"])
        if row["direction"] != "insufficient":
            phrases[phrase].append(row["exercise_name"])
    brief = "。".join("、".join(names) + " " + text for text, names in texts.items())
    if not count:
        title = "先看最近实绩，条件待核对" if target["historical_exercise_count"] else "尚无可比训练"
    elif count == total and count > 1 and len(phrases) == 1:
        title = f"{count} 项动作都{next(iter(phrases))}"
    else:
        prefix = f"{total} 项中 {count} 项可比，" if count < total else ""
        if len(phrases) > 1:
            prefix += "动作分化，"
        title = prefix + "，".join("、".join(names) + phrase for phrase, names in phrases.items())
    return {"headline": f"{label}｜{title}", "brief": brief, "direction": direction}


def attach_local_readings(actions, performance):
    labels = {row["target_id"]: row["label_zh"] for row in muscle_target_registry()["entities"]}
    instances = Counter(action["exercise_id"] for action in actions)
    for action in actions:
        action["recent_reading"] = _recent_reading(action, instances[action["exercise_id"]] > 1)
    for target in performance["targets"]:
        target.update(_target_reading(target, labels.get(target["target_id"], "当前目标")))


def _distinct_observations(entries):
    seen = set()
    for entry in entries:
        for observation in entry.get("observation_actions", ()):
            prior = observation.get("prior_observation") or {}
            original = prior.get("baseline") or observation["baseline"]
            identity = (original["id"], original["revision"], observation["condition_key"])
            if identity not in seen:
                seen.add(identity)
                yield observation


def _followup(observation, *, distinguish=False):
    status = observation["status"]
    name = observation["exercise"]
    if distinguish or observation["set_position"] > 1:
        name += f"第 {observation['set_position']} 个工作组"
    context = {
        "not_scheduled": "，本场未安排，不加练",
        "group_not_scheduled": "，本场未安排，不为复测加组",
        "ambiguous_instances": "，本场有多个同名动作，先核对是哪一个",
    }.get(observation.get("plan_status"), "")
    if status in {"baseline_ineligible", "new_record_ineligible", "baseline_not_in_current_evidence"}:
        return name + "原组或新记录受限，暂不比较" + context
    if observation.get("interrupted"):
        return name + "中途更换过条件，回到原条件后另行观察" + context
    if update := observation.get("followup"):
        values = [update["before"], *(p["value"] for p in update["points"])]
        load = load_label(observation["recorded_load"], observation["recorded_load_unit"],
                          (observation.get("comparison_condition") or {}).get("load_basis"))
        unit = _unit(update["from_ref"].get("unit"))
        text = f"{name} {load} " + "→".join(f"{v:g}" for v in values) + " " + unit
        if status == "observed_under_changed_conditions":
            text += "，执行条件已变"
        elif status == "descriptive_difference":
            text += "，仅对照实绩"
        elif status == "observed_rise" and (update.get("preceding_record") or {}).get("value", values[0]) > values[0]:
            text += "，一次回升仍需观察"
        return text + context
    if context or observation.get("plan_status") == "not_selected":
        return name + "待观察" + context
    return name + ("新条件另记，原条件待观察" if status == "incompatible_conditions" else "还没有新实绩，待观察")


def _plan_change(observation):
    changes = observation.get("plan_condition_changes") or []
    if "load_value" in changes:
        planned = observation["plan"]["targets"]["sets"][observation["set_position"] - 1]
        label = load_label(planned["load_value"], planned.get("load_unit"), planned.get("load_basis"))
        return f"计划改为{label}，不接续原负荷。"
    if "exercise_position" in changes:
        return "本场动作顺序已变，先核对前序安排。"
    return "器械或执行条件有变，按新条件另记。"


def _today_action(action, changed, position):
    name = action["exercise_name"]
    check = action.get("local_applicability") or {}
    status = check.get("status")
    limitations = list(dict.fromkeys([*check.get("limitations", ()), *check.get("pending", ())]))
    plan = _plan_change(changed) if changed else ""
    if limitations or status in {"restricted", "fatigue"} or check.get("candidate_permitted") is False:
        flagged = "、".join(limitations) or {"restricted": "相关不适", "fatigue": "明显疲劳"}.get(status, "局部状态待确认")
        return f"{name}，{flagged}。先处理当天状态，不为复测追次数。{plan}"
    if not any(row.get("target") and row["set_uuid"] in action["plan_work_set_ids"] for row in action["original_plan"]):
        return f"{name}尚未选定工作组计划，先核对状态与安排，按实际记录，不为复测加组。"
    if status != "conditional":
        first = f"{name}，先核对疲劳、不适和热身反应。"
        if plan:
            return first + plan
        if not action["recent_reading"]["recent_direction"]:
            return first + "按本场安排记录实绩和休息，确认执行条件。"
        recent = action["recent_reading"]
        declining = (recent["recent_direction"] == "fall" and position == recent["focus_position"]
                     and position <= len(action["plan_work_set_ids"]))
        return first + ("状态如常再按计划记录，看是否仍回落。" if declining else "状态如常再按计划观察能否保持。")
    return f"今天先看{name}。{plan}热身正常且状态未变时，按计划记实绩，不追历史次数。"


def today_reading(facts, window_days):
    """Select a planned instance by safety, changed conditions and unresolved questions."""
    actions = facts["actions"]
    if not actions:
        return {}
    observations = list(_distinct_observations(facts.get("muscle_judgments", ())))
    issues = [o for o in observations if o.get("prior_observation")]
    changes = {o["plan"]["instance_id"]: o for o in observations if o["plan_status"] == "conditions_changed"}
    waiting = {o["plan"]["instance_id"] for o in issues if o["status"] == "awaiting_observation" and o.get("plan")}

    def priority(action):
        check = action.get("local_applicability") or {}
        identity = action["instance_id"]
        return (check.get("status") != "restricted", check.get("candidate_permitted") is not False,
                check.get("status") != "fatigue", not check.get("limitations"), identity not in changes, identity not in waiting,
                action["recent_reading"]["recent_direction"] != "fall", action["position"])

    focus = min(actions, key=priority)
    identity = focus["instance_id"]
    target = next((target for target in facts["target_performance"]["targets"]
                   if target["target_id"] in focus["goals"]["muscle_target_ids"]), None)
    local = target or focus["recent_reading"]
    changed = changes.get(identity)
    primary = changed or next((o for o in issues if (o.get("plan") or {}).get("instance_id") == identity), None)
    position = primary["set_position"] if primary else focus["recent_reading"]["focus_position"]
    ordered = sorted(issues, key=lambda o: (not o.get("followup"), (o.get("plan") or {}).get("position", 0), o["set_position"]))
    counts = Counter(o["exercise_id"] for o in ordered)
    history = "。".join(_followup(o, distinguish=counts[o["exercise_id"]] > 1) for o in ordered)
    brief = "" if history else f"近 {window_days} 天，{local['brief']}。"
    if history:
        history += "。"
    return {"version": VERSION, "headline": local["headline"], "brief": brief, "followup": history,
            "action": _today_action(focus, changed, position),
            "instance_id": identity, "set_position": position, "target_id": target["target_id"] if target else None,
            "source_question_ids": list(dict.fromkeys(o["prior_observation"]["source_id"] for o in ordered))}
