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
                 "load": "负荷", "quality": "动作质量", "pain": "不适记录", "rest_seconds": "组前休息"}
_REASONS = {"judgment_pending": "本期部位研判正在生成", "model_unconfigured": "模型服务尚未配置", "network_consent_unavailable": "当前会话未授权外发或已撤回授权",
            "network_disabled": "当前会话未授权外发或已撤回授权", "knowledge_unavailable": "资料库暂不可读取",
            "no_eligible_source_text": "缺少适用且获准发送的原文", "no_permitted_source": "缺少适用且获准发送的原文",
            "no_personal_observations": "缺少可核对的个人训练", "insufficient_personal_records": "缺少可核对的个人训练",
            "model_timeout": "模型未在本次等待时间内返回", "time_budget_exhausted": "本次模型等待时间已用完",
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
_SCOPE = {"target_tasks": "目标相关任务", "single_action": "仅该动作", "insufficient": "现有覆盖不足",
          "task_class": "同类任务"}


def comparison_reading(entry):
    """Describe the signed comparison while preserving the older verdict contract."""
    comparison = entry.get("change") or {}
    prior = entry.get("prior_comparison") or {}
    if "previous_direction" not in comparison:
        if entry.get("status") == "completed":
            if prior.get("status") == "incompatible" and prior.get("reason_code") in _PRIOR_INCOMPATIBILITY:
                return _PRIOR_INCOMPATIBILITY[prior["reason_code"]]
            return _PRIOR_BOUNDARY.get(prior.get("status"))
        return None
    start = _CHANGE_DIRECTION[comparison["status"]]
    period = (prior.get("cutoff_time") or "")[:10]
    if period:
        kind = _PRIOR_KIND.get(prior.get("period"), "研判")
        start += f"（比较 {period} {kind}）"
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


def monthly_followup_reading(entry):
    continuation = entry.get("monthly_action_followup")
    if not continuation or entry.get("status") != "completed":
        return None
    previous = continuation["exercise"] or "月报关注的动作"
    current = (entry["next_step"].get("exercise") or {}).get("exercise") or "本场计划中的动作"
    if not continuation["in_plan"]:
        text = f"本场计划未安排{previous}，这次先核对{current}。"
    elif continuation["status"] == "retained" and continuation["plan_compatible"]:
        text = f"按本场计划继续核对月报关注的{previous}。"
    elif continuation["reason_records"]:
        refs = entry.get("personal_refs") or {}
        updates = [refs[ref] for ref in continuation["reason_records"] if ref in refs]
        latest = max(updates, key=lambda row: row.get("date") or "", default={})
        exercise = latest.get("exercise") or current
        unit = {"repetitions": "次", "reps": "次", "s": "秒", "m": "米"}.get(latest.get("unit"), latest.get("unit"))
        reading = (f" {latest['value']:g} {unit}"
                   if latest.get("value") is not None and latest.get("unit") else "")
        text = f"月报之后新增或订正了 {latest.get('date') or ''} 的{exercise}实绩{reading}，今天先核对{current}。"
    elif continuation["original_withdrawals"]:
        text = f"月报以来有原组撤回，本次根据仍有效的实绩先核对{current}。"
    elif not continuation["plan_compatible"]:
        text = f"本场计划条件与月报原参照无法直接对齐，今天按本场条件先核对{current}。"
    else:
        text = f"月报关注{previous}。结合本场的可比记录，今天先核对{current}。"
    return {"report_id": continuation["report_id"], "cutoff_time": continuation["cutoff_time"], "text": text,
            "records": continuation["reason_records"]}


def headline(entry):
    target = entry.get("target_label") or "训练部位"
    if entry["status"] != "completed":
        return f"{target} · 本次研判未完成。{unavailable_message(entry)}。"
    scope = (entry.get("target_assessment") or {}).get("scope_label") or _SCOPE[entry["judgment_scope"]]
    return f"{target} · {DIRECTION[entry['direction']]}（{scope}，{CONFIDENCE[entry['confidence']]}）"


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


def method_groups(entry):
    sources = entry.get("source_refs") or {}
    papers = {}
    for method in entry.get("methods", ()):
        reference = method["source"]
        source = sources[reference]
        title = source.get("title") or "已定位的来源"
        identity = source.get("study_id") or source.get("source_id") or title
        paper = papers.setdefault(identity, {"title": title, "passages": {}})
        passage = paper["passages"].setdefault(reference, {"source": source, "uses": []})
        if method["text"] not in passage["uses"]:
            passage["uses"].append(method["text"])
    return list(papers.values())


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
        for paper in method_groups(entry):
            lines.append(f"- 方法依据 · {_text(paper['title'])}")
            for passage in paper["passages"].values():
                source = passage["source"]
                location = source.get("section_path") or (source.get("locator") or {}).get("page") or "已定位段落"
                version = source.get("source_version_id") or ""
                lines.append(f"  - {_text(location)} · {_text(version)} · {_text(source.get('span_id'))}。"
                             + " ".join(map(_text, passage["uses"])))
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


def workbench_reading(entries, knowledge_root, *, active=False):
    output = []
    for entry in priority_entries(entries):
        row = {"target_id": entry["target_id"], "headline": headline(entry), "status": entry["status"],
               "coverage": entry.get("coverage"), "scope": entry.get("scope")}
        if changes := attribution_change_lines(entry):
            row["attribution_changes"] = changes
        if row["status"] == "completed":
            step = entry["next_step"]
            row.update(statements=statement_rows(entry), personal_refs=entry.get("personal_refs", {}),
                       sources={key: {**{field: source.get(field) for field in ("title", "section_path", "study_id",
                                                                              "source_version_id", "span_id")},
                                     **reading}
                                for key, reading in current_source_readings(entry, knowledge_root).items()
                                for source in [entry["source_refs"][key]]},
                       methods=entry.get("methods", []), next_step=step_reading(step),
                       candidate=step.get("candidate") if active else None)
        output.append(row)
    return output
