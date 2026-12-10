"""Carry a frozen finding into the next cutoff-visible training review."""
from __future__ import annotations

from collections import defaultdict
from json import dumps, loads

from healthzip.analytics.muscle_task_evidence import MATCH_FIELDS
from healthzip.science.contracts import finite, instant

VERSION = "monthly-observation-1"
_PHYSICAL = ("definition_version", "measurement_mode", "equipment_instance_id", "equipment_type", "settings",
             "side", "rom_protocol", "repetition_semantics", "symmetric_loading", "implement_count",
             "effective_bar_mass_kg", "assistance_method", "variant_id")
_DETAIL = tuple(field for field in MATCH_FIELDS if field in {"exercise_position", "prior_completed_work_sets",
                "rir", "rir_interval", "rpe", "rpe_scale", "rest_seconds"})
_LABELS = {"definition_version": "动作版本", "measurement_mode": "记录方式", "equipment_instance_id": "器械",
           "equipment_type": "器械类型", "settings": "器械设置", "side": "侧别", "rom_protocol": "动作幅度",
           "load": "负荷", "load_basis": "负荷口径", "set_position": "原组位", "protocol": "训练条件",
           "exercise_position": "动作顺序", "prior_completed_work_sets": "此前完成的工作组",
           "rir": "余力", "rir_interval": "余力范围", "rpe": "主观用力", "rpe_scale": "用力量表",
           "rest_seconds": "组前休息", "repetition_semantics": "次数口径", "symmetric_loading": "装载方式",
           "implement_count": "器械数量", "effective_bar_mass_kg": "杠铃有效重量",
           "assistance_method": "辅助方式", "variant_id": "动作变式", "record_quality": "原组可比性",
           "duplicate_position": "同场同组位有多条记录", "baseline_revised": "原参照已有修订",
           "baseline_withdrawn": "原参照已撤回", "baseline_unavailable": "原参照当前无法核对"}
_RESULTS = {"both_up": "两项这次共同回升，持续性尚待观察。",
            "diverged": "两项开始分化。一项回升，另一项继续下降。",
            "both_down": "两项增加了下行记录，原因仍未确定。",
            "partial": "这次更新已记录的动作，另一项等待可比记录。",
            "conditions_changed": "保留新记录，变化的条件暂时无法回答原来的比较问题。",
            "pending": "暂无新的实际记录，继续待观察。",
            "updated": "已有新记录，各动作按各自的原组对照。"}


def latest_monthly_observation(repo, *, cutoff_time, timezone_name, context_id=None, exercise_ids=None, user_id="local"):
    """Read only an eligible frozen focus from the prior monthly reading header."""
    allowed = None if exercise_ids is None else sorted(set(exercise_ids))
    if allowed == []:
        return None
    cutoff = instant(cutoff_time)
    rows = repo.conn.execute("""
        WITH published AS (
            SELECT r.report_id, r.created_at,
                   json_extract(COALESCE(h.payload_json,r.payload_json), '$.coach_summary.next_observation') AS focus
            FROM joint_period_report r
            LEFT JOIN report_content_object h ON h.user_id=r.user_id AND
                h.object_id=COALESCE(json_extract(r.payload_json,'$.reading_ref'),
                                    json_extract(r.payload_json,'$.content_ref'))
            WHERE r.user_id=? AND json_extract(r.payload_json,'$.period')='month'
                AND julianday(r.created_at)<=julianday(?)+0.001/86400
        )
        SELECT report_id,created_at,focus FROM published
        WHERE json_extract(focus,'$.version')=? AND json_extract(focus,'$.timezone')=?
            AND json_extract(focus,'$.context_id') IS ?
            AND julianday(json_extract(focus,'$.cutoff_time'))<=julianday(?)+0.001/86400
            AND (? IS NULL OR EXISTS (
                SELECT 1 FROM json_each(focus,'$.actions') action
                WHERE json_extract(action.value,'$.exercise_id') IN (SELECT value FROM json_each(?))))
        ORDER BY julianday(json_extract(focus,'$.cutoff_time')) DESC, julianday(created_at) DESC, report_id DESC
        """, (user_id, cutoff.isoformat(), VERSION, timezone_name, context_id, cutoff.isoformat(),
              None if allowed is None else dumps(allowed), dumps(allowed)))
    best = None
    for row in rows:
        focus = loads(row["focus"])
        origin, issued = instant(focus["cutoff_time"]), instant(row["created_at"])
        if issued <= cutoff and origin < cutoff:
            rank = origin, issued, row["report_id"]
            if best is None or rank > best[0]:
                best = rank, {**focus, "report_id": row["report_id"]}
    return best[1] if best else None


def observation_baseline_history(service, focus, *, cutoff_time):
    """Replay the frozen source sessions even outside the current report window."""
    baselines = [action["baseline"] for action in focus["actions"]]
    session_ids = {row["session_id"] for row in baselines if row.get("session_id") is not None}
    record_ids = {str(row["record_id"]) for row in baselines}
    events = service.events_as_of(cutoff_time=cutoff_time, _session_ids=session_ids,
                                  _replay_only=True, _share_report_readonly=True)
    rows = service.history_as_of(cutoff_time=cutoff_time, include_incomplete=True,
                                 include_deleted=True, _events=events)
    return [row for row in rows if str(row["set_uuid"]) in record_ids]


def report_observation_strength(service, focus, multi, *, cutoff_time):
    """Extend the observation window without changing the report's period facts."""
    start = focus["cutoff_time"]
    first_period = multi["periods"][0]
    if instant(start) >= instant(first_period["start"]):
        return multi["strength"]

    from .multi_period import strength_facts

    events = service.events_as_of(cutoff_time=cutoff_time, window_start=start, window_end=cutoff_time,
                                   _replay_only=True, _share_report_readonly=True)
    rows = service.history_as_of(cutoff_time=cutoff_time, include_incomplete=True, _events=events)
    exercise_ids = {action["exercise_id"] for action in focus["actions"]}
    sessions = {row["session_id"] for row in rows if (row.get("catalog_id") or row.get("exercise_id")) in exercise_ids}
    relevant = [row for row in rows if row["session_id"] in sessions]
    bounds = {"start": start, "end": cutoff_time, "observed_end": cutoff_time, "fair_end": cutoff_time,
              "timezone": first_period["timezone"]}
    return strength_facts(relevant, events, [bounds], cutoff_time, separate_protocols=True)[0]


def _result_point(track, point):
    return {"record_id": point.get("record_id") or next(iter(point.get("record_refs") or ()), None),
            "revision": point.get("revision"), "session_id": point.get("session_id"), "date": point.get("date"),
            "occurred_at": point["occurred_at"], "value": point["value"], "set_position": track.get("position"),
            "condition": point.get("condition") or point.get("physical_condition") or {},
            "mode": track.get("measurement_mode", "repetitions"), "unit": track.get("unit"),
            "load": point.get("recorded_load"), "load_unit": point.get("recorded_unit"),
            "normalized_load": track.get("load"), "normalized_unit": point.get("unit"),
            "load_basis": track.get("load_basis"), "comparison_eligible": point.get("comparison_eligible"),
            "condition_known": track.get("condition_known"),
            "quality": point.get("quality_status") or point.get("quality"), "pain_flag": point.get("pain_flag"),
            **{key: point.get(key) for key in _DETAIL}}


def _condition_changes(action, baseline, current):
    def physical(point):
        values = point.get("condition") or {}
        return {**{key: values.get(key) for key in _PHYSICAL},
                "protocol": values.get("reference_protocol") or values.get("protocol")}

    before = {**physical(baseline), "load_basis": baseline.get("load_basis") or action.get("load_basis"),
              "mode": baseline.get("mode") or action.get("measurement_mode", "repetitions"),
              **{key: baseline.get(key) for key in _DETAIL}}
    after = {**physical(current), "load_basis": current.get("load_basis"), "mode": current["mode"],
             **{key: current.get(key) for key in _DETAIL}}
    changed = [field for field in before if before[field] is not None and after[field] is not None
               and before[field] != after[field]]
    if all(point.get("normalized_unit") and point.get("normalized_load") is not None for point in (baseline, current)):
        load_fields = "normalized_load", "normalized_unit"
    else:
        load_fields = "load", "load_unit"
    load_before, load_after = ((finite(point.get(load_fields[0])), point.get(load_fields[1]))
                               for point in (baseline, current))
    if before["load_basis"] != "bodyweight_no_external" and (load_before != load_after or load_before[0] is None):
        changed.append("load")
    if action["set_position"] != current["set_position"]:
        changed.append("set_position")
    if (current.get("comparison_eligible") is not True or current.get("condition_known") is not True
            or baseline.get("comparison_eligible") is False or baseline.get("condition_known") is False
            or current.get("pain_flag") or baseline.get("pain_flag")
            or current.get("quality") in {"restricted", "technique_limited", "invalid", "failed"}
            or baseline.get("quality") in {"restricted", "technique_limited", "invalid", "failed"}):
        changed.append("record_quality")
    unknown = [field for field in ("exercise_position", "prior_completed_work_sets", "rest_seconds")
               if before[field] is None or after[field] is None]
    if not any(before[field] is not None and after[field] is not None for field in ("rir", "rir_interval", "rpe")):
        unknown.append("rir")
    if not before["protocol"] or not after["protocol"]:
        unknown.append("protocol")
    if before["definition_version"] is None or after["definition_version"] is None or not before["load_basis"]:
        changed.append("record_quality")
    return list(dict.fromkeys("measurement_mode" if field == "mode" else field for field in changed)), unknown


def _action_observation(action, points, history, planned):
    baseline = action["baseline"]
    result = {"exercise_id": action["exercise_id"], "exercise": action["exercise"], "series_id": action["series_id"],
              "unit": action["unit"], "set_position": action["set_position"], "baseline": baseline,
              "in_plan": None if planned is None else action["exercise_id"] in planned,
              "changed_conditions": [], "unknown_conditions": [], "observation": None, "state": "pending"}
    local = history.get(str(baseline["record_id"]))
    if local is None:
        baseline_change = "baseline_unavailable"
    elif (local.get("deleted_at") or local.get("session_deleted_at") or local.get("completion_state") != "completed"
          or local.get("set_type") != "work" or local.get("conflicted")):
        baseline_change = "baseline_withdrawn"
    elif local.get("revision") != baseline["revision"]:
        baseline_change = "baseline_revised"
    else:
        baseline_change = None
    if not points:
        return {**result, "state": "conditions_changed", "changed_conditions": [baseline_change]} if baseline_change else result
    latest = max(points, key=lambda row: (instant(row["occurred_at"]), str(row["record_id"])))
    same_position = [row for row in points if row["session_id"] == latest["session_id"]
                     and row["set_position"] == action["set_position"]]
    observation = same_position[0] if len(same_position) == 1 else latest
    changed, unknown = _condition_changes(action, baseline, observation)
    if len(same_position) > 1:
        changed.append("duplicate_position")
    if baseline_change:
        changed.append(baseline_change)
    before, after = baseline["value"], observation["value"]
    state = "conditions_changed" if changed else "up" if after > before else "down" if after < before else "same"
    return {**result, "observation": observation, "state": state, "changed_conditions": changed, "unknown_conditions": unknown}


def _status(actions):
    states = [row["state"] for row in actions]
    if all(state == "pending" for state in states):
        return "pending"
    if "conditions_changed" in states:
        return "conditions_changed"
    if "pending" in states:
        return "partial"
    if len(states) == 2:
        if states == ["up", "up"]:
            return "both_up"
        if states == ["down", "down"]:
            return "both_down"
        if set(states) == {"up", "down"}:
            return "diverged"
    return "updated"


def _action_text(row):
    position = f"第 {row['set_position']} 工作组" if row["set_position"] is not None else "所列工作组"
    label = f"{row['exercise']}（{position}）"
    observation = row["observation"]
    if row["changed_conditions"]:
        changes = "、".join(_LABELS[item] for item in row["changed_conditions"])
        applied = ""
        if observation:
            location = (f"第 {observation['set_position']} 工作组 " if "set_position" in row["changed_conditions"]
                        and observation["set_position"] is not None else "")
            load = finite(observation.get("load"))
            load_unit = observation.get("load_unit")
            if load is not None and load_unit and "load" in row["changed_conditions"]:
                basis = "每只 " if observation.get("load_basis") == "per_dumbbell_kg" else ""
                location += f"{basis}{load:g} {load_unit} × "
            applied = f"本次记录 {location}{observation['value']:g} {observation['unit']}，"
        return f"{label}{applied}需核对{changes}。"
    if observation is None:
        return f"{label}等待新的实际记录。"
    baseline = row["baseline"]
    reading = f"{label}由 {baseline['value']:g} {row['unit']} 到 {observation['value']:g} {row['unit']}。"
    if row["unknown_conditions"]:
        reading += "部分比较条件缺记录。"
    return reading


def resolve_monthly_observation(focus, strength, *, cutoff_time, planned_exercise_ids=None, history=None):
    """Compare latest actuals against each frozen baseline without changing the plan or past reports."""
    if not focus:
        return None
    origin, cutoff = instant(focus["cutoff_time"]), instant(cutoff_time)
    exercise_ids = {row["exercise_id"] for row in focus["actions"]}
    history = {str(row["set_uuid"]): row for row in history or () if row.get("set_uuid")}
    observed = defaultdict(list)
    for track in strength:
        exercise = track.get("exercise_id")
        if exercise not in exercise_ids or track.get("set_type") != "work":
            continue
        for point in track["points"]:
            if (point.get("session_id") is not None and point.get("value") is not None and point.get("occurred_at")
                    and origin <= instant(point["occurred_at"]) < cutoff):
                observed[exercise].append(_result_point(track, point))
    actions = [_action_observation(action, observed[action["exercise_id"]], history, planned_exercise_ids)
               for action in focus["actions"]]
    status = _status(actions)
    statement = _RESULTS[status]
    if status == "conditions_changed" and not any(row["observation"] for row in actions):
        statement = "原参照需要核对，暂时无法回答原来的比较问题。"
    return {"version": VERSION, "report_id": focus["report_id"], "finding_id": focus["finding_id"],
            "target_id": focus.get("target_id"), "cutoff_time": cutoff_time, "baseline_cutoff_time": focus["cutoff_time"],
            "status": status, "statement": statement, "actions": [
                {**row, "statement": _action_text(row)} for row in actions]}
