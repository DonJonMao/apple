"""Read signed judgments in the existing report views."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import timedelta
from html import escape
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import streamlit as st

from healthzip.science.contracts import instant
from healthzip.workflows.muscle_judgment_reading import (
    attribution_change_lines,
    comparison_reading,
    current_source_readings,
    headline,
    method_groups,
    priority_entries,
    recent_label,
    statement_rows,
    step_reading,
)
from healthzip.workflows.report_objects import read_muscle_judgment, read_series_directory
from healthzip.workflows.report_reading import number


def _visible_record(point):
    unit = {"repetitions":"次", "reps":"次", "s":"秒", "m":"米"}.get(point.get("unit"), point.get("unit") or "")
    load = f"{number(point['load'])} {point.get('load_unit') or ''} × " if point.get("load") is not None else ""
    value = f"{number(point['value'])} {unit}" if point.get("value") is not None else "读数未记录"
    effort = f" · RIR {number(point['rir'])}" if point.get("rir") is not None else ""
    if point.get("record_kind") != "body" and point.get("rir") is None:
        effort = " · 实际 RIR 未记录"
    if point.get("record_kind") != "body" and point.get("rest_seconds") is None:
        effort += " · 休息时长未知"
    return f"{point.get('date') or '日期未单列'} · {point.get('exercise') or point.get('metric') or '原始记录'} · {load}{value}{effort}"


def _scope_caption(entry):
    scope = entry.get("scope") or {}
    coverage = entry.get("coverage") or {}
    active, reference = (coverage.get(key) or {} for key in ("in_period", "reference"))
    start = str(scope.get("period_start") or "")[:10]
    observed = scope.get("observed_end") or scope.get("cutoff_time")
    stop = ""
    if observed:
        end = instant(observed)
        if not scope.get("partial_period") and scope.get("period_end") and instant(scope["period_end"]) == end:
            end -= timedelta(microseconds=1)
        stop = end.astimezone(ZoneInfo(scope.get("timezone") or "UTC")).date().isoformat()
    extent = "截至" if scope.get("partial_period") else "至"
    return f"{start} {extent} {stop} · 本期 {active.get('sessions', 0)} 场 · 此前参照 {reference.get('sessions', 0)} 场"


def render_report_judgments(repo, report, key, *, include_unavailable=True, detail=True):
    entries = [entry for entry in priority_entries(report.get("muscle_judgments"))
               if include_unavailable or entry.get("status") == "completed"]
    if not entries:
        return
    st.markdown('<span hidden data-hz-muscle-judgment="signed"></span>', unsafe_allow_html=True)
    st.subheader("部位表现研判")
    for entry in entries:
        target_id = entry["target_id"]
        token = f"muscle-judgment:{key}:{target_id}"
        st.write(headline(entry))
        st.caption(_scope_caption(entry))
        if entry.get("attribution", {}).get("priority_without_current"):
            st.caption("本期缺少优先目标的实际训练。此前的实绩仍可核对。")
        changes = attribution_change_lines(entry)
        if changes and not detail:
            st.caption(" · ".join(changes))
        if entry["status"] != "completed":
            if changes and detail:
                for line in changes:
                    st.caption(line)
            if detail and (entry.get("details_ref") or entry.get("examined_actions")):
                st.button("读取实际动作与原组", key=token,
                          on_click=st.session_state.update, args=({token + ":open": True},))
                if st.session_state.get(token + ":open"):
                    frozen = read_muscle_judgment(repo, report, target_id)
                    if frozen:
                        _render_examined_actions(report, frozen)
            continue
        st.write(entry["summary"]["text"])
        if comparison := comparison_reading(entry):
            st.caption(comparison)
        if (change := entry.get("change")) and "model_basis" in change:
            st.caption(change["statement"]["text"])
        if counter := entry.get("counterevidence"):
            st.write("最重要的例外 · " + counter[0]["text"])
        if recent := entry.get("recent"):
            st.caption(recent_label(entry) + " · " + recent["text"])
        if transition := entry.get("transition"):
            st.write("期内转折 · " + transition["text"])
        step = step_reading(entry["next_step"])
        st.write(f"{'下月' if report['period'] == 'month' else '下周'}优先关注 · {step['exercise']} · {step['condition']}")
        for field in ("reason", "alternative"):
            if step.get(field):
                st.caption(step[field])
        st.caption(f"记录{step['record']}。支持 · {step['would_support']}。削弱 · {step['would_weaken']}。")
        st.caption("局部肌肉形态未测量。")
        if detail:
            st.button("读取研判依据", key=token, on_click=st.session_state.update, args=({token+":open": True},))
            if st.session_state.get(token+":open"):
                frozen = read_muscle_judgment(repo, report, target_id)
                if frozen:
                    _render_reading_evidence(repo, report, frozen, token)


def _render_reading_evidence(repo, report, entry, token):
    records = entry.get("personal_refs") or {}
    sources = entry.get("source_refs") or {}
    _render_examined_actions(report, entry)
    st.markdown("**依据哪些训练**")
    for line in attribution_change_lines(entry):
        st.caption(line)
    for label, statement in statement_rows(entry):
        st.write(f"{label} · {statement['text']}")
        private = [_visible_record(records[ref]) for ref in statement.get("records", ()) if ref in records]
        methods = [sources[ref].get("title") or "已定位方法" for ref in statement.get("sources", ()) if ref in sources]
        if private or methods:
            st.caption(" · ".join([*private, *dict.fromkeys(methods)]))
    directory = read_series_directory(repo, report)
    allowed_series = {str(row["series_id"]) for row in directory["entries"]}
    judgment_originals = directory.get("judgment_originals", {})
    for ref, point in records.items():
        with st.expander(_visible_record(point)):
            identity = point.get("id") or "、".join(map(str, point.get("record_refs", ())))
            st.markdown(f'<span hidden data-hz-judgment-record="{escape(str(identity), quote=True)}"></span>', unsafe_allow_html=True)
            if point.get("record_kind") == "body":
                st.write(f"身体来源原记录 {identity}")
            else:
                st.write(f"原组位 {point.get('set_position') or '未知'} · 原组 {identity} · 修订 {point.get('revision') or '未知'}")
            series_id = str(point.get("series_id"))
            if identity and (series_id in allowed_series or str(identity) in judgment_originals.get(series_id, {})):
                query = urlencode({"workspace": "review", "report": report["report_id"], "series": point["series_id"],
                                   "series_day": point["date"], "session": point["session_id"], "record": identity})
                st.link_button("在报告轨迹打开这组", "?" + query)
    st.markdown("**知识库如何帮助判断**")
    for paper in method_groups(entry):
        with st.expander(paper["title"]):
            for ref, passage in paper["passages"].items():
                source = passage["source"]
                st.caption(" · ".join(str(value) for value in (
                    source.get("section_path"), source.get("source_version_id"), source.get("span_id")) if value))
                for use in passage["uses"]:
                    st.write("本例用途 · " + use)
                open_key = f"{token}:source:{ref}"
                st.button("打开原文", key=open_key, on_click=st.session_state.update, args=({open_key + ":open": True},))
                if st.session_state.get(open_key + ":open"):
                    reading = current_source_readings({"source_refs": {ref: source}}, ".local/knowledge")[ref]
                    if reading["status"] == "permitted":
                        st.write(reading["text"])
                    else:
                        st.caption("当前许可限制了这段原文。")


def _render_examined_actions(report, entry):
    states = {"no_record": "本期缺记录", "exposure_only": "仅间接参与", "conditions_limited": "比较条件有限",
              "no_comparable_history": "缺少可比实绩", "comparable": "有可比实绩"}
    outcomes = {"supports": "支持", "counterevidence": "反例", "observation": "实绩"}
    for action in entry.get("examined_actions", ()):
        with st.expander(f"{action['exercise']} · {states[action['state']]} · {action['period_sessions']} 场"):
            roles = {"declared": "用户声明", "direct": "审核映射 · 直接", "indirect": "审核映射 · 间接",
                     "unassigned": "未确认的归属"}
            st.caption(" · ".join(roles[key] for key in action["roles"]))
            by_original = {}
            for comparison in action.get("reviewed_comparisons") or action.get("comparisons", ()):
                role = outcomes.get(comparison.get("role"), "实绩")
                for point in comparison["originals"]:
                    by_original[point["id"]] = role, comparison["series_id"]
            rows = [{"日期": point["date"], "实绩": point["value"], "单位": point["unit"], "原组": point["id"],
                     "修订": point["revision"], "作用": by_original.get(point["id"], ("实绩", None))[0]}
                    for point in action["originals"]]
            if rows:
                st.dataframe(rows, hide_index=True, width="stretch")
            for point in reversed(action["originals"]):
                identity = point["id"]
                if identity in by_original:
                    _, series = by_original[identity]
                    query = urlencode({"workspace": "review", "report": report["report_id"], "series": series,
                                       "series_day": point["date"], "session": point["session_id"], "record": identity})
                    st.link_button("查看最近一条可比实绩的原组", "?" + query)
                    break
    for fact in entry.get("body_observations", ()):
        if fact.get("pairs"):
            with st.expander(fact["statement"]):
                st.json(fact["pairs"], expanded=False)


def permitted_judgment_audit(bundle, knowledge_root=".local/knowledge"):
    """Audit downloads obey current export purpose without changing frozen bytes."""
    from healthzip.knowledge import KnowledgeWorkbench
    from healthzip.knowledge.muscle_judgment import read_muscle_judgment_span

    entries = [row for row in bundle.get("content_objects", {}).values()
               if isinstance(row, dict) and row.get("schema_version", "").startswith("muscle-training-judgment-")]
    references = [ref for row in entries for ref in (row.get("source_refs") or {}).values()]
    if not references:
        return True
    if not all((Path(knowledge_root) / name).is_file() for name in ("sources.sqlite3", "theories.sqlite3")):
        return False
    try:
        with closing(KnowledgeWorkbench(knowledge_root, readonly=True)) as library:
            return all(read_muscle_judgment_span(library, ref, purpose="export")["status"] == "permitted" for ref in references)
    except (OSError, ValueError, sqlite3.Error):
        return False
