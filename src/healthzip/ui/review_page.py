"""Reviews are explicit computations, with existing reports and tasks retained."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import streamlit as st

from healthzip.analytics.cache import revision_identity
from healthzip.db import workspace
from healthzip.preferences import cycle_enabled
from healthzip.ui.phase4_report import _paged_report_rows as _paged_report_rows


def render_legacy_review(repo, *, timezone_name="Asia/Shanghai", section="问题分析", show_history=True):
    if section == "问题分析":
        from healthzip.ui.sequence_review import render_sequence_review
        render_sequence_review(repo)
    key = "review_snapshot:" + str(repo.path.resolve()) + ":" + timezone_name
    days = st.number_input("分析窗口（天）", min_value=1, max_value=3650,
                           value=int(st.session_state.get("analysis_window_days", 30)), key="review_window_days")
    st.caption("先选范围，再生成分析；保存的结果保留当时的事实与依据。")
    if st.button("更新分析", type="primary", key="review_compute"):
        from healthzip.analytics import all_analysis, persist_analysis
        with st.spinner("正在生成本次复盘…"):
            context = st.session_state.get("analysis_contexts", {}).get(str(repo.path.resolve()))
            value = all_analysis(repo, int(days), timezone_name=timezone_name, context_id=context)
            persist_analysis(repo, value)
        st.session_state[key] = {"value": value, "revision": revision_identity(repo), "days": days}
    saved = st.session_state.get(key)
    if not saved:
        st.info("生成一次分析后，可查看问题分析、周月复盘和下载报告。健康事实与训练记录可随时从顶部查看。")
        if show_history:
            _history(repo)
        return
    if saved["revision"] != revision_identity(repo) or saved["days"] != days:
        st.warning("以下为已保存的分析，数据或查看范围已有变化。点击“更新分析”生成当前结果。")
    value = saved["value"]
    from healthzip.workflows.storage import current_context_problem
    context = st.session_state.get("analysis_contexts", {}).get(str(repo.path.resolve()))
    value = {**value, "workflow_context_problem": current_context_problem(repo, context)}
    if value["workflow_context_problem"]:
        st.warning("当前选择的适用声明已撤回或被替换，依赖该声明的解释需重新确认；原记录与历史结果保留。")
    if section == "问题分析":
        from healthzip.ui.analysis_page import render_analysis
        render_analysis(repo, value)
        return
    choices = ["本周", "本月"] + (["当前分析窗口"] if section == "报告" else [])
    label = st.selectbox("报告范围", choices, key="review_report_period")
    period = {"本周": "week", "本月": "month"}.get(label)
    report_key = key + ":report:" + (period or f"window:{int(days)}")
    report_path = st.text_input("报告输出路径", "reports/latest.md") if section == "报告" else None
    if st.button("生成当前周期复盘" if section == "周月复盘" else "生成 Markdown 报告"):
        from healthzip.analytics.v13 import analyze
        from healthzip.workflows.period_report import create_report
        try:
            if report_path is not None:
                workspace.check_output(repo.path, report_path)
            selected_context = {**value["v13"].get("selection_context", {})}
            if context:
                selected_context["workflow_context_id"] = context
            explicit = value["v13"].get("cutoff_mode") == "explicit"
            current = analyze(repo, int(days), timezone_name=timezone_name,
                              cutoff_time=value["v13"]["cutoff_time"] if explicit else None,
                              context=selected_context or None,
                              retrospective=value["v13"].get("retrospective", False), use_cache=False)
            if period:
                report = create_report(repo, current, period=period, cycle_enabled=cycle_enabled(repo.path), include_details=True)
            else:
                from healthzip.analytics import all_analysis
                from healthzip.quality.coverage import inventory
                from healthzip.reporting.markdown_report import render_report
                from healthzip.workflows.reports import review_analysis
                current_analysis = dict(value) if explicit else all_analysis(
                    repo, int(days), timezone_name=timezone_name, context_id=context)
                current_analysis["v13"] = current
                current_analysis["workflow_reviews"] = review_analysis(repo, current, include_background=True)
                out = render_report(current_analysis, inventory(repo), report_path, repo=repo)
                report = {"markdown": out.read_text(encoding="utf-8"), "current": current}
            if report_path and period:
                workspace.write_output(repo.path, report_path, report["markdown"])
            st.session_state[report_key] = report
        except (ValueError, RuntimeError, OSError, sqlite3.Error):
            st.error("复盘或导出未完成。请重试，或从历史查看已保存的版本。")
    report = st.session_state.get(report_key)
    if not report:
        from healthzip.ui.joint_health import render_joint_health
        render_joint_health(value["v13"], key="review_current_joint")
    if report:
        from healthzip.ui.joint_health import render_joint_health
        render_joint_health(report["current"], key="review_joint", charts=True)
        st.markdown(report["markdown"])
        st.download_button("下载身体与力量联合报告" if period else "下载当前分析窗口报告", report["markdown"],
                           file_name=f"healthzip-{period or 'analysis'}.md", mime="text/markdown")
    if section == "报告":
        st.download_button("下载当前分析结果", json.dumps(value, ensure_ascii=False, indent=2, default=str),
                           file_name="healthzip-analysis.json", mime="application/json")
    if show_history:
        _history(repo)


def report_history_labels(rows, timezone_name):
    """Keep same-minute report versions individually selectable in the UI."""
    from healthzip.analytics.display_format import local_timestamp
    identities = [row["report_id"] for row in rows]
    labels = {}
    for row in rows:
        identity = row["report_id"]
        width = min(8, len(identity))
        while any(other != identity and other[:width] == identity[:width] for other in identities):
            width += 1
        period = {"day": "日", "week": "周", "month": "月"}.get(row.get("period"), "历史")
        scope = row.get("report_month") or row.get("report_date")
        day = " · " + scope if scope else ""
        created = local_timestamp(row["created_at"], timezone_name)
        if history := row.get("history"):
            completed = history["completed_judgments"]
            edition = f"含解释（{completed}/{history['total_judgments']} 个部位）" if completed else "事实版"
            kind = {"official": "正式原件", "custom": "自定义", "partial": "未完整月份"}.get(row.get("archive_kind"))
            if kind:
                edition = kind + " · " + edition
            cutoff = local_timestamp(history["cutoff_time"], timezone_name)
            start, end = history.get("first_training_date"), history.get("last_training_date")
            coverage = f"实绩 {start} 至 {end}" if start and end else f"本{period}暂无训练实绩"
            prior = history.get("preceding_fact_report_id")
            relation = f" · 关联事实版 {prior[:8]}" if prior else ""
            labels[identity] = (f"{scope} {period}报 · {edition} · 资料截至 {cutoff} · {coverage} · "
                                f"生成于 {created}{relation} · 版本 {identity[:width]}")
        else:
            labels[identity] = f"{created} · {period}复盘{day} · 版本 {identity[:width]}"
    return labels


def _set_history_report(state_key, report_id=None):
    from healthzip.ui.phase4_report import REPORT_LOCATION_PARAMS

    query = {name: st.query_params.get_all(name) for name in st.query_params
             if name != "report" and name not in REPORT_LOCATION_PARAMS}
    if report_id is None:
        st.session_state.pop(state_key, None)
        st.session_state.pop("_large_frozen_reading", None)
    else:
        st.session_state[state_key] = report_id
        st.session_state.pop("report_navigation:history:" + report_id, None)
        query["report"] = report_id
    st.query_params.from_dict(query)


def render_frozen_workspace(repo, report, key, *, toolbar=None):
    from healthzip.ui import phase4_report as panels

    for notice in panels._report_notices(repo, report):
        st.caption(notice)
    if report.get("archive_kind") == "official":
        st.caption(f"{report['report_month']} 正式月报 · 原件 {report['report_id'][:8]}")
        if st.toggle("单独查看这份原件的综合解释", key="explanations:" + key):
            _render_explanations(repo, report, key)
    elif report.get("archive_kind") == "custom":
        st.caption("自定义复盘 · 不替代正式月报，也不进入自动跟进。")
    elif report.get("period") == "month" and not report.get("archive_kind"):
        st.caption("旧版月报未冻结单独解释所需的输入，可查看已保存的原文与依据。")
    state = panels._state(key)
    panels._open_frozen_link(report, state)
    panel_key = "report_layer:" + key
    if st.session_state.get(panel_key) != state.get("panel", "概览"):
        st.session_state[panel_key] = state.get("panel", "概览")
    control = toolbar.popover("阅读") if toolbar else st
    panel = control.radio("报告阅读", panels._LAYERS, horizontal=True, key=panel_key,
                          on_change=panels._remember, args=(state, "panel", panel_key))
    if panel != "概览" or report.get("period") == "day":
        panels._mark_workspace(report, panel)
    if panel == "概览":
        if report.get("period") == "day":
            panels._calendar_days(repo, report, state, key, standalone=True)
        elif state.get("day_open"):
            panels._calendar_days(repo, report, state, key)
        else:
            from healthzip.workflows.calendar_facts import report_day_dates

            brief = ((report.get("multi_period") or {}).get("observation_summary") or {}).get("brief")
            if brief and st.query_params.get("report") == report["report_id"] and st.query_params.get("finding"):
                panels._mark_workspace(report, "核对")
                panels._finding_routes(repo, report, state, key)
                return

            def original_records():
                if report.get("calendar_facts") and report_day_dates(report):
                    st.button("打开报告内的训练日", key="open_report_day:" + key, on_click=state.update,
                              args=({"day_open": True},))
                elif report.get("multi_period") or report.get("multi_period_details_ref"):
                    st.button("读取旧报告的日期目录", key="open_historical_dates:" + key, on_click=state.update,
                              args=({"day_open": True, "legacy_days": True},))
                if not brief:
                    panels._finding_routes(repo, report, state, key)

            _render_readable_report(report, key, repo=repo, original_records=original_records)
    elif panel == "完整轨迹":
        panels._trajectory(repo, report, state, key)
    elif panel == "肌群与动作":
        panels._training_profile(repo, report)
        panels._calendar_days(repo, report, state, key, standalone=report.get("period") == "day")
    elif panel == "身体":
        panels._calendar_days(repo, report, state, key, body_only=True, standalone=report.get("period") == "day")
    elif panel == "证据":
        _render_frozen_details(repo, report, key, current_sources=_render_report_source_status(report, repo=repo))
    else:
        panels._audit(repo, report, key)
        _audit_download(repo, report, key)


def _render_explanations(repo, report, key):
    from uuid import uuid4

    from healthzip.ui.health_explanation import muscle_judgment_request
    from healthzip.ui.muscle_judgment import render_report_judgments
    from healthzip.workflows.period_report import (
        explain_month,
        month_explanation_limit,
        report_identity_for_request,
    )
    from healthzip.workflows.report_catalog import month_explanations, month_request

    request = muscle_judgment_request()
    limit = month_explanation_limit(repo, report, request)
    if limit == "frozen_explanation_authority_changed":
        st.warning("工作区或启用代次已变化。原件与已有解释仍可阅读，请勿重新提交旧请求。")
    elif limit == "frozen_explanation_dependencies_changed":
        st.warning("资料依据已变化，请查看已保存的原件和解释。")
    elif limit == "frozen_explanation_inputs_unavailable":
        st.warning("正式资格或解释依据未通过核对，请按原件编号查看已有记录。")
    elif not limit:
        if st.button("请求解释这份原件", key="explain:" + key):
            try:
                with st.spinner("正在请求解释，原件保持不变…"):
                    request_id = uuid4().hex
                    explain_month(repo, report["report_id"], judgment_request=request, request_id=request_id,
                                  request_owner=request.identity(), request_scope=report["report_id"])
                    receipt = month_request(repo, report_identity_for_request(request_id))
                    if not receipt or not receipt.get("explanation"):
                        st.warning("本次未保存解释，请核对授权、资料与原件依据。原文可继续阅读。")
            except (OSError, RuntimeError, ValueError, sqlite3.Error):
                st.warning("本次解释未确认，请先查看已有解释，再决定是否发起新请求。原件已保留。")
    try:
        entries = list(month_explanations(repo, report))
    except (KeyError, ValueError, TypeError):
        st.warning("综合解释未通过核对。原件可继续阅读。")
        return
    if not entries and not limit:
        st.caption("暂无已完成的综合解释。可核对授权、资料状态和模型设置后重试。")
    for entry in entries:
        st.caption("已保存独立解释，未纳入前序比较。生成于 " + entry["created_at"])
        render_report_judgments(repo, {**report, "muscle_judgments": entry["muscle_judgments"]},
                                key + entry["request_key"], include_unavailable=False)


def _history(repo, *, toolbar=None):
    from healthzip.workflows.report_catalog import report_history_page

    state_key = "opened_report:" + str(repo.path.resolve())
    zone = st.session_state.get("analysis_timezone", "Asia/Shanghai")
    filter_key = "report_history_filter:" + str(repo.path.resolve())
    filters = st.session_state.setdefault(filter_key, {"page": 1})

    def reset_page():
        filters["page"] = 1

    def set_page(page):
        filters["page"] = page

    with toolbar.popover("历史") if toolbar else st.expander("已保存的复盘"):
        query = st.text_input("搜索冻结复盘正文", key=filter_key + ":query", on_change=reset_page)
        lower = st.date_input("报告起始日期", value=None, key=filter_key + ":from", on_change=reset_page)
        upper = st.date_input("报告结束日期", value=None, key=filter_key + ":to", on_change=reset_page)
        st.caption("新版月报按所属月份的首日筛选；旧版未保存所属月份时按原日期筛选。")
        modes = {"全部": None, "日复盘": "day", "周复盘": "week", "月复盘": "month"}
        period = modes[st.selectbox("历史报告周期", list(modes), key=filter_key + ":period", on_change=reset_page)]
        if lower and upper and lower > upper:
            st.info("请将报告起始日期设在结束日期之前。")
            found = {"items": [], "total": 0, "page": 1, "page_count": 0}
        else:
            found = report_history_page(repo, query=query, date_from=lower.isoformat() if lower else None,
                date_to=upper.isoformat() if upper else None, timezone_name=zone, period=period, page=filters["page"])
        rows = found["items"]
        if rows:
            labels = report_history_labels(rows, zone)
            st.caption(f"匹配 {found['total']} 份 · 第 {found['page']} / {max(1, found['page_count'])} 页")
            previous, following = st.columns(2)
            previous.button("上一页报告", key=filter_key + ":prev", disabled=found["page"] <= 1,
                            on_click=set_page, args=(found["page"] - 1,))
            following.button("下一页报告", key=filter_key + ":next", disabled=found["page"] >= found["page_count"],
                             on_click=set_page, args=(found["page"] + 1,))
            selected = st.selectbox("历史复盘", list(labels), format_func=labels.get)
            if selected and labels.get(selected):
                st.caption(labels[selected])
            st.button("打开这份复盘", on_click=_set_history_report, args=(state_key, selected))
        else:
            st.caption("没有符合条件的已保存复盘。")
    identity = st.query_params.get("report") or st.session_state.get(state_key)
    if identity:
        from healthzip.workflows.period_report import load_report

        try:
            report = load_report(repo, identity, reading_cache=st.session_state.setdefault("_large_frozen_reading", {}))
        except ValueError:
            st.info("当前工作区没有可读取的这份报告。")
            return
        render_frozen_workspace(repo, report, "history:" + report["report_id"], toolbar=toolbar)
        st.download_button("下载这份复盘", report["markdown"], file_name="healthzip-review.md", on_click="ignore")


def render_review(repo, *, timezone_name="Asia/Shanghai"):
    from contextlib import nullcontext

    opened_key = "opened_report:" + str(repo.path.resolve())
    if st.session_state.get(opened_key) or st.query_params.get("report"):
        toolbar = st.container(horizontal=True, gap="xsmall", key="report_tools")
        toolbar.button("返回当前周期复盘", key="close_saved_report", on_click=_set_history_report, args=(opened_key,))
        _history(repo, toolbar=toolbar)
        return
    compact = (st.query_params.get("report_job") and st.query_params.get("report_mode") in {"month", "week"}
               and st.session_state.get("review_section", "周月复盘") in {"周月复盘", "报告"})
    toolbar = st.container(horizontal=True, gap="xsmall", key="generated_tools") if compact else None
    if not compact:
        st.subheader("复盘")
    if st.session_state.get("review_section") == "行动复评":
        st.caption("旧行动历史 · 保留原定义和已保存记录")
        if st.button("返回周月复盘", key="close_legacy_action"):
            st.session_state["review_section"] = "周月复盘"
            st.rerun()
        from healthzip.ui.action_page import render_actions
        render_actions(repo)
        return
    if "review_section" not in st.session_state and st.query_params.get("report_mode") == "day":
        st.session_state["review_section"] = "训练日"
    options = toolbar.popover("复盘") if toolbar else None
    with options if options else nullcontext():
        section = st.radio("复盘内容", ["周月复盘", "训练日", "问题分析", "报告"], horizontal=True, key="review_section")
    if section == "问题分析":
        from healthzip.ui.question_page import render_questions
        render_questions(repo, timezone_name=timezone_name)
        if st.toggle("打开专项分析与已有训练建议", key="review_advanced"):
            render_legacy_review(repo, timezone_name=timezone_name)
        return
    if section == "训练日":
        _render_day_entry(repo, timezone_name)
    else:
        _render_period_preview(repo, timezone_name, section, toolbar=toolbar, options=options)
    if section == "报告" and st.toggle("导出自定义分析窗口", key="review_custom_export"):
        render_legacy_review(repo, timezone_name=timezone_name, section="报告", show_history=False)
    _history(repo)
    with st.expander("旧行动历史"):
        st.button("读取旧行动历史", key="open_legacy_actions", on_click=_open_legacy_actions)


def _open_legacy_actions():
    st.session_state["review_section"] = "行动复评"


def _render_day_entry(repo, timezone_name):
    from datetime import date

    from healthzip.analytics import workspaces

    today = workspaces.datetime.now(timezone.utc).astimezone(ZoneInfo(timezone_name)).date()
    try:
        initial = min(today, date.fromisoformat(st.query_params.get("job_day", "")))
    except ValueError:
        initial = today
    selected = st.date_input("选择训练日期", value=initial, max_value=today, key="training_review_date")
    if selected:
        context_id = st.session_state.get("analysis_contexts", {}).get(str(repo.path.resolve()))
        _render_calendar_job(repo, timezone_name, "day", context_id=context_id, report_date=selected.isoformat())


def _render_period_preview(repo, timezone_name, section, *, toolbar=None, options=None):
    from datetime import date

    from healthzip.analytics import workspaces
    from healthzip.analytics.workspace_summary import workspace_summary
    from healthzip.ui.overview import _select_cards, _trend
    if "review_period" not in st.session_state and st.query_params.get("report_mode") == "month":
        st.session_state["review_period"] = "本月"
    database = str(repo.path.resolve())
    declaration = st.session_state.get("analysis_contexts", {}).get(database)
    declaration_key = f"month_declaration:{database}:{declaration}"
    today = workspaces.datetime.now(timezone.utc).astimezone(ZoneInfo(timezone_name)).date()
    try:
        initial = min(today, date.fromisoformat(st.query_params.get("report_month", "") + "-01"))
    except ValueError:
        initial = today.replace(day=1)
    # Widget events update session_state before this rerun. Peek at that exact
    # existing scope once so ready/pending results can lead with their facts.
    period = "month" if st.session_state.get("review_period") == "本月" else "week"
    monday = today - timedelta(days=today.weekday())
    initial_week = None
    if st.query_params.get("report_job") and st.query_params.get("report_mode") == period:
        # Restore only a plan still present in this workspace. The job owner
        # and exact selected scope are independently verified below.
        from healthzip.training.service import TrainingService
        from healthzip.ui.health_explanation import _digest

        if period == "week":
            try:
                requested = date.fromisoformat(st.query_params.get("week_start", ""))
                if requested.weekday() == 0 and requested <= today:
                    initial_week = requested
            except ValueError:
                initial_week = None
        plan_token = st.query_params.get("report_plan")
        if plan_token and "review_report_plan" not in st.session_state:
            for row in TrainingService(repo, initialize=False).list_sessions(active_only=True):
                if row.get("plan_snapshot") and row.get("session_status") in {"draft", "in_progress", "paused"} and (
                        _digest(row["id"]) == plan_token):
                    st.session_state["review_report_plan"] = row["id"]
                    break
        count = st.query_params.get("report_count", "")
        if count.isascii() and count.isdecimal() and len(count) <= 2 and 2 <= int(count) <= (52 if period == "week" else 24):
            st.session_state.setdefault("report_display_count:" + period, int(count))
    selected = st.session_state.get("review_report_month", initial)
    report_month = (selected.strftime("%Y-%m") if selected else today.strftime("%Y-%m")) if period == "month" else None
    def selected_week(value):
        day = value or today
        return (day - timedelta(days=day.weekday())).isoformat()

    week_start = selected_week(st.session_state.get("review_week", initial_week)) if period == "week" else None
    plan_session_id = st.session_state.get("review_report_plan")
    display_count = int(st.session_state.get("report_display_count:" + period) or (8 if period == "week" else 6))
    context_id = declaration if period != "month" or st.session_state.get(declaration_key) else None
    before_widgets = (period, report_month, week_start, plan_session_id, display_count, context_id)
    current = _calendar_job(repo, timezone_name, period, context_id=context_id, display_count=display_count,
                            report_month=report_month, plan_session_id=plan_session_id, week_start=week_start)
    compact = current[2] and (current[2]["status"] in {"pending", "ready"} or bool(current[2].get("fact_preview")))
    settings_key = "report_settings:" + str(repo.path.resolve()) + ":" + str((current[1] or {}).get("key", "select"))
    with (options or st).expander("报告设置", expanded=not compact, key=settings_key):
        st.checkbox("用今天的资料回顾，另列补签依据", key="report_retrospective",
                    on_change=_clear_report_job_location,
                    help="默认按资料截止时已发布的报告跟进。回顾时补签以前的训练不算建议后的复测。")
        label = st.radio("复盘范围", ["本周", "本月"], horizontal=True, key="review_period",
                         on_change=_clear_report_job_location)
        period = "week" if label == "本周" else "month"
        report_month, plan_session_id = None, None
        context_id = declaration
        if period == "month":
            use_declaration = declaration and st.checkbox(
                "采用本次分析声明，另存自定义复盘", key=declaration_key, on_change=_clear_report_job_location,
                help="默认月报独立于分析页的声明。采用声明后会另存，不会替换正式月报或参与自动跟进。")
            context_id = declaration if use_declaration else None
            selected = st.date_input("报告月份（选择该月任一天）", value=initial, max_value=today,
                                     key="review_report_month", on_change=_clear_report_job_location)
            report_month = selected.strftime("%Y-%m") if selected else today.strftime("%Y-%m")
            week_start = None
        else:
            selected = st.date_input("报告周（留空为本周，选任一天可看上周或历史周）", value=initial_week,
                                     max_value=today, key="review_week", on_change=_clear_report_job_location)
            week_start = selected_week(selected)
        from healthzip.training.service import TrainingService

        plans = {row["id"]: row for row in TrainingService(repo, initialize=False).list_sessions(active_only=True)
                 if row.get("plan_snapshot") and row.get("session_status") in {"draft", "in_progress", "paused"}}
        if plans or period == "month":
            plan_session_id = st.selectbox("本次建议参考的计划会话", [None, *plans],
                format_func=lambda identity: ("未选择当前计划" if identity is None else
                    f"{plans[identity].get('name') or '计划会话'} · {plans[identity].get('session_date') or ''}"),
                key="review_report_plan", on_change=_clear_report_job_location)
        if period == "month":
            st.caption("可选择尚未结束或已暂停的计划会话；不选择时，报告保留观察事项，不据历史重量编造计划。")
        elif not compact:
            start = date.fromisoformat(week_start)
            end = start + timedelta(days=6)
            progress = "截至周" + "一二三四五六日"[today.weekday()] if start == monday else "完整周"
            st.caption(f"{start} 至 {end} · {progress} · " + (
                "今天的计划只供下次核对" if plan_session_id is not None else "下次有安排时再观察"))
        default_count = 8 if period == "week" else 6
        with st.popover("比较范围"):
            count_key = "report_display_count:" + period
            st.session_state.setdefault(count_key, default_count)
            display_count = int(st.number_input("显示日历周数" if period == "week" else "显示日历月数",
                min_value=2, max_value=52 if period == "week" else 24, value=None, key=count_key,
                on_change=_clear_report_job_location) or default_count)
    if (period, report_month, week_start, plan_session_id, display_count, context_id) != before_widgets:
        # A widget can normalize a removed option. Do not use a result from the
        # pre-normalization scope, even for the first render after that change.
        _clear_report_job_location()
        current = _calendar_job(repo, timezone_name, period, context_id=context_id, display_count=display_count,
                                report_month=report_month, plan_session_id=plan_session_id, week_start=week_start)
    slot, job, status = current
    if period == "month" and report_month:
        from healthzip.ui.report_jobs import report_selection
        from healthzip.workflows.period_report import open_month
        from healthzip.workflows.report_catalog import month_kind

        kind = month_kind({"selection_context": report_selection(context_id, plan_session_id)},
                          display_count, _report_mode(period))
        if kind == "custom":
            st.caption("将单独保存自定义复盘，原件与自动跟进保持不变。")
        elif report_month != today.strftime("%Y-%m") and (
                not status or status["status"] not in {"pending", "failed"}):
            archived = (status or {}).get("result")
            try:
                if not archived or archived.get("archive_kind") != "official":
                    archived = open_month(repo, report_month)
            except (ValueError, KeyError, TypeError):
                st.warning("正式原件无法唯一定位或未通过核对。请从历史按原件编号查看，系统已停止自动签发。")
                return
            if archived:
                (toolbar or st).button(f"打开 {report_month} 原件", key="generate_period_report",
                    on_click=_set_history_report,
                    args=("opened_report:" + str(repo.path.resolve()), archived["report_id"]))
                if status and status["status"] == "ready" and status["result"]["report_id"] == archived["report_id"]:
                    _render_report_progress(slot, str(repo.path.resolve()), None, status=status, toolbar=toolbar)
                else:
                    render_frozen_workspace(repo, archived, "archive:" + archived["report_id"], toolbar=toolbar)
                    st.download_button("下载正式月报原件", archived["markdown"], file_name=f"healthzip-{report_month}.md",
                                       mime="text/markdown", on_click="ignore")
                return
    if period == "week":
        _render_calendar_job(repo, timezone_name, period, context_id=context_id, display_count=display_count,
            week_start=week_start, plan_session_id=plan_session_id, current=current, toolbar=toolbar)
        if status or week_start != monday.isoformat():
            return
    if not status or (status["status"] not in {"pending", "ready"} and not status.get("fact_preview")):
        if report_month is not None and report_month != today.strftime("%Y-%m"):
            from healthzip.workflows.calendar_facts import month_window

            bounds = month_window(report_month, workspaces.datetime.now(timezone.utc).isoformat(), timezone_name)
            st.caption(f"{report_month} · [{bounds['start']}, {bounds['end']}) · 生成时使用当时已可见的资料。")
            st.info("生成所选月份的复盘后，可查看该月事实、身体背景和计划内观察事项。")
            _render_calendar_job(repo, timezone_name, period, context_id=context_id, display_count=display_count,
                report_month=report_month, plan_session_id=plan_session_id, week_start=week_start, current=(slot, job, status), toolbar=toolbar)
            return
        summary = workspace_summary(repo, "总览", timezone_name=timezone_name, period=period)
        item = next(row for row in summary["periods"] if row["period"] == period)
        first = datetime.fromisoformat(item["window"]["start"]).astimezone(ZoneInfo(timezone_name))
        end = datetime.fromisoformat(item["window"]["end"]).astimezone(ZoneInfo(timezone_name))
        st.caption(f"{first:%Y-%m-%d} — {end:%Y-%m-%d %H:%M} · {timezone_name}")
        cards = _select_cards(item["facts"])
        if cards:
            st.caption("当前范围预览 · 生成后可核对完整冻结轨迹。")
            for observation in item.get("conclusions", [])[:3]:
                st.write(observation)
            for column, (title, fact) in zip(st.columns(len(cards)), cards):
                number = f"{fact['value']:,.0f}" if fact.get("unit") in {"次", "场", "组"} else f"{fact['value']:,.1f}"
                column.metric(title, f"{number} {fact.get('unit', '')}")
            _trend(item)
        else:
            st.info("本期还没有可用于复盘的记录。可以直接记录训练或导入健康数据。")
        st.caption("生成复盘后，这份阅读内容会补充多期变化、训练背景、适用说明与冻结依据。")
    if period == "week":
        return
    _render_calendar_job(repo, timezone_name, period, context_id=context_id, display_count=display_count,
        report_month=report_month, plan_session_id=plan_session_id, week_start=week_start, current=(slot, job, status), toolbar=toolbar)


def _clear_report_job_location():
    """A changed setting must resolve its own scope, not a previous job URL."""
    for name in ("report_job", "report_plan", "report_count", "week_start"):
        st.query_params.pop(name, None)


def _report_mode(period):
    return "retrospective" if period != "day" and st.session_state.get("report_retrospective") else "strict"


def _calendar_job(repo, timezone_name, period, *, context_id=None, display_count=None, report_date=None,
                  report_month=None, plan_session_id=None, week_start=None):
    from healthzip.ui.health_explanation import muscle_judgment_request
    from healthzip.ui.report_jobs import poll_report, recent_report_job, report_slot, request_scope

    database = str(repo.path.resolve())
    request_authorization = muscle_judgment_request() if period != "day" else None
    authority = request_authorization.identity() if request_authorization else None
    scope = request_scope(timezone_name, period, context_id, display_count, report_date, report_month,
                          plan_session_id, week_start, mode=_report_mode(period))
    slot = report_slot(database, authority, scope)
    request = st.query_params.get("report_job", "")
    job = st.session_state.get(slot)
    if request and st.query_params.get("report_mode") == period:
        from healthzip.ui.health_explanation import _digest

        valid = (request.startswith("period-report:") and len(request) == 78
                 and all(char in "0123456789abcdef" for char in request[14:])
                 and (period != "day" or st.query_params.get("job_day") == report_date)
                 and (period != "month" or st.query_params.get("report_month") == report_month)
                 and (period != "week" or st.query_params.get("week_start") == week_start)
                 and (period == "day" or (
                     st.query_params.get("report_count") == str(display_count)
                     and st.query_params.get("report_plan") == (_digest(plan_session_id) if plan_session_id is not None else None))))
        if not valid:
            return slot, None, {"status": "expired"}
        if not job or job["key"] != request:
            job = {"key": request, "attempt": 0, "revision": None, "knowledge": None}
    else:
        job = job or recent_report_job(database, timezone_name=timezone_name,
            period=period, context_id=context_id, display_count=display_count, report_date=report_date,
            judgment_authority=authority, mode=_report_mode(period), report_month=report_month, plan_session_id=plan_session_id, week_start=week_start)
    if not job:
        return slot, None, None
    st.session_state[slot] = {**job, "judgment_authority": authority, "request_scope": scope}
    return slot, job, poll_report(job["key"], database=database, judgment_authority=authority, request_scope=scope)


def _month_failure(repo, month, *, damaged=False):
    from urllib.parse import urlencode

    from healthzip.workflows.period_report import open_month
    from healthzip.workflows.report_objects import audit_bundle

    # A report job cannot attest to a browser draft. Only acknowledge records
    # that are already in the local store for this selected month.
    recorded = repo.one("""SELECT 1 FROM strength_set WHERE user_id='local'
        AND deleted_at IS NULL AND completion_state='completed'
        AND set_type='work' AND substr(set_date,1,7)=? LIMIT 1""", (month,))
    state = "训练记录已保留，" if recorded else ""
    problem = "月报未通过完整性核对，已停止展示。" if damaged else "本次月报未生成。"
    st.warning(state + problem + "请核对报告设置后重试。")
    try:
        prior = open_month(repo, month)
        if prior:
            audit_bundle(repo, prior["report_id"])
            st.link_button(f"查看正式月报 · {month} · 资料截至 {prior['cutoff_time'][:10]}",
                           "?" + urlencode({"workspace": "review", "report": prior["report_id"]}))
    except (KeyError, TypeError, ValueError):
        st.info("无法确认正式原件，请按编号查看历史记录。")


def _render_calendar_job(repo, timezone_name, period, *, context_id=None, display_count=None, report_date=None,
                         report_month=None, plan_session_id=None, week_start=None, current=None, toolbar=None):
    from healthzip.ui.health_explanation import muscle_judgment_request
    from healthzip.ui.report_jobs import submit_report
    from healthzip.workflows.dependencies import input_version

    slot, job, status = current or _calendar_job(repo, timezone_name, period, context_id=context_id,
        display_count=display_count, report_date=report_date, report_month=report_month, plan_session_id=plan_session_id, week_start=week_start)
    pending = status and status["status"] == "pending"
    database = str(repo.path.resolve())
    label = ("生成这一天的复盘" if period == "day" else
             f"生成 {report_month} 月报" if report_month else "生成当前周期复盘")
    failed_month = (period == "month" and status and status["status"] == "failed"
                    and not status.get("fact_preview"))
    if failed_month:
        label = f"重试生成 {report_month} 月报"
    button = "generate_day_report" if period == "day" else "generate_period_report"
    if (toolbar or st).button(label, type="primary", disabled=bool(pending), key=button):
        from healthzip.analytics import workspaces

        # Preview summaries may be reused for several minutes. An explicit new
        # freeze uses the actual click clock, including newly saved declarations.
        freeze_cutoff = workspaces.datetime.now(timezone.utc).isoformat()
        revision = input_version(repo, context_id, include_sleep_selection=True,
                                 include_target_attribution=period != "day")
        attempt = job.get("attempt", 0)+1 if job else 0
        day_option = {"report_date": report_date} if report_date else {}
        judgment = muscle_judgment_request() if period != "day" else None
        key = submit_report(database, cutoff_time=freeze_cutoff, mode=_report_mode(period), timezone_name=timezone_name,
                            period=period, context_id=context_id, revision=revision, attempt=attempt,
                            display_count=display_count, judgment_request=judgment,
                            report_month=report_month, plan_session_id=plan_session_id, week_start=week_start, **day_option)
        from healthzip.ui.health_explanation import knowledge_clock
        st.session_state[slot] = {"key": key, "revision": revision, "attempt": attempt,
                                  "knowledge": knowledge_clock(".local/knowledge"),
                                  "judgment_authority": judgment.identity() if judgment else None}
        st.query_params["report_job"] = key
        st.query_params["report_mode"] = period
        if period != "day":
            from healthzip.ui.health_explanation import _digest

            if report_month:
                st.query_params["report_month"] = report_month
                st.query_params.pop("week_start", None)
            else:
                st.query_params["week_start"] = week_start
                st.query_params.pop("report_month", None)
            st.query_params["report_count"] = str(display_count)
            if plan_session_id is not None:
                st.query_params["report_plan"] = _digest(plan_session_id)
            else:
                st.query_params.pop("report_plan", None)
        else:
            st.query_params.pop("report_month", None)
        if report_date:
            st.query_params["job_day"] = report_date
        else:
            st.query_params.pop("job_day", None)
        st.rerun()
    if failed_month:
        _month_failure(repo, report_month, damaged=status.get("reason_code") == "invalid_receipt")
    elif pending:
        st.fragment(run_every=0.5)(_render_report_progress)(slot, database, context_id)
    elif status and not job:
        st.warning("任务链接与报告范围不符或已过期。请从历史查看原报告。")
    elif status:
        _render_report_progress(slot, database, context_id, status=status, toolbar=toolbar)


def _render_report_progress(slot, database, context_id, *, status=None, toolbar=None):
    from healthzip.db.repository import Repository
    from healthzip.ui.report_jobs import poll_report, report_progress
    job = st.session_state[slot]
    from_fragment = status is None
    if from_fragment:
        status = poll_report(job["key"], database=database, judgment_authority=job.get("judgment_authority"),
                             request_scope=job.get("request_scope"))
    pending = status["status"] == "pending"
    if from_fragment and not pending:
        st.rerun()
    if pending and not status.get("fact_preview"):
        st.info(f"{report_progress(job['key'])} · 已用 {status['elapsed_seconds']:.0f} 秒。可以切页，返回后继续查看。")
    if status["status"] != "ready":
        if preview := status.get("fact_preview"):
            from healthzip.ui.report_observations import render_fact_preview

            render_fact_preview(preview, pending=pending)
        elif not pending:
            st.warning("这次任务未完成或已过期，当前没有可打开的任务结果。请核对报告设置后重新生成，或从历史打开已保存的版本。")
        return
    report = status["result"]
    from contextlib import closing
    from urllib.parse import urlencode


    with closing(Repository(database)) as details_repo:
        render_frozen_workspace(details_repo, report, "completed:" + report["report_id"], toolbar=toolbar)
    elapsed = report.get("job_elapsed_seconds")
    st.caption(f"完整本地复盘已保存，用时 {elapsed:.2f} 秒。" if elapsed is not None else "完整本地复盘已保存。")
    st.link_button("打开这份冻结报告的链接", "?" + urlencode({"workspace": "review", "report": report["report_id"]}))
    st.download_button("下载身体与力量联合报告", report["markdown"], file_name=f"healthzip-{report['period']}.md",
                       mime="text/markdown", on_click="ignore")


def report_sections(markdown):
    """Split at Markdown chapter boundaries, never inside tables or code fences."""
    sections, lines, title, fenced = [], [], "报告开头", False
    for line in markdown.splitlines():
        if line.startswith("```"):
            fenced = not fenced
        if not fenced and line.startswith("## "):
            if lines:
                sections.append((title, "\n".join(lines)))
            title, lines = line[3:], []
        lines.append(line)
    if lines:
        sections.append((title, "\n".join(lines)))
    return sections


def _render_full_text(markdown, key):
    if len(markdown) <= 50_000:
        st.markdown(markdown)
        return
    sections = report_sections(markdown)
    st.caption("按章节查看；下载保留完整正文，表格与句子不拆分。")
    selected = st.selectbox("报告章节", range(len(sections)), format_func=lambda i: sections[i][0],
                            key="report_chapter:" + key)
    st.markdown(sections[selected][1])


def _prose_boundaries(markdown, *, page_size=12_000):
    """Split generated prose between paragraphs or list rows, preserving tables and fenced text."""
    start = offset = boundary = 0
    fence = None
    previous_blank = previous_item = False
    for line in markdown.splitlines(keepends=True):
        stripped = line.strip()
        marker = stripped[:3] if stripped.startswith(("```", "~~~")) else None
        if fence is None and (previous_blank or (previous_item and line.startswith("- "))):
            if offset - start > page_size and boundary > start:
                yield start, boundary
                start = boundary
            boundary = offset
        if marker:
            fence = marker if fence is None else None if marker == fence else fence
        previous_blank = not stripped and fence is None
        previous_item = line.startswith("- ") and fence is None
        offset += len(line)
    if offset - start > page_size and boundary > start:
        yield start, boundary
        start = boundary
    yield start, offset


def _render_report_prose(markdown, title, key):
    if len(markdown) <= 12_000:
        st.markdown(markdown)
        return
    ranges = list(_prose_boundaries(markdown))
    page_key = "report_prose_page:" + key + ":" + title
    page = int(st.session_state.get(page_key, 1))
    start, end = ranges[page - 1]
    if page > 1 and markdown.startswith("## " + title):
        st.markdown("## " + title)
    st.markdown(markdown[start:end])
    if len(ranges) > 1:
        st.number_input(title + "正文页", min_value=1, max_value=len(ranges), step=1, key=page_key)
        st.caption(f"第 {page} / {len(ranges)} 页 · 下载含完整冻结正文")


def _render_readable_report(report, key, *, repo=None, original_records=None):
    """One reading path: main findings, frozen chart, then explanation/actions."""
    reading = report.get("reading_view")
    summary = (report.get("multi_period") or {}).get("observation_summary")
    if summary:
        from healthzip.ui.report_observations import render_observation_report

        render_observation_report(repo, report, summary, key, original_records=original_records)
        return _render_report_source_status(report, repo=repo)
    st.markdown('<span data-hz-report-id="' + report["report_id"] + '" data-reading-view="'
                + (reading or {}).get("version", "legacy") + '" style="display:none"></span>', unsafe_allow_html=True)
    if not reading:
        current_sources = _render_report_source_status(report, repo=repo)
        _render_full_text(report["markdown"], key)
        if original_records:
            original_records()
        return current_sources
    if reading.get("version") in {"report-reading-view-3", "report-reading-view-4"}:
        from healthzip.ui.muscle_judgment import render_report_judgments
        from healthzip.workflows.muscle_judgment import completed_judgments

        sections = report_sections(report["markdown"])
        opening = next((body for title, body in sections if title == "报告开头"), "")
        header = [line for line in opening.splitlines() if line.strip()]
        st.caption(" · ".join(line.lstrip("# ") for line in header[:2]))
        judgments = report.get("muscle_judgments")
        if repo is not None and completed_judgments(judgments):
            render_report_judgments(repo, report, key)
        first = next((body for title, body in sections if title == "本期主要发现"), "")
        findings, _, coverage = first.partition("各期实际覆盖与训练机会：")
        _render_report_prose(findings, "本期主要发现", key)
        _render_multi_period_chart(reading.get("multi_period", {}), key, repo=repo, report=report)
        if repo is not None and judgments and not completed_judgments(judgments):
            render_report_judgments(repo, report, key, detail=False)
        if original_records:
            original_records()
        current_sources = _render_report_source_status(report, repo=repo)
        for title, body in sections:
            if title not in {"报告开头", "本期主要发现"}:
                if title == "力量训练怎样变化":
                    st.markdown("## " + title)
                    with st.expander("展开各原组位、实际 RIR、日期与比较依据"):
                        _render_report_prose(body.removeprefix("## " + title), title, key)
                else:
                    _render_report_prose(body, title, key)
                if title == "共同观察与反例" and repo is not None:
                    _render_sleep_strength_observations(repo, report, reading.get("multi_period", {}), key)
                if title == "下期关注" and repo is not None:
                    _render_focus_records(repo, report, key)
        if coverage:
            with st.expander("各期实际覆盖与训练机会"):
                _render_report_prose(coverage, "各期实际覆盖与训练机会", key)
        with st.expander("报告范围与阅读口径"):
            st.markdown(opening)
        return current_sources
    sections = report_sections(report["markdown"])
    opening = next((body for title, body in sections if title == "报告开头"), "")
    # The complete frozen opening remains available below. Keep its title and
    # interval compact so mobile readers reach an actual finding in one screen.
    header = [line for line in opening.splitlines() if line.strip()]
    st.caption(" · ".join(line.lstrip("# ") for line in header[:2]))
    for title, body in sections:
        if title in {"本期主要变化", "已填写的状态与备注"}:
            st.markdown(body.replace("## " + title, "### " + title, 1))
    if original_records:
        original_records()
    charts = reading.get("charts", [])
    if charts:
        from healthzip.analytics.health_context import stream_labels, stream_navigation_labels
        from healthzip.ui.health_comparison import _chart
        choices = [(chart, stream, stream.get("display_label") or label, navigation) for chart in charts
                   for stream, label, navigation in zip(chart["comparison"]["streams"],
                       stream_labels(chart["comparison"]["streams"]), stream_navigation_labels(chart["comparison"]["streams"]))]
        index = st.selectbox("查看本期趋势", range(len(choices)),
            format_func=lambda i: (choices[i][0]["title"] + " · " + choices[i][2] if choices[i][2] == choices[i][3]
                                   else choices[i][3] + " · " + choices[i][0]["title"]),
            key="report_chart:" + key)
        chart, stream, label, _ = choices[index]
        st.markdown('<span data-hz-report-chart="' + stream.get("fact_id", "") + '" style="display:none"></span>',
                    unsafe_allow_html=True)
        if not stream.get("display_label"):
            st.caption("当前查看的冻结记录条件：" + label + "。历史正文保持生成时的原文。")
        else:
            st.caption("当前查看：" + label)
        _chart(stream, chart["title"], chart["unit"], chart["scale"], "report_plot:" + key)
        with st.expander("本组冻结身份与条件"):
            st.caption("名称来自本报告的冻结记录；独立记录组别名只用于区分原身份，不证明测量条件相同。")
            st.write({"来源、设备、协议、来源版本": stream.get("protocol"),
                      "原分组身份": stream.get("stream_id"), "事实身份": stream.get("fact_id")})
    # Keep actual frozen observations first. Current evidence restrictions still
    # precede every historical explanation/action, with precise claim details
    # retained below; repeated warnings must not push the first fact off mobile.
    current_sources = _render_report_source_status(report, repo=repo)
    for title, body in sections:
        if title not in {"报告开头", "本期主要变化", "已填写的状态与备注"}:
            st.markdown(body)
    with st.expander("报告范围与阅读口径"):
        st.markdown(opening)
    return current_sources




def multi_series_label(series):
    from healthzip.workflows.report_objects import _series_directory_label
    return _series_directory_label(series)


def _distinct_track_labels(labels):
    """Keep a widget's displayed choices reversible when recorded conditions match."""
    from collections import Counter

    counts = Counter(labels)
    used = set(labels)
    next_index = Counter()
    result = []
    for label in labels:
        if counts[label] == 1:
            result.append(label)
            continue
        while True:
            next_index[label] += 1
            option = f"{label} · 同名轨迹 {next_index[label]}"
            if option not in used:
                break
        used.add(option)
        result.append(option)
    return result


def report_line_points(series, *, calendar_periods=()):
    """Keep missing days/periods visible without changing selectable raw points."""
    from datetime import date, timedelta

    points = [point for point in series.get("points", []) if point.get("value") is not None]
    if not points or series.get("kind") == "estimate":
        return []
    observed = {point["date"][:10] for point in points}
    first, last = min(observed), max(observed)
    missing = set()
    if series.get("metric"):
        day, end = date.fromisoformat(first), date.fromisoformat(last)
        while day <= end:
            if day.isoformat() not in observed:
                missing.add(day.isoformat())
            day += timedelta(days=1)
    elif series.get("periods"):
        missing.update(period["start"][:10] for period in series.get("periods", [])
            if period.get("value") is None and first < period["start"][:10] < last)
    else:
        # Early compact strength previews omitted per-series periods but kept
        # the report's frozen calendar. Break only calendar periods with no
        # saved point for this trajectory; other actions' training totals do
        # not establish its coverage. Use full calendar end dates so a point
        # already observed on the current partial day remains inside its week.
        for period in calendar_periods:
            start, end = period.get("start"), period.get("end")
            if (start and end and first < start[:10] < last
                    and not any(start[:10] <= day < end[:10] for day in observed)):
                missing.add(start[:10])
    return sorted([*points, *({"date": day, "value": None} for day in missing)], key=lambda point: point["date"])


def _render_multi_period_chart(multi, key, *, repo=None, report=None):
    """Actual points, without interpolating missing weeks or picking best sets."""
    from healthzip.analytics.display_format import display_unit, display_value
    from healthzip.workflows.report_reading import rir_label
    choices = [(kind, item) for kind in ("strength", "body") for item in multi.get(kind, []) if item.get("points")]
    if not choices and (repo is None or report is None):
        return
    scope = st.radio("轨迹范围", ["摘要轨迹", "全部轨迹"], horizontal=True,
        key="multi_period_scope:" + key) if repo is not None and report is not None else "摘要轨迹"
    if scope == "全部轨迹":
        from healthzip.workflows.report_objects import read_directory_series, read_series_directory
        directory_key = "report_series_directory:" + str(repo.path.resolve()) + ":" + report["report_id"]
        if directory_key not in st.session_state:
            st.session_state[directory_key] = read_series_directory(repo, report)
        directory = st.session_state[directory_key]
        if directory.get("limitation"):
            st.caption(directory["limitation"])
        category = st.selectbox("轨迹类别", ["力量", "身体"], key="multi_period_kind:" + key)
        query = st.text_input("查找轨迹", key="multi_period_search:" + key).strip().casefold()
        kind = {"力量": "strength", "身体": "body"}[category]
        entries = sorted([entry for entry in directory["entries"] if entry["kind"] == kind
            and query in entry["label"].casefold()], key=lambda entry: (entry["label"], entry["series_id"]))
        st.caption(f"本报告冻结保存的{category}轨迹：{len([entry for entry in directory['entries'] if entry['kind'] == kind])} 条；当前匹配 {len(entries)} 条。")
        if not entries:
            return
        labels = _distinct_track_labels([entry["label"] for entry in entries])
        selected = st.selectbox("查看实际训练与身体趋势", range(len(entries)),
            format_func=labels.__getitem__, key="multi_period_chart:" + key + ":all:" + category)
        series = read_directory_series(repo, entries[selected])
    else:
        if not choices:
            st.caption("摘要未列出可绘制轨迹，可切换全部轨迹核对实际冻结目录。")
            return
        labels = _distinct_track_labels([multi_series_label(series) for _, series in choices])
        selected = st.selectbox("查看实际训练与身体趋势", range(len(choices)),
            format_func=labels.__getitem__,
            key="multi_period_chart:" + key)
        kind, series = choices[selected]
    st.caption("当前查看：" + labels[selected])
    from html import escape
    st.markdown('<span hidden data-hz-selected-series-id="' + escape(series.get("series_id", ""), quote=True)
        + '" data-hz-selected-series-kind="' + kind + '"></span>', unsafe_allow_html=True)
    points = series["points"]
    valid = [point for point in points if point.get("value") is not None]
    if not valid:
        return
    import plotly.graph_objects as go
    fig = go.Figure(go.Scatter(x=[point["date"] for point in valid],
        y=[display_value(point["value"], series.get("unit"), series.get("metric")) for point in valid],
        mode="markers", connectgaps=False, marker={"color": "#128779", "size": 7},
        customdata=[rir_label(point) if kind == "strength" else
            point.get("sleep_observation_text", "睡眠分类与完整性未单列，见冻结原记录") for point in valid],
        hovertemplate="%{x}<br>%{y}<br>RIR %{customdata}<extra></extra>" if kind == "strength" else
            "%{x}<br>%{y}<br>%{customdata}<extra></extra>" if series.get("metric") == "sleep_stage" else
            "%{x}<br>%{y}<extra></extra>"))
    line_points = report_line_points(series, calendar_periods=multi.get("periods", []))
    if line_points:
        fig.add_trace(go.Scatter(x=[point["date"] for point in line_points],
            y=[display_value(point["value"], series.get("unit"), series.get("metric"))
               if point["value"] is not None else None for point in line_points],
            mode="lines", connectgaps=False, line={"color": "#128779"},
            hoverinfo="skip", showlegend=False))
    fig.update_layout(height=240, margin={"l": 8, "r": 8, "t": 12, "b": 32},
        yaxis_title=display_unit(series.get("unit"), series.get("metric")) or ("实际次数" if kind == "strength" else None),
        xaxis_title=None, clickmode="event+select", dragmode="pan", showlegend=False)
    selection = st.plotly_chart(fig, theme=None, use_container_width=True, config={"displayModeBar": False},
        key="multi_period_plot:" + key + ":" + series.get("series_id", str(selected)),
        on_select="rerun", selection_mode="points")
    if kind == "strength":
        st.caption("每个点对应实际记录日期；同周多场分别保留。点选一个训练点，直接查看这场训练冻结保存的全部组。")
    elif series.get("point_projection") == "frozen-body-daily-values-1":
        st.caption("图中为冻结日代表值，完整日与部分日分别保留；事件使用原有日计数。点击可看当日全部原样本、事件与测量条件，片段数不代表独立测量数。")
    else:
        st.caption("每个点保留实际样本或来源发布点；点选后核对本报告冻结的原值、测量时间与匹配睡眠区间。")
    if kind == "strength" and repo is not None and report is not None:
        point = selected_training_point(series, selection)
        selected_key = "opened_report_point:" + str(repo.path.resolve()) + ":" + report["report_id"] + ":" + series.get("series_id", str(selected))
        if point is not None:
            st.session_state[selected_key] = valid.index(point)
        else:
            point = training_point_at_index(series, st.session_state.get(selected_key))
        if point is not None:
            from healthzip.workflows.report_objects import read_multi_period
            frozen = read_multi_period(repo, report, fields=("raw_training_records", "window"))
            rows = frozen_session_sets(frozen, point)
            _render_selected_training_sets({**point, "timezone": (multi.get("window", {}).get("timezone")
                or frozen.get("window", {}).get("timezone") or "Asia/Shanghai")}, rows, report["report_id"])
    elif kind == "body" and repo is not None and report is not None:
        index = selected_body_point_index(valid, selection)
        selected_key = "opened_report_body_point:" + str(repo.path.resolve()) + ":" + report["report_id"] + ":" + series["series_id"]
        if index is not None:
            st.session_state[selected_key] = index
        index = st.session_state.get(selected_key)
        if type(index) is int and 0 <= index < len(valid):
            from healthzip.workflows.report_objects import read_multi_period
            frozen = read_multi_period(repo, report, fields=("body",))
            detail = frozen_body_point_details(frozen, series, index)
            if detail is not None:
                point = detail["point"]
                from html import escape

                from healthzip.science.contracts import canonical_hash
                fact = point.get("fact_id") or canonical_hash([series["series_id"], point])
                refs = ",".join(detail["record_refs"])
                st.markdown('<span hidden data-hz-body-point-fact-id="' + escape(fact, quote=True)
                    + '" data-hz-body-point-record-refs="' + escape(refs, quote=True)
                    + '" data-hz-body-point-original-count="' + str(len(detail["original_points"])) + '"></span>', unsafe_allow_html=True)
                if detail["record_detail_scope"] == "observations":
                    description = "本报告冻结保存的当日全部身体原记录" if detail["daily"] else "本报告冻结保存的身体原记录"
                else:
                    description = "本报告冻结日代表值" if detail["daily"] else "本报告冻结点值"
                st.write(point["date"] + " · " + description)
                st.caption(body_point_coverage_label(detail))
                from healthzip.analytics.display_format import format_measurement
                observations = detail["observations"]
                if not observations:
                    st.markdown("**" + format_measurement(point.get("value"), series.get("unit"), kind=series.get("metric")) + "**")
                st.caption(body_point_records_label(detail))
                page = int(st.number_input("当日原记录页", min_value=1, max_value=(len(observations)+49)//50,
                    key=selected_key + ":page:" + str(index))) if len(observations) > 50 else 1
                for observation in observations[(page-1)*50:page*50]:
                    with st.container(border=True):
                        st.write(("记录睡眠事件 " if observation.get("episode_id") else "原记录 ")
                            + str(observation.get("source_record_id") or observation.get("id")
                                or observation.get("episode_id") or "引用见完整依据"))
                        st.markdown("**" + format_measurement(observation.get("value"), observation.get("unit"), kind=series.get("metric")) + "**")
                        st.caption("测量 " + str(observation.get("event_start") or observation.get("start") or "时间未记录")
                            + " 至 " + str(observation.get("event_end") or observation.get("end") or "时间未记录"))
                        protocol = observation.get("protocol") or []
                        st.write("来源：" + str(observation.get("source") or (protocol[0] if protocol else None) or "未记录")
                            + " / " + str(observation.get("device") or (protocol[1] if len(protocol) > 1 else None) or "设备未记录"))
                        match = observation.get("sleep_interval_match") or {}
                        if match:
                            st.write(match.get("label") or "睡眠区间条件见原字段")
                            st.caption(f"实际匹配 {len(observation.get('sleep_episode_ids') or [])} 个记录睡眠事件；区间、来源冲突和原引用见下方完整依据。")
                detail_title = ("本点原记录、实际睡眠区间与来源冲突" if observations else
                    "本点已保存的日摘要、计数与引用" if detail["daily"] else "本点已保存的点值、计数与引用")
                with st.expander(detail_title):
                    st.json(detail, expanded=True)


def frozen_body_point_details(multi, preview, index):
    """Resolve new daily previews by frozen series/date; legacy keeps raw indexes."""
    from healthzip.workflows.report_objects import DAILY_PROJECTION, PUBLICATION_PROJECTION
    visible = [point for point in preview.get("points", []) if point.get("value") is not None]
    if type(index) is not int or not 0 <= index < len(visible):
        return None
    original = next((item for item in multi.get("body", []) if item.get("series_id") == preview.get("series_id")), None)
    if original is None:
        return None
    selected = visible[index]
    projection = preview.get("point_projection")
    if projection == DAILY_PROJECTION:
        originals = [point for point in original.get("points", []) if point.get("date") == selected.get("date")]
    elif projection in {None, PUBLICATION_PROJECTION}:
        raw = [point for point in original.get("points", []) if point.get("value") is not None]
        originals = raw[index:index+1]
    else:
        return None
    if not originals:
        return None
    observations = [observation for point in originals for observation in (point.get("observations") or point.get("episodes") or [])]
    references = list(dict.fromkeys(str(ref) for point in originals for ref in point.get("record_refs", [])))
    from healthzip.science.body_catalog import METRIC_CATALOG
    kind = original.get("kind") or METRIC_CATALOG.get(original.get("metric"), {}).get("kind")
    return {"point": selected if projection == DAILY_PROJECTION else originals[0],
        "daily": projection == DAILY_PROJECTION or kind == "daily" and not observations,
        "kind": kind,
        "series_id": original["series_id"], "original_points": originals,
        "record_refs": references, "observations": observations,
        "record_detail_scope": "observations" if observations else "references_only" if references else "summary_only"}


def body_point_coverage_label(detail):
    if detail.get("kind") == "estimate":
        return "来源发布点；支持窗口保留于原记录，重复或重叠窗口不等同新增独立测量。"
    complete = detail["point"].get("complete_day")
    if complete is True:
        return "完整日，用于比较。"
    if complete is False:
        return "部分日，已有记录保留，不进入完整日比较。"
    return "完整日标记未单列，参与比较情况见本组冻结覆盖。"


def body_point_records_label(detail):
    count = len(detail["observations"])
    if not count:
        description = "冻结日代表值" if detail.get("daily") else "冻结点值"
        saved = detail["point"].get("n")
        recorded = f"已保存计数 n={saved}" if saved is not None else "原样本计数未保存"
        references = detail.get("record_refs") or []
        available = f"另保存 {len(references)} 条引用" if references else "记录引用未保存"
        return description + "；" + recorded + "；原样本未保存，" + available + "。不从当前数据库补造原样本。"
    prefix = f"保留 {len(detail['original_points'])} 个原值点"
    return prefix + f"、{count} 条原观测或记录事件；原始样本/片段数 {detail['point'].get('n', '见明细')}，不推断独立测量次数。"


def selected_body_point_index(points, event):
    from collections.abc import Mapping
    if not isinstance(event, Mapping) or not isinstance(event.get("selection"), Mapping):
        return None
    chosen = event["selection"].get("points") or []
    if len(chosen) != 1 or not isinstance(chosen[0], Mapping):
        return None
    index, curve = chosen[0].get("point_index"), chosen[0].get("curve_number", 0)
    if type(index) is int and type(curve) is int and curve == 0 and 0 <= index < len(points):
        return index
    return None



def selected_training_point(series, event):
    """Resolve only the server's plotted point; client IDs/values are ignored."""
    from collections.abc import Mapping
    if not isinstance(event, Mapping):
        return None
    selection = event.get("selection") or {}
    if not isinstance(selection, Mapping):
        return None
    points = selection.get("points") or []
    if len(points) != 1 or not isinstance(points[0], Mapping):
        return None
    selected = points[0]
    index = selected.get("point_index")
    curve = selected.get("curve_number", 0)
    if type(index) is not int or type(curve) is not int or curve != 0:
        return None
    return training_point_at_index(series, index)


def training_point_at_index(series, index):
    """Remember only an index; redraws resolve it against this frozen series."""
    if type(index) is not int:
        return None
    visible = [point for point in series.get("points", []) if point.get("value") is not None]
    if not 0 <= index < len(visible):
        return None
    point = visible[index]
    return point if point.get("session_id") is not None else None


def frozen_session_sets(multi, point):
    """A report point opens every original group in that frozen session."""
    session_id = str(point["session_id"])
    return [row for row in multi.get("raw_training_records", []) if str(row.get("session_id")) == session_id]


def _render_sleep_strength_observations(repo, report, multi, key):
    """A sentence opens its original sets, sleep revisions and evidence receipt."""
    choices = [(name, title) for name, title in (
        ("sleep_strength", "显示范围内的观察"), ("sleep_strength_current", "仅本期观察"))
        if ((multi.get(name) or {}).get("value") or {}).get("groups")]
    if not choices:
        return
    selected = st.selectbox("核对睡眠与次数观察的范围", range(len(choices)),
        format_func=lambda index: choices[index][1], key="sleep_strength_scope:" + key)
    metric_key, _ = choices[selected]
    preview = multi[metric_key]
    bounds = preview.get("window") or {}
    st.caption("观察窗 " + str(bounds.get("start", "")) + " 至 " + str(bounds.get("end", ""))
        + "；点选一句观察，核对这份报告冻结的原组与睡眠记录。")
    requested = "sleep_strength_opened:" + key + ":" + metric_key
    from healthzip.workflows.report_reading import sleep_confirmation_label, sleep_declaration_label

    zone = bounds.get("timezone") or "Asia/Shanghai"
    for audit in (preview.get("value") or {}).get("sleep_declaration_audit", []):
        st.caption(sleep_declaration_label(audit, zone))
    groups = (preview.get("value") or {}).get("groups", [])
    for group in _paged_report_rows(groups, "睡眠与次数观察页", requested + ":page"):
        fact_id = group["fact_id"]
        if st.button(group.get("summary") or group.get("title") or "核对观察",
                     key="sleep_strength_fact:" + key + ":" + metric_key + ":" + fact_id):
            st.session_state[requested] = fact_id
        if st.session_state.get(requested) != fact_id:
            continue
        from healthzip.workflows.report_objects import read_multi_period
        from healthzip.workflows.report_reading import rir_label, sleep_window_label

        frozen = read_multi_period(repo, report, fields=(metric_key, "raw_training_records"))
        detail = next((item for item in ((frozen.get(metric_key) or {}).get("value") or {}).get("groups", [])
            if item.get("fact_id") == fact_id), None)
        if detail is None:
            st.caption("这份历史载荷未保存这条观察的完整记录；保留原正文，不读取当前数据库补造。")
            continue
        sleep_count = (f"不同完整主睡眠夜 {detail.get('complete_main_sleep_count', 0)} 夜；"
            f"仅不完整主睡眠 {detail.get('partial_sleep_session_count', 0)} 场；"
            f"完整性未知 {detail.get('completeness_unknown_session_count', 0)} 场"
            if "complete_main_sleep_count" in detail else
            f"不同主睡眠夜 {detail.get('distinct_sleep_nights', 0)} 夜（历史完整性见冻结原记录）"
            if detail.get("sleep_definition") == "main" else
            f"不同未分类睡眠观测事件 {detail.get('distinct_sleep_events', 0)} 个；未确认主睡眠")
        st.caption(f"候选 {detail.get('candidate_session_count', 0)} 场；实际配对 {detail.get('paired_session_count', 0)} 场；{sleep_count}。")
        rows = detail.get("rows") or []
        if rows:
            table = []
            for row in rows:
                reference = row.get("reference") or {}
                table.append({"训练日期": row["date"], "场次": str(row["session_id"]),
                    "睡眠记录": row.get("sleep_observation_text") or f"记录到 {row['sleep_minutes']:g} 分钟；完整性见原记录",
                    "参考覆盖": reference.get("coverage_text") or "历史覆盖见原记录",
                    "个人前置参考分钟": reference.get("value"),
                    "与参考差分钟": reference.get("difference_from_median_minutes"),
                    "实际次数": row["reps"], "RIR": rir_label(row),
                    "用户确认": sleep_confirmation_label(row, zone),
                    "前24小时同来源睡眠总量": sleep_window_label(row),
                    "所选片段练前可见": "已可见" if row.get("known_before_training") is True
                        else "当时不可见，回顾补录" if row.get("known_before_training") is False else "未知"})
            st.dataframe(table, hide_index=True)
            chosen = st.selectbox("这条观察中的实际训练与睡眠", range(len(rows)),
                format_func=lambda index: rows[index]["date"] + " · 场次 " + str(rows[index]["session_id"]),
                key="sleep_strength_session:" + key + ":" + metric_key + ":" + fact_id)
            row = rows[chosen]
            point = {"date": row["date"], "session_id": row["session_id"],
                "timezone": bounds.get("timezone") or "Asia/Shanghai"}
            _render_selected_training_sets(point, frozen_session_sets(frozen, point), report["report_id"])
            st.write(f"对应睡眠：{row['sleep_minutes']:g} min；{row.get('sleep_start', '起时未知')} 至 {row.get('sleep_end', '结束未知')}。")
            if row.get("sleep_observation_text"):
                st.caption(row["sleep_observation_text"])
            if row.get("sleep_declaration"):
                st.caption(sleep_confirmation_label(row, zone))
            if row.get("sleep_24h_observed_minutes") is not None:
                st.caption("前24小时同来源睡眠总量 · " + sleep_window_label(row))
            protocol = row.get("sleep_protocol") or []
            if protocol:
                st.caption("睡眠来源：" + " / ".join(str(value or "未记录") for value in protocol))
            if (row.get("reference") or {}).get("coverage_text"):
                st.caption(row["reference"]["coverage_text"])
            st.caption("睡眠原记录：" + "、".join(str(identity) for identity in row.get("sleep_source_record_ids", [])))
            with st.expander("这条睡眠的修订、前置参考与训练条件"):
                st.json(row, expanded=False)
        for limitation in detail.get("limitations", []):
            st.caption(limitation)
        with st.expander("配对、排除、反例和科学依据核对"):
            st.json({name: detail.get(name) for name in ("fact_id", "groups", "median_difference",
                "exclusions", "counterexamples", "limitations")}, expanded=False)
            receipt = (report.get("sleep_strength_evidence") or {}).get(metric_key)
            if receipt:
                for note in receipt.get("direction_notes", []):
                    st.write(note)
                for statement in receipt.get("statements", []):
                    st.write(statement.get("statement", ""))
                for source in receipt.get("source_contexts", []):
                    st.write("来源说明：" + source.get("statement", ""))
                for reference in receipt.get("source_claim_refs", []):
                    for citation in reference.get("citations", []):
                        locator = citation.get("locator") or {}
                        place = citation.get("section") or ""
                        if isinstance(locator, dict):
                            place += (" · " + str(locator["native_id"]) if locator.get("native_id") else
                                      " · 第 " + str(locator["page"]) + " 页" if locator.get("page") else "")
                        st.caption("来源：" + str(citation.get("title") or citation.get("source_id") or "")
                            + " · " + place + " · " + str(citation.get("url") or ""))
                _render_frozen_evidence(repo, receipt)


def _render_frozen_evidence(repo, evidence):
    from healthzip.knowledge.frozen_reading import frozen_reading_projection
    from healthzip.workflows.report_objects import read_object

    projection = frozen_reading_projection(evidence,
        resolve_span=lambda reference: read_object(repo, reference))
    if not projection["raw_content_allowed"]:
        st.caption("当前来源许可限制原文展示；保留来源身份和合法定位，原冻结内容未改写。")
    st.json(projection["value"], expanded=False)


def _render_focus_records(repo, report, key):
    """Open the same frozen fact that selected the report's follow-up question."""
    focus = (report.get("multi_period") or {}).get("focus_fact") or {}
    if not focus.get("session_ids"):
        return
    from html import escape
    st.markdown('<span hidden data-hz-focus-fact-id="' + escape(focus.get("fact_id", ""), quote=True) + '"></span>', unsafe_allow_html=True)
    opened = "focus_records:" + key
    if st.button("核对这条发现的原场次", key="open_focus_records:" + key):
        st.session_state[opened] = True
    if st.session_state.get(opened):
        from healthzip.workflows.report_objects import read_multi_period
        frozen = read_multi_period(repo, report, fields=("context", "raw_training_records", "window"))
        sessions = (frozen.get("context") or {}).get("sessions") or {}
        ids = [str(sid) for sid in focus["session_ids"]]
        selected = st.selectbox("这条发现的实际场次", ids,
            format_func=lambda sid: sessions.get(sid, {}).get("date", "日期未记录") + " · 场次 " + sid,
            key="focus_session:" + key)
        point = {"session_id": selected, "date": sessions.get(selected, {}).get("date", "日期未记录"),
            "timezone": frozen.get("window", {}).get("timezone", "Asia/Shanghai")}
        _render_selected_training_sets(point, frozen_session_sets(frozen, point), report["report_id"])


def _render_selected_training_sets(point, rows, report_id):
    from html import escape

    from healthzip.analytics.display_format import local_timestamp
    from healthzip.workflows.report_reading import rir_label

    session_id = str(point["session_id"])
    references = ",".join(str(row.get("set_uuid") or row.get("id")) for row in rows)
    st.markdown('<span hidden data-hz-selected-session-id="' + escape(session_id, quote=True)
        + '" data-hz-selected-report-id="' + escape(report_id, quote=True)
        + '" data-hz-selected-set-ids="' + escape(references, quote=True) + '"></span>', unsafe_allow_html=True)
    st.write(point["date"] + f" · 本次核对的 {len(rows)} 组（报告生成时的记录）")
    if not rows:
        st.caption("这份旧报告未保存对应场次的原始组，保留原图点和原正文，不读取当前记录代替。")
        return
    states = {"completed": "已完成", "draft": "草稿", "in_progress": "进行中", "aborted": "中断", "skipped": "跳过"}
    def number(value):
        if value is None:
            return "未填"
        return f"{value:g}" if type(value) in (int, float) else str(value)
    for row in rows:
        reference = str(row.get("set_uuid") or row.get("id"))
        with st.container(border=True):
            st.markdown('<span hidden data-hz-selected-set-id="' + escape(reference, quote=True) + '"></span>', unsafe_allow_html=True)
            position = "第 " + number(row.get("set_number")) + " 组"
            if point.get("display_exercise") and point.get("set_position") and point["set_position"] != row.get("set_number"):
                position = f"第 {point['set_position']} 个工作组（本项{position}）"
            st.write(str(row.get("exercise_name") or row.get("exercise_id") or "实际动作") + " · " + position)
            condition = row.get("condition") or {}
            no_external = (row.get("load_basis", condition.get("load_basis")) == "bodyweight_no_external"
                and row.get("load_basis_confirmed", condition.get("load_basis_confirmed")) is True)
            load_text = "徒手／无外加负荷" if no_external else number(row.get("load_value")) + " " + str(row.get("load_unit") or "单位未填")
            if point.get("display_exercise"):
                from healthzip.workflows.report_reading import (
                    observation_load_label,
                    outcome_unit_label,
                )

                load_text = observation_load_label(point)
                observed = number(point["value"]) + " " + outcome_unit_label(point["unit"])
            else:
                observed = number(row.get("reps")) + " 次"
            st.markdown("**" + load_text + " × " + observed + " · RIR " + rir_label(row) + "**")
            at = local_timestamp(row.get("ended_at"), point.get("timezone") or "Asia/Shanghai") if row.get("ended_at") else "完成时间未记录"
            st.caption(str(states.get(row.get("completion_state"), row.get("completion_state") or "状态未记录"))
                + " · " + at + " · " + str(point.get("timezone") or "Asia/Shanghai"))
    with st.expander("这些组的冻结身份与来源"):
        st.caption("来自所选报告的不可变内容；后来修订不会替换这里的原始值。")
        st.json([{key: row.get(key) for key in ("set_uuid", "revision", "session_id", "session_exercise_id", "source_method", "started_at", "ended_at", "condition")} for row in rows], expanded=False)

def _render_report_source_status(report, *, repo=None):
    from healthzip.workflows.reports import current_report_source_status
    current = current_report_source_status(report, repo=repo)
    restricted = [i for i in current["items"] if i["status"] != "verified"]
    if current["status"] == "unavailable":
        st.caption(current["label"])
    elif restricted:
        st.warning(f"这份历史报告有 {len(restricted)} 个主张或依赖来源当前不可直接用于新建议；冻结正文未改写。")
        labels = {}
        for item in restricted:
            labels[item["label"]] = labels.get(item["label"], 0) + 1
        for label, count in labels.items():
            st.caption(label + (f"（{count} 项）" if count > 1 else ""))
    return {(i["claim_id"], i["version"]): i for i in current["items"]}


def _render_frozen_details(repo, report, key, *, current_sources=None):
    if current_sources is None:
        current_sources = _render_report_source_status(report, repo=repo)
    if report.get("multi_period_details_ref") or report.get("multi_period"):
        with st.expander("多期比较的原始记录与覆盖"):
            detail_key = "read_multi_period:" + key
            if st.button("读取多期比较明细", key=detail_key):
                st.session_state[detail_key + ":requested"] = True
            if st.session_state.get(detail_key + ":requested"):
                from healthzip.workflows.report_objects import read_multi_period
                multi = read_multi_period(repo, report)
                st.write("各日历期与相同已过长度的覆盖")
                st.dataframe(multi.get("periods", []), hide_index=True)
                choices = [(kind, item) for kind in ("strength", "body") for item in multi.get(kind, [])]
                if choices:
                    labels = _distinct_track_labels([multi_series_label(series) for _, series in choices])
                    selected = st.selectbox("动作或身体指标", range(len(choices)),
                        format_func=labels.__getitem__,
                        key="multi_period_detail_series:" + key)
                    series = choices[selected][1]
                    st.write(series.get("summary", ""))
                    st.dataframe(series.get("points", []), hide_index=True)
                    with st.expander("本轨迹的来源与计算身份"):
                        st.json(series, expanded=False)
                with st.expander("共同记录、未匹配与反例"):
                    context = multi.get("context", {})
                    st.caption("同日发生、实际发生在练前、练前已经可见是不同条件；未知保持未知。")
                    st.write(f"实际 {context.get('observed_sessions', 0)} 场；其中 {context.get('paired_sessions_with_sleep', 0)} 场有同日且练前已结束的记录睡眠事件。")
                    if context.get("source_coverage"):
                        st.dataframe(context["source_coverage"], hide_index=True)
                    sessions = context.get("sessions") or {}
                    if sessions:
                        selected = st.selectbox("核对某场训练前后的实际记录", list(sessions),
                            format_func=lambda sid: sessions[sid]["date"] + " · 场次 " + sid,
                            key="multi_context_session:" + key)
                        st.json(sessions[selected], expanded=True)
                    st.json({name: value for name, value in context.items() if name != "sessions"}, expanded=False)
    questions = report.get("questions", [])
    if questions:
        with st.expander("按问题查看冻结记录与依据"):
            selected = st.selectbox("冻结问题", range(len(questions)),
                format_func=lambda i: questions[i]["title"], key="frozen_question:" + key)
            preview = questions[selected]
            # Streamlit executes collapsed expanders too. A deliberate request
            # gates object loading instead of merely putting work in an expander.
            requested_key = "requested_question:" + key
            if st.button("读取这个问题的冻结明细", key="read_question:" + key):
                st.session_state[requested_key] = preview["id"]
            if st.session_state.get(requested_key) != preview["id"]:
                st.caption(preview.get("observation", "选择问题后读取其冻结记录。"))
            else:
                from healthzip.workflows.report_objects import read_object, read_question
                question = read_question(repo, preview)
                st.caption("以下保留生成时的记录与来源版本。当前建议需重新核对，不以历史解释替代。")
                rows = question.get("rows", [])
                if rows:
                    page = st.number_input("记录页", min_value=1, max_value=max(1, (len(rows)+49)//50),
                                           key="frozen_records:" + key)
                    labels = {"date": "日期", "first_date": "比较日期", "title": "项目", "source": "来源",
                              "value": "本期值", "first_value": "前期值", "unit": "单位", "difference": "差值",
                              "exercise": "动作", "reps": "次数", "load": "负荷", "position": "组位"}
                    st.dataframe([{labels[k]: v for k, v in row.items() if k in labels}
                                  for row in rows[(page-1)*50:page*50]], hide_index=True, use_container_width=True)
                training = question.get("ordinary_training", {})
                ordinary = training.get("series", [])
                if training.get("index_ref"):
                    if st.button("读取动作轨迹目录", key="read_training_index:" + key):
                        st.session_state["training_index:" + key] = training["index_ref"]
                    if st.session_state.get("training_index:" + key) == training["index_ref"]:
                        ordinary = read_object(repo, training["index_ref"])
                if ordinary:
                    index = st.selectbox("动作与条件轨迹", range(len(ordinary)),
                        format_func=lambda i: ordinary[i]["summary"], key="frozen_training:" + key)
                    group = read_object(repo, ordinary[index]["reference"]) if "reference" in ordinary[index] else ordinary[index]
                    st.dataframe(group["points"], hide_index=True, use_container_width=True)
                for item in question.get("evidence", {}).get("items", []):
                    status = current_sources.get((item["claim_id"], item["version"]))
                    if status and status["status"] != "verified":
                        st.warning(status["label"])
                    st.write(item["statement"])
                    st.caption("；".join(item.get("limitations", [])))
                    for source in item.get("citations", []):
                        st.markdown(f"[{source['title']}]({source['url']})")
                with st.expander("测量方法、适用条件、冲突及未命中的完整依据"):
                    st.caption("一般 HRV、睡眠和其他未直接解释当前事实的方法在此保留；撤销或冲突不获得新的使用权限。")
                    _render_frozen_evidence(repo, question.get("evidence", {}))
                st.caption("事实身份：" + question.get("fact_id", "旧版本未单列"))
    _audit_download(repo, report, key)


def _audit_download(repo, report, key):
    if st.button("准备完整审计包", key="prepare_audit:" + key):
        from healthzip.workflows.report_objects import audit_bundle
        st.session_state["audit:" + key] = json.dumps(audit_bundle(repo, report["report_id"]), ensure_ascii=False)
    if "audit:" + key in st.session_state:
        from healthzip.knowledge.frozen_reading import frozen_reading_projection
        from healthzip.ui.muscle_judgment import permitted_judgment_audit
        original = st.session_state["audit:" + key]
        bundle = json.loads(original)
        projection = frozen_reading_projection(bundle,
            resolve_span=lambda reference: bundle["content_objects"][reference["$frozen_object"]])
        if projection["raw_content_allowed"] and permitted_judgment_audit(bundle):
            st.download_button("下载完整审计包", original,
                               file_name="healthzip-frozen-audit.json", mime="application/json", key="download_audit:" + key)
        else:
            st.caption("完整审计包包含当前许可不允许再展示的原文，暂不能下载该原包；冻结对象与普通正文下载保留原值。")
