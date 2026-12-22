"""Actual activity records, with one temporal window for every visible number."""
from __future__ import annotations

from collections import defaultdict
from datetime import date

import streamlit as st

from healthzip.analytics.workouts import _totals, scoped_workout_inventory, summarize_workouts
from healthzip.db.apple_workouts import resolve_energy, resolve_measurement
from healthzip.science.state import local_date_domain
from healthzip.ui.body_pages import _cards, _empty, _window
from healthzip.ui.calendar_cards import resolve_card, return_button


def _number(value, divisor=1):
    return "未记录" if value is None else f"{value / divisor:,.1f}"


def _review_energy(repo, rows, read_only, focus=None):
    pending = [r for r in rows if r.get("energy_review")]
    if not pending:
        return
    st.warning(f"{len(pending)} 场运动的能量待核对。场次和时长只计一次，能量暂不计入汇总。")
    if read_only:
        st.caption("这是当时的记录。请退出回放，按当前资料核对。")
    for row in pending:
        review = row["energy_review"]
        when = row["local_start"].strftime("%Y/%m/%d %H:%M")
        with st.expander(f"{when} · {row['activity_name']} · 核对能量", expanded=focus == row["id"]):
            source = row["source_name"] or "未注明"
            st.text(f"来源 {source} · 设备 {row['device'] or '未注明'}")
            st.caption(f"本机运动记录 {row['id']}。请对照 Apple 健康中的这次运动。")
            if row["source_record_id"]:
                st.text(f"来源标识 {row['source_record_id']}")
            if review.get("field") == "active":
                st.caption("运动头未提供总能量。以下是覆盖整场的活动能量统计，子区间不参与选择。")
            labels = {}
            for variant in review["variants"]:
                label = f"{variant['raw']} {variant['unit'] or '单位未注明'}"
                if variant["kcal"] is not None:
                    if variant["unit"].lower() != "kcal":
                        label += f"（约 {variant['kcal']:.2f} kcal）"
                    labels[variant["key"]] = label
                if not review["token"] or variant["kcal"] is None:
                    st.text(label)
                observed = [variant, *variant.get("observations", [])]
                if any(v.get("version") for v in observed) or len(observed) > 1:
                    originals = "、".join(
                        f"{v['raw']} {v['unit'] or '单位不明'}（同步版本 {v.get('version') or '未注明'}）"
                        for v in observed
                    )
                    st.text("原记录 " + originals)
            if read_only:
                continue
            if not review["token"]:
                st.caption("缺少可靠的运动标识。请先在原设备核对来源，当前保留分歧，不能直接选择。")
                continue
            if not labels:
                st.caption("无法确认单位或数值。请核实来源后重新导入。")
                continue
            key = review["token"]
            selected = st.radio("本次采用哪个值？", list(labels), format_func=labels.get,
                                index=None, key="energy_choice:" + key)
            st.caption("仅更新当前统计，保留原记录和旧报告。不确定时可暂不选择。")
            if st.button("确认运动能量", disabled=selected is None, key="energy_confirm:" + key):
                try:
                    resolve_energy(repo, row["id"], key, selected, read_only=read_only)
                except ValueError:
                    st.warning("记录已变化，未应用选择。请刷新后重新核对。")
                else:
                    st.session_state["energy_confirmation"] = (
                        str(repo.path), f"{when} · {source} · 本机记录 {row['id']} 已按 {labels[selected]} 更新运动能量。"
                    )
                    st.rerun()


def _review_measurements(repo, rows, read_only, focus=None):
    for row in rows:
        for review in row["measurement_reviews"]:
            field = review["field"]
            name = "距离" if field == "distance" else "时长"
            when = row["local_start"].strftime("%Y/%m/%d %H:%M")
            st.warning(f"{when} · {row['activity_name']} · {name}待核对。场次只计一次，暂不汇总有分歧的{name}。")
            with st.expander(f"核对{name} · 本机记录 {row['id']}", expanded=focus == row["id"]):
                st.text(f"来源 {row['source_name'] or '未注明'} · 设备 {row['device'] or '未注明'}")
                labels = {}
                for variant in review["variants"]:
                    observed = [variant, *variant.get("observations", [])]
                    st.text("、".join(
                        f"{v['raw']} {v['unit'] or '单位未注明'}（同步版本 {v['version'] or '未注明'}）"
                        for v in observed
                    ))
                    if variant["normalized"] is not None:
                        labels[variant["key"]] = f"{variant['raw']} {variant['unit']}"
                token = review["token"]
                if read_only:
                    st.caption("这是当时的记录。请退出回放，按当前资料核对。")
                    continue
                if not labels or not token:
                    st.caption("无法确认运动身份、单位或数值。请核实来源后重新导入。")
                    continue
                selected = st.radio(f"本次采用哪个{name}？", list(labels), format_func=labels.get,
                                   index=None, key="field_choice:" + token)
                if st.button(f"确认运动{name}", disabled=selected is None, key="field_confirm:" + token):
                    try:
                        resolve_measurement(repo, row["id"], field, token, selected, read_only=read_only)
                    except ValueError:
                        st.warning("记录已变化，未应用选择。请刷新后重新核对。")
                    else:
                        st.session_state["energy_confirmation"] = (
                            str(repo.path), f"{when} · 本机记录 {row['id']} 已按 {labels[selected]} 更新运动{name}。"
                        )
                        st.rerun()


def render_workouts(repo, timezone_name="Asia/Shanghai", *, period="30d", cutoff_time=None,
                    window_start=None, window_days=30, window_end=None, show_title=True):
    card = resolve_card(repo, "运动", period, timezone_name)
    if card is False:
        return
    if card:
        cutoff_time = card["window"]["end"]
    read_only = bool(card or (window_start and st.session_state.get("body_replay")))
    inventory = scoped_workout_inventory(repo, timezone_name, period=period, read_only=read_only,
        cutoff_time=cutoff_time, window_start=window_start, window_days=window_days, window_end=window_end)
    rows = inventory["rows"]
    scope = inventory["workspace_scope"]
    if show_title:
        st.subheader("运动")
    _window(inventory)
    for record in inventory.get("pending", []):
        detail = ("跨来源时间重合。" if record["reason"] == "suspected_duplicate_workout" else "")
        detail += "此处保留当时的核对状态。" if read_only else "请在设置的“导入与同步”中核对来源和运动时间。"
        st.warning(f"运动记录 {record['id']} 待核对，未计入汇总。{detail}")
    if not rows:
        if inventory.get("pending"):
            if card:
                return_button(period)
            return
        _empty("所选范围内没有运动记录可供查看。当前可见资料不能判断是否运动。可切换范围或导入记录。", "workout")
        return
    totals = _totals(rows)
    _cards([{"label": "运动记录", "value": f"{totals['workout_count']} 次"},
            {"label": "已记录时长", "value": _number(totals["duration_seconds"], 60) + " 分钟"
             if totals["duration_seconds"] is not None else "未记录"},
            {"label": "运动日期", "value": f"{len({row['local_date'] for row in rows})} 天"}])
    if card:
        return_button(period)
    confirmation = st.session_state.pop("energy_confirmation", None)
    if confirmation and confirmation[0] == str(repo.path):
        st.success(confirmation[1])
    target = st.session_state.pop("pending_workout", None)
    focus = target[1] if target and target[0] == str(repo.path) and not read_only else None
    if focus is not None and not any(r["id"] == focus and (r["energy_review"] or r["measurement_reviews"]) for r in rows):
        st.info("所选运动的待核对记录已变化，请按当前资料重新查看。")
    _review_energy(repo, rows, read_only, focus)
    _review_measurements(repo, rows, read_only, focus)
    chart_labels = {"记录时长（分钟）": ("duration_seconds", 60), "运动次数": ("workout_count", 1),
                    "记录能量（kcal）": ("energy_kcal", 1)}
    chart = st.selectbox("趋势内容", list(chart_labels), key="workout_chart")
    field, divisor = chart_labels[chart]
    daily = defaultdict(list)
    for row in rows:
        daily[row["local_date"]].append(row)
    points = [{"日期": day.isoformat(), chart: _totals(items)[field] / divisor
               if _totals(items)[field] is not None else None}
              for day, items in sorted(daily.items())]
    if any(row[chart] is not None for row in points):
        import plotly.express as px
        figure = px.bar(points, x="日期", y=chart, color_discrete_sequence=["#128779"])
        figure.update_layout(height=290, margin={"t": 12, "b": 32, "l": 12, "r": 12},
                             paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                             font={"color": "#F1F5F9", "family": "system-ui,sans-serif"},
                             xaxis={"title": None, "type": "date", "tickformat": "%m/%d"},
                             yaxis={"gridcolor": "#2B3543"})
        if len(points) <= 5:
            figure.update_xaxes(tickmode="array", tickvals=[p["日期"] for p in points])
        figure.update_traces(hovertemplate="%{x|%Y-%m-%d}<br>%{y:.1f}<extra></extra>")
        st.plotly_chart(figure, theme=None, use_container_width=True, config={"displayModeBar": False})
    else:
        st.info("所选范围没有可绘制的该项记录。")
    st.markdown("**本期关键记录**")
    kinds = defaultdict(int)
    for row in rows:
        kinds[row["activity_name"]] += 1
    st.write("、".join(f"{name} {count} 次" for name, count in sorted(kinds.items(), key=lambda item: -item[1])))
    st.caption("仅显示有记录的日期；空白日期不能据此判断没有运动。本期部分日期不与完整上期比较总量。")
    if totals["suspected_duplicate_count"]:
        st.info(f"有 {totals['suspected_duplicate_count']} 条运动被标记为可能重复；原记录仍保留，请在明细核对来源。")
    st.markdown("**下一步**")
    st.write("查看同类运动的时长与记录频率；有氧适能估计可在“有氧”单独查看。")
    with st.expander("原始明细", expanded=False):
        pages = max(1, (len(rows) + 49) // 50)
        page = st.number_input("明细页", 1, pages, 1, key="workout_details_page") if pages > 1 else 1
        st.dataframe([{
            "开始时间（本地）": item["local_start"].strftime("%Y-%m-%d %H:%M:%S %z"),
            "运动类型": item["activity_name"],
            "记录时长（分钟）": item["duration_seconds"] / 60 if item["duration_seconds"] is not None else None,
            "记录能量（kcal）": item["energy_kcal"], "设备或应用来源": item["source_name"] or "未记录",
        } for item in rows[(page - 1) * 50:page * 50]], hide_index=True, use_container_width=True)
        st.caption(f"共 {len(rows)} 条记录，每页最多 50 条。")
    with st.expander("分析依据与范围", expanded=False):
        _window(inventory)
        pending_duration = sum(any(v["field"] == "duration" for v in r["measurement_reviews"]) for r in rows)
        pending_energy = sum(bool(r["energy_review"]) for r in rows)
        st.caption(f"时长缺失 {totals['missing_duration_count'] - pending_duration} 次；"
                   f"能量缺失 {totals['missing_energy_count'] - pending_energy} 次。"
                   f"另有时长待核对 {pending_duration} 次，能量待核对 {pending_energy} 次。"
                   "缺失不补零；真实记录的 0 保留为 0。")
        st.caption("时长使用原始记录，不根据起止时间补算。设备报告能量不等于真实代谢或全天总消耗（TEE）。")
        for limitation in scope.get("limitations", []):
            st.caption(limitation)
        dates = local_date_domain(scope["window_start"], scope["window_end"], scope["timezone"])
        start, end = date.fromisoformat(min(dates)), date.fromisoformat(max(dates))
        summary = summarize_workouts(rows, "week" if period == "week" else "month", start, end)
        st.dataframe([{"周期": item["period_label"],
                       "实际筛选日期": f"{item['selected_start']} 至 {item['selected_end']}",
                       "运动次数": item["workout_count"],
                       "记录时长（分钟）": item["duration_seconds"] / 60 if item["duration_seconds"] is not None else None,
                       "时长缺失（次）": item["missing_duration_count"],
                       "记录能量（kcal）": item["energy_kcal"], "能量缺失（次）": item["missing_energy_count"]}
                      for item in summary["periods"]], hide_index=True, use_container_width=True)
