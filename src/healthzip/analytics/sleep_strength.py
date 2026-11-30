"""A declared, descriptive sleep question over original comparable work sets.

No search over outcomes, sleep windows or cut points is performed. The lower
quartile of the existing preceding 28-local-day reference describes "shorter";
it is neither a clinical boundary nor a training decision rule.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from statistics import median
from zoneinfo import ZoneInfo

from healthzip.science.contracts import Window, canonical_hash, instant, result
from healthzip.science.state import observed_sleep_episodes, period_statistics

from .body_metrics import _rows

VERSION = "pretraining-sleep-original-work-set-1.0"
RELATIONSHIP = "sleep_before_same_load_original_work_position_actual_repetitions"


def _reference(episode, episodes, timezone_name, baseline_days):
    zone = ZoneInfo(timezone_name)
    end = instant(episode["event_end"]).astimezone(zone).replace(hour=0, minute=0, second=0, microsecond=0)
    start = end - timedelta(days=baseline_days)
    identity_known = bool(episode["protocol"][1] and episode["protocol"][2])
    selected = [e for e in episodes if identity_known and e.get("event_time_precision", "instant") == "instant"
        and e["protocol"] == episode["protocol"]
        and e["classification"] == episode["classification"]
        and e["episode_complete"] == episode["episode_complete"]
        and start <= instant(e["event_end"]) < end
        and e["episode_id"] != episode["episode_id"]]
    # One independent local wake date per source is the reference unit. An
    # ambiguous pair of main episodes is retained in the audit, not averaged.
    by_day = defaultdict(list)
    for e in selected:
        by_day[e["date"]].append(e)
    points = [{"date": day, "value": entries[0]["value"], "n": entries[0]["n"],
        "source_ids": entries[0]["source_record_ids"]}
        for day, entries in by_day.items() if len(entries) == 1]
    bounds = {"start": start.isoformat(), "end": end.isoformat(), "timezone": timezone_name, "closure": "[start,end)"}
    summary = period_statistics(points, bounds, end.isoformat(), "min")
    quartiles = summary["quartiles"]
    position = ("shorter" if episode["value"] < quartiles[0] else
        "longer" if episode["value"] > quartiles[2] else "typical") if quartiles else "reference_unavailable"
    return {**summary, "baseline_days": baseline_days, "position": position,
        "difference_from_median_minutes": episode["value"] - summary["value"] if summary["value"] is not None else None,
        "excluded_ambiguous_dates": sorted(day for day, entries in by_day.items() if len(entries) > 1),
        "method": "preceding_local_days_same_sleep_definition_inclusive_quartiles",
        "classification_rule": "below_Q1_shorter_above_Q3_longer_otherwise_typical_descriptive_only",
        "reason_codes": [] if identity_known else ["sleep_device_or_protocol_unknown_reference_not_comparable"],
        "excludes_evaluated_episode_and_its_local_date": True}


def _summary(group):
    rows, buckets = group["rows"], group["groups"]
    n = len(rows)
    short, typical = buckets["shorter"], buckets["typical"]
    is_main = group.get("sleep_definition") == "main"
    exposure_unit = "夜" if is_main else "个观测事件"
    exposure_count = group["distinct_sleep_events"]
    exposure_label = "不同主睡眠夜" if is_main else "不同未分类睡眠观测事件（未确认主睡眠）"
    prefix = f"{group['title']}：{group['candidate_session_count']} 个候选场次中，{n} 场配到训练前睡眠，来自 {exposure_count} 个{exposure_label}。"
    if not rows:
        return prefix + "逐场缺项与剔除原因保留；尚无可配对原值。"
    reps = [p["reps"] for p in rows]
    rirs = [p["rir"] for p in rows]
    load_text = f"{group['load']:g} {group['load_unit']}" if group["load"] is not None else "已记录自重口径"
    if len(set(reps)) == 1:
        prefix += f"这些场次都是 {load_text} × {reps[0]:g} 次"
        if all(v is not None for v in rirs) and len(set(rirs)) == 1:
            prefix += f"，记录的 RIR 都是 {rirs[0]:g}"
        prefix += "。"
        if short["session_count"]:
            exposure = "前夜睡得比自己平时短" if is_main else "训练前未分类睡眠事件的时长比本人同口径参考短"
            prefix += f"其中 {short['session_count']} 场{exposure}，这些场次也都做了 {reps[0]:g} 次。"
    labels = {"shorter": "相对较短组", "typical": "个人典型范围组", "longer": "高于个人典型范围组",
        "reference_unavailable": "个人参考不足组"}
    for key, bucket in buckets.items():
        if bucket["session_count"]:
            prefix += (f"{labels[key]} {bucket['session_count']} 场／{bucket['distinct_sleep_events']} {exposure_unit}，"
                f"实际次数 {bucket['reps']} 次，中位数 {bucket['median_reps']:g} 次。")
    if short["session_count"] and typical["session_count"]:
        prefix += f"中位数差（较短−典型）{group['median_difference']:+g} 次。"
    else:
        prefix += "逐场睡眠分钟、实际次数和个人参考差值见明细；没有两组齐备的次数差。"
    if group["counterexamples"]:
        prefix += "反例：" + "；".join(f"{p['date']} 睡眠相对较短（{p['sleep_minutes']:g} 分钟），仍完成 {p['reps']:g} 次" for p in group["counterexamples"]) + "。"
    return prefix + "这是这些记录的描述，不能把睡眠写成个人次数变化或停滞的原因。"


def build_sleep_strength(repo, strength, sessions=(), *, window_start, window_end, cutoff_time,
                         timezone_name="Asia/Shanghai", source_filter=(), baseline_days=28):
    """Return an ordinary MetricResult with explicit question and denominators.

    ``strength`` is the existing physical-condition/load/original-position
    series, as produced by multi_period.strength_facts. Each supplied point is
    clipped to this observation window; references are fetched independently.
    A report uses its own cutoff; an issued suggestion passes its issue time.
    """
    if isinstance(baseline_days, bool) or not isinstance(baseline_days, int) or baseline_days < 1:
        raise ValueError("positive_reference_days_required")
    start, end, cutoff = instant(window_start), instant(window_end), instant(cutoff_time)
    end = min(end, cutoff)
    window = Window(start.isoformat(), end.isoformat(), cutoff.isoformat(), timezone_name)
    zone = ZoneInfo(timezone_name)
    lower = start.astimezone(zone).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=baseline_days + 2)
    raw = _rows(repo, "health_sample", ["sleep_stage"], lower, end, cutoff.isoformat(), source_filter)
    episodes = observed_sleep_episodes(raw, Window(lower.isoformat(), end.isoformat(), cutoff.isoformat(), timezone_name))
    session_map = {str(s["id"]): s for s in sessions}
    output, all_exclusions, candidate_refs, paired_refs = [], [], {}, {}
    for series in strength:
        if series.get("set_type") != "work":
            continue
        candidates = [p for p in series.get("points", []) if p.get("occurred_at")
            and start <= instant(p["occurred_at"]) < end]
        if not candidates:
            continue
        streams, exclusions = defaultdict(list), []
        for point in candidates:
            refs = point.get("record_refs") or [point["record_id"]]
            for ref in refs:
                candidate_refs[str(ref)] = {"id": ref, "session_id": point["session_id"]}
            at = (session_map.get(str(point["session_id"]), {}).get("started_at")
                or point.get("training_started_at"))
            reason = ("physical_condition_or_original_position_not_uniquely_comparable"
                if not series.get("condition_known") or not point.get("comparison_eligible") else
                "actual_repetitions_missing" if point.get("value") is None else
                "training_start_unknown" if not at else None)
            if reason:
                exclusions.append({"record_refs": refs, "session_id": point["session_id"], "date": point.get("date"), "reason": reason})
                continue
            started = instant(at)
            before = [e for e in episodes if started - timedelta(hours=24) < instant(e["event_end"]) <= started and e["value"] > 0]
            unknown_timing = [e for e in before if e.get("event_time_precision", "instant") != "instant"]
            if unknown_timing:
                exclusions.append({"record_refs": refs, "session_id": point["session_id"], "date": point.get("date"),
                    "reason": "sleep_time_precision_unknown_direction_not_identifiable",
                    "episode_refs": [e["episode_id"] for e in unknown_timing]})
            before = [e for e in before if e.get("event_time_precision", "instant") == "instant"]
            by_protocol = defaultdict(list)
            for episode in before:
                by_protocol[tuple(episode["protocol"])].append(episode)
            if not before:
                exclusions.append({"record_refs": refs, "session_id": point["session_id"], "date": point.get("date"), "reason": "no_sleep_event_ended_in_pretraining_24_elapsed_hours"})
            for protocol, options in by_protocol.items():
                mains = [e for e in options if e.get("classification") == "main"]
                options = mains or [e for e in options if e.get("classification") != "nap"]
                if len(options) != 1:
                    exclusions.append({"record_refs": refs, "session_id": point["session_id"], "source_identity": list(protocol),
                        "reason": "multiple_or_no_main_sleep_events_no_unique_exposure", "episode_refs": [e["episode_id"] for e in options]})
                    continue
                episode = options[0]
                reference = _reference(episode, episodes, timezone_name, baseline_days)
                known = (instant(episode["available_at"]) <= started
                    if episode.get("available_at") and not episode.get("historical_visibility_unknown") else None)
                row = {"record_refs": refs, "session_id": point["session_id"], "date": point.get("date"),
                    "training_started_at": at, "training_ended_at": session_map.get(str(point["session_id"]), {}).get("ended_at"),
                    "reps": point["value"], "rir": point.get("rir"), "rir_interval": point.get("rir_interval"),
                    "rpe": point.get("rpe"), "rpe_scale": point.get("rpe_scale"), "effort_protocol": point.get("effort_protocol"),
                    "physical_condition": point.get("physical_condition"), "revision": point.get("revision"),
                    "stop_reason": point.get("stop_reason"), "quality": point.get("quality"),
                    "recorded_load": point.get("recorded_load"), "recorded_unit": point.get("recorded_unit"),
                    "sleep_minutes": episode["value"], "sleep_unit": "min", "sleep_episode_id": episode["episode_id"],
                    "sleep_date": episode["date"], "sleep_start": episode["event_start"], "sleep_end": episode["event_end"],
                    "sleep_source_record_ids": episode["source_record_ids"], "sleep_source_revisions": episode.get("source_revisions", []),
                    "sleep_available_at": episode.get("available_at"), "known_before_training": known,
                    "sleep_classification": episode["classification"], "sleep_episode_complete": episode["episode_complete"],
                    "reference": reference, "classification": reference["position"],
                    "exercise_position": point.get("exercise_position"), "prior_completed_work_sets": point.get("prior_completed_work_sets"),
                    "prior_set_refs": point.get("prior_set_refs", []), "rest_seconds": point.get("rest_seconds"),
                    "unrecorded_confounders": "unknown_not_assumed_absent"}
                streams[(protocol, episode["classification"], episode["episode_complete"])].append(row)
                for ref in refs:
                    paired_refs[str(ref)] = {"id": ref, "session_id": point["session_id"]}
        all_exclusions.extend(exclusions)
        # No exposure still produces a concrete per-series missingness record.
        for key, rows in (streams.items() if streams else [(None, [])]):
            rows.sort(key=lambda p: (instant(p["training_started_at"]), str(p["session_id"])))
            for index, row in enumerate(rows):
                row["previous_comparable_session_elapsed_hours"] = (
                    (instant(row["training_started_at"]) - instant(rows[index - 1]["training_started_at"])).total_seconds() / 3600
                    if index else None)
            buckets = {}
            for label in ("shorter", "typical", "longer", "reference_unavailable"):
                items = [p for p in rows if p["classification"] == label]
                reps = [p["reps"] for p in items]
                buckets[label] = {"session_count": len({p["session_id"] for p in items}),
                    "distinct_sleep_nights": len({p["sleep_episode_id"] for p in items}) if key and key[1] == "main" else None,
                    "distinct_sleep_events": len({p["sleep_episode_id"] for p in items}),
                    "reps": reps, "unit": "次", "median_reps": median(reps) if reps else None,
                    "dates": [p["date"] for p in items], "record_refs": [r for p in items for r in p["record_refs"]]}
            short, typical = buckets["shorter"], buckets["typical"]
            difference = short["median_reps"] - typical["median_reps"] if short["reps"] and typical["reps"] else None
            counter = [p for p in rows if p["classification"] == "shorter" and typical["median_reps"] is not None and p["reps"] >= typical["median_reps"]]
            support = [p for p in rows if p["classification"] == "shorter" and typical["median_reps"] is not None and p["reps"] < typical["median_reps"]]
            adjacent = [{"previous_session_id": a["session_id"], "session_id": b["session_id"],
                "previous_record_refs": a["record_refs"], "record_refs": b["record_refs"],
                "from_date": a["date"], "to_date": b["date"], "reps_difference": b["reps"] - a["reps"],
                "sleep_minutes_difference": b["sleep_minutes"] - a["sleep_minutes"],
                "independence": "overlapping_adjacent_descriptions_not_independent_experiments"}
                for a, b in zip(rows, rows[1:])]
            limits = ["固定前24实际小时召回；优先唯一已声明主睡眠，否则仅唯一未分类观测事件；小睡不替代主睡眠。",
                "个人参考是前28本地日同设备/协议/睡眠口径的有效日期；缺日不补零，四分位范围不是测量误差或个人目标。",
                "实际 RIR、动作位置、前序工作组和已知休息保留；未知疾病、饮酒和压力不填成无。",
                "尚无适用于该原组位实际次数结局的经核验个人关联推断方法，仅描述原值、分布和反例。"]
            if rows and len({p["reps"] for p in rows}) == 1:
                limits.append("实际次数无变异，不支持以睡眠解释个人次数停滞。")
            if rows and len({p["sleep_minutes"] for p in rows}) == 1:
                limits.append("配对睡眠时长无变异，不能估计随睡眠变化的次数差。")
            if any(p["known_before_training"] is not True for p in rows):
                limits.append("部分睡眠在训练前已发生但当时尚不可见或可见时间未知；只用于本截止的回顾。")
            if any(p["rir"] is None for p in rows):
                limits.append("RIR 缺失或只有边界时保留原协议，不能认定努力相同。")
            observed_conditions = {name: list(dict.fromkeys(p.get(name) for p in rows))
                for name in ("rir", "exercise_position", "prior_completed_work_sets", "rest_seconds")}
            if any(len([v for v in values if v is not None]) > 1 for values in observed_conditions.values()):
                limits.append("已记录努力、动作顺序、前序工作组或休息条件存在差别；分组次数差未调整这些差别，不能作个人解释。")
            group = {"series_id": series["series_id"], "relationship_id": RELATIONSHIP,
                "fact_id": canonical_hash([VERSION, series["series_id"], key, rows, exclusions]),
                "title": series["title"], "exercise": series["exercise"], "position": series["position"],
                "condition_key": series["condition_key"], "load": series["load"],
                "load_unit": candidates[0].get("unit") or candidates[0].get("recorded_unit") or "未知单位",
                "load_basis": series["load_basis"], "sleep_source_identity": list(key[0]) if key else None,
                "sleep_definition": key[1] if key else None, "candidate_session_count": len({p["session_id"] for p in candidates}),
                "paired_session_count": len({p["session_id"] for p in rows}),
                "distinct_sleep_nights": len({p["sleep_episode_id"] for p in rows}) if key and key[1] == "main" else None,
                "distinct_sleep_events": len({p["sleep_episode_id"] for p in rows}),
                "rows": rows, "groups": buckets, "median_difference": difference, "difference_unit": "次",
                "support": support, "counterexamples": counter, "adjacent_changes": adjacent,
                "exclusions": exclusions, "observed_conditions": observed_conditions,
                "limitations": limits, "status": "descriptive_only"}
            group["summary"] = _summary(group)
            output.append(group)
    contract = {"question_id": RELATIONSHIP, "exposure": "sleep_minutes_before_actual_training_start",
        "outcome": "actual_completed_repetitions_at_same_physical_condition_load_original_work_position",
        "direction": "sleep_event_end_before_training_start", "lookback_elapsed_hours": 24,
        "baseline_days": baseline_days, "reference_cutoff": "start_of_evaluated_sleep_local_wake_date",
        "visibility_cutoff": cutoff.isoformat(), "comparison_unit": "one_original_work_position_per_stable_session",
        "hypothesis": "descriptive_shorter_than_personal_Q1_vs_personal_IQR_repetitions_no_causal_estimation",
        "not_a_training_decision_rule": True}
    value = {"version": VERSION, "contract": contract, "groups": output,
        "summary": [g["summary"] for g in output], "exclusions": all_exclusions,
        "raw_sleep_records": raw, "sleep_episodes": episodes}
    metric = result("STR-12", window, value=value, unit="次", evidence_status="descriptive",
        data_status="valid" if paired_refs else "insufficient", records=list(candidate_refs.values()),
        valid_n=len(paired_refs), total_n=len(candidate_refs), count_domain="unique_original_work_set_records",
        reasons=["descriptive_sleep_strength_no_personal_causal_or_prescriptive_inference"],
        parameter_set_id=VERSION, relationship_id=RELATIONSHIP, computed_at=cutoff.isoformat(),
        computed_at_semantics="deterministic_as_of_projection_timestamp_report_created_at_records_execution")
    metric["fact_id"] = canonical_hash([VERSION, window.as_dict(), cutoff.isoformat(), value])
    return metric
