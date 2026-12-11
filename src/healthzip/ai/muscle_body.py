"""Bind selected body context to computed pairs without generating new facts."""
from __future__ import annotations

from healthzip.science.contracts import canonical_hash


def body_options(case, records):
    options, identities = {}, set()
    focus = {case["action_options"][ref]["exercise"] for ref in case.get("focus_actions", ())}
    for fact in case.get("computed_observations", ()):
        if focus and fact.get("exercise_id") not in focus:
            continue
        body = fact.get("body") or {}
        groups = [("previous_main_sleep", body.get("sleep") or {}),
                  *((item.get("metric"), item) for item in body.get("physiology", ()))]
        for metric, group in groups:
            if not group.get("pairs_total"):
                continue
            pairs = [*group.get("pairs", ()), *group.get("support", ()), *group.get("counterexamples", ())]
            refs = list(dict.fromkeys(ref for pair in pairs for key in ("from_ref", "to_ref")
                                      if (ref := pair.get(key)) in records))
            if not refs:
                continue
            status = group["status"]
            identity = canonical_hash([metric, status, group.get("source_protocol"),
                [(p.get("from_date"), p.get("to_date"), p.get("body_before"), p.get("body_after")) for p in pairs]])
            if identity in identities:
                continue
            identities.add(identity)
            options[f"H{len(options) + 1}"] = {"metric":metric, "status":status, "records":refs[:12],
                "paired_changes":group["pairs_total"], "supporting_changes":group.get("support_total", 0),
                "contrary_changes":group.get("counterexamples_total", 0),
                "followup_focus":"day_state_and_overall_arrangement" if group.get("support_total") else
                                 "execution_conditions_and_day_state"}
    if not options:
        refs = [ref for ref, row in records.items() if row.get("record_kind") != "body"]
        paired = [ref for ref in refs if records[ref].get("sleep") or records[ref].get("physiology")]
        options["H1"] = {"metric":"recorded_body_context", "status":"recorded_unpaired_context" if paired else "missing_or_unpaired",
                         "records":(paired or refs)[-12:],
                         "followup_focus":"execution_conditions_and_day_state"}
    return options


def selected_body(ref, options, records):
    if not isinstance(ref, str) or ref not in options:
        raise ValueError("selection_body_context_must_use_a_supplied_option")
    option = options[ref]
    refs = option["records"]
    if not refs or any(original not in records for original in refs):
        raise ValueError("selection_body_context_originals")
    status, metric = option["status"], option["metric"]
    if status == "missing_or_unpaired":
        text = "当前没有可用的练前身体配对，缺失不代表状态正常；先核对已记录执行条件，训练当天再确认状态。"
    elif status == "recorded_unpaired_context":
        text = "已有训练前身体记录，但尚无可用的跨场配对；保留这些记录与可见范围，不能据此判断共同变化或原因。"
    elif metric == "previous_main_sleep":
        text = {
            "mixed_observations":"较短主睡眠与表现减少有共同记录，也有相反观察；这些配对不能确定原因，睡眠质量与其他因素仍未知。",
            "cochange_observed":"主睡眠时长减少与表现减少存在共同记录，值得复核当日状态与其他条件；这不能确定个人原因。",
            "not_supported_by_pairs":"主睡眠配对中的相反观察限制了时长缩短的解释；现有记录不支持直接将这些表现差异归因于前夜睡眠时长减少。",
        }.get(status, "已有主睡眠配对仅作为训练背景，睡眠质量与其他未记录因素仍未知，不能确定表现变化的原因。")
    elif metric == "resting_heart_rate_bpm":
        text = {
            "mixed_observations":"静息心率变化与部分表现减少共同出现，也有相反观察；优先复核当日状态和整体安排，不能定位局部肌肉或确定原因。",
            "cochange_observed":"静息心率增加与表现减少共同出现，增加了复核当日状态及整体安排的理由；共同变化不能确定原因。",
            "not_supported_by_pairs":"静息心率配对中有相反观察，未支持用该指标直接解释这些表现差异；先核对执行条件与当日状态。",
        }.get(status, "静息心率配对保留原值与个人参照，只提供背景，不能据此认定恢复状态或确定原因。")
    else:
        text = "身体记录只在已配对且当时可见的范围内提供背景，支持、相反观察及缺项分别核对，不能据此定位局部肌肉状态。"
    if len(options) > 1:
        text += "其他身体配对及相反观察见完整证据。"
    return {"text":text, "records":list(refs), "sources":[]}, {
        "choice":ref, **option, "valid_option_count":len(options),
        "rendering":"model_selected_context_rendered_from_verified_facts",
        "other_context_options":[key for key in options if key != ref]}


def body_action_hint(selection):
    return ("先核对当日感受、热身与整体安排。" if selection["followup_focus"] == "day_state_and_overall_arrangement"
            else "先核对已记录执行条件与当日感受。")
