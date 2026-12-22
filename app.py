"""Local health and training workbench with five top-level destinations."""
from __future__ import annotations

import sqlite3
from time import perf_counter
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import streamlit as st

from healthzip.config import DEFAULT_DB_PATH
from healthzip.db import workspace
from healthzip.db.repository import Repository
from healthzip.ui.navigation import PAGES, current_route, initialize_navigation
from healthzip.ui.overview import render_overview
from healthzip.ui.theme import apply_theme, render_footer, render_header


def _recover_training_inputs():
    if any(key.startswith("training_form:") for key in st.session_state):
        from healthzip.ui.training_page import show_retired_inputs

        show_retired_inputs()


st.set_page_config(page_title="HealthZIP · 健康与训练", layout="wide", initial_sidebar_state="collapsed")
apply_theme()
try:
    with workspace.lock(workspace.selector().with_suffix(".lock")):
        selected = workspace.active()
    if not selected:
        options = workspace.candidates()
        if len(options) > 1:
            st.warning("发现多个工作区，请核对后选择。")
            for candidate in options:
                st.write(workspace.inspect(candidate))
                if st.button(f"启用 {candidate}"):
                    workspace.activate(candidate)
                    st.rerun()
            st.stop()
        if options:
            selected = workspace.open_target(options[0])
    if selected:
        if st.session_state.setdefault("activation_id", selected["activation_id"]) != selected["activation_id"]:
            raise workspace.WorkspaceError("此页属于先前工作区，请保留输入并重开。")
        st.session_state["database_path"] = selected["path"]
        st.session_state["analysis_timezone"] = selected["timezone"]
    else:
        st.session_state.setdefault("database_path", str(DEFAULT_DB_PATH))
        st.session_state.setdefault("analysis_timezone", "Asia/Shanghai")
except (workspace.WorkspaceError, sqlite3.Error, OSError, ValueError) as exc:
    st.error(str(exc))
    _recover_training_inputs()
    st.caption("已暂停写入。请保留旧库和未发队列。中断切换可用 workspace-resume 继续或退回。选择器损坏或主库丢失时，先核对副本，再用 workspace-recover 明确启用已有库。")
    st.stop()
st.session_state.setdefault("analysis_window_days", 30)
initialize_navigation()
page = render_header(PAGES)
timezone_name = st.session_state["analysis_timezone"]
try:
    ZoneInfo(timezone_name)
except (ZoneInfoNotFoundError, ValueError):
    st.error("分析时区无效，请在设置中选择有效 IANA 时区。")
    if page != "设置":
        st.stop()

if not selected and page != "设置" and not workspace.DEFAULT_DB_PATH.exists():
    from pathlib import Path

    if not Path(st.session_state["database_path"]).exists():
        st.info("请先初始化本机工作区，或在设置的导入与同步中选择已有数据库。")
        if st.button("初始化本机工作区"):
            workspace.open_target(DEFAULT_DB_PATH, create=True)
            st.rerun()
        st.stop()

if page == "设置":
    from healthzip.ui.settings_page import render_settings
    render_settings()
else:
    started = perf_counter()
    repo = None
    try:
        repo = Repository(st.session_state["database_path"], expected_activation=st.session_state.get("activation_id"))
        if page == "总览":
            render_overview(repo, timezone_name=timezone_name)
        elif page == "训练":
            st.session_state.setdefault("training_section", "本次训练")
            sections = ["本次训练", "动作进展", "运动记录"]
            token = st.query_params.get("card", "").split(".")
            if len(token) == 3 and token[0] == "strength" and token[1] in {"week", "month"}:
                sections.append("训练明细")
            elif st.session_state["training_section"] == "训练明细":
                st.session_state["training_section"] = "本次训练"
            section = st.radio("训练内容", sections, horizontal=True, key="training_section", label_visibility="collapsed")
            if section == "本次训练":
                from healthzip.ui.training_page import render_training
                render_training(repo)
            elif section == "训练明细":
                from healthzip.ui.calendar_cards import render_training_card
                render_training_card(repo, token[1], timezone_name)
            elif section == "动作进展":
                from healthzip.ui.sequence_review import render_exercise_progress
                render_exercise_progress(repo)
            else:
                from healthzip.ui.body_workspace import range_controls
                from healthzip.ui.workout_page import render_workouts
                scope = range_controls(timezone_name)
                render_workouts(repo, timezone_name=timezone_name, period=scope["period"], window_days=scope["window_days"],
                                window_start=scope["window_start"], window_end=scope["cutoff_time"],
                                cutoff_time=scope["visible_at"] if scope["window_start"] else None)
        elif page == "复盘":
            from healthzip.ui.review_page import render_review
            render_review(repo, timezone_name=timezone_name)
        elif page == "身体":
            from healthzip.ui.body_workspace import render_body
            render_body(repo, timezone_name=timezone_name)
    except (sqlite3.Error, OSError, RuntimeError) as exc:
        st.error(f"这次读取未完成，{exc}。已保存记录仍可恢复，请重试。")
        _recover_training_inputs()
        if st.button("重新读取当前页面", key="page_retry"):
            st.rerun()
    finally:
        if repo is not None:
            repo.close()
        st.session_state["page_timing"] = {"workspace": page, "server_seconds": perf_counter() - started}
        st.markdown(f'<span hidden data-hz-render="{uuid4()}" data-workspace="{current_route(page)}" '
                    f'data-server-ms="{st.session_state["page_timing"]["server_seconds"] * 1000:.3f}"></span>',
                    unsafe_allow_html=True)
route = current_route(page)
if "card" in st.query_params and not st.query_params["card"].startswith(route + "."):
    from healthzip.ui.calendar_cards import clear_card
    clear_card()
if st.query_params.get("workspace") != route:
    st.query_params["workspace"] = route
render_footer()
