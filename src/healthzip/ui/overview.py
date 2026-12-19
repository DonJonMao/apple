"""Calendar overview: current facts, one trend and a useful next action."""
from __future__ import annotations

from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

import streamlit as st

from healthzip.analytics import workspace_summary as summaries
from healthzip.analytics.workspaces import latest_observation_dates
from healthzip.science.contracts import instant
from healthzip.ui import calendar_cards as cards
from healthzip.ui.theme import open_workspace


def overview_data(repo, timezone_name="Asia/Shanghai"):
    """Small metadata reads; empty/draft sessions cannot become completion counts."""
    observed = [day for day in latest_observation_dates(repo, timezone_name).values() if day]
    batch = repo.one("SELECT imported_at,status FROM import_batch ORDER BY id DESC LIMIT 1")
    active = repo.one("SELECT id,name,started_at FROM strength_session WHERE deleted_at IS NULL "
                      "AND session_status IN ('draft','in_progress','paused') ORDER BY id DESC LIMIT 1")
    return {"latest_date": max(observed) if observed else None,
            "latest_import": dict(batch) if batch else None, "active": dict(active) if active else None}


def _select_cards(facts):
    groups = [
        ("完成训练", ("已完成训练次数", "已完成训练", "完成训练场次")),
        ("已记录工作组", ("已完成工作组", "已记录工作组")),
        ("睡眠中位数", ("已观察睡眠",)),
        ("静息心率", ("静息心率",)),
        ("体重", ("体重",)),
    ]
    selected = []
    for title, labels in groups:
        matches = [fact for fact in facts if fact.get("label") in labels and fact.get("value") is not None]
        if matches:
            selected.append((title, cards.primary_fact(matches)))
    return selected


def _trend(item):
    import plotly.graph_objects as go
    strength = item.get("strength_daily", [])
    if strength:
        values = [(row["date"], row.get("completed_work_sets", row.get("work_sets", 0))) for row in strength]
        fig = go.Figure(go.Bar(x=[p[0] for p in values], y=[p[1] for p in values], marker_color="#128779", width=43200000))
        if len(values) <= 6:
            fig.update_xaxes(tickmode="array", tickvals=[p[0] for p in values])
        title, unit = "本期已记录工作组", "组"
    else:
        for identity, title in (("STATE-RHR", "静息心率日值"), ("BODY-MASS-DAILY", "体重日值"),
                                ("REPORT-STATE-SUMMARY", "已观察睡眠")):
            fact = cards.primary_fact(f for f in item["facts"] if f.get("metric_id") == identity)
            if fact:
                break
        else:
            return False
        unit, points = fact["unit"], fact["points"]
        title += " · " + fact["source"]
        fig = go.Figure(go.Scatter(x=[p["date"] for p in points], y=[p["value"] for p in points],
                                  mode="markers", marker={"size": 8, "color": "#128779"}))
    st.write(title)
    if not strength and len(points) <= 6:
        fig.update_xaxes(tickmode="array", tickvals=sorted({p["date"] for p in points}))
    fig.update_layout(height=260, margin={"l": 12, "r": 12, "t": 16, "b": 44},
                      yaxis_title=unit, xaxis_title=None, showlegend=False)
    fig.update_xaxes(type="date", tickformat="%m/%d", nticks=6)
    fig.update_traces(hovertemplate=f"%{{x}}<br>%{{y:.1f}} {unit}<extra></extra>")
    st.plotly_chart(fig, theme=None, use_container_width=True, config={"displayModeBar": False}, key="overview_trend")
    st.caption("仅展示实际观测日期；缺失日期不填零。")
    return True


def render_overview(repo, *, timezone_name="Asia/Shanghai", **_unused):
    st.subheader("总览")
    with st.container(key="overview_period"):
        label = st.radio("总结范围", ["本周", "本月"], horizontal=True, key="overview_period_choice", label_visibility="collapsed")
    period = "week" if label == "本周" else "month"
    result = summaries.workspace_summary(repo, "总览", timezone_name=timezone_name, period=period)
    item = next(row for row in result["periods"] if row["period"] == period)
    zone = ZoneInfo(timezone_name)
    first = datetime.fromisoformat(item["window"]["start"]).astimezone(zone)
    end = datetime.fromisoformat(item["window"]["end"]).astimezone(zone)
    st.caption(f"{first:%Y-%m-%d} — {end:%Y-%m-%d %H:%M} · {timezone_name}")
    if repo.one("SELECT 1 FROM sqlite_master WHERE type='table' AND name='advice_profile_revision'"):
        from healthzip.advice import profile
        from healthzip.ui.basic_profile import GOALS
        goal = profile(repo)["fields"].get("training_goal")
        if goal:
            st.write("当前目标 · " + GOALS.get(goal, str(goal)))
    data = overview_data(repo, timezone_name)
    chosen = _select_cards(item["facts"])
    active = data["active"]
    with st.container(border=True, key="today_training"):
        if active:
            st.write("有未结束的训练 · " + (active["name"] or "进行中"))
            if active.get("started_at"):
                try:
                    started = datetime.fromisoformat(active["started_at"].replace("Z", "+00:00"))
                except ValueError:
                    st.caption("开练时刻未核实，结束前不计入完成场次。")
                else:
                    if started.tzinfo:
                        started = started.astimezone(zone)
                    st.caption(f"{started:%m/%d %H:%M} 开始 · 结束前不计入完成场次")
        else:
            st.write("当前没有进行中的训练")
        st.button("继续本次训练" if active else "开始训练", key="overview_open_training",
                  type="primary", on_click=open_workspace, args=("力量",), use_container_width=True)
        daily = item.get("strength_daily", [])
        if daily:
            facts = [f"{point['date'][5:]} 记 {point.get('completed_work_sets', point.get('work_sets', 0))} 组"
                     for point in sorted(daily, key=lambda day: day["date"])[-2:]]
            st.caption(f"{label}最近工作组 · " + " → ".join(facts) + " · 按记录日统计")
        elif not active:
            st.caption("直接添加动作并记录，无需先创建计划。")
    from healthzip.ui.weight_review import render_weight_review
    render_weight_review(repo, timezone_name)
    sport = item.get("workouts")
    if sport:
        count = sport["workout_count"]
        seconds, missing = sport["duration_seconds"], sport["missing_duration_count"]
        if seconds is None:
            duration = "时长未记录"
        elif missing:
            duration = f"其中 {count - missing} 次共 {seconds / 60:g} 分钟，另 {missing} 次未记时长"
        else:
            duration = f"共 {seconds / 60:g} 分钟"
        with st.container(border=True, key="overview_workouts"):
            st.markdown(f"**{label}已记录 {count} 次运动，{duration}**")
            if sport["suspected_duplicate_count"]:
                st.caption(f"含 {sport['suspected_duplicate_count']} 条疑似重复记录，待核对来源。")
            st.button(f"查看{label}运动", key="overview_sport", on_click=cards.open_card,
                      args=(cards.context(repo, "运动", item, timezone_name, sport),))
    if chosen:
        columns = st.columns(len(chosen))
        for column, (title, fact) in zip(columns, chosen):
            value = fact["value"]
            number = f"{value:,.0f}" if fact.get("unit") in {"次", "场", "组"} else f"{value:,.1f}"
            comparison = item.get("comparison", {})
            previous = next((row for row in comparison.get("facts", [])
                             if row["label"] == fact["label"]
                             and row.get("source_identity") == fact.get("source_identity")
                             and row.get("value") is not None), None)
            comparable_days = comparison.get("coverage", {}).get("window_days") == item["coverage"]["window_days"]
            delta = (f"{value - previous['value']:+.1f} {fact.get('unit', '')} · "
                     + comparison.get("label", "上期同期")) if previous and comparable_days else None
            metric_title = {"体重": "体重日值平均", "静息心率": "静息心率中位数"}.get(title, title)
            column.metric(metric_title, f"{number} {fact.get('unit', '')}", delta=delta,
                          delta_color="off", delta_arrow="off")
            if fact.get("source") and title not in {"完成训练", "已记录工作组"}:
                column.caption(fact["source"])
            destination = {"睡眠中位数": "睡眠", "静息心率": "心率", "体重": "体重"}.get(title, "训练")
            column.button("查看" + title, key="overview_fact:" + title, on_click=cards.open_card,
                          args=(cards.context(repo, destination, item, timezone_name, fact),))
        _trend(item)
        st.write("本期发现")
        # The same period's deterministic statements; no full-period comparison.
        findings = [fact["conclusion"] for _, fact in chosen if fact.get("conclusion")]
        for text in (findings or item["conclusions"])[:3]:
            st.markdown("- " + text)
        comparison = item.get("comparison", {})
        if comparison:
            bounds = comparison["window"]
            prior_start = datetime.fromisoformat(bounds["start"]).astimezone(zone)
            prior_end = datetime.fromisoformat(bounds["end"]).astimezone(zone)
            st.caption(f"卡片比较{comparison['label']}：{prior_start:%m-%d %H:%M} — {prior_end:%m-%d %H:%M}；只比较相同来源的已记录值。")
            if comparison["coverage"]["window_days"] != item["coverage"]["window_days"]:
                st.caption("上一周期较短；范围长度不同时不显示差值，避免把不同天数的记录直接相比。")
        st.caption("本期尚未结束，变化不代表完整周期或因果关系。")
    elif not sport:
        last = data["latest_date"]
        if last:
            message = f"{label}暂无可汇总的卡片。最近一次健康或运动观测在 {last}，可切换范围或查看明细。"
        elif repo.one("SELECT 1 FROM strength_session WHERE deleted_at IS NULL LIMIT 1"):
            message = f"{label}没有可汇总的完成组。可在训练页查看已有场次。"
        else:
            message = "本期还没有健康与训练记录。可以直接开始力量训练，或在设置中导入健康数据。"
        st.markdown(f'<div class="hz-empty">{escape(message)}</div>', unsafe_allow_html=True)
    if chosen:
        st.caption("下次记录尽量沿用同一来源和测量条件，让前后变化更容易比较。")
    left, right = st.columns(2)
    left.button("查看身体主题", on_click=_open_body, args=(label,), use_container_width=True)
    right.button("导入与同步", on_click=open_workspace, args=("导入与同步",), use_container_width=True)
    recent = []
    for row in repo.conn.execute("SELECT name,started_at,session_uuid FROM strength_session "
                                 "WHERE deleted_at IS NULL AND session_status='completed'"):
        try:
            when = instant(row["started_at"])
        except (TypeError, ValueError):
            continue  # A missing or unzoned time cannot be ranked as the most recent start.
        recent.append((when, row))
    if recent:
        st.write("最近训练")
        recent.sort(key=lambda item: (item[0], str(item[1]["session_uuid"])), reverse=True)
        for when, row in recent[:3]:
            local = when.astimezone(zone)
            if st.button(f"{local:%Y-%m-%d} · {row['name'] or '训练'}", key="recent_training:" + row["session_uuid"]):
                from healthzip.ui.training_workbench import open_recorded_session
                open_recorded_session(repo, row["session_uuid"])
                st.rerun()
            st.caption(f"{local:%Y-%m-%d %H:%M %z} 开始 · {timezone_name}")
        st.button("查看训练历史", on_click=open_workspace, args=("训练",), key="overview_history")
    st.button("周月复盘", on_click=open_workspace, args=("复盘",), key="overview_review")
    with st.expander("分析依据与范围"):
        for note in item.get("limitations", []):
            st.caption(note)
        st.caption(f"本期 {item['coverage']['observed_days']} 个观测日期；同类指标按来源分别统计，卡片优先显示观测日期最多的来源。")
    last = data["latest_date"] or "暂无健康或运动观测"
    imported = data["latest_import"]
    updated = imported["imported_at"] if imported else "尚未导入"
    if imported and updated:
        try:
            timestamp = datetime.fromisoformat(updated)
            if timestamp.tzinfo is not None:
                updated = timestamp.astimezone(zone).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            updated = "时间未注明"
    st.caption(f"最近观测日期：{last} · 数据导入时间：{updated}")


def _open_action(action_id):
    st.session_state["review_action_id"] = action_id
    st.session_state["review_section"] = "行动复评"
    open_workspace("复盘")


def _open_body(label):
    st.session_state["body_overview_period"] = label
    open_workspace("身体总览")
