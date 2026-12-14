"""Bind selected body context to computed pairs without generating new facts."""
from __future__ import annotations

from healthzip.science.contracts import canonical_hash, instant


class BodyProjectionExceeded(ValueError):
    """A complete diagnostic projection cannot fit the signed citation budget."""


def _reading(record, metric, protocol):
    candidates = (record.get("sleep") or ()) if metric == "previous_main_sleep" else (
        row for row in record.get("physiology") or () if row.get("metric") == metric)
    matched = [row for row in candidates if canonical_hash(row.get("source_protocol") or row.get("protocol")) == protocol]
    if len(matched) != 1 or not record.get("comparison_eligible"):
        raise ValueError("selection_body_source_protocol_or_original_mismatch")
    reading = matched[0]
    if not reading.get("available_at") or instant(reading["available_at"]) > instant(record["occurred_at"]):
        raise ValueError("selection_body_not_available_at_training")
    return reading


def _pair_aliases(group, records, members, metric):
    """Keep complete edges. Never split a counterexample while bounding citations."""
    edges = {}
    for role in ("support", "counterexamples", "pairs"):
        for pair in reversed(group.get(role, ())):
            key = pair.get("from_ref"), pair.get("to_ref")
            if not set(key) <= members:
                raise ValueError("selection_body_pair_outside_track")
            left, right = (records[alias] for alias in key)
            if (left["value"], right["value"]) != (pair["outcome_before"], pair["outcome_after"]):
                raise ValueError("selection_body_pair_outcome_mismatch")
            protocol = pair.get("source_protocol")
            for point, field in ((left, "body_before"), (right, "body_after")):
                reading = _reading(point, metric, protocol)
                if reading.get("value", reading.get("minutes")) != pair.get(field):
                    raise ValueError("selection_body_pair_reading_mismatch")
            edges.setdefault(key, (role, protocol))
    # Ensure both types of diagnostic evidence have priority over background.
    seen = set()
    for (left, right), (role, protocol) in edges.items():
        if len(seen | {left, right}) <= 12:
            seen.update((left, right))
            yield [left, right, role, protocol]
        elif role != "pairs":
            raise BodyProjectionExceeded("diagnostic_body_originals_exceed_citation_limit")


def body_options(case, records):
    options, identities = {}, set()
    focus = {case["action_options"][ref]["exercise"] for ref in case.get("focus_actions", ())}
    for fact in case.get("computed_observations", ()):
        if focus and fact.get("exercise_id") not in focus:
            continue
        track = case.get("tracks", {}).get(fact.get("series_id"))
        if not track or track["exercise"] != fact.get("exercise_id"):
            continue
        members = [ref for ref, _, phase, *_ in track["timeline"] if phase == "in_period" or case["entry"] == "pretraining"]
        body = fact.get("body") or {}
        groups = [("previous_main_sleep", body.get("sleep") or {}),
                  *((item.get("metric"), item) for item in body.get("physiology", ()))]
        for metric, group in groups:
            if not group.get("pairs_total"):
                continue
            pairs = list(_pair_aliases(group, records, set(members), metric))
            if not pairs:
                continue
            refs = {ref for edge in pairs for ref in edge[:2]}
            status = group["status"]
            # A single night can be relevant to several distinct tasks. The
            # task and its paired originals must survive even when values tie.
            identity = canonical_hash([fact["series_id"], metric, status, pairs])
            if identity in identities:
                continue
            identities.add(identity)
            options[f"H{len(options) + 1}"] = {
                "exercise": fact["exercise_id"], "track": fact["series_id"], "set_position": fact.get("set_position"),
                "metric":metric, "status":status, "coverage":group.get("coverage", {}), "records":[ref for ref in members if ref in refs],
                "pairs":pairs, "cited_changes":len(pairs), "paired_changes":group["pairs_total"], "supporting_changes":group.get("support_total", 0),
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


def _pair_originals(selection, records):
    """Resolve protocol and both signed body readings locally, never on the wire."""
    metric = selection["metric"]
    for left, right, role, protocol in selection["pairs"]:
        endpoints = []
        for ref in (left, right):
            record = records[ref]
            reading = _reading(record, metric, protocol)
            endpoints.append({"original":ref, "revision":record["revision"], "value":reading.get("value", reading.get("minutes")),
                              "body_records":reading.get("record_refs") or [reading.get("record_ref")],
                              "body_revisions":reading.get("revisions") or [reading.get("revision")],
                              "available_at":reading.get("available_at")})
        yield {"role":role, "source_protocol":protocol, "endpoints":endpoints}


def selected_body(ref, options, records, *, support=None, action=None):
    if not isinstance(ref, str) or ref not in options:
        raise ValueError("selection_body_context_must_use_a_supplied_option")
    option = options[ref]
    refs = option["records"]
    if not refs or any(original not in records for original in refs):
        raise ValueError("selection_body_context_originals")
    status, metric = option["status"], option["metric"]
    binding = {}
    if option.get("pairs") and support is not None:
        if not any(set(refs) <= set(choice["points"]) for choice in support):
            raise ValueError("selection_body_outside_supported_task_or_window")
        row = records[refs[0]]
        binding = {"exercise_id":row["exercise_id"], "series_id":row["series_id"],
                   "original_pairs":list(_pair_originals(option, records)),
                   "applies_to_observation":action is not None and action.get("baseline") in refs}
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
    if binding:
        from .muscle_selection import _label

        text = f"就{_label(records[refs[0]])}而言，" + text
        if not binding["applies_to_observation"]:
            text += "这组配对只说明该段记录的背景，不据此调整其他动作。"
    if len(options) > 1:
        text += "其他身体配对及相反观察见完整证据。"
    return {"text":text, "records":list(refs), "sources":[]}, {
        "choice":ref, **option, **binding, "valid_option_count":len(options),
        "rendering":"model_selected_context_rendered_from_verified_facts" if len(options) > 1 else "only_available_context",
        "other_context_options":[key for key in options if key != ref]}


def body_action_hint(selection):
    if selection.get("applies_to_observation") is False:
        return ""
    if selection["status"] == "missing_or_unpaired":
        return "下次可先补记练前疲劳感。"
    if selection["metric"] == "previous_main_sleep" and selection.get("supporting_changes"):
        return "下次睡眠接近平常时再核对表现，若仍偏低则削弱单一睡眠解释。"
    if selection["metric"] == "resting_heart_rate_bpm" and selection.get("supporting_changes"):
        return "先核对当日感受、热身与近期安排。静息心率接近平常时若表现仍偏低，就削弱了两者同步变化的解释。"
    if selection["metric"] == "resting_heart_rate_bpm" and selection.get("contrary_changes"):
        return "先核对动作执行与休息，不因心率单项变化调整全部训练。"
    return "先核对实际休息时长、动作执行和练前感受。"
