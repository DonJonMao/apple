"""Versioned daily single-set options over all latest-session observations.

Selection is separate from strict research reference sampling. Arithmetic and
reviewed-rule gates are shared with STR-25/26; these business results have their
own identity and do not claim to be those unchanged scientific metrics.
"""
import json
from zoneinfo import ZoneInfo

from healthzip.science.applicability import candidate_applicability
from healthzip.science.contracts import finite, instant
from healthzip.science.semantics import flatten_record
from healthzip.science.strength import _completed, progression_candidate
from healthzip.state_log import ANCHORS, SCALE_VERSION

from .ontology import progression_domain_refusal

VERSION = "daily-set-options-1.1.0"
STRATEGIES = ("double_progression", "heavier_lower_reps", "repetition_progression")


def session_review_observations(rows, session_id):
    """Select current-session observations from cutoff-visible history."""
    return [row for row in rows if row["session_id"] == session_id and not row.get("deleted_at")
            and (row.get("started_at") or row.get("ended_at"))]


def session_review_conflicted_targets(rows, session_id):
    """Return only draft work targets blocked by their own open conflict."""
    return {row["set_uuid"] for row in rows if row["session_id"] == session_id and row.get("conflicted")
            and row.get("planned") and row.get("set_type") == "work" and row.get("completion_state") == "draft"
            and not (row.get("deleted_at") or row.get("started_at") or row.get("ended_at"))}


def observation(record):
    row = flatten_record(record)
    return {k: row.get(k) for k in ("set_uuid", "session_id", "session_exercise_id", "set_number",
        "set_type", "completion_state", "started_at", "ended_at", "available_at", "revision", "deleted_at",
        "exercise_name", "load_value", "load_unit", "load_basis", "reps", "rir", "rir_interval", "rir_qualifier",
        "quality_status", "pain_flag", "stop_reason", "conflicted", "condition", "daily_comparability")}


def latest_symptom_reports(records):
    """Keep all reports at the latest actual time per exact recorded scope."""
    latest = {}
    for row in records:
        if row.get("record_kind") != "subjective_log" or row.get("pain") is None or not row.get("observed_at"):
            continue
        key = (row.get("source_name"), row.get("muscle"), row.get("side"), row.get("location"))
        previous = latest.get(key, [])
        if not previous or instant(row["observed_at"]) > instant(previous[0]["observed_at"]):
            latest[key] = [row]
        elif instant(row["observed_at"]) == instant(previous[0]["observed_at"]) and row not in previous:
            previous.append(row)
    return sorted([row for group in latest.values() for row in group], key=lambda row: str(row.get("id")))


def _body_checks(records, action_scopes):
    """Latest explicit pain self-report per recorded scope, without expiry.

    Reported symptoms require current review, not a diagnosis or a load mapping.
    No report creates no prerequisite. Dates and scope stay in the frozen check.
    """
    checks = []
    for row in latest_symptom_reports(records):
        scope_known = not row.get("muscle") or row["muscle"] in action_scopes
        checks.append({"group": "body_self_report", "record_id": row["id"],
            "applicable": True if row["pain"] == "denied" else False if row["pain"] == "reported" and scope_known else None,
            "reason_codes": [] if row["pain"] == "denied" else
                ["latest_body_pain_report_requires_current_review"] if row["pain"] == "reported" and scope_known else
                ["body_pain_scope_or_status_requires_clarification"],
            "scope_status": "general_or_matching_recorded_region" if scope_known else "free_text_scope_not_inferred",
            "observations": {k: row.get(k) for k in ("observed_at", "available_at", "pain", "muscle", "side", "location", "movement_impact")}})
    return checks


def session_state_observations(body, cutoff_time, timezone_name):
    """Return the latest dated local self-reports per metric and exact scope.

    A same-day answer describes its observation time, never a clearance for
    the rest of the day. Older symptoms remain in the separate safety ledger.
    """
    cutoff = instant(cutoff_time)
    zone = ZoneInfo(timezone_name)
    latest = {}
    for metric_id in ("STATE-PAIN", "STATE-FATIGUE"):
        metric = ((body or {}).get("metrics") or {}).get(metric_id) or {}
        value = metric.get("value")
        if not isinstance(value, dict):
            continue
        sources = set(metric.get("source_record_ids") or ())
        for row in value.get("observations") or ():
            if not isinstance(row, dict) or not isinstance(row.get("id"), str) or row["id"] not in sources:
                continue
            if (not row["id"].startswith("subjective_log:") or row.get("quality") in ("invalid", "restricted")
                    or not row.get("observed_at") or not row.get("available_at")):
                continue
            try:
                at, visible = instant(row["observed_at"]), instant(row["available_at"])
            except (ValueError, TypeError, AttributeError):
                continue
            if at > cutoff or visible > cutoff or at.astimezone(zone).date() != cutoff.astimezone(zone).date():
                continue
            raw = row.get("value")
            label = None
            if metric_id == "STATE-PAIN":
                if raw not in ("reported", "denied", "unknown"):
                    continue
            else:
                number = finite(raw)
                if number is None or isinstance(raw, bool):
                    continue
                anchors = row.get("anchors")
                if isinstance(anchors, str):
                    try:
                        anchors = json.loads(anchors)
                    except ValueError:
                        anchors = None
                if row.get("scale_version") == SCALE_VERSION and anchors == ANCHORS and number in range(5):
                    label = ANCHORS[str(int(number))]
            scope = tuple(row.get(k) for k in ("muscle", "side", "location"))
            if any(v is not None and not isinstance(v, str) for v in scope):
                continue
            key = (metric_id, *scope)
            item = {"metric": metric_id, "value": raw, "unit": metric.get("unit"),
                    "record_refs": [row["id"]], "observed_at": row["observed_at"],
                    "available_at": row["available_at"], "muscle": row.get("muscle"), "side": row.get("side"),
                    "scale_version": row.get("scale_version"), "response_label": label, "local_only": True}
            if key not in latest or at > latest[key][0]:
                latest[key] = (at, [item])
            elif at == latest[key][0] and item not in latest[key][1]:
                latest[key][1].append(item)
    return sorted([item for _, group in latest.values() for item in group],
                  key=lambda item: (instant(item["observed_at"]), item["metric"], item["record_refs"]))


def session_applicability(observations, symptoms, action_scopes):
    """Use the existing pain check and the questionnaire's own fatigue labels."""
    checks = _body_checks(symptoms, action_scopes)
    rows = [r for r in observations if not r.get("muscle") or r["muscle"] in action_scopes]
    pain = [r for r in rows if r["metric"] == "STATE-PAIN"]
    fatigue = [r for r in rows if r["metric"] == "STATE-FATIGUE"]
    for row in fatigue:
        label = row.get("response_label")
        if label in ("明显", "很强") or not label:
            checks.append({"group": "body_self_report", "record_id": row["record_refs"][0],
                           "applicable": False if label else None, "observations": row,
                           "reason_codes": ["fatigue_requires_current_review" if label else "fatigue_scale_unknown"]})
    status = "verify"
    if any(r["value"] == "reported" for r in pain):
        status = "restricted"
    elif any(r["response_label"] in ("明显", "很强") for r in fatigue):
        status = "fatigue"
    elif (pain and fatigue and all(r["value"] == "denied" for r in pain)
          and all(r["response_label"] == "无" for r in fatigue)
          and all(check["applicable"] is True for check in checks)):
        status = "conditional"
    return {"status": status, "record_refs": sorted({ref for r in rows for ref in r["record_refs"]}),
            "checks": checks, "observations": rows}


def option(record, history, target, loads, strategy, authority, context, *, target_set_uuid=None):
    """Evaluate one recorded work set; every observation also informs restrictions."""
    row = flatten_record(record) if record else None
    all_observations = [r for r in history["records"] + history.get("unranked_records", []) if not r.get("deleted_at")
        and (r.get("completion_state") in {"completed", "aborted", "failed", "in_progress"}
             or r.get("started_at") or r.get("ended_at"))]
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
        if strategy == "repetition_progression":
            pass  # Retains this actual load; no equipment-step arithmetic.
        elif context.get("equipment_load_unit") is None:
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
                 or record.get("started_at") or record.get("ended_at")) else ["latest_session_fact"],
            "evaluations": [{"target_set_uuid": o["basis"]["target_set_uuid"], "strategy": o["strategy"],
                "load": o["load"], "reps": o["reps"], "metric": o["metric"]} for o in options]})
    return {"version": VERSION, "input_record_ids": [r["set_uuid"] for r in history["records"]],
        "records": rows, "limitations": ["没有单一代表组，没有组间平均或最好成绩替代。",
        "现有规则提供单组可选试验，未授权整场处方、严格停滞或个人因果推断。"]}
