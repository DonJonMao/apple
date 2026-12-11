"""Descriptive, full-sequence observations for the existing report facts.

These are record descriptions, never capacity tests, causal estimates or rules
for changing a training prescription. Model/display projections may be bounded;
the calculations here always consume the complete supplied series.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from statistics import median

from healthzip.science.contracts import canonical_hash, instant

VERSION = "report-observations-2"


def _n(value):
    return f"{value:g}" if isinstance(value, (int, float)) else str(value)


def segment(points):
    points = sorted((p for p in points if p.get("value") is not None),
                    key=lambda p: (instant(p["occurred_at"]), p["id"]))
    transitions, excluded = [], []
    session_counts = Counter(p["session_id"] for p in points)
    for before, after in zip(points, points[1:]):
        # Distinct sessions keep their actual order, including on one day.
        # Repeated instances in one session are not independent retests.
        if before["session_id"] == after["session_id"]:
            continue
        if (not before.get("comparison_eligible", True) or not after.get("comparison_eligible", True)
                or session_counts[before["session_id"]] != 1 or session_counts[after["session_id"]] != 1):
            excluded.append({"from_ref": before["id"], "to_ref": after["id"], "reason": "ambiguous_or_ineligible_conditions"})
            continue
        transitions.append({"from_ref": before["id"], "to_ref": after["id"],
                            "from_date": before["date"], "to_date": after["date"],
                            "before": before["value"], "after": after["value"],
                            "delta": after["value"] - before["value"]})
    deltas = [p["delta"] for p in transitions]
    up, down = any(d > 0 for d in deltas), any(d < 0 for d in deltas)
    pattern = ("insufficient" if not transitions else "fluctuating" if up and down else
               "rising" if up else "falling" if down else "recorded_equal")
    if excluded:
        pattern = "partly_incomparable"
    tail = []
    for pair in reversed(transitions):
        if tail and pair["to_ref"] != tail[-1]["from_ref"]:
            break
        if pair["delta"] >= 0:
            break
        tail.append(pair)
    if tail and tail[0]["to_ref"] != points[-1]["id"]:
        tail = []
    values = [p["value"] for p in points]
    return {"pattern": pattern, "records": len(points),
            "sessions": len({p["session_id"] for p in points}),
            "dates": sorted({p["date"] for p in points}),
            "first": values[0] if values else None, "last": values[-1] if values else None,
            "median": median(values) if values else None, "max": max(values) if values else None,
            "max_refs": [p["id"] for p in points if p["value"] == max(values)] if values else [],
            "transitions": transitions, "excluded_transitions": excluded, "trailing_decreases": len(tail),
            "tail": list(reversed(tail))}


def _paired_changes(points, observations):
    """Pair one source/protocol with distinct successive training sessions."""
    pairs, missing = [], []
    for before, after in zip(points, points[1:]):
        if before["session_id"] == after["session_id"] or before["date"] == after["date"]:
            continue
        if not before.get("comparison_eligible", True) or not after.get("comparison_eligible", True):
            missing.append({"from_ref": before["id"], "to_ref": after["id"], "reason": "conditions_not_eligible"})
            continue
        left, right = observations(before), observations(after)
        if len(left) != 1 or len(right) != 1:
            missing.append({"from_ref": before["id"], "to_ref": after["id"]})
            continue
        a, b = left[0], right[0]
        left_protocol, right_protocol = a.get("source_protocol") or a.get("protocol"), b.get("source_protocol") or b.get("protocol")
        if not left_protocol or not right_protocol or left_protocol != right_protocol:
            missing.append({"from_ref": before["id"], "to_ref": after["id"], "reason": "source_protocol_changed"})
            continue
        pairs.append({"from_ref": before["id"], "to_ref": after["id"],
                      "from_date": before["date"], "to_date": after["date"],
                      "outcome_before": before["value"], "outcome_after": after["value"],
                            "outcome_unit": after.get("unit"),
                      "body_before": a["value"], "body_after": b["value"],
                      "body_refs": [a.get("record_refs", [a.get("record_ref")]),
                                    b.get("record_refs", [b.get("record_ref")])],
                      "source_protocol": b.get("source_protocol") or b.get("protocol"),
                      "baseline": b.get("personal_reference")})
    return pairs, missing


def body_observations(points):
    def sleep(p):
        return [{**s, "value": s["minutes"]} for s in p.get("sleep") or ()]

    sleep_pairs, missing = _paired_changes(points, sleep)
    # Shorter sleep is an exposure description, not a threshold or causal test.
    support = [p for p in sleep_pairs if p["body_after"] < p["body_before"]
               and p["outcome_after"] < p["outcome_before"]]
    contrary = [p for p in sleep_pairs if (p["outcome_after"] < p["outcome_before"]
                and p["body_after"] >= p["body_before"]) or
                (p["body_after"] < p["body_before"] and p["outcome_after"] >= p["outcome_before"])]
    result = {"sleep": {"status": "missing_or_unpaired" if not sleep_pairs else
                         "mixed_observations" if support and contrary else
                         "cochange_observed" if support else "not_supported_by_pairs" if contrary else "observed_pairs",
                         "pairs": sleep_pairs, "support": support, "counterexamples": contrary,
                         "missing": missing}, "physiology": []}
    identities = {(o["metric"], tuple(o.get("source_protocol") or ()))
                  for p in points for o in p.get("physiology") or ()}
    for metric, protocol in sorted(identities, key=str):
        def matched(p):
            return [o for o in p.get("physiology") or () if o["metric"] == metric
                    and tuple(o.get("source_protocol") or ()) == protocol]
        pairs, absent = _paired_changes(points, matched)
        # For RHR only, increasing values and decreasing repetitions co-occur.
        # SDNN retains raw observations without assigning recovery meaning.
        supporting = [p for p in pairs if metric == "resting_heart_rate_bpm"
                      and p["outcome_after"] < p["outcome_before"] and p["body_after"] > p["body_before"]]
        counter = [p for p in pairs if metric == "resting_heart_rate_bpm" and
                   ((p["outcome_after"] < p["outcome_before"] and p["body_after"] <= p["body_before"])
                    or (p["body_after"] > p["body_before"] and p["outcome_after"] >= p["outcome_before"]))]
        result["physiology"].append({"metric": metric, "source_protocol": list(protocol),
            "status": "missing_or_unpaired" if not pairs else "mixed_observations" if supporting and counter else
                      "cochange_observed" if supporting else "not_supported_by_pairs" if counter else "observed_pairs",
            "pairs": pairs, "support": supporting, "counterexamples": counter, "missing": absent})
    return result


def bind_action_plan(action, plan, condition=None):
    """Keep duplicate plan instances and condition changes explicit."""
    candidates = [p for p in plan if p["exercise_id"] == action["exercise_id"]
                  and p.get("applicability") == "included_in_current_plan"]
    action["plan"] = None
    action["plan_status"] = "not_scheduled" if plan else "not_selected"
    if len(candidates) != 1:
        if candidates:
            action["plan_status"] = "ambiguous_instances"
        return
    selected = candidates[0]
    position = action["set_position"]
    sets = (selected.get("targets") or {}).get("sets") or []
    if sets and (not position or position > len(sets)):
        action["plan_status"] = "group_not_scheduled"
        return
    changes = []
    before = condition or action.get("comparison_condition") or {}
    after = selected.get("condition") or {}
    for key, value in before.items():
        other = after.get("reference_protocol") if key == "protocol" else after.get(key)
        if value is not None and other is not None and value != other:
            changes.append(key)
    target = sets[position - 1] if sets and position else {}
    for key, previous in (("load_value", action.get("recorded_load")), ("load_unit", action.get("recorded_load_unit"))):
        if target.get(key) is not None and previous is not None and target[key] != previous:
            changes.append(key)
    action["plan"] = selected
    action["plan_status"] = "conditions_changed" if changes else "selected"
    action["plan_condition_changes"] = changes


def describe_case(rows, plan, scope):
    groups = defaultdict(list)
    for row in rows:
        groups[row["series_id"]].append(row)
    facts = []
    for sid, group in sorted(groups.items()):
        group.sort(key=lambda p: (instant(p["occurred_at"]), p["id"]))
        current = [p for p in group if p["phase"] == "in_period"]
        reference = [p for p in group if p["phase"] != "in_period"]
        selected = current if scope["kind"] != "pretraining" else group
        first = group[0]
        facts.append({"series_id": sid, "exercise_id": first["exercise_id"], "exercise": first["exercise"],
            "set_position": first["set_position"], "load": first["load"], "load_unit": first["load_unit"],
            "load_basis": first["load_basis"], "unit": first["unit"], "points": group,
            "condition_key": canonical_hash([first["exercise_id"], first["condition"], first["set_position"],
                                               first["load"], first["load_unit"], first.get("mode"), first["unit"]]),
            "in_period": segment(selected), "reference": segment(reference),
            "body": body_observations(selected),
            "order_changed": len({p["exercise_position"] for p in selected if p["exercise_position"] is not None}) > 1,
            "limitations": sorted({r for p in selected for r in p["limitations"]})})
    active = [f for f in facts if f["in_period"]["records"]]
    # Keep improving and declining tasks when they diverge. A moved but
    # unchanged auxiliary task cannot displace the task whose values changed.
    changed = [f for f in active if f["in_period"]["pattern"] not in {"recorded_equal", "insufficient"}]
    focus = changed or active
    actions = []
    for fact in focus:
        points = [p for p in fact["points"] if p["phase"] == "in_period"] or fact["points"]
        last = points[-1]
        action = {"id": canonical_hash([VERSION, fact["condition_key"], last["id"], last["revision"]]),
            "exercise_id": fact["exercise_id"], "exercise": fact["exercise"], "series_id": fact["series_id"],
            "set_position": fact["set_position"], "condition_key": fact["condition_key"],
            "baseline": {k: last.get(k) for k in ("id", "revision", "date", "value", "unit", "session_id",
                                                "exercise_position", "prior_completed_work_sets", "rir", "rir_interval", "rest_seconds")},
            "finding_refs": [p["id"] for p in points], "comparison_condition": last["condition"],
            "recorded_load": last["load"], "recorded_load_unit": last["load_unit"],
            "status": "awaiting_observation", "order_changed": fact["order_changed"],
            "conditions": ["usual_state_and_no_discomfort", "fatigue_or_unusual_warmup", "discomfort", "unknown_state", "not_scheduled"],
            "updates": ["rise", "level_below_prior_high", "fall", "divergent", "no_new_record", "incompatible_conditions"]}
        bind_action_plan(action, plan)
        actions.append(action)
    return facts, actions


def fact_reading(fact):
    s = fact["in_period"]
    points = [p for p in fact["points"] if p["phase"] == "in_period"]
    if not points:
        return f"{fact['exercise']}：本月没有已记录实际组，历史记录另列。"
    unit = {"repetitions": "次", "s": "秒", "m": "米"}.get(fact["unit"], fact["unit"])
    basis = {"per_hand": "每只", "per_implement": "每只", "per_dumbbell_kg": "每只",
             "total_external": "合计外重", "external_total_kg": "合计外重"}.get(fact.get("load_basis"), "")
    load = f"{basis}{_n(fact['load'])} {fact.get('load_unit') or ''}" if fact.get("load") is not None else "负荷口径见原组"
    if fact.get("load_basis") == "bodyweight_no_external":
        load = "徒手／无外加负荷"
    prefix = f"{fact['exercise']}（{load}，第 {fact['set_position']} 个工作组）"
    if s["pattern"] == "partly_incomparable":
        text = (f"{points[0]['date']} 至 {points[-1]['date']} 保留 {len(points)} 条实际记录，"
                f"首末值 {_n(s['first'])}→{_n(s['last'])} {unit}；部分组的条件或实例不能唯一配对，不能把它们连成可比升降轨迹。")
    elif not s["transitions"]:
        text = f"{points[-1]['date']} 记录 {_n(points[-1]['value'])} {unit}，跨场记录不足。"
    elif s["trailing_decreases"] and s["pattern"] == "fluctuating":
        first = s["tail"][0]
        maxima = [p for p in points if p["id"] in s["max_refs"]]
        top = maxima[-1]
        text = (f"月内有升有降，{top['date']} 达到记录最高值 {_n(s['max'])} {unit}；"
                f"{first['from_date']} 至 {points[-1]['date']} 连续 {s['trailing_decreases']} 次相邻减少，"
                f"最近记录为 {_n(s['last'])} {unit}。")
    elif s["pattern"] == "recorded_equal":
        text = f"{s['sessions']} 场记录均为 {_n(s['last'])} {unit}；记录值未变不等于已测出能力持平。"
    else:
        changes = s["transitions"]
        nonzero = [p for p in changes if p["delta"]]
        label = ("各次记录逐次增加" if all(p["delta"] > 0 for p in changes) else
                 "各次记录逐次减少" if all(p["delta"] < 0 for p in changes) else
                 "最后一场首次减少" if len(nonzero) == 1 and nonzero[-1] == changes[-1] and nonzero[-1]["delta"] < 0 else
                 "记录有升有降" if s["pattern"] == "fluctuating" else "记录分步增加" if s["pattern"] == "rising" else "记录分步减少")
        text = f"{points[0]['date']} 至 {points[-1]['date']}，{_n(s['first'])}→{_n(s['last'])} {unit}，{label}。"
    text += f" 本期中位数 {_n(s['median'])} {unit}。"
    ref = fact["reference"]
    if ref["records"]:
        text += f" 历史 {ref['records']} 条参照中位数 {_n(ref['median'])} {unit}，不代表完整上月能力。"
    if fact["order_changed"]:
        text += " 动作顺序发生改变，应先核对对应日期与前序任务。"
    return prefix + "：" + text


def body_reading(fact):
    lines = []
    outcome = "次数" if fact["unit"] == "repetitions" else "完成时长" if fact["unit"] == "s" else "完成距离" if fact["unit"] == "m" else "记录值"
    sleep = fact["body"]["sleep"]
    for pair in sleep["counterexamples"]:
        if pair["outcome_after"] < pair["outcome_before"]:
            lines.append(f"{pair['to_date']} {outcome}回落前主睡眠 {_n(pair['body_after'])} 分钟，未比前一场缩短。")
        else:
            change = (f"{outcome}反而从 {_n(pair['outcome_before'])} 增至 {_n(pair['outcome_after'])}" if pair["outcome_after"] > pair["outcome_before"] else
                      f"{outcome}仍为 {_n(pair['outcome_after'])}")
            lines.append(f"{pair['to_date']} 主睡眠缩短至 {_n(pair['body_after'])} 分钟，{change}。")
    if sleep["pairs"]:
        if sleep["support"]:
            lines.append(f"存在较短睡眠与{outcome}减少共同出现的记录，仍需核对相反观察及执行条件，不能确定原因。")
        elif any(p["outcome_after"] < p["outcome_before"] for p in sleep["pairs"]):
            lines.append("这些配对不支持直接将回落归因于前夜睡眠时长减少。")
        else:
            lines.append("这些配对只描述睡眠时长与实际表现共同出现的情况，不足以确定个人因果或恢复状态。")
    for item in fact["body"]["physiology"]:
        if item["metric"] == "STATE-FATIGUE":
            lines.append("已有训练前可见的主观疲劳记录；量表或协议未明确，不能把数值自动归类为明显疲劳，也不据此推断局部恢复。")
            continue
        if item["metric"] == "hrv_sdnn_ms" and item["pairs"]:
            pair = item["pairs"][-1]
            lines.append(f"{pair['to_date']} 练前同来源 SDNN 记录 {_n(pair['body_before'])}→{_n(pair['body_after'])} ms；"
                         "配对原值与个人参照保留，不能由其升降独立判断整体或局部恢复。")
            continue
        if item["metric"] != "resting_heart_rate_bpm":
            continue
        for pair in item["support"]:
            lines.append(f"{pair['to_date']} 练前静息心率 {_n(pair['body_before'])}→{_n(pair['body_after'])} bpm 与{outcome}减少共同出现；优先核对当日感受、热身及整体安排。")
            if baseline := pair.get("baseline"):
                if baseline.get("median") is not None:
                    lines.append(f"该时点此前同来源同协议有 {baseline['days']} 个已记录日，个人参照中位数 {_n(baseline['median'])} bpm；参照覆盖不是恢复阈值。")
        for pair in item["counterexamples"]:
            lines.append(f"{pair['to_date']} 静息心率 {_n(pair['body_before'])}→{_n(pair['body_after'])} bpm、{outcome} {_n(pair['outcome_before'])}→{_n(pair['outcome_after'])}，限制了用该指标直接解释回落。")
    if not sleep["pairs"] and not fact["body"]["physiology"]:
        lines.append("没有可用的练前身体配对，先核对已记录执行条件，并在训练当天确认状态。")
    return lines


def attach_report_plan(multi, repo, selection):
    """An explicitly selected unfinished session is a plan, never a template guess."""
    from healthzip.training.service import TrainingService

    identity = (selection or {}).get("report_plan_session_id")
    if identity is None:
        multi.pop("report_plan", None)
        return
    sessions = TrainingService(repo).sessions_as_of(cutoff_time=multi["window"]["cutoff_time"])
    session = next((s for s in sessions if str(s["id"]) == str(identity)
                    or str(s.get("session_uuid")) == str(identity)), None)
    if session is None or session.get("session_status") not in {"in_progress", "draft", "paused"}:
        raise ValueError("report_plan_session_not_visible_or_unfinished")
    actions = []
    for action in session.get("exercises", ()):
        actions.append({"exercise_id": action["catalog_id"], "exercise": action["exercise"]["name"],
                        "instance_id": action["id"], "position": action["position"],
                        "condition": action["condition"], "targets": action.get("planned") or {},
                        "applicability": "included_in_current_plan",
                        "session_id": session["id"], "template_id": session.get("template_id"),
                        "template_version": session.get("template_version"), "session_revision": session.get("revision")})
    multi["report_plan"] = {"status": "selected_unfinished_session", "session_id": session["id"],
                            "template_id": session.get("template_id"), "template_version": session.get("template_version"),
                            "available_at": session.get("available_at"), "actions": actions}
