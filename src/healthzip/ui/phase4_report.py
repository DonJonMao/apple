"""Read daily and longitudinal views of the same frozen calendar report."""
from __future__ import annotations

from datetime import date
from html import escape
from urllib.parse import urlencode

import streamlit as st

from healthzip.analytics.display_format import (
    body_record_reading,
    format_measurement,
    local_timestamp,
)

_LAYERS = ("概览", "肌群与动作", "身体", "证据", "完整轨迹", "审计")
_LABELS = {"day": "训练日", "week": "周报", "month": "月报"}
REPORT_LOCATION_PARAMS = ("day", "series", "series_day", "session", "record", "finding")


def _marker(**fields):
    attributes = " ".join(f'data-hz-{key.replace("_", "-")}="{escape(str(value), quote=True)}"'
                          for key, value in fields.items() if value is not None)
    st.markdown(f"<span hidden {attributes}></span>", unsafe_allow_html=True)


def _state(key):
    return st.session_state.setdefault("report_navigation:" + key, {})


def _remember(state, field, widget, *, reset=None):
    state[field] = st.session_state[widget]
    if reset:
        state[reset] = 1


def _mark_workspace(report, panel):
    _marker(report_id=report["report_id"], reading_view="calendar-report", report_panel=panel)


def _switch(state, layer):
    state["panel"] = layer


def _zoom(state, target):
    state["panel"] = "完整轨迹"
    state["finding"] = target
    state["active_series"] = target["series_ids"][0]
    state["detail_page"] = 1
    if target.get("record_ref"):
        state["active_ref"] = target["record_ref"]
    else:
        state.pop("active_ref", None)


def _open_frozen_link(report, state):
    if st.query_params.get("report") != report["report_id"]:
        return
    incoming = tuple(st.query_params.get(name) for name in REPORT_LOCATION_PARAMS)
    if state.get("seen_link") == incoming:
        return
    state["seen_link"] = incoming
    day, series, observed, session, record, finding = incoming
    if finding:
        state.update(panel="概览", day_open=False)
    if series and len(series) <= 160:
        state.update(panel="完整轨迹", active_series=series, detail_page=1)
        state["finding"] = {"statement": "已保存的轨迹位置", "series_ids": [series], "date": observed,
                            "session_id": session, "record_ref": record}
    elif day:
        state.update(panel="概览", day_open=True, calendar_day=day)


def _report_link(report, **location):
    return "?" + urlencode({"workspace": "review", "report": report["report_id"], **location})


def _report_notices(repo, report):
    """All entry points use the signed input clocks, including after restart."""
    from healthzip.workflows.dependencies import input_version
    from healthzip.workflows.period_report import _knowledge_identity
    from healthzip.workflows.report_versions import REPORT_VERSION

    revision = report.get("input_revision")
    context_id = (report.get("declaration") or {}).get("context_id")
    if not revision or ("context" in revision and not context_id):
        yield "这份历史报告缺少完整的资料版本，无法核验后续更新。"
    elif input_version(repo, context_id, include_sleep_selection=True,
                       include_target_attribution=report["period"] != "day") != revision:
        yield "以下复盘保留生成时的范围和记录版本，当前数据已有更新。"
    signature, algorithm = _knowledge_identity(".local/knowledge")
    if not report.get("knowledge_signature") or report.get("knowledge_signature_algorithm") != algorithm:
        yield "无法核验这份历史报告的资料审核版本。"
    elif report["knowledge_signature"] != signature:
        yield "资料或用途审核已有更新。以下内容保留为历史复盘，新解释请重新生成并核对当前依据。"
    if report["period"] in ("week", "month") and report.get("version") != REPORT_VERSION:
        yield "旧版原文和入口按签发时保留。部分行动与原组的对应关系无法核实，请对照原始记录。"


def render_frozen_workspace(repo, report, key, *, toolbar=None):
    from healthzip.ui.review_page import (
        _render_frozen_details,
        _render_readable_report,
        _render_report_source_status,
    )

    for notice in _report_notices(repo, report):
        st.caption(notice)
    state = _state(key)
    _open_frozen_link(report, state)
    panel_key = "report_layer:" + key
    if st.session_state.get(panel_key) != state.get("panel", "概览"):
        st.session_state[panel_key] = state.get("panel", "概览")
    control = toolbar.popover("阅读") if toolbar else st
    panel = control.radio("报告阅读", _LAYERS, horizontal=True, key=panel_key,
                          on_change=_remember, args=(state, "panel", panel_key))
    if panel != "概览" or report.get("period") == "day":
        _mark_workspace(report, panel)
    if panel == "概览":
        if report.get("period") == "day":
            _calendar_days(repo, report, state, key, standalone=True)
        elif state.get("day_open"):
            _calendar_days(repo, report, state, key)
        else:
            from healthzip.workflows.calendar_facts import report_day_dates

            brief = ((report.get("multi_period") or {}).get("observation_summary") or {}).get("brief")
            if brief and st.query_params.get("report") == report["report_id"] and st.query_params.get("finding"):
                _mark_workspace(report, "核对")
                _finding_routes(repo, report, state, key)
                return

            def original_records():
                if report.get("calendar_facts") and report_day_dates(report):
                    st.button("打开报告内的训练日", key="open_report_day:" + key, on_click=state.update,
                              args=({"day_open": True},))
                elif report.get("multi_period") or report.get("multi_period_details_ref"):
                    st.button("读取旧报告的日期目录", key="open_historical_dates:" + key, on_click=state.update,
                              args=({"day_open": True, "legacy_days": True},))
                if not brief:
                    _finding_routes(repo, report, state, key)

            _render_readable_report(report, key, repo=repo, original_records=original_records)
    elif panel == "完整轨迹":
        _trajectory(repo, report, state, key)
    elif panel == "肌群与动作":
        _training_profile(repo, report)
        _calendar_days(repo, report, state, key, standalone=report.get("period") == "day")
    elif panel == "身体":
        _calendar_days(repo, report, state, key, body_only=True, standalone=report.get("period") == "day")
    elif panel == "证据":
        _render_frozen_details(repo, report, key, current_sources=_render_report_source_status(report, repo=repo))
    else:
        _audit(repo, report, key)


def _finding_routes(repo, report, state, key):
    from healthzip.ui.review_page import _paged_report_rows
    from healthzip.workflows.report_catalog import report_finding_links

    if ((report.get("multi_period") or {}).get("observation_summary") or {}).get("brief"):
        from healthzip.ui.report_observations import render_evidence

        render_evidence(repo, report, key, st.query_params.get("finding", ""))
        return
    if "finding_links" not in report:
        if not (report.get("multi_period") or report.get("multi_period_details_ref")):
            return
        st.button("读取旧报告的发现索引", key="read_historical_findings:" + key,
                  on_click=state.update, args=({"historical_findings": True},))
        if not state.get("historical_findings"):
            return
    findings = report_finding_links(repo, report)
    if not findings:
        return
    st.subheader("从发现核对原记录")
    indexed = list(enumerate(findings)) if state.get("all_findings") else list(enumerate(findings[:3]))
    for index, finding in _paged_report_rows(indexed, "发现轨迹页", "report_finding_page:" + key):
        if finding.get("series_ids"):
            with st.container(border=True):
                st.write(finding["statement"])
                st.button("查看本条发现的轨迹", key=f"finding:{key}:{index}",
                          on_click=_zoom, args=(state, finding))
    if len(findings) > 3 and not state.get("all_findings"):
        st.button("查看其余发现", key="more_findings:" + key,
                  on_click=state.update, args=({"all_findings": True},))


def _calendar_days(repo, report, state, key, *, body_only=False, standalone=False):
    from healthzip.workflows.calendar_facts import day_attention, read_report_day, report_day_dates
    from healthzip.workflows.report_reading import day_activity_label, number, pending_workout_label

    dates = list(report_day_dates(report, repo=repo)) if state.get("legacy_days") else list(report_day_dates(report))
    requested = report.get("report_date") if standalone else st.query_params.get("day")
    if not dates and not requested:
        st.info("该报告版本没有保存可打开的逐日事实。可以继续读取冻结原文和原有详情。")
        return
    if not standalone:
        if state.get("day_open"):
            st.button("返回本报告概览", key="close_period_day:" + key,
                      on_click=state.update, args=({"day_open": False},))
        if not dates:
            st.caption("该日期没有可核对的冻结日记录。")
            return
        chosen = state.get("calendar_day") or requested or dates[-1]
        day_widget = "report_calendar_day:" + key
        day = st.selectbox("报告内日期", dates, index=dates.index(chosen) if chosen in dates else len(dates) - 1,
                           key=day_widget, on_change=_remember,
                           args=(state, "calendar_day", day_widget))
    else:
        day = requested or dates[-1]
    try:
        detail = read_report_day(repo, report, day)
    except ValueError:
        st.info("这份报告没有保存该日明细。")
        return
    st.subheader(f"{day} · {'身体记录' if body_only else '训练日'}")
    if not standalone:
        st.link_button("打开这份报告的日期链接", _report_link(report, day=day))
    window = detail.get("window") or {}
    zone = window.get("timezone") or "Asia/Shanghai"
    _marker(report_day=day, report_day_version=detail.get("schema_version"))
    if cutoff := report.get("cutoff_time"):
        st.caption(f"冻结记录截止 {local_timestamp(cutoff, zone)} · {zone}")
    _body_rows(detail, key, zone)
    if body_only:
        return
    training = detail.get("training") or {}
    sessions = detail.get("sessions", [])
    activities = detail.get("activities", [])
    activity_coverage_saved = detail.get("activity_counts") is not None
    count = training.get("actual_session_count", 0)
    sets = training.get("work_set_count", 0)
    st.write(f"实际力量训练 {count} 场 · 工作组 {sets} 组")
    if detail.get("status") == "legacy_partial":
        for limitation in detail.get("limitations", []):
            st.caption(limitation)
        for row in detail.get("raw_training_records", []):
            st.write(row.get("exercise_name") or "历史动作")
            _work_record(row, zone)
        if not detail.get("raw_training_records"):
            for point in detail.get("saved_strength_points", []):
                if point.get("value") is not None:
                    st.write(f"冻结轨迹点 {number(point['value'])} 次 · 此版未保存原组明细")
    elif not sessions and not activities and activity_coverage_saved:
        st.info("该日没有可见的训练记录。")
    if not activity_coverage_saved:
        st.caption("该版未保存疑似重复运动的明细。")
    for session in sessions:
        _day_session(repo, report, day, session, zone, key)
    confirmed = [row for row in activities if not row.get("count_exclusion_reason")]
    pending = [row for row in activities if row.get("count_exclusion_reason")]
    if confirmed:
        st.write(f"运动记录 {len(confirmed)} 次")
        for activity in confirmed:
            st.write(day_activity_label(activity))
    if pending:
        st.warning(pending_workout_label(pending))
        for row in pending:
            source = row.get("source_name") or "来源未记录"
            with st.expander(f"核对运动原记录 · {source}"):
                _marker(report_record_ref=row["record_id"], report_record_revision=row.get("source_revision_id"))
                _activity_record(row, zone, {}, {})
    _exposure(detail.get("exposure") or {}, sessions=sessions, zone=zone, key=key + ":" + day)
    if detail.get("recent_exposure"):
        with st.expander("近期已记录的肌群暴露"):
            _exposure(detail["recent_exposure"])
    attention = detail.get("attention", []) if detail.get("status") == "legacy_partial" else []
    if detail.get("status") != "legacy_partial" and (activity_coverage_saved or sessions or activities):
        attention = day_attention(training, sessions, activities)
    if attention:
        st.subheader("可关注事项")
        for item in attention:
            if isinstance(item, str):
                st.write(item)


def _body_rows(detail, key, zone):
    from healthzip.analytics.body_metrics import METRIC_CATALOG

    body = detail.get("body") or {}
    records = body.get("records", [])
    st.markdown("#### 身体记录")
    if not records and not body.get("subjective_records") and not body.get("saved_daily_points"):
        st.caption("该日暂无可见身体记录。")
        return
    page = int(st.number_input("身体记录页", min_value=1, max_value=(len(records) + 49) // 50,
                               key="calendar_body_page:" + key + ":" + detail["date"])) if len(records) > 50 else 1
    for row in records[(page - 1) * 50:page * 50]:
        kind = row.get("canonical_type") or row.get("metric_type")
        config = METRIC_CATALOG.get(kind) or {}
        label = config.get("label") or config.get("title") or "来源观测"
        _body_record(row, zone, label)
    for row in body.get("subjective_records", []):
        for field, label in (("fatigue", "疲劳自评"), ("soreness", "酸痛自评"), ("pain", "疼痛自评")):
            if row.get(field) is not None:
                value = {"reported": "有记录", "denied": "已明确否认", "unknown": "未知"}.get(row[field], row[field])
                _body_record({**row, "value": value}, zone, label)
    if not records:
        for point in body.get("saved_daily_points", []):
            _body_record(point, zone, "已保存的日代表值")


def _body_record(row, zone, label):
    at = row.get("event_end") or row.get("end_utc") or row.get("observed_at") or row.get("end")
    reading, raw_category = body_record_reading(row)
    parts = [label, reading]
    if at:
        parts.append(local_timestamp(at, zone))
    st.write(" · ".join(parts))
    if raw_category is not None:
        st.caption(f"原始类别 {raw_category}")
    protocol = row.get("protocol") or []
    source = row.get("source_name") or row.get("source") or (protocol[0] if isinstance(protocol, (list, tuple)) and protocol else None)
    equipment = row.get("device") or row.get("device_id") or (protocol[1] if isinstance(protocol, (list, tuple)) and len(protocol) > 1 else None)
    if source or equipment:
        st.caption(" · ".join(str(value) for value in (source, equipment) if value))
    method = row.get("protocol_id") or (protocol[2] if isinstance(protocol, (list, tuple)) and len(protocol) > 2 else None)
    if method:
        st.caption(f"记录协议 {method}")
    if row.get("available_at"):
        st.caption(f"可见于 {local_timestamp(row['available_at'], zone)}")


def _activity_record(row, zone, series, point):
    from healthzip.analytics.workouts import activity_name
    from healthzip.workflows.report_reading import number

    def measurement(field, unit):
        value = row.get(field, point.get("value") if field == series.get("endpoint") else None)
        if value is None:
            return None
        if field == "pace":
            minutes, seconds = divmod(round(value), 60)
            return f"{minutes}:{seconds:02d}/{unit.removeprefix('s/')}（{number(value)} {unit}）" if unit else number(value)
        return format_measurement(value, unit)

    st.write(activity_name(row.get("activity_type")))
    for field, label in (("start_utc", "开始时间"), ("end_utc", "结束时间")):
        if row.get(field):
            st.caption(f"{label} {local_timestamp(row[field], zone)}")
    endpoints = {"distance_m": ("距离", "m"), "duration_seconds": ("时长", "s"),
                 "pace": ("配速", row.get("pace_unit") or series.get("unit")), "speed_m_s": ("速度", "m/s")}
    endpoint = series.get("endpoint")
    values = [f"{label} {value}" for field, (label, unit) in endpoints.items()
              if (not endpoint or field == endpoint) and (value := measurement(field, unit)) is not None]
    st.write(" · ".join(values) if values else "未保存可用的距离、时长、配速或速度。")
    source = [str(row[field]) for field in ("source_name", "device", "source_version") if row.get(field)]
    if source:
        st.caption("来源 " + " · ".join(source))
    if identity := row.get("source_record_id") or row.get("record_id"):
        st.caption(f"原始运动记录 {identity}")
    if row.get("source_revision_id") is not None:
        st.caption(f"原始运动修订 {row['source_revision_id']}")
    if row.get("count_exclusion_reason"):
        st.caption("疑似重复 · 次数待核对")
    if row.get("raw_distance_value") is not None:
        st.caption(f"原始距离 {number(row['raw_distance_value'])} {row.get('raw_distance_unit') or '单位未记录'}")
    missing = {"workout_distance_missing_or_unit_unverified": "距离未记录或单位未确认。",
               "workout_duration_missing_or_invalid": "时长未记录或不可用。"}
    for reason in row.get("reason_codes", []):
        if reason in missing:
            st.caption(missing[reason])


def _goal_labels(value):
    from healthzip.training.ontology import muscle_target_registry, outcome_domain_registry

    targets = {row["target_id"]: row["label_zh"] for row in muscle_target_registry()["entities"]}
    domains = {row["domain_id"]: row["label_zh"] for row in outcome_domain_registry()["domains"]}
    declared = [targets[target] for target in value.get("muscle_target_ids", []) if target in targets]
    domain = (value.get("outcome_selection") or {}).get("domain_id") or value.get("outcome_domain_id")
    return " · ".join([*declared, domains.get(domain, "训练目标未单列")])


def _day_session(repo, report, day, session, zone, key):
    from healthzip.workflows.report_reading import session_timing_lines

    binding = session.get("binding") or {}
    review = session.get("review") or {}
    status = binding.get("status")
    session_id = session.get("session_id")
    name = session.get("name") or "力量训练"
    with st.container(border=True):
        _marker(day_session=session_id, binding_status=status, bound_review_id=binding.get("review_id"))
        st.markdown(f"#### {name}")
        for timing in session_timing_lines(session, zone):
            st.caption(timing)
        if status == "locked" and binding.get("review_id"):
            st.write("开练时有有效训练前回顾")
            if review.get("generated_at"):
                st.caption(f"回顾签发 {local_timestamp(review['generated_at'], zone)}")
            _bound_review(repo, report, day, session_id, key)
            with st.expander("训练前原计划与线索"):
                for action in review.get("actions", []):
                    st.write(action.get("name") or "计划动作")
                    st.caption(_goal_labels(action.get("goals") or {}))
                    plan = [entry.get("target") or {} for entry in action.get("plan", [])]
                    if any(plan):
                        st.write("原计划 " + " / ".join(_plan_values(row) for row in plan))
                    for clue in action.get("sleep_clues", []):
                        for stream in clue.get("series", []):
                            if not stream.get("training_protocol") or stream["training_protocol"] != (action.get("condition") or {}).get("reference_protocol"):
                                continue
                            for observation in stream.get("observations", []):
                                st.write(f"{observation['date']} · 主睡眠 {observation['sleep_minutes']:g} 分钟 · 实际 {observation['reps']:g} 次")
                                with st.expander("配对原组和睡眠来源"):
                                    st.json({key: observation.get(key) for key in (
                                        "record_refs", "sleep_episode_id", "sleep_source_revisions", "sleep_protocol")}, expanded=False)
        elif status == "open":
            st.write("报告截止时尚未记录训练前回顾的关闭边界。")
        elif status in {"locked_without_review", "unverified"}:
            st.write("当时无可核验的有效训练前回顾。")
        else:
            st.caption("此版本没有保存训练前绑定。")
        actions = session.get("actions", [])
        groups = [row for action in actions for row in action.get("groups", [])] + session.get("unassigned_groups", [])
        if not groups:
            st.caption("这场没有可见的实际组。")
        elif all(row.get("set_type") == "warmup" for row in groups):
            st.caption("这场只记录了热身。")
        for action in actions:
            st.write(action.get("name") or action.get("exercise_name") or "训练动作")
            st.caption(_goal_labels(action.get("goal") or action.get("goals") or {}))
            for row in action.get("groups", []):
                _work_record(row, zone)
            _day_action_history(action, zone)
        present_actions = {action.get("instance_id") for action in actions}
        for action in review.get("actions", []):
            if action.get("instance_id") not in present_actions and (action.get("history") or {}).get("records"):
                st.write(action.get("name") or "训练前动作")
                _day_action_history(action, zone)
        if session.get("unassigned_groups"):
            st.caption("动作归属未完整保存的实际组")
            for row in session["unassigned_groups"]:
                _work_record(row, zone)
        if binding:
            with st.expander("本场绑定依据"):
                st.json(binding, expanded=False)


def _day_action_history(action, zone):
    from healthzip.workflows.report_reading import history_comparability_label

    history = action.get("history") or {}
    if history.get("records"):
        with st.expander("核对历史组"):
            latest = history.get("session") or {}
            if at := latest.get("occurred_at") or latest.get("ended_at") or latest.get("started_at"):
                st.caption(f"历史参考 {local_timestamp(at, zone)}")
            for row in history["records"]:
                with st.container():
                    st.caption(history_comparability_label(history, row))
                    _work_record(row, zone)
    elif history.get("status") == "no_history":
        st.caption("首次记录，当时暂无个人历史参考。")
    elif history.get("status") == "history_visibility_unknown":
        st.caption("当时的历史覆盖或记录时间待核对。")


def _bound_review(repo, report, day, session_id, key):
    from healthzip.workflows.report_catalog import read_report_session_review
    from healthzip.workflows.report_reading import number

    report_id = report["report_id"]
    opened = f"bound_review:{key}:{report_id}:{day}:{session_id}"
    visible = st.session_state.get(opened, False)
    st.button("收起当时的回顾" if visible else "查看当时的回顾", key=opened + ":button",
              on_click=st.session_state.__setitem__, args=(opened, not visible))
    if not visible:
        return

    reading = read_report_session_review(repo, report_id, day, session_id)
    messages = {"restricted": "当前权限限制了原回顾的候选与依据。",
                "no_numerical_options": "当时的回顾未产生数值候选。",
                "unbound": "当时无有效训练前回顾。",
                "unavailable": "当前无法读取已绑定的回顾。"}
    strategies = {"double_progression": "双进阶", "heavier_lower_reps": "较高负荷、较低次数",
                  "repetition_progression": "原负荷增加次数"}
    with st.container(border=True):
        st.markdown("**当时签发的可选项**")
        if reading["status"] != "permitted":
            st.caption(messages[reading["status"]])
            return
        for action in reading["actions"]:
            st.write(action["name"] or "训练动作")
            for option in action["options"]:
                strategy = strategies.get(option["strategy"], "可选安排")
                st.write(f"第 {option['set_number']} 组 · 选项 {option['option_number']} · {strategy}")
                unit = option["load_unit"] or "单位未知"
                rir = option["rir"] if option["rir"] is not None else "未指定"
                st.write(f"{number(option['load'])} {unit} × {number(option['reps'])} 次 · RIR {rir}")
                for reason in option["reasons"]:
                    st.caption(reason)


def _plan_values(row):
    from healthzip.workflows.report_reading import number

    reps = row.get("reps_min")
    upper = row.get("reps_max")
    if reps is not None:
        target = f"{number(reps)}–{number(upper)} 次" if upper is not None and upper != reps else f"{number(reps)} 次"
    elif row.get("duration_s") is not None:
        target = f"{number(row['duration_s'])} 秒"
    elif row.get("distance_m") is not None:
        target = f"{number(row['distance_m'])} 米"
    else:
        target = "次数或时长未填写"
    if row.get("load_value") is not None:
        if row.get("load_unit") == "level":
            target = f"第 {number(row['load_value'])} 档 × {target}"
        else:
            target = f"{number(row['load_value'])} {row.get('load_unit') or '单位未填'} × {target}"
    return target


def _work_record(row, zone):
    from healthzip.workflows.report_reading import rir_label

    condition = row.get("condition") or {}
    _marker(report_set_id=row.get("set_uuid") or row.get("record_id"), report_session_id=row.get("session_id"))
    label = "热身" if row.get("set_type") == "warmup" else "第 " + str(row.get("set_number") or "未知") + " 组"
    actual = _plan_values({**row, "reps_min": row.get("reps"), "reps_max": row.get("reps")})
    st.write(f"{label} · 实际 {actual} · RIR {rir_label(row)}")
    if row.get("ended_at"):
        st.caption(local_timestamp(row["ended_at"], zone))
    bases = {"external_total_kg": "合计外重", "plates_per_side_kg": "单边配重", "per_dumbbell_kg": "每只哑铃",
             "bodyweight_no_external": "徒手", "machine_setting": "器械刻度", "assistance_setting": "器械助力"}
    tempos = {"slow": "慢节奏", "regular": "普通节奏"}
    tempo = (condition.get("reference_protocol") or {}).get("tempo")
    attrs = [bases.get(condition.get("load_basis") or row.get("load_basis")),
             condition.get("equipment_label") or row.get("equipment_label"), tempos.get(tempo, tempo),
             condition.get("rom_protocol")]
    if any(attrs):
        st.caption(" · ".join(str(value) for value in attrs if value))
    if row.get("planned"):
        st.caption("原计划 " + _plan_values(row["planned"]))


EXPOSURE_ROLE_LABELS = {
    "direct": "直接", "indirect": "间接", "context_only": "仅作背景", "not_applicable": "明确不适用",
    "unknown": "已标记未知", "condition_pending": "条件待核对", "other_target": "已有其他目标的映射",
    "unmapped": "尚未映射", "unresolved": "无法核实",
}


def _exposure(value, *, sessions=(), zone="Asia/Shanghai", key=None):
    from healthzip.analytics.muscle_exposure import parent_participation

    if not value or value.get("status") == "not_saved":
        return
    st.markdown("#### 肌群暴露")
    profiles = value.get("profiles", [])
    if value.get("status") == "unavailable" or not any(p.get("direct_count") is not None for p in profiles):
        st.caption("没有足够的已审核映射来计算肌群组数。")
    coverage = value.get("coverage") or {}
    denominator = coverage.get("eligible_completed_work_parent_sets")
    if denominator is not None:
        st.caption(f"全局分母 {denominator} 个合格工作父组 · 尚未映射 {coverage.get('unmapped_parent_sets', 0)} 组")
    targets = value.get("labels") or {}
    for profile in profiles:
        direct, indirect = profile.get("direct_count"), profile.get("indirect_count")
        name = profile.get("label") or profile.get("target_label") or targets.get(profile.get("target_id")) or "已审核目标"
        role_counts = profile.get("role_counts") or {}
        fields = [f"{name} · 直接 {direct if direct is not None else '未知'} 组",
                  f"间接 {indirect if indirect is not None else '未知'} 组"]
        if role_counts:
            for role in ("context_only", "not_applicable", "unknown", "condition_pending", "other_target", "unresolved"):
                if role_counts.get(role) or role in {"context_only", "unknown"} and profile["target_reviewed_parent_sets"]:
                    fields.append(f"{EXPOSURE_ROLE_LABELS[role]} {role_counts[role]} 组")
        st.write(" · ".join(fields))
        if direct is not None and "direct_training_day_ids" in profile:
            st.caption(f"直接 {len(profile['direct_session_ids'])} 场／{len(profile['direct_training_day_ids'])} 个训练日 · "
                       f"间接 {len(profile['indirect_session_ids'])} 场／{len(profile['indirect_training_day_ids'])} 个训练日 · "
                       f"本目标已量化 {profile['covered_parent_sets']} / {denominator} 个合格工作父组")
    parents = value.get("parent_sets") or ()
    if not (parents and profiles and sessions and key):
        return
    read_key = "exposure_groups:" + key
    st.button("按肌群核对原始工作组", key="read:" + read_key,
              on_click=st.session_state.update, args=({read_key: True},))
    if not st.session_state.get(read_key):
        return
    profile_names = {item["target_id"]: item.get("label") or targets.get(item["target_id"], "已审核目标")
                     for item in profiles}
    target = st.selectbox("核对目标", list(profile_names), format_func=profile_names.__getitem__, key=read_key + ":target")
    eligible = [row for row in parents if "eligible_completed_work_parent_sets" in row.get("coverage_labels", ())]
    roles = {role: [] for role in EXPOSURE_ROLE_LABELS}
    for parent in eligible:
        roles[parent_participation(parent, target)].append(parent)
    selected = st.selectbox("原始组角色", [role for role, rows in roles.items() if rows],
                            format_func=EXPOSURE_ROLE_LABELS.__getitem__, key=read_key + ":role")
    if not selected:
        return
    rows = roles[selected]
    page_size = 20
    page = int(st.number_input("原始组页", min_value=1, max_value=(len(rows) + page_size - 1) // page_size,
                               key=read_key + ":" + target + ":" + selected)) if len(rows) > page_size else 1
    by_record = {"strength_set:" + row["set_uuid"]: (action.get("name"), action.get("position"), row)
                 for session in sessions
                 for action in [*session.get("actions", ()), {"groups": session.get("unassigned_groups", ())}]
                 for row in action.get("groups", ())}
    for group in rows[(page - 1) * page_size:page * page_size]:
        version = next((item["mapping_version"] for item in group.get("mapping_version_bindings", ())
                        if item["target_id"] == target), None)
        first = True
        for ref in group.get("source_record_ids", ()):
            if ref not in by_record:
                continue
            name, position, row = by_record[ref]
            if first:
                context = [name or "动作未分配", f"动作位置 {position + 1}" if position is not None else None,
                           EXPOSURE_ROLE_LABELS[selected], f"已审核版本 {version}" if version is not None else None]
                st.write(" · ".join(part for part in context if part))
                first = False
            _work_record(row, zone)
            quality = {"acceptable": "合格", "restricted": "受限", "technique_limited": "技术受限",
                       "normal": "已记录为正常"}.get(row.get("quality_status"), "未记录")
            pain = "有疼痛记录" if row.get("pain_flag") else "明确无疼痛" if row.get("pain_flag") == 0 else "疼痛未记录"
            st.caption(f"质量 {quality} · {pain}")
        if first:
            st.caption("该父组的分段原记录可在对应的冻结训练日期核对。")


def _training_profile(repo, report):
    from healthzip.ui.muscle_judgment import render_report_judgments

    calendar = report.get("calendar_facts") or {}
    periods = calendar.get("periods") or []
    if not periods:
        return
    render_report_judgments(repo, report, report["report_id"] + ":muscles")
    st.subheader("训练表现与肌群趋势")
    current = periods[-1]
    counts = current.get("training") or {}
    if counts:
        st.write(f"本期 {counts['actual_session_count']} 场 · {counts['work_set_count']} 工作组 · {counts['action_count']} 个动作实例")
    _exposure(current.get("exposure") or {})
    if len(periods) > 1:
        with st.expander("各期实际训练与已审核肌群计数"):
            for row in reversed(periods):
                window = row.get("window") or {}
                st.caption(f"{window.get('start', '')[:10]} 至 {window.get('end', '')[:10]}（末日不含）")
                counts = row.get("training") or {}
                if counts:
                    st.write(f"{counts['actual_session_count']} 场 · {counts['work_set_count']} 工作组")
                _exposure(row.get("exposure") or {})
    from healthzip.workflows.report_objects import read_multi_period

    inspect_key = "calendar_longitudinal_profile:" + report["report_id"]
    st.button("读取动作表现、反例与测量限制", key="read_" + inspect_key,
              on_click=lambda: st.session_state.update({inspect_key: True}))
    if st.session_state.get(inspect_key):
        frozen = read_multi_period(repo, report, fields=("training_longitudinal_profile", "findings"))
        profile = frozen.get("training_longitudinal_profile") or {}
        from healthzip.workflows.report_catalog import (
            PERFORMANCE,
            TARGET_PERFORMANCE,
            performance_series_reading,
        )

        states = {**PERFORMANCE,
                  "mixed_or_divergent": "不同观察分化", "observed_improvement": "已记录改善",
                  "observed_decline": "已记录下降"}
        for action in profile.get("action_performance_profiles", []):
            if action.get("exercise"):
                st.write(f"{action['exercise']} · {states.get(action.get('state'), '查看各条件下的原记录')}")
                st.caption(f"{action.get('training_session_count', 0)} 场 · "
                           f"{action.get('observation_session_count', 0)} 场有适用参考 · "
                           f"{action.get('observed_work_set_count', 0)} 个工作组")
                for series in action.get("outcome_series", []):
                    if labels := performance_series_reading(series):
                        st.caption(" · ".join(labels))
                        _performance_limits(series)
        patterns = TARGET_PERFORMANCE
        if profile.get("algorithm_version") == "training-longitudinal-profile-1.0.0":
            patterns = {**patterns, "declining_signal": "多动作有下降信号"}
        for target in profile.get("user_intent_target_profiles", []):
            label = _goal_labels({"muscle_target_ids": [target.get("target_id")],
                                  "outcome_domain_id": target.get("outcome_domain")})
            coverage = target.get("coverage") or {}
            st.write(f"{label} · {patterns.get(target.get('cross_exercise_pattern'), '查看已记录变化')}")
            st.caption(f"可比动作 {coverage.get('comparable_exercise_trajectories', 0)} / "
                       f"{coverage.get('exercise_trajectories', 0)}。按用户选定目标归纳，局部形态测量未保存。")
            if planned := target.get("planned_without_observations"):
                st.caption(f"模板中另有 {len(planned)} 个动作未保存实际观察。")
        from healthzip.ui.review_page import _paged_report_rows

        for line in _paged_report_rows(frozen.get("findings", []), "表现发现页", inspect_key + ":page"):
            if isinstance(line, str):
                st.write(line)
        st.caption("按原动作条件和组位比较实际表现。局部测量缺失时保留缺失。")
        with st.expander("冻结的适用性、测量限制与排除范围"):
            st.json(profile, expanded=False)


def _performance_limits(series):
    unit = {"repetitions": "次", "s": "秒", "m": "米"}.get(series["outcome_unit"], series["outcome_unit"])
    points = series["points"]
    if len(points) > 1:
        st.caption(f"首末原值 {points[0]['value']:g} → {points[-1]['value']:g} {unit}")
    difference = series["measurement_error_comparison"]
    if "lower" in difference:
        st.caption(f"两次测量重复性界限 {difference['lower']:.3g} 至 {difference['upper']:.3g} {unit}")
    if model := series.get("model_conditional_trend"):
        interval = model["interval"]
        bounds = model["practical_equivalence"]
        st.caption(f"模型变化区间 {interval['lower']:.3g} 至 {interval['upper']:.3g} {unit}，"
                   f"预设实际意义界限 {-bounds['lower_magnitude']:g} 至 {bounds['upper_magnitude']:g} {unit}")


def _pager(state, field, value, pages, key, label):
    st.caption(f"{label} {value} / {pages}")
    previous, following = st.columns(2)
    previous.button(f"上一{label}", key=key + ":prev", disabled=value <= 1,
                    on_click=state.update, args=({field: value - 1},))
    following.button(f"下一{label}", key=key + ":next", disabled=value >= pages,
                     on_click=state.update, args=({field: value + 1},))


def _trajectory(repo, report, state, key):
    from healthzip.workflows.report_catalog import trajectory_page

    st.button("返回原报告", key="return_trajectory:" + key, on_click=_switch, args=(state, "概览"))
    label = _LABELS.get(report.get("period"), "报告")
    st.subheader(f"{label}完整轨迹")
    finding = state.get("finding")
    if finding:
        st.write(finding["statement"])
        if len(finding.get("series_ids", ())) > 1:
            names = finding.get("series_labels") or {}
            selected = st.selectbox("这条发现关联的原组位轨迹", finding["series_ids"],
                index=finding["series_ids"].index(state["active_series"]),
                format_func=lambda sid: names.get(sid) or f"相关轨迹 {finding['series_ids'].index(sid) + 1}",
                key="related_series:" + key + ":" + finding["series_ids"][0])
            if selected != state["active_series"]:
                state.update(active_series=selected, detail_page=1)
                chosen = (finding.get("series_locations") or {}).get(selected) or {}
                state["active_ref"] = chosen.get("record_ref")
    if series_id := state.get("active_series"):
        st.button("返回轨迹列表", key="return_trajectory_list:" + key, on_click=_close_track, args=(state,))
        _trajectory_records(repo, report, state, key, series_id)
    filters = state.setdefault("filters", {})
    filter_prefix = "trajectory-filter:" + key
    initial = trajectory_page(repo, report["report_id"], page_size=1)
    facets = initial.get("facets") or {}
    with st.expander("筛选轨迹", expanded=True):
        for field, title, factory in (("query", "搜索动作或身体指标", st.text_input),
                ("date_from", "轨迹起始日期", st.date_input), ("date_to", "轨迹结束日期", st.date_input)):
            widget = f"{filter_prefix}:{field}"
            factory(title, value=filters.get(field, "" if field == "query" else None), key=widget,
                    on_change=_remember, args=(filters, field, widget), kwargs={"reset": "page"})
        for field, facet, title in (("kind", "kinds", "轨迹类型"), ("muscle_target", "muscle_targets", "已审核目标肌群"),
                ("exercise_id", "exercises", "动作"), ("outcome_domain", "outcome_domains", "训练结局"),
                ("performance_status", "performance_statuses", "表现状态"), ("evidence_status", "evidence_statuses", "证据状态")):
            options = facets.get(facet) or {}
            values = [None, *options]
            widget = f"{filter_prefix}:{field}"
            choice = filters.get(field)
            st.selectbox(title, values, index=values.index(choice) if choice in values else 0,
                         format_func=lambda value, tags=options: tags.get(value, "全部"), key=widget,
                         on_change=_remember, args=(filters, field, widget), kwargs={"reset": "page"})
        st.button("清除轨迹筛选", key="clear_tracks:" + key, on_click=_clear_filters,
                  args=(filters, filter_prefix))
    track_query = {field: str(value) if isinstance(value, date) else value
                   for field, value in filters.items() if field != "page" and value is not None}
    if track_query.get("date_from", "") > track_query.get("date_to", "\uffff"):
        st.info("请将轨迹起始日期设在结束日期之前。")
        return
    result = trajectory_page(repo, report["report_id"], **track_query, page=filters.get("page", 1))
    if result.get("limitation"):
        st.caption(result["limitation"])
    st.caption(f"符合条件的冻结轨迹 {result['total']} 条")
    _pager(filters, "page", result["page"], max(1, result["page_count"]), "trajectory-list:" + key, "轨迹页")
    for track in result["items"]:
        st.button(track["label"], key="track-open:" + key + ":" + track["series_id"],
                  on_click=_select_track, args=(state, track["series_id"]))
    if not result["items"]:
        st.info("没有符合这些条件的轨迹。" if initial["total"] else "这份报告没有可展开的冻结轨迹。")


def _clear_filters(filters, prefix):
    for field in tuple(filters):
        st.session_state.pop(f"{prefix}:{field}", None)
    filters.clear()


def _select_track(state, series_id):
    state.update(active_series=series_id, detail_page=1)
    state.pop("finding", None)
    state.pop("active_ref", None)
    state.pop("detail_date", None)


def _close_track(state):
    for field in ("active_series", "finding", "active_ref", "detail_date", "detail_page"):
        state.pop(field, None)


def _trajectory_records(repo, report, state, key, series_id):
    from healthzip.workflows.report_catalog import trajectory_detail

    finding = state.get("finding") or {}
    representative = not finding or finding.get("series_ids", [None])[0] == series_id
    anchor = (finding.get("series_locations") or {}).get(series_id) or (finding if representative else {})
    detail_args = {name: anchor[name] for name in ("date", "session_id", "record_ref") if anchor.get(name)}
    if not finding and state.get("detail_date"):
        detail_args["date"] = state["detail_date"]
    try:
        detail = trajectory_detail(repo, report["report_id"], series_id, **detail_args, page=state.get("detail_page", 1))
    except ValueError:
        st.info("这份报告未保存所请求的轨迹或原记录。")
        return
    series = detail.get("series") or {}
    st.subheader(detail.get("label") or series.get("title") or "所选轨迹")
    _marker(report_series_id=series_id, report_detail_page=detail["page"], report_detail_total=detail["total"])
    url_args = {field: detail_args[name] for field, name in (("series_day", "date"), ("session", "session_id"),
                ("record", "record_ref")) if name in detail_args}
    st.link_button("打开这条轨迹的冻结链接", _report_link(report, series=series_id, **url_args))
    if finding and detail_args and not detail.get("judgment_evidence_only"):
        st.button("查看该轨迹的全部日期", key="all_track_dates:" + key,
                  on_click=_select_track, args=(state, series_id))
    if not finding:
        dates = sorted({point["date"] for point in detail.get("points", []) if point.get("date")})
        if dates:
            choices = [None, *dates]
            old = state.get("detail_date")
            date_key = f"track_date:{key}:{series_id}"
            st.selectbox("原记录日期", choices, index=choices.index(old) if old in choices else 0,
                         format_func=lambda value: value or "全部日期", key=date_key,
                         on_change=_remember, args=(state, "detail_date", date_key), kwargs={"reset": "detail_page"})
        points = [point for point in detail.get("points", []) if point.get("date") and point.get("value") is not None]
        if len(points) > 1:
            import plotly.graph_objects as go

            from healthzip.analytics.display_format import display_unit, display_value

            unit, metric = series.get("unit"), series.get("metric")
            fig = go.Figure(go.Scatter(x=[point["date"] for point in points],
                y=[display_value(point["value"], unit, metric) for point in points], mode="markers",
                marker={"color": "#128779"}))
            fig.update_layout(height=240, margin={"l": 8, "r": 8, "t": 8, "b": 32},
                              yaxis_title=display_unit(unit, metric))
            st.plotly_chart(fig, theme=None, config={"displayModeBar": False}, key="full_trajectory:" + key + ":" + series_id)
    if detail.get("limitation"):
        st.caption(detail["limitation"])
    if series.get("summary"):
        st.write(series["summary"])
    if series.get("measurement_mode") in {"duration", "distance"}:
        from healthzip.workflows.presentation import condition_label

        for reason in series.get("limitations", []):
            if reason.startswith("outcome_series_"):
                st.caption(condition_label(reason))
    if series.get("periods"):
        with st.expander("查看该轨迹的全部冻结窗口"):
            st.dataframe([{name: window[name] for name in ("start", "end", "observed_end", "value", "n", "session_count")
                           if name in window} for window in series["periods"]], hide_index=True)
    st.caption(f"冻结原记录 {detail['total']} 条")
    _pager(state, "detail_page", detail["page"], max(1, detail["page_count"]), "trajectory-rows:" + key, "原记录页")
    zone = (report.get("calendar_facts") or {}).get("timezone") or (report.get("reading_view") or {}).get("window", {}).get("timezone") or "Asia/Shanghai"
    for item in detail["items"]:
        row = item.get("row") or item.get("record")
        with st.container(border=True):
            _marker(report_record_ref=item.get("record_ref"), report_record_session=item.get("session_id"),
                    report_record_revision=(row or {}).get("source_revision_id", (row or {}).get("revision")))
            if item.get("date"):
                st.caption(str(item["date"]))
            if row is None:
                point = item.get("point") or {}
                if point.get("value") is not None:
                    st.write("保存的轨迹点 " + format_measurement(point["value"], series.get("unit")))
            elif detail.get("kind") == "strength" or row.get("set_uuid"):
                _work_record(row, zone)
                if row.get("revision") is not None:
                    st.caption(f"原组修订 {row['revision']}")
            elif detail.get("kind") == "activity":
                _activity_record(row, zone, series, item.get("point") or {})
            else:
                _body_record(row, zone, series.get("title") or "身体原记录")
                if series.get("daily_original_records"):
                    revision = row.get("source_revision_id")
                    reference = f"原始身体记录 {item['record_ref']}"
                    st.caption(reference + (f" · 修订 {revision}" if revision is not None else ""))
            if (report.get("period") == "day" or series.get("measurement_mode") in {"duration", "distance"}) and row and not detail_args.get("record_ref"):
                location = {"series": series_id, "record": item["record_ref"]}
                if item.get("date"):
                    location["series_day"] = item["date"]
                if item.get("session_id") is not None:
                    location["session"] = item["session_id"]
                st.link_button("打开这条原记录的冻结链接", _report_link(report, **location))
    if not detail["items"]:
        st.caption("该轨迹只有当时保存的汇总值，原始记录未保存或不可用。")


def _audit(repo, report, key):
    from healthzip.ui.review_page import _audit_download

    metadata = {name: report[name] for name in ("version", "report_id", "period", "report_month", "week_start", "report_window",
                "record_coverage", "cutoff_time", "created_at",
                "analysis_run_id", "source_run_id", "content_signature", "input_revision", "knowledge_signature",
                "current_claim_refs", "reading_evidence_bindings") if name in report}
    facts = report.get("calendar_facts") or {}
    metadata.update({name: facts[name] for name in ("schema_version", "timezone", "source_revisions", "versions",
                     "window", "day_index") if name in facts})
    st.subheader("运行与冻结身份")
    st.json(metadata, expanded=False)
    if facts:
        _calendar_days(repo, report, _state(key), key + ":audit", standalone=report.get("period") == "day")
    _audit_download(repo, report, key)
