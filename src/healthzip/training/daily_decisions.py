"""Versioned daily single-set options over all latest-session observations.

Selection is separate from strict research reference sampling. Arithmetic and
reviewed-rule gates are shared with STR-25/26; these business results have their
own identity and do not claim to be those unchanged scientific metrics.
"""

from zoneinfo import ZoneInfo

from healthzip.science.applicability import RESTRICTED_STOPS, candidate_applicability
from healthzip.science.contracts import finite, instant
from healthzip.science.semantics import flatten_record
from healthzip.science.strength import _completed, progression_candidate

from .ontology import progression_domain_refusal
from .state_scope import (
    _body_checks,
    latest_symptom_reports,
    session_applicability,
    session_state_observations,
)

__all__ = ["latest_symptom_reports", "session_applicability", "session_state_observations", "decisions", "option",
           "session_review_observations", "session_review_conflicted_targets", "observation"]

VERSION = "daily-set-options-1.8.0"
STRATEGIES = ("double_progression", "heavier_lower_reps", "repetition_progression")


def limited_skip(row):
    """A skipped set can report a limitation without ever becoming an attempt."""
    return row.get("completion_state") == "skipped" and bool(attempt_limits(flatten_record(row)))


def session_review_observations(rows, session_id, *, include_skip_limits=True):
    """Select current-session observations from cutoff-visible history."""
    return [row for row in rows if row["session_id"] == session_id
            and not row.get("deleted_at") and not row.get("session_deleted_at")
            and ((include_skip_limits and limited_skip(row)) or row.get("started_at") or row.get("ended_at")
                 or row.get("completion_state") in {"completed", "aborted", "failed", "in_progress"})]


def session_review_conflicted_targets(rows, session_id):
    """Return only draft work targets blocked by their own open conflict."""
    return {row["set_uuid"] for row in rows if row["session_id"] == session_id and row.get("conflicted")
            and row.get("planned") and row.get("set_type") == "work" and row.get("completion_state") == "draft"
            and not (row.get("deleted_at") or row.get("started_at") or row.get("ended_at"))}


def attempt_limits(actual, *, include_state=True):
    reasons = []
    if include_state and actual.get("conflicted"):
        reasons.append("原组有未解决的修订冲突")
    if include_state and actual["status"] in {"aborted", "failed"}:
        reasons.append("中止")
    if actual.get("pain_flag") in (True, 1) or actual.get("stop_reason") in {"pain", "discomfort", "symptoms"}:
        reasons.append("不适")
    if (actual.get("quality") in {"restricted", "technique_limited", "invalid"}
            or actual.get("stop_reason") in RESTRICTED_STOPS - {"pain", "discomfort", "symptoms"}):
        reasons.append("动作质量受限")
    return reasons


def account_for_attempts(decision, history, timezone_name, current_attempts=(), *, instances=()):
    """A stopped attempt can interrupt an otherwise eligible completed history."""
    from .option_scope import work_positions

    # Actual attempts reported after opening this session are still relevant
    # before the first work set. They must not replace historical performance.
    locations = {i["id"]: i["position"] for i in instances}
    positions = work_positions([r for item in instances for r in item["sets"]])
    recent = []
    for row in current_attempts:
        if row.get("deleted_at") or not attempt_limits(flatten_record(row)):
            continue
        source = row.get("session_exercise_id")
        recent.append({**row, "source_position": locations.get(source),
                       "other_instance": source != decision["instance_id"],
                       "work_position": positions.get(row["set_uuid"])})
    recent.sort(key=lambda r: r["other_instance"])
    current_refs = {row["set_uuid"] for row in recent}
    attempts = [*recent, *history.get("restriction_records", history["records"])]
    if recent:
        history["restriction_records"] = attempts
    positions = work_positions(attempts)
    for row in attempts:
        if row.get("deleted_at"):
            continue
        reasons = attempt_limits(flatten_record(row))
        if not reasons:
            continue
        ref = row["set_uuid"]
        historical = ref not in current_refs
        position = row.get("work_position", positions.get(ref))
        stamp = row.get("ended_at") or row.get("started_at")
        date = instant(stamp).astimezone(ZoneInfo(timezone_name)).strftime("%m/%d %H:%M") if stamp else "时间待核对"
        work = row.get("set_type") == "work"
        label = (f"第 {position} 组" if position else "工作组") if work else {
            "warmup": "热身组", "assessment": "测试组", "other": "其他组"
        }.get(row.get("set_type"), "组类型待确认")
        latest = [r for r in history.get("latest_work_completions", [])
                  if not work or r["work_position"] == position]
        stopped = row.get("completion_state") in {"aborted", "failed"}
        if stopped:
            cause = {"fatigue": "疲劳", "other": "其他原因", "volitional_failure": "力竭",
                     "target_rir": "原填达到目标余力", "plan_target": "原填完成计划",
                     "unknown": "原因未记录", None: "原因未记录"}.get(row.get("stop_reason"))
            if cause:
                reasons.append(cause)
        amount = f"（{row['reps']} 次）" if not work and row.get("reps") is not None else ""
        if row.get("completion_state") == "skipped":
            reasons.insert(0, "已跳过")
        detail = f"{date} {label}{'、'.join(reasons)}{amount}"
        if historical:
            detail = "历史记录 " + detail
        if row.get("other_instance"):
            # The safety check crosses instances. Its originating side and
            # the selected action's previous performance must never mix.
            origin = row.get("source_position")
            source = f"第 {origin + 1} 项" if origin is not None else "同动作另一项"
            source += {"left": "左侧", "right": "右侧"}.get(flatten_record(row).get("side"), "")
            detail = f"{source} · {detail}，本项也需先核对，暂停进阶"
        else:
            detail += "，本动作暂停进阶"
        if not row.get("other_instance") and len(latest) == 1:
            done = latest[0]
            day = instant(done["ended_at"]).astimezone(ZoneInfo(timezone_name)).strftime("%m/%d %H:%M")
            detail += f"。最近可比完成在 {day}" if work else f"。最近可比工作组完成于 {day}"
            if done.get("reps") is not None:
                detail += f"，{done['reps']} 次"
            if (load := finite(done.get("load_value"))) is not None and done.get("load_unit"):
                detail += f"（{load:g} {done['load_unit']}）"
            if (historical and stamp and instant(done["ended_at"]) > instant(stamp)
                    and done["session_id"] != row["session_id"]):
                # A newer completion can be visible without qualifying as a
                # reassessment. Never infer symptoms or clearance from a gap.
                codes = candidate_applicability(done)["reason_codes"]
                gaps = [label for key, label in (
                    ("stop_reason_unknown", "停止原因"),
                    ("pain_status_unknown", "不适情况"),
                    ("quality_unknown", "动作质量"),
                ) if key in codes]
                if gaps:
                    detail += "。后一次记录的" + "、".join(gaps) + "未确认"
        decision["limitations"].append(detail)
        decision["candidate_permitted"] = False
        if not historical:
            decision["status"] = "restricted"
        elif decision["status"] in {"conditional", "verify"}:
            decision["status"] = "history_pending"
        decision["record_refs"] = sorted({*decision["record_refs"], ref})
        decision["checks"].append({"group": "recent_attempt", "record_id": ref, "applicable": False,
                                    "source_scope": "history" if historical else "current_session",
                                    "reason_codes": ["recent_attempt_requires_review"],
                                    "observations": {**observation(row), "work_position": position}})


def observation(record):
    row = flatten_record(record)
    return {k: row.get(k) for k in ("set_uuid", "session_id", "session_exercise_id", "set_number",
        "set_type", "completion_state", "started_at", "ended_at", "available_at", "revision", "deleted_at",
        "exercise_name", "load_value", "load_unit", "load_basis", "reps", "rir", "rir_interval", "rir_qualifier",
        "quality_status", "pain_flag", "stop_reason", "conflicted", "condition", "daily_comparability")}


def option(record, history, target, loads, strategy, authority, context, *, target_set_uuid=None):
    """Evaluate one recorded work set; every observation also informs restrictions."""
    row = flatten_record(record) if record else None
    all_observations = [r for r in history["records"] + history.get("unranked_records", []) if not r.get("deleted_at")
        and (r.get("completion_state") in {"completed", "aborted", "failed", "in_progress"}
             or r.get("started_at") or r.get("ended_at") or limited_skip(r))]
    check = candidate_applicability(row, all_observations + context.get("current_session_observations", []))
    decision = context.get("local_applicability")
    body_checks = (decision["checks"] if decision is not None else
                   _body_checks(context.get("body_observations", []), context.get("body_action_scopes", [])))
    check["checks"].extend(body_checks)
    check["reason_codes"] = sorted(set(check["reason_codes"]) | {r for c in body_checks for r in c["reason_codes"]})
    if any(c["applicable"] is False for c in body_checks):
        check.update(applicable=False, status="restricted")
    elif check["applicable"] is True and any(c["applicable"] is None for c in body_checks):
        check.update(applicable=None, status="unknown")
    reasons = list(context.get("session_review_refusals", ()))
    if history.get("unranked_records"):
        reasons.append("history_occurrence_order_unknown")
    if row is None:
        reasons.append("no_personal_exercise_observation")
    else:
        if any(r.get("conflicted") for r in all_observations + context.get("current_session_observations", [])):
            reasons.append("relevant_observation_conflicted")
        if not _completed(row):
            reasons.append("completed_work_set_with_positive_observed_repetitions_required")
        if row.get("deleted_at"):
            reasons.append("source_record_deleted")
        if not record.get("daily_comparability", {}).get("comparable"):
            reasons.extend(record.get("daily_comparability", {}).get("reason_codes") or ["daily_condition_not_comparable"])
        if not (row.get("ended_at") or row.get("started_at")):
            reasons.append("source_observation_time_unknown")
        if row.get("measurement_mode") != "repetitions":
            reasons.append("repetition_rule_not_applicable_to_measurement_mode")
        if target.get("load_unit") and target["load_unit"] != row.get("load_unit"):
            reasons.append("target_and_observation_load_units_differ")
        # Repetition arithmetic remains available as a read-only trial.
        # bind_confirmations tests the actual result of every strategy.
        if strategy != "repetition_progression":
            if context.get("equipment_load_unit") is None:
                reasons.append("explicit_equipment_step_unit_required")
            elif context["equipment_load_unit"] != row.get("load_unit"):
                reasons.append("equipment_and_observation_load_units_differ")
    plan = {"rep_upper": target.get("reps_max"), "next_target_reps": target.get("reps_min"),
            "target_rir_min": target.get("rir"), "target_rir_max": target.get("rir"), "available_loads": loads}
    code = 25 if strategy == "double_progression" else 26
    evaluated_context = {**context, "strategy": strategy, "progression_plan": plan if target else None,
        "reviewed_principles": authority["principles"], "allowed_trial_actions": [strategy] if code == 26 else []}

    def emit(value=None, status="valid", **extra):
        # Deliberately not MetricResult STR-25/26: different input-selection purpose.
        return {"business_rule_id": "DAILY-SET-OPTION", "algorithm_version": VERSION,
                "data_status": status, "value": value, "reason_codes": extra.pop("reasons", []),
                "candidate_applicability": check, **extra}

    if reasons:
        refusal = progression_domain_refusal(context, as_of=context.get("as_of"))
        metric = emit(None, "insufficient", reasons=([refusal] if refusal else []) + reasons)
    else:
        metric = progression_candidate(code, [row], evaluated_context, check, emit, require_protocol=False)
    value = metric.get("value") or {}
    trial = value.get("task_trial") or {}
    load = value.get("next_load") if code == 25 else trial.get("load_value")
    reps = value.get("target_reps") if code == 25 else trial.get("reps_target")
    # Ordinary evidence must never acquire reference-set terminology or identity.
    for item in (value, trial):
        if "reference_set_id" in item:
            item["source_set_id"] = item.pop("reference_set_id")
    if "verification_task" in value:
        value["verification_task"] = "Record this optional target set, actual load, reps, RIR, quality and stop reason; stop or revise if unsuitable"
    source_id = row.get("set_uuid") if row else None
    used = [source_id] if row and not reasons else []
    excluded = [{"set_uuid": r.get("set_uuid"), "reason": "separate_observation_not_aggregated_for_this_single_set_option",
                 "applicability_checked": r in all_observations} for r in history["records"] if r.get("set_uuid") not in used]
    rule_list = [p for p in authority["principles"] if strategy in p.get("permitted_actions", [])]
    return {"strategy": strategy, "metric": metric, "load": load,
        "load_unit": (value.get("load_unit") if code == 25 else trial.get("load_unit")) if load is not None else None,
        "reps": reps, "rir": target.get("rir") if load is not None else None,
        "basis": {"rules": rule_list, "source_set_id": source_id, "source_observation": observation(record) if row else None,
            "source_set_ids": [r["set_uuid"] for r in history["records"]], "calculation_record_ids": used,
            "other_record_uses": excluded, "latest_session": history.get("latest_session"),
            "scope": "one_optional_set_trial_not_all_sets", "target_set_uuid": target_set_uuid,
            "weight_origin": "该普通实际组的记录负荷" if strategy == "repetition_progression" else "匹配行动规则许可的实际器械档位",
            "repetitions_origin": "沿用用户计划次数上限" if strategy == "repetition_progression" else "沿用用户计划次数下限",
            "rir_origin": "用户计划 RIR；未指定时保持未知", "plan": target, "available_loads": loads},
        "limitations": ["仅为此目标组的可选试验；各历史组分别核对，不能推出全场统一加重。",
            "历史表现是观察，不等于今天能力；未使用间隔衰减或安全重量公式。",
            "可自由保持或调整并记录；不推断采纳、拒绝或效果。"],
        "excluded_rules": authority.get("excluded", [])}


def decisions(history, groups):
    rows = []
    for record in history["records"]:
        options = [o for g in groups for o in g["options"] if o["basis"]["source_set_id"] == record["set_uuid"]]
        rows.append({"set_uuid": record["set_uuid"], "observation": observation(record),
            "uses": ["latest_session_fact", "restriction_check"] if not record.get("deleted_at") and
                (record.get("completion_state") in {"completed", "aborted", "failed", "in_progress"}
                 or record.get("started_at") or record.get("ended_at") or limited_skip(record)) else ["latest_session_fact"],
            "evaluations": [{"target_set_uuid": o["basis"]["target_set_uuid"], "strategy": o["strategy"],
                "load": o["load"], "reps": o["reps"], "metric": o["metric"]} for o in options]})
    return {"version": VERSION, "input_record_ids": [r["set_uuid"] for r in history["records"]],
        "records": rows, "limitations": ["没有单一代表组，没有组间平均或最好成绩替代。",
        "现有规则提供单组可选试验，未授权整场处方、严格停滞或个人因果推断。"]}
