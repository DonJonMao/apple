"""Structurally valid controlled model outputs for transport and browser tests."""
from __future__ import annotations

import json
from collections import defaultdict

_METHOD_TEXT = {
    "specificity": "比较围绕记录中的原任务条件，本案只讨论已记录表现。",
    "order": "动作先后可能影响当场表现，排序差异值得作为待检验条件。",
    "effort": "记录的余力有助于判断工作组之间是否处于相近的努力条件。",
    "reliability": "固定负荷的复测才能帮助区分波动和持续变化。",
    "representation": "动作代表性取决于已声明目标和实际动作条件。",
    "missingness": "缺少记录不能作为实际完成或没有变化的依据。",
}
_SUMMARIES = {
    "week": "本周表现和跨周背景分别核对，近期例外值得复测。",
    "month": "月内表现以原组轨迹为依据，末段例外需要另作观察。",
    "pretraining": "本次计划可用已有同条件表现作参照，优先核对最近的变化。",
}


def expand_timeline_records(case):
    """Read each original with its timeline and shared facts, preserving old packets."""
    fields = ("relative_day", "phase", "value", "exercise_position", "rir")
    records = {alias: dict(row) for alias, row in (case.get("records") or {}).items()}
    tracks = case.get("tracks") or {}
    sessions = case.get("sessions") or {}
    for alias, track in tracks.items():
        for original, *values in track.get("timeline", ()):
            if original in records:
                timeline = {field: value for field, value in zip(fields, values) if value is not None}
                records[original] = {"track": alias, **timeline, **records[original]}
    for alias, record in records.items():
        track = tracks.get(record.get("track"), {})
        action = {"action": track["exercise"]} if track.get("exercise") else {}
        records[alias] = {**track.get("common", {}), **sessions.get(record.get("session"), {}), **action, **record}
    return records


def controlled_response(request, *, direction="improving", confidence="moderate", action=None, narrative=None,
                        preferred_topics=("specificity", "order", "effort", "reliability"), candidate=None):
    """Respond to both the current contract and older acceptance checkouts."""
    case = json.loads(request["messages"][1]["content"])["case"]
    if "comparisons" in case:
        from tests.muscle_judgment_selection_fixture import controlled_selection_response

        return controlled_selection_response(request, direction=direction, confidence=confidence,
                                             action=action, candidate=candidate)
    return legacy_response(request, direction=direction, confidence=confidence, action=action, narrative=narrative,
                           preferred_topics=preferred_topics, candidate=candidate)


def legacy_response(request, *, direction="improving", confidence="moderate", action=None, narrative=None,
                    preferred_topics=("specificity", "order", "effort", "reliability"), candidate=None):
    """Build the baseline prose response for frozen playback and adversarial tests."""
    packet = json.loads(request["messages"][1]["content"])
    case, sources = packet["case"], packet["sources"]
    records, plans = expand_timeline_records(case), case["action_options"]
    narrative = narrative or {}
    details = {alias: method for source in sources.values() for alias, method in source["method_claims"].items()}
    selected = []
    for topic in preferred_topics:
        for key, method in details.items():
            if method["topic"] != topic or key in selected:
                continue
            refs = list(dict.fromkeys([*selected, key, *method.get("companion_methods", [])]))
            if len(refs) <= 5:
                selected = refs
                break
    if not selected:
        key, method = next(iter(details.items()))
        selected = list(dict.fromkeys([key, *method.get("companion_methods", [])]))
    cited = selected[:]

    by_track = defaultdict(dict)
    for key, point in records.items():
        if point.get("comparable") is not False and (track := point.get("track")):
            by_track[(point["action"], track)][point.get("relative_day")] = key
    viable = {track: [by_day[day] for day in sorted(by_day)] for track, by_day in by_track.items()
              if len(by_day) >= (3 if direction == "stable" else 2)}
    actions = {}
    for pair, refs in viable.items():
        original = actions.get(pair[0])
        if original is None or len(refs) > len(original):
            actions[pair[0]] = refs
    scope = "target_tasks" if len(actions) >= 2 else "single_action" if actions else "insufficient"
    decisive = [ref for refs in list(actions.values())[:3] for ref in (refs[0], *refs[-2:])]
    decisive = list(dict.fromkeys(decisive)) or list(records)[:4]
    recent_records = sorted(records, key=lambda key: records[key].get("relative_day", -999))[-4:]
    paired_body = [ref for ref, row in records.items() if row.get("pre_session_sleep_minutes") or row.get("pre_session_body")]
    body_records = paired_body[-4:] or list(case.get("body", {}))[:4] or recent_records[-2:]
    current_records = (case.get("recent_originals", recent_records) or [])[-4:]
    counter = next((refs[-2:] for refs in viable.values() if len(refs) >= 2
                    and records[refs[-1]].get("value", 0) < records[refs[0]].get("value", 0)), None)
    if narrative.get("counterevidence") and not counter:
        counter = recent_records[-2:]
    target_action = action or next(iter(case.get("focus_actions") or plans))
    if target_action not in plans:
        target_action = next(key for key, plan in plans.items() if plan["exercise"] == action)
    mode = plans[target_action].get("mode") or plans[target_action].get("measurement_mode")
    observed_only = plans[target_action].get("applicability") == "observed_action_only"
    measure = {"duration": "duration_s", "distance": "distance_m"}.get(mode, "reps")
    month_tracks = [(track[0] == plans[target_action]["exercise"], filtered) for track, group in viable.items()
                    if len(filtered := [ref for ref in group if records[ref].get("phase") == "in_period"]) >= 3]
    transition_refs = max(month_tracks, key=lambda entry: (entry[0], len(entry[1])))[1] if month_tracks else []

    def statement(key, default, rc, sc=()):
        return {"text": narrative.get(key, default), "records": rc, "sources": list(sc)}

    past = case.get("prior_judgment")
    change = None
    if past:
        tag = "unchanged" if past["direction"] == direction else (
            "reversed" if {past["direction"], direction} == {"improving", "declining"} else "weakened")
        change = {"status": tag, "statement": statement("change", "新增的可查记录改变或延续了先前观察的依据。",
                                                        (past.get("new_records") or recent_records)[-8:], cited)}
    return {
        "direction": direction, "confidence": confidence, "judgment_scope": scope,
        "summary": statement("summary", _SUMMARIES[case["entry"]], decisive, cited),
        "support": [statement("support", "部分记录保留了能够反复核对的任务条件。", decisive, cited)],
        "counterevidence": ([statement("counterevidence", "有动作的观察和整体判断并不一致，仍需按原条件复测。",
                                       counter, cited)] if counter else []),
        "body_explanation": statement("body_explanation", "身体背景仅在配对且当时已知的范围内解释，未知不按正常处理。",
                                      body_records, cited),
        "recent": (statement("recent", "最近的场次提供了需要独立核对的观察。", current_records)
                   if current_records else None),
        "transition": (statement("transition", "月内阶段变化需要沿原组轨迹查看。",
                                 [transition_refs[0], transition_refs[len(transition_refs)//2], transition_refs[-1]], cited)
                       if "transition" in narrative and transition_refs else None),
        "change": change,
        "sensitivity": statement("sensitivity", "去掉主要动作后，判断对其余可比记录更敏感。", decisive),
        "methods": [{"source": ref, "text": _METHOD_TEXT.get(details[ref]["topic"],
                      "文献仅帮助限定比较范围，个人观察须回到实际原组。")}
                    for ref in cited],
        "next_step": {"action_ref": target_action,
                      "kind": "review_existing_candidate" if candidate else "record_missing_condition" if observed_only else
                              "repeat_original_conditions",
                      "condition": narrative.get("condition", "尚无当前计划，先确认下次是否安排该动作及当日状态。" if observed_only else
                                                 "当日状态接近平常、无相关不适且热身无异常，并且计划允许时核对实际表现。" if case["entry"] == "month" else
                                                 "沿用原条件并记录首个工作组的实际表现和努力程度。"),
                      "record": [measure, "equipment", "exercise_position"],
                      "would_support": narrative.get("would_support", "相同任务条件下重复出现的变化支持现有判断。"),
                      "would_weaken": narrative.get("would_weaken", "匹配后若变化方向不同，需要降低对原判断的把握。"),
                      "candidate_ref": candidate},
    }
