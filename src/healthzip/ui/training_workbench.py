"""Local bidirectional strength workspace and lazily opened legacy tools.

The component has no network API or credentials. Commands cross Streamlit's
component channel and are validated by training_bridge before TrainingService
persists them. Only the selected secondary editor is evaluated.
"""
from __future__ import annotations

import hashlib
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import BoundedSemaphore
from uuid import uuid4

import streamlit as st
import streamlit.components.v1 as components

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService

_component = components.declare_component(
    "healthzip_strength_workbench", path=str(Path(__file__).with_name("strength_component"))
)


# Optional advice has its own bounded queue and connection. No UI thread waits
# for knowledge retrieval, and a worker never reuses Streamlit's SQLite handle.
_ADVICE_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="strength-advice")
_ADVICE_SLOTS = BoundedSemaphore(4)
_REVIEW_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="strength-session-review")
_REVIEW_SLOTS = BoundedSemaphore(4)
# Optional network work cannot occupy the local fact queue or block refresh.
_EXPLANATION_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="strength-review-explanation")
_EXPLANATION_SLOTS = BoundedSemaphore(4)


def _advice_worker(database, command, context, activation=None):
    from healthzip.ui.training_bridge import handle_command

    try:
        with closing(Repository(database, expected_activation=activation)) as repo:
            receipt = handle_command(repo, command, context)
        return receipt, {key: context.get(key) for key in
            ("advice", "advice_dependencies", "advice_stale")}
    finally:
        _ADVICE_SLOTS.release()


def _collect_advice(state):
    job = state.get("advice_job")
    if not job:
        return
    future = job["future"]
    if future.done():
        try:
            receipt, result = future.result()
            state.update(result)
            public = {"status": "ready" if receipt["status"] == "saved" else "error",
                      "message": receipt.get("message")}
        except Exception:
            public = {"status": "error", "message": "建议暂不可用，实际记录仍可继续。"}
        state["advice_job_public"] = public
        state.pop("advice_job", None)
    elif time.monotonic() - job["started"] > 20:
        state["advice_job_public"] = {"status": "slow", "message": "建议核对耗时较长，可返回继续记录。"}


def _start_advice(repo, command, state):
    _collect_advice(state)
    target = (command.get("payload") or {}).get("instance_id")
    if state.get("advice_job") and state["advice_job"].get("instance_id") != target:
        return {"id": command["id"], "action": "advice", "status": "error",
                "message": "上一动作的建议仍在核对，可继续训练，稍后再读取本动作。"}
    if not state.get("advice_job"):
        if not _ADVICE_SLOTS.acquire(blocking=False):
            return {"id": command["id"], "action": "advice", "status": "error",
                    "message": "建议服务正在处理其他请求，请稍后再试；训练可继续。"}
        context = {key: state.get(key) for key in ("context_id", "window_days", "timezone_name")}
        context["window_days"] = context.get("window_days") or 30
        context["timezone_name"] = context.get("timezone_name") or "Asia/Shanghai"
        context["workbench_before_start"] = True
        state["advice_job"] = {"started": time.monotonic(), "instance_id": target,
            "future": _ADVICE_EXECUTOR.submit(_advice_worker, str(repo.path.resolve()), command, context, repo.activation_id)}
        state["advice_job_public"] = {"status": "running"}
        state.pop("advice", None)
    return {"id": command["id"], "action": "advice", "status": "saved", "data": {"queued": True}}


def _explanation_worker(database, pending, activation=None):
    from healthzip.training.session_review import explain_live_review

    try:
        with closing(Repository(database, expected_activation=activation)) as repo:
            return explain_live_review(repo, pending)
    finally:
        _EXPLANATION_SLOTS.release()


def _review_worker(database, request, judgment_request=None, activation=None):
    from healthzip.training.session_review import issue_live_review, issue_review

    try:
        with closing(Repository(database, expected_activation=activation)) as repo:
            if not judgment_request:
                return issue_review(repo, request)
            receipt, pending = issue_live_review(repo, request, judgment_request=judgment_request)
        if not pending:
            return receipt
        if not _EXPLANATION_SLOTS.acquire(blocking=False):
            return {**receipt, "message": "可选解释服务繁忙，可先看本地记录。"}
        try:
            worker = _EXPLANATION_EXECUTOR.submit(_explanation_worker, database, pending, activation)
        except RuntimeError:
            _EXPLANATION_SLOTS.release()
            return {**receipt, "message": "可选解释服务已关闭，本地回顾已保留。"}
        return {**receipt, "explanation_future": worker}
    finally:
        _REVIEW_SLOTS.release()


def _collect_session_review(state):
    job = state.get("session_review_job")
    if job:
        future = job["future"]
        out = {"session_id": job["session_id"]}
        if not future.done():
            if time.monotonic() - job["started"] > 20:
                state["session_review_job_public"] = {**out, "status": "slow"}
            return
        try:
            response = future.result()
            out["status"] = response["status"]
            out["message"] = {
                "plan_changed": "计划已更新。可重新核对本场，或直接记录。",
                "dependencies_changed": "相关记录或依据已更新。可重新核对本场。",
                "started": "本场已开始训练，可继续记录。",
            }.get(response["status"], response.get("message"))
            if worker := response.get("explanation_future"):
                state["session_explanation_job"] = {"session_id": job["session_id"], "future": worker}
        except (OSError, ValueError, KeyError, RuntimeError, sqlite3.Error):
            out.update(status="error", message="训练前回顾暂不可用，可继续记录。")
        state["session_review_job_public"] = out
        state.pop("session_review_job", None)

    if extra := state.get("session_explanation_job"):
        future = extra["future"]
        out = {"session_id": extra["session_id"], "phase": "explanation", "status": "ready"}
        if future.done():
            state.pop("session_explanation_job")
            try:
                state["session_explanation"] = future.result()
            except (OSError, ValueError, KeyError, RuntimeError, sqlite3.Error):
                out["message"] = "可选解释未完成，已保留本地回顾。"
        else:
            out.update(status="running", message="本地回顾已可读，正在核对可选解释。")
        state["session_review_job_public"] = out


def _start_session_review(repo, command, state, session, review, *, refresh):
    from healthzip.training.session_review import capture_request
    from healthzip.ui.health_explanation import muscle_judgment_request

    identity = command.get("id")
    payload = command.get("payload") or {}
    ack = {"id": identity, "action": "session_review"}
    if (not isinstance(identity, str) or not 1 <= len(identity) <= 128
            or not session or not review or payload.get("session_id") != session["id"]):
        return {**ack, "status": "error", "message": "该训练已切换，请重新查看。"}
    job = state.get("session_review_job")
    if job and job["session_id"] == session["id"] and job["request_id"] == identity:
        return {**ack, "status": "saved"}
    if job or not _REVIEW_SLOTS.acquire(blocking=False):
        return {**ack, "status": "error", "message": "训练前回顾正在处理中，可继续记录。"}
    try:
        judgment = muscle_judgment_request()
        request = capture_request(repo, session["id"],
            expected_plan_revision=payload.get("plan_revision"), request_id=identity, refresh=refresh,
            context_id=state.get("context_id"), timezone_name=state.get("timezone_name") or "Asia/Shanghai",
            window_days=int(state.get("window_days") or 30), judgment_request=judgment)
        args = (str(repo.path.resolve()), request, judgment) if judgment else (str(repo.path.resolve()), request)
        future = _REVIEW_EXECUTOR.submit(_review_worker, *args, activation=repo.activation_id)
    except (ValueError, KeyError, OSError, RuntimeError, sqlite3.Error):
        _REVIEW_SLOTS.release()
        message = "暂未生成训练前回顾。可重新核对本场，或继续记录。"
        state["session_review_job_public"] = {"session_id": session["id"], "status": "error", "message": message}
        return {**ack, "status": "error", "message": message}
    state.pop("session_explanation_job", None)
    # Retain an already completed attachment on a no-change refresh. Its
    # grant, exact review ID and signed hash are rechecked on every render.
    if review.get("status") != "ready" or not refresh:
        state.pop("session_explanation", None)
    state["session_review_job"] = {"session_id": session["id"], "request_id": identity,
                                   "future": future, "started": time.monotonic()}
    state["session_review_job_public"] = {"session_id": session["id"], "status": "running"}
    return {**ack, "status": "saved", "data": {"queued": True}}


def _maybe_start_session_review(repo, state, snapshot):
    session, view = snapshot.get("session"), snapshot.get("session_review")
    if not session or not view or view.get("status") != "not_generated" or state.get("session_review_job"):
        return
    identity = session["id"]
    previous = state.get("session_review_job_public") or {}
    if previous.get("session_id") == identity:
        return
    command = {"id": str(uuid4()), "payload": {"session_id": identity, "plan_revision": view["plan_revision"]}}
    _start_session_review(repo, command, state, session, view, refresh=False)
    view["job"] = state.get("session_review_job_public")


def _scope(repo):
    # An opaque per-database namespace, never the private filesystem path.
    return hashlib.sha256(f"{repo.path.resolve()}:{repo.workspace_uuid}:{repo.activation_id}".encode()).hexdigest()[:24]


def open_recorded_session(repo, session_uuid):
    """Open an existing session through the ordinary editable/history workbench."""
    state = st.session_state.setdefault("strength_workbench:" + _scope(repo), {})
    state["session_id"] = session_uuid
    state["open_record"] = str(uuid4())
    state.pop("legacy", None)
    st.session_state["strength_workspace_next"] = "训练"


def render_workbench(repo):
    from healthzip.ui.theme import appearance
    from healthzip.ui.training_bridge import build_snapshot, handle_command

    scope = _scope(repo)
    state = st.session_state.setdefault("strength_workbench:" + scope, {})
    state["context_id"] = st.session_state.get("analysis_contexts", {}).get(str(repo.path.resolve()))
    state["window_days"] = int(st.session_state.get("analysis_window_days", 30))
    if state.get("legacy"):
        try:
            _secondary(repo, state)
        except (ValueError, KeyError, OSError, sqlite3.Error):
            st.error("这条训练记录暂时无法打开，请返回工作台重新选择；本地输入仍会保留。")
        return
    _collect_advice(state)
    _collect_session_review(state)
    try:
        snapshot = build_snapshot(
            repo, state, timezone_name=st.session_state.get("analysis_timezone", "Asia/Shanghai")
        )
    except (ValueError, KeyError, OSError, sqlite3.Error) as exc:
        st.error(f"训练页面暂时无法读取：{exc}")
        if st.button("重新读取训练", key="strength_retry_load"):
            st.rerun()
        return
    _maybe_start_session_review(repo, state, snapshot)
    command = _component(
        appearance=appearance(), snapshot=snapshot, open_record=state.get("open_record"), receipt=state.get("receipt"), key="strength_component_" + scope,
        default=None,
    )
    if not isinstance(command, dict) or not command.get("id"):
        return
    # A component's last value is returned on unrelated reruns as well. A
    # delivery nonce permits deliberate retries with the SAME business ID.
    delivery = (command["id"], command.get("delivery"))
    if state.get("last_delivery") == delivery:
        return
    state["last_delivery"] = delivery
    if command.get("action") == "workspace":
        payload = command.get("payload") or {}
        session = snapshot.get("session") or {}
        if payload.get("workspace") == "导入与总览":
            st.session_state["strength_workspace_next"] = "导入与总览"
        elif (payload.get("workspace") == "复盘" and session.get("session_uuid") == payload.get("session_uuid")
              and session.get("session_status") in {"completed", "aborted"} and not session.get("deleted_at")
              and session.get("started_at")):
            from datetime import datetime
            from zoneinfo import ZoneInfo

            from healthzip.ui.review_page import _clear_report_job_location

            day = datetime.fromisoformat(session["started_at"]).astimezone(ZoneInfo(snapshot["timezone"])).date()
            _clear_report_job_location()
            st.session_state.update(strength_workspace_next="复盘", review_section="周月复盘",
                                    review_period="本周", review_week=day, review_report_plan=None)
        state["receipt"] = {"id": command["id"], "status": "saved", "action": "workspace"}
    elif command.get("action") == "legacy":
        state["legacy"] = dict(command.get("payload") or {})
        state["receipt"] = {"id": command["id"], "status": "saved", "action": "legacy"}
    elif command.get("action") == "advice":
        state["receipt"] = _start_advice(repo, command, state)
    elif command.get("action") == "advice_status":
        _collect_advice(state)
        state["receipt"] = {"id": command["id"], "action": "advice_status", "status": "saved"}
    elif command.get("action") == "session_review":
        state["receipt"] = _start_session_review(repo, command, state, snapshot.get("session"),
                                                snapshot.get("session_review"), refresh=True)
    elif command.get("action") == "session_review_status":
        # The snapshot for this rerun already reports the job. Polls must not
        # overwrite the last mutation receipt or interrupt actual recording.
        return
    else:
        state["receipt"] = handle_command(repo, command, state)
    st.rerun()


def _secondary(repo, state):
    from healthzip.ui import training_page as old

    svc = TrainingService(repo)
    if st.button("← 返回训练工作台", key="strength_secondary_back"):
        state.pop("legacy", None)
        state.pop("history", None)
        state.pop("advice", None)
        state["calendar_dirty"] = True
        st.rerun()
    target = state["legacy"]
    view = target.get("view", "management")
    st.caption("力量训练 · 更多功能")
    if notice := st.session_state.pop("training_notice", None):
        st.warning(notice)
    if view == "progress":
        from healthzip.ui.sequence_review import render_exercise_progress

        render_exercise_progress(repo, catalog_id=target.get("catalog_id"))
    elif view == "set_details":
        row = svc.get_set(target.get("set_id") or target.get("id"))
        instance = svc.get_session_exercise(row["session_exercise_id"])
        st.subheader(instance["exercise"]["name"] + " · 组详情")
        old._set_editor(repo, svc, row, instance)
        _target_attribution_editor(svc, row)
    elif view == "instance_settings":
        instance = svc.get_session_exercise(target.get("instance_id") or target.get("id"))
        st.subheader(instance["exercise"]["name"] + " · 动作设置")
        old._instance_controls(svc, instance)
        _instance_order(svc, instance)
        from healthzip.training.current import equipment_loads, save_equipment_loads

        settings = equipment_loads(repo, instance)
        with st.form("strength_equipment_loads"):
            text = st.text_input("实际可用档位（逗号分隔）", ",".join(map(str, settings["available_loads"])))
            options = [None, "kg", "lb", "level", "stack_level"]
            unit = settings.get("load_unit")
            if unit not in options:
                options.append(unit)
            chosen = st.selectbox("档位单位", options, index=options.index(unit),
                                  format_func=lambda value: value or "未知")
            st.caption("器械档位是事实，不会单独授予加重建议。")
            if st.form_submit_button("保存本动作档位"):
                if old._act(save_equipment_loads, repo, instance["id"],
                            [x.strip() for x in text.split(",") if x.strip()], load_unit=chosen):
                    st.success("档位已保存。")
    elif view == "pre_state":
        _pre_state(repo, state.get("session_id"), target.get("symptom_id"))
    elif view == "catalog_detail":
        item = svc.get_exercise(target.get("exercise_id") or target.get("id"))
        st.subheader(item["name"])
        old._exercise_detail(svc, item, "strength_catalog_detail_" + item["exercise_id"])
    elif view in {"recommendations", "comparison"}:
        instance = svc.get_session_exercise(target.get("instance_id") or target.get("id"))
        from healthzip.ui.current_training import (
            render_current_training,
            render_objective_comparison,
        )

        if view == "comparison":
            render_objective_comparison(repo, instance["id"])
        else:
            render_current_training(repo, instance)
            if st.checkbox("查看旧建议与可选手工反馈", key="strength_old_recommendations"):
                from healthzip.ui.recommendation_page import render_candidates

                session = svc.get_session(instance["session_id"])
                render_candidates(repo, svc, session, instance,
                                  allow_create=session["session_status"] in {"draft", "in_progress", "paused"})
    elif view == "session_details":
        _session_details(svc, target.get("session_id") or target.get("id"))
    else:
        options = ["请选择", "模板", "动作与器械", "历史记录与撤销", "历史冲突", "导入导出", "离线记录器", "表现分析与复盘"]
        selected = st.selectbox("训练管理", options, key="strength_management_view")
        if selected == "模板":
            old._templates(svc)
        elif selected == "动作与器械":
            old._catalog(svc)
        elif selected == "历史记录与撤销":
            old._history(svc)
        elif selected == "历史冲突":
            old._conflicts(svc)
        elif selected == "导入导出":
            old._exchange(svc)
            old._legacy_history(svc)
        elif selected == "离线记录器":
            from healthzip.training.offline import recorder_html

            st.download_button("下载可离线打开的记录器", recorder_html(repo),
                               file_name="HealthZIP_离线记录器.html", mime="text/html")
            st.caption("浏览器本地草稿、连接设置和原有鉴权保持有效。请在清理浏览器数据前导出未同步记录。")
        elif selected == "表现分析与复盘":
            from healthzip.analytics import all_analysis
            from healthzip.ui.analysis_page import render_analysis

            value = all_analysis(repo, int(st.session_state.get("analysis_window_days", 30)),
                                 timezone_name=st.session_state.get("analysis_timezone", "Asia/Shanghai"),
                                 context_id=state.get("context_id"))
            render_analysis(repo, value)


def _instance_order(svc, instance):
    from healthzip.ui.training_page import _act

    session = svc.get_session(instance["session_id"])
    ids = [item["id"] for item in session["exercises"] if not item.get("deleted_at")]
    index = ids.index(instance["id"])
    for label, delta in (("将此动作上移", -1), ("将此动作下移", 1)):
        if 0 <= index + delta < len(ids) and st.button(label):
            ids[index], ids[index + delta] = ids[index + delta], ids[index]
            if _act(svc.reorder_exercises, session["id"], ids, base_revision=session["revision"]):
                st.rerun()


def _pre_state(repo, session_id=None, symptom_id=None):
    from healthzip.science.contracts import canonical_hash
    from healthzip.state_log import (
        ANCHORS,
        action_binding,
        binding_matches,
        read_action_scope,
        save_state,
    )
    from healthzip.training.semantics import timestamp
    from healthzip.training.state_scope import latest_symptom_reports, scope_labels, visible_answers
    from healthzip.ui.training_page import _act

    labels = scope_labels()
    sides = {None: "未区分", "left": "左侧", "right": "右侧", "both": "双侧"}

    def scope(title, prefix):
        area = st.selectbox(title + "部位", [None, *labels],
                            format_func=lambda k: labels.get(k, "未定位"))
        side = st.selectbox(title + "侧别", list(sides), format_func=sides.get)
        detail = st.text_input(title + "部位补充（可选）")
        return {prefix + "_muscle": area, prefix + "_side": side, prefix + "_location": detail or None}

    st.subheader("训练前状态（可选）")
    st.caption("总体疲劳适用于本场。酸痛和不适各自选择部位，留空表示未记录。")
    fatigue = st.selectbox("当前总体疲劳", [None, 0, 1, 2, 3, 4],
                           format_func=lambda x: "未回答" if x is None else ANCHORS[str(x)])
    soreness = st.selectbox("当前酸痛", [None, 0, 1, 2, 3, 4],
                            format_func=lambda x: "未回答" if x is None else ANCHORS[str(x)])
    soreness_scope = scope("酸痛", "soreness") if soreness is not None else {}
    prior = None
    if symptom_id:
        reports = latest_symptom_reports(visible_answers(repo, timestamp()))
        prior = next((r for r in reports if r["id"] == symptom_id and r["pain"] == "reported"
                      and r.get("soreness") is None and not r.get("source_name")), None)
        if not prior:
            st.warning("原不适记录可能已更新，请按当前情况重新填写。")
    pain = st.selectbox("疼痛或不适", [None, "reported", "denied", "unknown"], index=1 if prior else 0,
                        format_func=lambda x: {None: "未回答", "reported": "有", "denied": "明确没有", "unknown": "不确定"}[x])
    if prior and pain is not None:
        pain_scope = {"pain_" + k: prior[k] for k in ("muscle", "side", "location")}
        location = labels.get(prior["muscle"], prior["muscle"] or "未定位")
        st.text(f"核对此前报告 · {sides.get(prior['side'], '')}{location} {prior['location'] or ''}")
        st.caption("保存将追加本次回答，原记录和原回顾保持不变。")
    else:
        pain_scope = scope("不适", "pain") if pain is not None else {}
    impact = (st.text_input("不适对动作的影响", value=(prior or {}).get("movement_impact") or "")
              if pain in ("reported", "unknown") else None)
    association = None
    bindings = {}
    changed = False
    if pain == "reported" and session_id:
        svc = TrainingService(repo, initialize=False)
        session = svc.get_session(session_id)
        stations = {item["id"]: item["label"] for item in svc.list_equipment()}
        choices = {}
        for item in session["exercises"]:
            if item.get("deleted_at") or item.get("replaced_by_instance_id"):
                continue
            condition = item["condition"]
            bindings[item["id"]] = action_binding(repo, item)
            name = item["exercise"].get("name") or item["exercise"].get("name_zh")
            station = stations.get(condition.get("equipment_instance_id"))
            side = sides.get(condition.get("side"))
            choices[item["id"]] = " · ".join(filter(None, [f"第 {item['position'] + 1} 项 {name}", station, side]))
        # A click reruns the page with fresh SQL rows but the previous widgets.
        # Compare what was rendered first and give changed fields new identities.
        form = f"symptom_scope_{session_id}_{symptom_id}"
        changed = st.session_state.get(form, bindings) != bindings
        st.session_state[form] = bindings
        token = form + canonical_hash(bindings)
        if changed:
            st.warning("动作侧别、器械或设置已变化，请按当前条件重新核对不适范围。")
        if choices and session["session_status"] in {"draft", "in_progress", "paused"}:
            prior_actions = read_action_scope((prior or {}).get("action_scope_json")) or {}
            if prior_actions.get("session_id") != session["id"]:
                prior_actions = {}
            def confirmed(key):
                return binding_matches(prior_actions, key, bindings.get(key))

            if any(not confirmed(k) for k in prior_actions.get("affected", []) + prior_actions.get("unrelated", [])):
                st.caption("原回答时的条件已变或未确认。请重新选择受影响或明确无关的动作。")
            affected = st.multiselect("本场哪些动作受影响（可选）", [*choices, "other", "uncertain"],
                                      default=[k for k in prior_actions.get("affected", []) if confirmed(k)],
                                      key=token + "_affected",
                                      format_func={**choices, "other": "其他动作", "uncertain": "暂时不确定"}.get,
                                      placeholder="可多选，未选的动作仍待核对")
            unrelated = [] if "uncertain" in affected else st.multiselect(
                "已确认不受影响的动作（可选）", [key for key in choices if key not in affected],
                default=[k for k in prior_actions.get("unrelated", []) if confirmed(k) and k not in affected],
                key=token + "_unrelated",
                format_func=choices.get, placeholder="只选择本场已确认无关的动作")
            st.caption("本场未确认的动作暂停进阶，仍可手记实际情况。")
            if affected or unrelated:
                association = {"session_id": session["id"], "affected": [k for k in affected if k in choices],
                               "unrelated": unrelated, "other": "other" in affected,
                               "uncertain": "uncertain" in affected}
    if st.button("保存当前状态"):
        # Preserve the symptoms the user explicitly saved, even if a different
        # window changed a physical condition while the form was open. Losing
        # the report would turn an unresolved symptom into no report at all.
        if _act(save_state, repo, fatigue=fatigue, soreness=soreness, pain=pain,
                expected_action_conditions=bindings,
                **soreness_scope, **pain_scope, movement_impact=impact or None,
                pain_actions=None if changed else association):
            if changed:
                st.warning("已保存不适原文和身体状态，未采用原动作确认。请重新核对受影响的动作。")
            else:
                st.success("已保存。")


def _target_attribution_editor(svc, row, *, confirmation_only=False):
    from healthzip.training.ontology import muscle_target_registry
    from healthzip.training.target_attribution import target_attribution_options

    current = target_attribution_options(svc, row)
    if not current:
        return
    initial = not current["target_ids"]
    if confirmation_only and not initial:
        st.caption("此组已有部位归属。重新签发后可核对，旧报告保持原样。")
        return
    registry = muscle_target_registry()
    labels = {item["target_id"]: item["label_zh"]
              for key in ("entities", "retired_entities") for item in registry.get(key, ())}
    remaining = sorted({item["target_id"] for item in registry["entities"]} - set(current["target_ids"]), key=labels.get)
    if not remaining:
        return
    key = f"target_attribution_{row['set_uuid']}_{row['revision']}_{current['revision']}"
    with st.container() if confirmation_only else st.expander("确认部位（可选）" if initial else "部位研判归属更正"):
        st.caption("只为这一个工作组确认训练目标，供之后的报告使用。不填也可继续记录和复盘。"
                   if initial else "更正自保存时生效，供后续部位研判取证。")
        if current.get("recorded_at"):
            st.caption(f"最近更正 {current['recorded_at']}")
        with st.form(key):
            if not initial:
                previous = st.selectbox("原目标部位", current["target_ids"], format_func=lambda target: labels.get(target, target))
            replacement = st.selectbox("本组训练目标" if initial else "更正为", [None, *remaining],
                                       format_func=lambda target: labels.get(target, "请选择目标部位"))
            if not st.form_submit_button("确认本组部位" if initial else "保存部位归属更正"):
                return
            if replacement is None:
                st.error("请选择本组训练目标" if initial else "请选择更正后的目标部位")
                return
            try:
                options = dict(base_revision=row["revision"], attribution_revision=current["revision"], event_id=str(uuid4()))
                if initial:
                    receipt = svc.confirm_set_target_attribution(row["set_uuid"], replacement, **options)
                else:
                    receipt = svc.correct_set_target_attribution(row["set_uuid"], previous, replacement, **options)
            except ValueError as exc:
                st.error(str(exc))
                return
            if receipt["status"] != "saved":
                st.error("归属已经变化，请重新打开本组核对")
                return
            if not confirmation_only:
                st.session_state["training_notice"] = "已确认本组部位" if initial else "已保存部位归属更正"
            st.rerun()


def _session_details(svc, identity):
    """Explicit historical metadata editor; never part of the recording view."""
    from healthzip.ui.training_page import _act

    session = svc.get_session(identity)
    st.subheader("训练信息与历史版本")
    name = st.text_input("训练名称", value=session["name"])
    started = st.text_input("真实开始时间（含时区）", value=session.get("started_at") or "")
    if st.button("保存训练信息"):
        if _act(svc.update_session, identity, {"name": name, "started_at": started or None},
                base_revision=session["revision"]):
            st.rerun()
    if session["session_status"] in {"draft", "in_progress", "paused"}:
        status = "in_progress" if session["session_status"] == "paused" else "paused"
        if st.button("继续训练" if status == "in_progress" else "暂停训练"):
            if _act(svc.update_session, identity, {"session_status": status},
                    base_revision=session["revision"]):
                st.rerun()
    title = st.text_input("另存为模板名称")
    if st.button("按本次目标另存模板"):
        if _act(svc.save_session_as_template, identity, title):
            st.success("模板已保存，实际记录不会变成处方。")
    with st.expander("冻结建议和客观对照"):
        if st.checkbox("读取这场训练的冻结结果"):
            from healthzip.ui.current_training import render_objective_comparison

            for instance in session["exercises"]:
                st.write(instance["exercise"]["name"])
                render_objective_comparison(svc.repo, instance["id"])
