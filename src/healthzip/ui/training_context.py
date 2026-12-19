"""Read-only group comparison between current records and the opening snapshot."""

from healthzip.science.contracts import finite, instant
from healthzip.science.semantics import flatten_record
from healthzip.training.daily_decisions import attempt_limits
from healthzip.training.option_scope import work_positions


def _record(row, history):
    condition = row.get("condition") or {}
    result = {k: row.get(k) for k in (
        "set_uuid", "revision", "started_at", "ended_at", "load_value", "load_unit", "reps", "duration_s",
        "distance_m", "rir", "rir_interval", "rir_qualifier", "rpe", "rpe_scale", "session_exercise_id",
        "rest_recorded_s", "completion_state", "side", "load_basis", "work_position")}
    result["equipment"] = history.get("equipment_names", {}).get(condition.get("equipment_instance_id"))
    return result


def _actual(detail, history, position):
    if position in history.get("uncertain_work_positions", ()):
        detail["difference"] = "上次实记有并列、冲突或时间缺失，需核对历史"
        return
    actual = next((s for s in history.get("last_work_actuals", ()) if s["work_position"] == position), None)
    if not actual:
        return
    detail["last_actual"] = _record(actual, history)
    labels = {"equipment_instance_id": "器械", "settings": "设置", "load_basis": "负荷口径",
              "side": "侧别", "rom_protocol": "动作幅度", "repetition_semantics": "计次方式",
              "measurement_mode": "测量方式", "reference_protocol": "组间协议", "definition_version": "动作版本"}
    differences = [labels[k] for k in actual["condition_changes"] if k in labels]
    reasons = attempt_limits(flatten_record(actual))
    if differences:
        reasons.insert(0, "、".join(differences) + "与本次不同")
    if actual.get("completion_state") != "completed" and not reasons:
        reasons.append("尚未完成")
    if reasons:
        detail["difference"] = "、".join(reasons) + "，仅供查看"


def recording_context(session, review, *, disputed=()):
    """Do not reissue a locked review or infer a target from a prior result."""
    if session.get("session_uuid") != review.get("session_uuid"):
        return {}
    today = review.get("today_reading") or {}
    groups = {g["set_uuid"]: g for g in today.get("groups", []) if g.get("set_uuid")}
    checks = {g["set_uuid"]: g for g in today.get("checks", []) if g.get("set_uuid")}
    actions = {a["instance_id"]: a for a in review.get("actions", [])}
    result = {}
    # A displayed ordinal is not proof of earlier work. Supersets, out-of-order
    # entry and one-tap completion can all differ from the plan's sequence.
    completed = [r for item in session["exercises"] if not item.get("deleted_at")
                 for r in item["sets"] if not r.get("deleted_at") and r.get("set_type") == "work"
                 and r.get("completion_state") == "completed"]
    for instance in session["exercises"]:
        action = actions.get(instance["id"])
        if instance.get("deleted_at"):
            continue
        positions = work_positions(instance["sets"])
        for row in instance["sets"]:
            uid = row["set_uuid"]
            if uid not in positions:
                continue
            position = positions[uid]
            detail = result[uid] = {"position": position}
            if row.get("conflicted") or uid in disputed:
                detail["reason"] = "此组有修订冲突，已保存实绩保留，请先核对两个版本"
                continue
            if not action or instance.get("replaced_by_instance_id"):
                detail["reason"] = "开练时没有这个动作，按本次条件记录"
                continue
            original = action.get("condition") or {}
            history = action.get("history") or {}
            if history.get("status") == "no_history":
                detail["reason"] = "还没有上次记录"
                continue
            if (original.get("condition_key") != instance["condition"].get("condition_key")
                    or instance["position"] != action.get("position")):
                detail["reason"] = "器械、侧别或动作顺序有变化，暂不比较"
                continue
            group = groups.get(uid)
            if group and (group.get("instance_id") != instance["id"] or group.get("set_position") != position):
                detail["reason"] = "工作组位已变化，请核对组序"
                continue
            if history.get("ambiguous_instance"):
                detail["reason"] = "本场同名同条件动作不止一项，请核对各项原组"
                continue
            _actual(detail, history, position)
            if not original.get("condition_key"):
                detail["reason"] = "器械或动作条件尚未确认，暂不比较"
                continue
            sources = [s for s in history.get("latest_work_completions", ()) if s.get("work_position") == position]
            if len(sources) != 1 or history.get("ambiguous_source"):
                detail["reason"] = ("原组并列，不能唯一对应" if sources else
                                    "没有可确认条件的同组位完成记录")
                continue
            old = sources[0]
            if old["set_uuid"] in disputed:
                detail["reason"] = "上次实记有修订冲突，请先核对"
                continue
            detail["previous"] = _record(old, history)
            point = next((p for p in (group or {}).get("points", ()) if p.get("id") == old["set_uuid"]
                          and p.get("revision") == old["revision"]), None)
            if history.get("restriction_records") or history.get("unranked_records"):
                detail["reason"] = "另有受限或时间未确认的记录，请先核对"
                continue
            if group and group.get("change"):
                detail["reason"] = group["change"]
                continue
            task = checks.get(uid)
            if (task and point and task.get("instance_id") == instance["id"]
                    and task.get("set_position") == position and task.get("kind") == "fall"):
                detail["watch"] = task["sequence"] + " · " + task["prompt"]
            if row["completion_state"] != "completed":
                continue
            if not point or not point.get("comparison_eligible") or point.get("ambiguous"):
                detail["reason"] = "原组的顺序或执行条件待核对"
            elif not row.get("started_at") or not point.get("set_started_at"):
                detail["reason"] = "缺少开始时刻，无法核实组前完成量，仅并列实记"
            elif (not row.get("ended_at") or instant(row["started_at"]) <= instant(old["ended_at"])
                  or any(not r.get("ended_at") for r in completed)
                  or point.get("prior_completed_work_sets") != sum(
                      instant(r["ended_at"]) <= instant(row["started_at"])
                      for r in completed if r["set_uuid"] != uid)):
                detail["reason"] = "记录时间或前置组数不同，暂不比较"
            elif (finite(row.get("load_value")) != finite(old.get("load_value"))
                  or not row.get("load_unit") or row["load_unit"] != old.get("load_unit")):
                detail["reason"] = "重量或单位不同，分开记录"
            elif (not attempt_limits(flatten_record(row)) and not row.get("conflicted")
                  and row.get("reps") and old.get("reps")):
                detail["reps_difference"] = int(row["reps"]) - int(old["reps"])
    return result
