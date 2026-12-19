"""Short report updates, derived only from signed, rechecked questions."""

from collections import defaultdict

from .observation_execution import backfill_note, comparison_note, execution_note
from .observation_followup import execution_change, previous_result


def _groups(actions):
    positions = defaultdict(list)
    for action in actions:
        name = action.get("display_exercise") or action["exercise"]
        if name == f"{action['exercise']}（第 {action['set_position']} 组）":
            name = action["exercise"]
        if action["set_position"] not in positions[name]:
            positions[name].append(action["set_position"])
    return "、".join(
        name
        + ("第 " + "、".join(map(str, sorted(slots))) + " 组" if all(slots) else "（组位待确认）")
        for name, slots in positions.items()
    )


def _outcome(action, *, monthly):
    """Answer the prior question separately from reading this period's values."""
    status = action["status"]
    pair = action.get("followup") or {}
    if status in {"baseline_ineligible", "baseline_not_in_current_evidence"}:
        return (
            "原组已订正，不能直接比较"
            if action.get("baseline_revision_change")
            else "原组已不适用，不能直接比较"
        )
    if (action.get("historical_additions") and not action.get("new_actuals")) or (
        pair.get("late_arrivals") and set(pair["record_ids"]) == set(pair["late_arrivals"])
    ):
        return "，" + backfill_note(action, monthly=monthly)
    if action.get("interrupted") or pair.get("intervening_actuals"):
        return "中途条件改变，分开看"
    if not pair and (receipt := previous_result(action)):
        return "，" + receipt
    if status == "incompatible_conditions":
        return "按新条件另记，原条件待观察"
    if status == "observed_under_changed_conditions":
        if pair.get("history"):
            lead = (
                comparison_note(action) + "。" if len(pair["history"]) > 1 or action["prior_observation"].get("was_focus") else ""
            )
            return "，" + lead + execution_note(action)
        return "".join(execution_change(action)) + "，不更新原判断"
    if status == "new_record_ineligible":
        if action.get("restart"):
            return "中间有受限或先后不明的记录，从本次另看"
        return "新记录的执行或先后受限，暂不能比较"
    if status == "descriptive_difference":
        return "有新实绩，执行和休息约定仍待核对"
    if not pair:
        if action.get("stopped_refs"):
            return "有中止尝试，没有新完成组，原判断待核对"
        prior = action["prior_observation"]
        previous = (prior.get("preceding_record") or {}).get("value")
        if (
            previous is not None
            and prior["baseline"].get("value") is not None
            and previous > prior["baseline"]["value"]
        ):
            return "没有新记录，是否回升仍待观察"
        if (
            not monthly
            and previous is not None
            and previous == prior["baseline"].get("value")
            and prior["baseline"].get("comparison_eligible")
            and prior["preceding_record"].get("comparison_eligible")
        ):
            return "此前持平，本次没有新记录"
        return "没有新记录，仍待观察"
    if monthly and (not action["prior_observation"].get("was_focus") or
                    pair.get("from_date", "")[:7] == pair.get("to_date", "")[:7]):
        return "有新实绩"
    if len(pair.get("history", ())) > 1:
        if all(p["value"] == pair["before"] for p in pair["history"]):
            return "持平"
        movement = comparison_note(action)
        note = execution_note(action)
        return "，" + movement + ("。" + note if note else "")
    if len(pair["points"]) > 1:
        return "有多场新实绩，分场看变化"
    before = (pair.get("preceding_record") or {}).get("value")
    was_lower = (
        not action["prior_observation"].get("retired_baseline")
        and before is not None
        and before > pair["before"]
    )
    if status == "observed_rise":
        result = "已回升，持续回落的判断减弱，再看能否保持" if was_lower else "增加，再看能否保持"
    elif status == "observed_level":
        result = "没再降，尚未看到回升" if was_lower or pair.get("prior_higher_record") else "持平"
    else:
        result = "再次回落" if was_lower else "比上次减少"
    note = execution_note(action) if pair.get("history") else ""
    return result + ("。" + note if note else "")


def handoff(actions, *, monthly=False, claims=None):
    """Group only matching outcomes from the same signed source. Keep each source ID."""
    sources = defaultdict(lambda: defaultdict(list))
    for action in actions:
        prior = action.get("prior_observation")
        if not prior or not all(
            prior.get(k) for k in ("source_id", "cutoff_time", "kind", "baseline")
        ):
            continue
        source = prior["source_id"], prior["cutoff_time"], prior["kind"], monthly or prior.get("was_focus", False)
        sources[source][_outcome(action, monthly=monthly)].append(action)
    lines = []
    for (_, cutoff, kind, focused), groups in sorted(sources.items(), key=lambda pair: not pair[0][-1]):
        label = {"week": "周报", "month": "月报"}.get(kind, "报告")
        prefix = (
            f"截至 {cutoff[:10]} 的{label}后，"
            if monthly
            else f"上次关注（{label}截至 {cutoff[:10]}）" if focused else f"同期实绩（{label}截至 {cutoff[:10]}）"
        )
        if monthly and list(groups) == ["没有新记录，仍待观察"]:
            focus = [
                a for group in groups.values() for a in group
                if a["prior_observation"].get("was_focus")
            ]
            lines.append(prefix + (_groups(focus) + "仍待新的实际记录。" if focus else "关注的组还没有新实绩。"))
            if claims is not None:
                claims.append(dict(role="finding", kind="pending", text=lines[-1], series_ids=[]))
            continue
        lines.append(prefix)
        if monthly and claims is not None:
            claims.append(dict(role="finding", text=prefix, series_ids=[]))
        for result, group in sorted(
            groups.items(), key=lambda item: item[0].startswith("没有新记录")
        ):
            sentence = _groups(group) + result + "。"
            lines.append(sentence)
            if claims is not None:
                claims.append(
                    {
                        "role": "finding",
                        "text": sentence,
                        "kind": "handoff",
                        "series_ids": [a["series_id"] for a in group],
                    }
                )
    return "".join(lines)
