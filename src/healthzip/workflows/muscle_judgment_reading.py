"""Reading and export projections preserve the signed adjudication."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from zoneinfo import ZoneInfo

from healthzip.science.contracts import instant

DIRECTION = {"improving": "倾向进步", "stable": "大致持平", "declining": "倾向退步", "indeterminate": "暂无法判定"}
CONFIDENCE = {"limited": "证据有限", "moderate": "有一定把握", "strong": "多场证据一致"}
CHANGE = {"unchanged": "维持先前观察", "strengthened": "先前观察得到更多支持", "weakened": "先前观察的支持减弱",
          "reversed": "改变先前判断", "incomparable": "与先前条件不同"}
RECORD_FIELDS = {"reps": "次数", "duration_s": "时长", "distance_m": "距离", "rir": "余力（RIR）", "rpe": "实际 RPE",
                 "equipment": "器械", "settings": "设置", "exercise_position": "动作顺序", "set_position": "原组位",
                 "load": "负荷", "quality": "动作质量", "pain": "不适记录"}
_REASONS = {"pretraining_action_not_applicable": "请先核对当天状态与本场安排，已保留本地记录",
            "model_unconfigured": "模型服务尚未配置", "model_not_requested": "本版保留事实，未请求模型解释",
            "network_consent_unavailable": "当前会话未授权外发或已撤回授权",
            "network_disabled": "当前会话未授权外发或已撤回授权", "knowledge_unavailable": "资料库暂不可读取",
            "no_eligible_source_text": "缺少适用且获准发送的原文", "no_permitted_source": "缺少适用且获准发送的原文",
            "no_personal_observations": "缺少可核对的个人训练", "insufficient_personal_records": "缺少可核对的个人训练",
            "model_timeout": "模型未在本次等待时间内返回", "time_budget_exhausted": "本次模型等待时间已用完",
            "context_budget_exceeded": "完整证据超出本次模型可核验的输入范围，完整事实与观察事项仍可查看",
            "selection_contract_unsatisfiable": "可选证据与行动无法形成可验证的完整解释，已保留本地事实",
            "model_response_invalid": "模型输出未通过依据核验", "model_unreachable": "模型服务暂不可用",
            "inputs_changed": "签发前的训练或依据已经更新", "context_changed": "签发前的训练或依据已经更新",
            "frozen_model_judgment_restricted": "当前用途限制了这项研判的阅读"}


def unavailable_message(entry):
    return _REASONS.get(entry.get("reason_code"), "本次缺少可核对且获准使用的研判依据")


def priority_entries(entries):
    return sorted(entries or (), key=lambda row: (
        row["status"] != "completed",
        not any(declaration.get("priority") == 1 for declaration in row.get("attribution", {}).get("declarations", ())),
        -row.get("coverage", {}).get("across_window", {}).get("sessions", 0),
        row["target_id"],
    ))


_CHANGE_DIRECTION = {
    "unchanged": "方向维持", "reversed": "方向反转", "changed": "方向改变",
    "first_determined": "首次形成方向", "no_longer_determined": "当前证据不足以维持原方向",
    "incomparable": "本次判断范围与前序不同",
}
_PRIOR_BOUNDARY = {"first": "暂无已签发的同部位前序判断", "incompatible": "前序判断的目标、结局或记录口径不兼容",
                   "not_visible": "本次截止时前序判断尚不可见", "lookup_failed": "前序判断暂未能读取"}
_PRIOR_INCOMPATIBILITY = {
    "comparison_context_changed": "本次训练上下文或记录来源筛选与前序不同，方向无法直接比较",
    "comparison_outcome_changed": "本次判断的训练结局与前序不同，方向无法直接比较",
    "comparison_goal_changed": "本次适用的训练目标与前序不同，方向无法直接比较",
    "comparison_timezone_changed": "本次采用的本地日期时区与前序不同，方向无法直接比较",
}
_CONFIDENCE_CHANGE = {"increased": "把握提高", "decreased": "把握下降", "unchanged": "把握维持"}
_PRIOR_KIND = {"week": "周报", "month": "月报", "pretraining": "练前回顾"}
_SCOPE = {"target_tasks": "目标相关任务", "single_action": "仅该动作", "insufficient": "现有覆盖不足"}


def comparison_reading(entry):
    """Describe the signed comparison while preserving the older verdict contract."""
    reading = _signed_comparison(entry)
    prior = entry.get("prior_comparison") or {}
    if prior.get("attachment_unverified"):
        return (reading or "") + "独立解释未通过核对，未纳入前序比较。"
    if prior.get("independent_explanation"):
        return (reading or "") + "已保存独立解释，未纳入前序比较。"
    return reading


def _signed_comparison(entry):
    comparison = entry.get("change") or {}
    prior = entry.get("prior_comparison") or {}
    if "previous_direction" not in comparison:
        if entry.get("status") == "completed":
            if prior.get("status") == "incompatible" and prior.get("reason_code") in _PRIOR_INCOMPATIBILITY:
                return _PRIOR_INCOMPATIBILITY[prior["reason_code"]]
            return _PRIOR_BOUNDARY.get(prior.get("status"))
        return None
    start = _CHANGE_DIRECTION[comparison["status"]]
    period = (prior.get("period_start") or prior.get("cutoff_time") or "")[:10]
    if period:
        kind = _PRIOR_KIND.get(prior.get("period"), "研判")
        cutoff = prior.get("cutoff_time")
        until = f"，资料截至 {cutoff[:10]}" if cutoff and prior.get("period_start") else ""
        start += f"（比较 {period} {kind}{until}）"
    before, current = DIRECTION[comparison["previous_direction"]], DIRECTION[comparison["direction"]]
    if comparison.get("boundary") == "judgment_scope_changed" and prior.get("judgment_scope") in _SCOPE:
        before += f"（{_SCOPE[prior['judgment_scope']]}）"
        if entry.get("judgment_scope") in _SCOPE:
            current += f"（{_SCOPE[entry['judgment_scope']]}）"
    elif comparison.get("boundary") == "judged_exercise_changed":
        start += "。本次判断针对另一动作"
    line = f"{start}。此前{before}，本次{current}"
    if comparison.get("confidence") in CONFIDENCE:
        line += f"，当前{CONFIDENCE[comparison['confidence']]}"
    if compared := _CONFIDENCE_CHANGE.get(comparison.get("confidence_change")):
        line += f"，{compared}"
    return line + "。"


def statement_rows(entry):
    """Preserve each interpretation alongside its own immutable references."""
    if entry.get("status") != "completed":
        return []
    rows = [("个案判断", entry["summary"])]
    if entry.get("body_explanation"):
        rows.append(("身体解释", entry["body_explanation"]))
    rows.extend(("支持", row) for row in entry.get("support", ()))
    rows.extend(("其他任务实绩", row) for row in entry.get("context_evidence", ()))
    rows.extend(("反证或限制", row) for row in entry.get("counterevidence", ()))
    rows.extend((label, entry[key]) for key, label in (
        ("recent", recent_label(entry)), ("transition", "期内转折"), ("sensitivity", "判断依赖")) if entry.get(key))
    comparison = entry.get("change")
    if line := comparison_reading(entry):
        rows.append(("前序对照", {"text": line, "records": [], "sources": []}))
    if comparison:
        label = "模型选择的变化依据" if "model_basis" in comparison else CHANGE[comparison["status"]]
        rows.append((label, comparison["statement"]))
    return rows


def recent_label(entry):
    if entry.get("scope_inventory") and entry.get("recent_scope") == "late_period":
        return "各任务末次实绩"
    return {"in_period": "本周实绩", "late_period": "月内近期实绩", "before_session": "最近训练实绩"}.get(
        entry.get("recent_scope"), "近期表现")


def attribution_change_lines(entry):
    """Show the evidence change without treating a withdrawn group as new evidence."""
    labels = {"moved_in": "归入本部位", "moved_out": "移出本部位", "withdrawn": "实绩已撤回"}
    zone = ZoneInfo((entry.get("scope") or {}).get("timezone") or "UTC")
    output = []
    seen = set()
    for row in (*entry.get("target_attribution_changes", ()), *entry.get("prior_record_withdrawals", ())):
        identifier = row.get("event_id")
        if identifier in seen or row.get("change_kind") not in labels:
            continue
        seen.add(identifier)
        recorded_date = instant(row["recorded_at"]).astimezone(zone).date()
        line = f"{labels[row['change_kind']]} · 原组 {row['set_uuid']} · 更正记录日期 {recorded_date}"
        if occurred := row.get("occurred_at"):
            original_date = instant(occurred).astimezone(zone).date()
            line += f" · 实际日期 {original_date}"
        output.append(line)
    return output


def headline(entry):
    target = entry.get("target_label") or "训练部位"
    if entry["status"] != "completed":
        return f"{target} · 本次研判未完成。{unavailable_message(entry)}。"
    if entry.get("details_ref") and entry.get("signed_headline") and "descriptive_facts" not in entry:
        return entry["signed_headline"]
    if entry.get("weekly_action_label") and entry.get("judgment_scope") == "single_action":
        return (f"{target} · 仅看{entry['weekly_action_label']}，{DIRECTION[entry['direction']]}"
                f"（{CONFIDENCE[entry['confidence']]}）")
    inventory = entry.get("scope_inventory")
    if inventory and entry.get("scope", {}).get("kind") == "month":
        from healthzip.analytics.report_observations import change_reading, load_label

        scope = entry["judgment_scope"]
        primary = entry["verified_comparisons"][entry["primary_comparison"]]
        first = primary["originals"][0]
        facts = {fact["series_id"]:fact for fact in entry.get("descriptive_facts", ())}
        labels = {"up":"末次高于首次", "down":"末次低于首次", "steady":"多日记录相近",
                  "mixed":"所引记录有升有降", "incomparable":"需分条件核对"}

        def label(item):
            name = item["exercise"]
            if sum(row["exercise_id"] == item["exercise_id"] for row in inventory) > 1:
                point = entry["personal_refs"][item["records"][0]]
                load = load_label(point.get("load"), point.get("load_unit"), point.get("load_basis"))
                name += f"（第 {item['set_position']} 组，{load}）"
            return name

        if scope == "single_action":
            exercise = next((label(item) for item in inventory if item["series_id"] == first["series_id"]), "该动作")
            detail = DIRECTION[entry["direction"]]
            fact = facts.get(first["series_id"])
            if fact and primary["originals"][-1]["id"] == fact["in_period"].get("latest_ref"):
                detail = change_reading(fact, short=True)
            return f"{target} · 仅看{exercise}，{detail}（{CONFIDENCE[entry['confidence']]}）"
        if scope == "target_tasks":
            divergent = {"up", "down"} <= {item["pattern"] for item in inventory}
            details = []
            for item in sorted(inventory, key=lambda row: row["series_id"] != first["series_id"]):
                fact = facts.get(item["series_id"])
                if fact and fact.get("in_period", {}).get("records"):
                    change = change_reading(fact, short=True)
                    if fact.get("order_changed"):
                        change += "（动作顺序有变）"
                else:
                    change = labels[item["pattern"]]
                details.append(label(item) + " " + change)
            lead = "动作表现分化，" if divergent else ""
            return f"{target} · {lead}{'。'.join(details)}（{CONFIDENCE[entry['confidence']]}）"
    return f"{target} · {DIRECTION[entry['direction']]}（{_SCOPE[entry['judgment_scope']]}，{CONFIDENCE[entry['confidence']]}）"


def step_reading(step):
    exercise = (step.get("exercise") or {}).get("exercise") or "现有计划动作"
    fields = "、".join(RECORD_FIELDS[key] for key in step["record"])
    prose = {key: step[key].rstrip("。！？.!? ") for key in ("condition", "would_support", "would_weaken")}
    context = {key: step[key] for key in ("reason", "reason_records", "reason_sources", "alternative",
                                          "alternative_records", "alternative_sources", "baseline_record_ref") if key in step}
    return {"exercise": exercise, "record": fields, **prose, **context}


def _text(value):
    # Metadata titles are allowed to contain Markdown punctuation. Keep Markdown
    # excerpts as plaintext, without turning a catalog string into a link.
    return str(value or "").replace("\n", " ").replace("\r", " ").translate(str.maketrans({
        "<": "＜", ">": "＞", "[": "［", "]": "］", "`": "｀", "*": "＊", "_": "＿"}))


def export_lines(entries):
    from healthzip.ai.muscle_judgment import judgment_exportable

    lines = []
    for entry in priority_entries(entries):
        lines += ["", "### 部位表现研判", ""] if not lines else [""]
        if entry["status"] != "completed":
            lines.append(_text(headline(entry)))
            lines.extend(f"- {_text(line)}" for line in attribution_change_lines(entry))
            continue
        if not judgment_exportable(entry):
            lines.append(f"{_text(entry['target_label'])} · 已签发研判可在工作台核对。当前下载缺少覆盖所引依据的导出许可。")
            lines.extend(f"- {_text(line)}" for line in attribution_change_lines(entry))
            continue
        lines.append(_text(headline(entry)))
        lines.extend(f"- {_text(line)}" for line in attribution_change_lines(entry))
        for label, statement in statement_rows(entry):
            lines.append(f"- {label} · {_text(statement['text'])}")
        step = step_reading(entry["next_step"])
        lines += [f"- 下次关注 · {_text(step['exercise'])}。{_text(step['condition'])}。记录{step['record']}。",
                  f"- 支持这一观察 · {_text(step['would_support'])}", f"- 削弱这一观察 · {_text(step['would_weaken'])}"]
        lines.extend(f"- {_text(step[field])}" for field in ("reason", "alternative") if step.get(field))
        if entry.get("morphology") in {None, "not_measured"}:
            lines.append("- 局部形态未测量。")
        for method in entry.get("methods", ()):
            source = entry["source_refs"][method["source"]]
            location = source.get("section_path") or (source.get("locator") or {}).get("page") or "已定位段落"
            lines.append(f"- 方法依据 · {_text(source.get('title'))}，{_text(location)}。{_text(method['text'])}")
    return lines


def current_source_readings(entry, knowledge_root):
    """Use exact frozen receipts to open permitted text without a model call."""
    from healthzip.knowledge import KnowledgeWorkbench
    from healthzip.knowledge.muscle_judgment import read_muscle_judgment_span

    references = entry.get("source_refs") or {}
    withheld = {ref: {"status": "withheld", "reason": "knowledge_unavailable"} for ref in references}
    if not references or not all((Path(knowledge_root) / name).is_file() for name in ("sources.sqlite3", "theories.sqlite3")):
        return withheld
    try:
        with closing(KnowledgeWorkbench(knowledge_root, readonly=True)) as workbench:
            return {ref: read_muscle_judgment_span(workbench, source) for ref, source in references.items()}
    except (sqlite3.Error, OSError, ValueError):
        return withheld


def state_reading(check):
    """The latest explicit report informs today's check, never an exercise prescription."""
    if not check:
        return ""
    status = check["status"]
    concerns = [*check.get("limitations", ()), *check.get("pending", ())]
    if concerns:
        what = "、".join(dict.fromkeys(concerns))
        if status == "restricted":
            return what + "。先处理不适，不为复测继续或追次数。"
        if status == "fatigue":
            return what + "。先核对当天状态和热身反应，不为复测硬做。"
        if check.get("candidate_permitted") is False:
            return what + "。先确认是否影响这个动作，不为复测继续。"
        return what + "。先核对动作感受、疲劳和热身反应。"
    if status == "restricted":
        return "已记录相关不适，不为复测继续或追平历史次数。"
    if status == "fatigue":
        return "已记录明显疲劳，先核对当天状态和热身反应，按已有规则调整，不为复测硬做。"
    if any(obs.get("scope_status") == "unrelated" for obs in check.get("observations", ())):
        return "本场已确认所报不适与此动作无关，仍需核对疲劳与热身反应。"
    if status == "conditional":
        return "已记录无相关不适、无疲劳。热身正常、状态未变且计划允许时才观察。"
    if any(row.get("applicable") is not True for row in check.get("checks", ())):
        return "尚待核对。已有状态记录需确认，先核对是否仍有相关不适或明显疲劳。"
    return "尚待核对。先确认不适、疲劳和热身反应。有相关不适时不为复测继续。"


def _plan_reading(action):
    from healthzip.analytics.report_observations import load_label

    status = action.get("plan_status")
    if status == "conditions_changed":
        changes = action.get("plan_condition_changes", ())
        if "load_value" in changes:
            target = action["plan"]["targets"]["sets"][action["set_position"] - 1]
            before = load_label(action.get("recorded_load"), action.get("recorded_load_unit"),
                                (action.get("comparison_condition") or {}).get("load_basis"))
            after = load_label(target.get("load_value"), target.get("load_unit"), target.get("load_basis"))
            return f"条件已改，原记录为{before}，这次计划为{after}，不按旧负荷复测。"
        return "条件已改，先核对本场器械、顺序和执行方式，新条件下另记。"
    return {"not_scheduled": "本场不安排这个动作，不额外加练。",
            "group_not_scheduled": "本场不安排这个组位，不为复测加组。",
            "not_selected": "尚未选定这项计划，不直接套用历史结果。",
            "ambiguous_instances": "本场有多个同名动作，先核对具体位置和安排。",
            "selected": "计划有这一组，按当天状态决定是否观察。"}.get(status, "")


def _observation_reading(action):
    from .observation_followup import followup_reading

    check = action.get("local_applicability") or {}
    prior = action.get("prior_observation") or {}
    latest = action.get("latest_actual")
    status = action["status"]
    baseline = action["baseline"]
    before = prior.get("baseline") or baseline
    records = [before]
    if revision := action.get("baseline_revision_change"):
        records.append(revision["current"])
    if points := (action.get("followup") or {}).get("points"):
        records.extend(points)
    elif latest:
        records.append(latest)
    text = followup_reading(action)
    if not text:
        unit = {"repetitions": "次", "s": "秒", "m": "米"}.get(before.get("unit"), before.get("unit") or "")
        text = f"{action['exercise']}第 {action['set_position']} 个工作组"
        if before.get("value") is not None:
            text += f"，上次记录 {before['value']:g} {unit}。"
    return {"id": action["id"], "exercise_id": action["exercise_id"], "exercise": action["exercise"], "status": status,
            "prior_source_id": prior.get("source_id"), "prior_kind": prior.get("kind"),
            "plan_status": action.get("plan_status"), "plan_reading": _plan_reading(action),
            "local_applicability": {"status": check.get("status"), "record_refs": check.get("record_refs", ()),
                                    "reading": state_reading(check)},
            "reading": text, "records": [{key: r.get(key) for key in ("date", "occurred_at", "id", "revision", "value", "unit")}
                                           for r in records]}


def workbench_reading(entries, knowledge_root, *, active=False):
    output = []
    for entry in priority_entries(entries):
        row = {"target_id": entry["target_id"], "headline": headline(entry), "status": entry["status"],
               "coverage": entry.get("coverage"), "scope": entry.get("scope")}
        observations = [_observation_reading(a) for a in entry.get("observation_actions", ())
                        if a.get("local_applicability") or (a.get("prior_observation") or {}).get("kind")]
        if observations:
            row["observation_actions"] = sorted(observations, key=lambda a: (
                not a["prior_source_id"], a["status"] == "awaiting_observation"))
        if changes := attribution_change_lines(entry):
            row["attribution_changes"] = changes
        if row["status"] == "completed":
            step = entry["next_step"]
            row.update(statements=statement_rows(entry), personal_refs=entry.get("personal_refs", {}),
                       sources={key: {"title": source.get("title"), "section_path": source.get("section_path"),
                                     **reading}
                                for key, reading in current_source_readings(entry, knowledge_root).items()
                                for source in [entry["source_refs"][key]]},
                       methods=entry.get("methods", []), next_step=step_reading(step),
                       candidate=step.get("candidate") if active else None)
        output.append(row)
    return output
