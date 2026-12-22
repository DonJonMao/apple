"""Read-only review of recorded exercise order and comparable set observations.

This is a descriptive workflow, not a new physiological metric. It preserves
individual loads/RIR and never uses total tonnage as a common stimulus scale.
Optional source explanations use the existing STR-15 scientific and permission
contracts, retrieved afresh; frozen retrieval receipts confer no current rights.
"""
from __future__ import annotations

import ast
from collections import Counter
from datetime import timedelta
from pathlib import Path

from healthzip.science.contracts import instant
from healthzip.science.semantics import flatten_record

from .daily_decisions import attempt_limits
from .daily_history import daily_comparability
from .positions import with_work_positions
from .semantics import TrainingError, load_change, timestamp

VERSION = "exercise-sequence-review-1.2.0"


def _instance(session, catalog_id):
    matches = [item for item in session["exercises"]
               if item["catalog_id"] == catalog_id and not item.get("deleted_at")]
    if len(matches) != 1:
        raise TrainingError("所选动作在每场训练中须恰好有一个实例；重复实例请先在历史中核对")
    return matches[0]


def _work_sets(instance):
    return [row for row in instance["sets"] if row.get("completion_state") == "completed"
            and not row.get("deleted_at") and row.get("set_type") == "work"]


def _observations(rows):
    keys = ("set_uuid", "set_number", "set_position", "load_value", "load_unit", "reps", "rir",
            "duration_s", "distance_m", "started_at", "ended_at", "rest_recorded_s",
            "rest_recorded_method", "rest_actual_s", "stop_reason", "rir_qualifier",
            "quality_status", "pain_flag", "completion_state", "revision")
    return [{**{key: row.get(key) for key in keys},
             "load_basis": (row.get("condition") or {}).get("load_basis", "unknown")}
            for row in rows]


def _paired_rest(old, new):
    """A stopwatch, recollection and derived wall-clock interval have distinct identities."""
    method = old.get("rest_recorded_method")
    if (method and method == new.get("rest_recorded_method")
            and all(row.get("rest_recorded_s") is not None for row in (old, new))):
        return old["rest_recorded_s"], new["rest_recorded_s"], "同方法主动记录"
    if all(row.get("rest_actual_s") is not None and row.get("rest_derivation") for row in (old, new)):
        return old["rest_actual_s"], new["rest_actual_s"], "相邻实际时间推算"
    return None, None, None


def compare_work_sets(previous_rows, current_rows, *, chronological=False):
    """Match work slots within distinct instances and retain both physical ordinals."""
    from healthzip.analytics.report_observations import actual_neighbors, exact_reserve

    periods = []
    for source in (previous_rows, current_rows):
        rows = _work_sets({"sets": with_work_positions(source)})
        periods.append(sorted(rows, key=lambda r: (r.get("set_number") or 0, r["set_uuid"])))

    def position(row):
        return row.get("set_position", row.get("set_number"))

    indexed = []
    for period in periods:
        counts = Counter(map(position, period))
        indexed.append({position(row): row for row in period if type(position(row)) is int
                        and position(row) > 0 and counts[position(row)] == 1})
    matched = sorted(indexed[0].keys() & indexed[1].keys())
    pairs, observations, next_steps = [], [], []
    for number in matched:
        old, new = indexed[0][number], indexed[1][number]
        if chronological:
            # Whole-session completion order only selects the two sessions.
            # A later group cannot date an earlier group for comparison.
            times = [row.get("ended_at") or row.get("started_at") for row in (old, new)]
            if not all(times) or instant(times[0]) == instant(times[1]):
                pairs.append({"set_number": number, "previous_set_id": old["set_uuid"],
                              "current_set_id": new["set_uuid"], "unordered": True, "comparable": False,
                              "reps_change": None, "same_reps_load_change": None, "target_limited": False})
                continue
            if instant(times[0]) > instant(times[1]):
                old, new = new, old
            if not actual_neighbors(dict(old, id=old["set_uuid"]), new):
                pairs.append({"set_number": number, "previous_set_id": old["set_uuid"],
                              "current_set_id": new["set_uuid"], "interrupted": True, "comparable": False,
                              "reps_change": None, "same_reps_load_change": None, "target_limited": False})
                continue
        condition = daily_comparability(old, new)
        delta = {"recorded_change": None, "recorded_unit": None}
        if condition["comparable"]:
            try:
                delta = load_change(old, new, old.get("condition") or {})
            except TrainingError:
                pass  # Keep an unsupported legacy unit as a visible original observation.
        same_external = delta["recorded_change"] == 0
        bodyweight = ((old.get("condition") or {}).get("load_basis") == "bodyweight_no_external"
                      and old.get("load_value") is None and new.get("load_value") is None)
        previous, current = flatten_record(old), flatten_record(new)
        restricted = bool(attempt_limits(previous) or attempt_limits(current))
        same_protocol = previous.get("reference_protocol") == current.get("reference_protocol")
        comparable = condition["comparable"] and (same_external or bodyweight) and same_protocol and not restricted
        rest_old, rest_new, rest_method = _paired_rest(old, new)
        comparable_reps = comparable and all(row.get("reps") is not None for row in (old, new))
        same_reps = old.get("reps") is not None and old["reps"] == new.get("reps")
        old_rir, new_rir = exact_reserve(old), exact_reserve(new)
        pairs.append({"set_number": number, "set_position": number, "previous_set_id": old["set_uuid"],
            "same_protocol": same_protocol,
            "previous_raw_number": old["set_number"], "current_raw_number": new["set_number"],
            "previous_revision": old.get("revision"), "current_revision": new.get("revision"),
            "previous_instance_id": old.get("session_exercise_id"), "current_instance_id": new.get("session_exercise_id"),
            "current_set_id": new["set_uuid"], "comparable": comparable, "condition_check": condition,
            "previous_load_value": old.get("load_value"), "previous_load_unit": old.get("load_unit"),
            "load_value": new.get("load_value"),
            "load_unit": new.get("load_unit"), "previous_reps": old.get("reps"),
            "current_reps": new.get("reps"), "previous_rir": old.get("rir"), "current_rir": new.get("rir"),
            "previous_rir_qualifier": old.get("rir_qualifier"), "current_rir_qualifier": new.get("rir_qualifier"),
            "reps_change": new["reps"] - old["reps"] if comparable_reps else None,
            "same_reps_load_change": delta["recorded_change"] if same_reps and not restricted else None,
            "change_unit": delta["recorded_unit"],
            "rir_change": new_rir - old_rir if comparable and None not in (old_rir, new_rir) else None,
            "previous_rest_s": rest_old, "current_rest_s": rest_new, "rest_basis": rest_method,
            "target_limited": all(row.get("stop_reason") in {"plan_target", "planned_stop"}
                                  for row in (old, new))})
    unmatched = [[row["set_uuid"] for row in period if position(row) not in matched]
                 for period in periods]
    # A missing earlier set must not turn a later surviving pair into the "first" set.
    first = pairs[0] if pairs and pairs[0]["set_number"] == 1 and all(period and period[0]["set_uuid"] == pairs[0][key]
                        for period, key in zip(periods, ("previous_set_id", "current_set_id"))) else None
    if first and first["reps_change"] == 0:
        for later in pairs[1:]:
            if (later["current_set_id"] == indexed[1][later["set_number"]]["set_uuid"]
                    and later["reps_change"] is not None and later["reps_change"] < 0
                    and later["current_rest_s"] is not None
                    and later["current_rest_s"] < later["previous_rest_s"]):
                observations.append(f"首个工作组均完成 {first['current_reps']} 次。"
                    f"第 {later['set_number']} 组同口径次数 {later['previous_reps']} → {later['current_reps']}，"
                    f"该组前休息 {later['previous_rest_s']:g} → {later['current_rest_s']:g} 秒"
                    f"（{later['rest_basis']}）。")
                next_steps.append("下次沿用相同动作顺序和负荷，并按上次比较场次的休息方式计时，复查后续组次数与实际 RIR。")
                break
    limited = [pair for pair in pairs if pair["target_limited"] and pair["reps_change"] == 0]
    if limited:
        pair = limited[0]
        load = (f"{pair['load_value']} {pair['load_unit']} × "
                if pair["load_value"] is not None else "自重 × ")
        observations.append(f"第 {pair['set_number']} 组两次均为 {load}{pair['current_reps']} 次，"
                            "且均记录达到目标后停止。实际完成相同，超过该目标的表现仍未知。")
        next_steps.append("下次继续记录停止原因，可选记录当组实际 RIR，再核对相同目标下的表现。")
    return {"comparisons": pairs, "observations": observations, "next_steps": next_steps,
            "unmatched_previous": unmatched[0], "unmatched_current": unmatched[1]}


def _background(svc, session, cutoff, timezone_name):
    from healthzip.db.temporal_schema import samples_as_of
    from healthzip.science import evaluate

    end = instant(session["started_at"])
    start = end - timedelta(hours=24)
    records = []
    for sample in samples_as_of(svc.repo, cutoff, "health_sample", window_start=start.isoformat(),
                                window_end=end.isoformat(), canonical_types=["sleep_stage"]):
        # Do not include observations that ended after the training began.
        if instant(sample["end_utc"]) > end:
            continue
        records.append({**sample, "record_kind": "health_sample", "id": f"health_sample:{sample['id']}",
                        "event_start": sample["start_utc"], "event_end": sample["end_utc"]})
    metric = evaluate("REPORT-STATE-SUMMARY", records, cutoff_time=cutoff,
        window_start=start.isoformat(), window_end=end.isoformat(),
        context={"timezone": timezone_name, "retrospective": True})
    sleep = [point for point in metric.get("daily_facts", [])
             if point.get("series_id") == "observed_sleep_by_wake_date" and point.get("value", 0) > 0]
    previous = svc.conn.execute("SELECT s.id,s.started_at FROM strength_session s "
        "WHERE s.user_id=? AND s.deleted_at IS NULL AND julianday(s.started_at)<julianday(?) "
        "AND EXISTS (SELECT 1 FROM strength_set g WHERE g.session_id=s.id AND g.deleted_at IS NULL "
        "AND g.completion_state='completed') ORDER BY julianday(s.started_at) DESC LIMIT 1",
        (svc.user_id, session["started_at"])).fetchone()
    return {"training_started_at": session["started_at"], "sleep_window": metric["window"],
            "sleep": sleep, "sleep_metric": metric,
            "previous_recorded_training_at": previous["started_at"] if previous else None,
            "hours_since_previous_recorded_training": (end - instant(previous["started_at"])).total_seconds() / 3600 if previous else None,
            "visibility": "retrospective_currently_available_records_not_pretraining_prediction"}


def _current_evidence(svc, sessions, rows, *, cutoff, knowledge_root, context_id):
    """Optional explicit action. Reuse MetricResult and the current rights gate."""
    from healthzip.knowledge import KnowledgeWorkbench
    from healthzip.science import evaluate
    from healthzip.workflows.evidence import local_context
    from healthzip.workflows.storage import context_as_of

    first = min(instant(session["started_at"]) for session in sessions)
    last = max(instant(session.get("ended_at") or session["started_at"]) for session in sessions)
    end = min(last + timedelta(microseconds=1), instant(cutoff))
    canonical = [{**row, "record_kind": "strength_set", "raw_id": row["id"],
                  "id": f"strength_set:{row['set_uuid']}", "event_end": row.get("ended_at"),
                  "event_start": row.get("started_at") or row.get("ended_at")}
                 for row in rows]
    metric = evaluate("STR-15", canonical, cutoff_time=cutoff, window_start=first.isoformat(),
                      window_end=end.isoformat(), context={"retrospective": True})
    result = {"metric_result": metric, "current_checked": False, "claims": [], "spans": []}
    root = Path(knowledge_root)
    if not all((root / name).is_file() for name in ("sources.sqlite3", "theories.sqlite3")):
        return {**result, "status": "source_unavailable"}
    if metric.get("value") is None:
        return {**result, "status": "metric_requirements_missing"}
    declaration = context_as_of(svc.repo, context_id, cutoff, "retrospective") if context_id else {"values": {}}
    workbench = KnowledgeWorkbench(root)
    try:
        import json
        releases = workbench.lib.sources.execute(
            "SELECT release_id,manifest_json FROM index_release ORDER BY created_at DESC")
        release = next((row[0] for row in releases
                        if json.loads(row[1]).get("candidate_scope_version")), None)
        if not release:
            return {**result, "status": "compatible_release_missing"}
        context = local_context("STR-15", metric, sessions, declaration)
        protocols = {(row.get("condition") or {}).get("reference_protocol", {}).get("protocol_id")
                     for row in rows if isinstance((row.get("condition") or {}).get("reference_protocol"), dict)}
        if len(protocols) == 1 and None not in protocols and len(rows) == sum(
                isinstance((row.get("condition") or {}).get("reference_protocol"), dict) for row in rows):
            context["measurement_protocol"] = next(iter(protocols))
        response = workbench.retrieve_for_metric("STR-15", "strength", metric,
            context, release,
            mode="lexical", candidate_scope="reviewed_metric", query_form="en", k=6)
        allowed = response.get("capability_permissions", {}).get("source_explanation", False)
        return {**result, "current_checked": True, "status": response["status"],
                "source_explanation": bool(allowed),
                "claims": response.get("matched_claims", []) if allowed else [],
                "spans": [{key: span.get(key) for key in ("source_id", "source_version", "span_id",
                    "source_metadata", "section_path", "locator")} for span in
                    response.get("evidence_spans", [])] if allowed else [],
                "limitations": response.get("limitations", []),
                "conflicts": response.get("conflicts", [])}
    finally:
        workbench.close()


def review_sequence(svc, session_id, prior_session_id, preceding_catalog_id, target_catalog_id,
                    *, knowledge=None, include_evidence=False, knowledge_root=".local/knowledge",
                    context_id=None, timezone_name="Asia/Shanghai"):
    """Compare two explicit sessions; no auto-selection of a favourable baseline.

    ``knowledge`` is accepted only for compatibility; a historical permission
    receipt is deliberately not trusted. Set include_evidence for fresh local
    retrieval, ideally in an independent UI background worker.
    """
    if str(session_id) == str(prior_session_id) or preceding_catalog_id == target_catalog_id:
        raise TrainingError("请选择两场不同训练，以及不同的前置和后续动作")
    owns = not svc.conn.in_transaction
    if owns:
        svc.conn.execute("BEGIN")
    try:
        previous, current = svc.get_session(prior_session_id), svc.get_session(session_id)
        if any(session.get("deleted_at") for session in (previous, current)):
            raise TrainingError("所选训练已删除，请重新选择")
        if not all(session.get("started_at") for session in (previous, current)):
            raise TrainingError("所选训练缺少实际开始日期，暂不能确定先后")
        if instant(previous["started_at"]) >= instant(current["started_at"]):
            raise TrainingError("比较训练必须发生在本次训练之前")
        before = [_instance(session, preceding_catalog_id) for session in (previous, current)]
        after = [_instance(session, target_catalog_id) for session in (previous, current)]
        cutoff = timestamp()
        events = svc.events_as_of(cutoff_time=cutoff, _session_ids=[previous["id"], current["id"]])
        history = svc.history_as_of(cutoff_time=cutoff, include_incomplete=True, _events=events)
        visible = {r["set_uuid"]: {**r, "set_position": r.get("set_position", r.get("set_number"))}
                   for r in with_work_positions(history) if r.get("set_uuid")}
        before_rows = [[{**row, **visible.get(row["set_uuid"], {})} for row in _work_sets(item)]
                       for item in before]
        after_rows = [[{**row, **visible.get(row["set_uuid"], {})} for row in _work_sets(item)]
                      for item in after]
        backgrounds = [_background(svc, session, cutoff, timezone_name) for session in (previous, current)]
        revisions = {"data_version": svc.data_version(),
                     "sessions": [session["revision"] for session in (previous, current)]}
        if owns:
            svc.conn.commit()
    except BaseException:
        if owns:
            svc.conn.rollback()
        raise
    order = [left["position"] < right["position"] for left, right in zip(before, after)]
    order_changed = [(before[0]["position"], after[0]["position"])] != [(before[1]["position"], after[1]["position"])]
    missing, observations = [], []
    preceding_name = before[1]["exercise"]["name"]
    target_name = after[1]["exercise"]["name"]
    from zoneinfo import ZoneInfo
    zone = ZoneInfo(timezone_name)
    observations.append(f"{instant(previous['started_at']).astimezone(zone):%Y-%m-%d} 与 "
                        f"{instant(current['started_at']).astimezone(zone):%Y-%m-%d}：按所选两场保存的动作顺序核对。")
    leading_counts = [sum(not r.get("conflicted") for r in rows) for rows in before_rows]
    observations.append(f"{preceding_name}已完成工作组 {leading_counts[0]} → {leading_counts[1]}；各组负荷、次数与 RIR 分别列出。")
    if not all(order):
        missing.append("至少一场中前置动作并未排在所选后续动作之前")
    if order_changed:
        missing.append("两场动作位置改变，不能把差异只归于前置训练量")
    all_rows = sum(before_rows + after_rows, [])
    disputed = any(row.get("conflicted") for row in all_rows)
    if disputed:
        missing.append("部分组有待核对的修订冲突，保留实绩，不计入比较或前置工作组数。")
    if not all_rows or any(row.get("rest_recorded_s") is None for row in all_rows):
        missing.append("部分组未记录实际休息时长")
    if any(row.get("rir") is None for row in all_rows):
        missing.append("部分组缺少本次实际 RIR，努力程度不可完全对照")
    if any(row.get("started_at") is None for row in all_rows):
        missing.append("部分组缺少实际开始时刻，执行顺序主要依据保存的动作次序")
    for leading, trailing in zip(before_rows, after_rows):
        ends = [instant(row["ended_at"]) for row in leading if row.get("ended_at")]
        starts = [instant(row["started_at"]) for row in trailing if row.get("started_at")]
        if ends and starts and max(ends) > min(starts):
            missing.append("组时间显示动作可能交错执行，不能视为完整前置后再做后续")
    review = compare_work_sets(*after_rows)
    comparisons = review["comparisons"]
    observations.extend(review["observations"])
    preceding_comparisons = compare_work_sets(*before_rows)["comparisons"]
    if len(after_rows[0]) != len(after_rows[1]):
        missing.append("两场后续动作的完成工作组数不同，仅按已记录顺序并列对应组")
    if not comparisons or any(not pair["comparable"] for pair in comparisons):
        missing.append("后续动作部分器械、负荷口径、ROM、侧别或重量不完整／不同，相关组不计算次数变化")
    for pair in comparisons:
        if pair["reps_change"] is not None:
            load = (f"{pair['load_value']} {pair['load_unit']}" if pair['load_value'] is not None else "自重")
            efforts = [("至少 " if pair.get(period + "_rir_qualifier") == "at_least" else "") +
                       str(pair[period + "_rir"]) if pair[period + "_rir"] is not None else "未记录"
                       for period in ("previous", "current")]
            observations.append(f"{target_name}第 {pair['set_number']} 组：{load}，"
                f"{pair['previous_reps']} → {pair['current_reps']} 次；RIR "
                f"{efforts[0]} → {efforts[1]}。")
    evidence = {"status": "not_requested", "current_checked": False, "claims": [], "spans": []}
    if include_evidence:
        try:
            evidence = _current_evidence(svc, [previous, current], all_rows, cutoff=cutoff,
                knowledge_root=knowledge_root, context_id=context_id)
        except (ValueError, KeyError, OSError, RuntimeError):
            evidence = {**evidence, "status": "unavailable"}
    explanations = []
    comparable_decline = any(pair["reps_change"] is not None and pair["reps_change"] < 0 for pair in comparisons)
    preceding_increase = leading_counts[1] > leading_counts[0] or any(
        pair["reps_change"] is not None and pair["reps_change"] > 0 for pair in preceding_comparisons)
    if not disputed and evidence.get("source_explanation") and all(order) and comparable_decline and preceding_increase:
        for claim in evidence["claims"]:
            statements = claim.get("statements", [])
            text = str(statements)
            scope_matches = any(term in text.lower() for term in ("exercise order", "preceding", "prior exercise", "动作顺序", "前置", "前序"))
            if scope_matches and ("fatigue" in text.lower() or "疲劳" in text):
                explanations.append({"text": "前置训练疲劳可作为待核对的可能解释，已有来源说明了动作顺序的适用边界。"
                    "该依据不证明前置动作造成了后续下降，也不推断肌肉损伤或恢复不全。",
                    "claim_id": claim.get("claim_id"), "claim_version": claim.get("claim_version"),
                    "statements": statements, "scope": claim.get("scope"),
                    "evidence_span_ids": claim.get("evidence_span_ids", [])})
    if not explanations:
        missing.append("尚无本次可用且当前审核通过的机制解释；不能由先后关系推断原因")
    for label, background in zip(("比较场次", "本次场次"), backgrounds):
        gap = background["hours_since_previous_recorded_training"]
        if gap is None:
            missing.append(label + "之前没有可定位的已完成训练，训练间隔未知")
        else:
            observations.append(f"{label}距上一场有完成组的记录 {gap:.1f} 小时；未记录活动仍未知。")
        if not background["sleep"]:
            missing.append(label + "前24小时没有可用睡眠片段，不能假定睡眠相同")
        else:
            streams = list(dict.fromkeys(point["source_id"] for point in background["sleep"]))
            for point in background["sleep"]:
                try:
                    fields = ast.literal_eval(point["source_id"])
                    name = fields[0] if isinstance(fields, (list, tuple)) and fields else "未注明"
                except (ValueError, SyntaxError):
                    name = "未注明"
                source = f"来源{streams.index(point['source_id']) + 1}（{name or '未注明'}）"
                observations.append(f"{label}前24小时内，{source}在{point['date']}已观察睡眠 {point['value'] / 60:.2f} 小时（完整性未知）。")
    return {"version": VERSION, "cutoff_time": cutoff, "revisions": revisions,
        "session_ids": [previous["session_uuid"], current["session_uuid"]],
        "observations": observations, "possible_explanations": explanations,
        "next_steps": [*review["next_steps"], "下次在相同器械与负荷口径下，按相同动作和组顺序记录表现，补记实际 RIR 与组间休息。",
                       "同时查看前置动作的工作组、各组次数及 RIR；一次只核对一个条件变化，不把总吨位当作同等刺激。"],
        "missing": list(dict.fromkeys(missing)), "evidence": evidence,
        "comparisons": comparisons, "preceding_comparisons": preceding_comparisons,
        "backgrounds": backgrounds, "session_gap_hours": (instant(current["started_at"]) - instant(previous["started_at"])).total_seconds() / 3600,
        "order": {"preceding_before_target": order, "changed": order_changed,
                  "basis": "recorded_instance_position_with_available_actual_time_checks"},
        "preceding": {"name": preceding_name, "previous": _observations(before_rows[0]), "current": _observations(before_rows[1])},
        "target": {"name": target_name, "previous": _observations(after_rows[0]), "current": _observations(after_rows[1])},
        "identity": "descriptive_record_review_not_causal_confirmation"}
