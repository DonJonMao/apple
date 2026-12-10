"""Six functional views share the frozen MetricResult snapshot."""

from __future__ import annotations

import json

import streamlit as st

from healthzip.ui.health_explanation import render_optional_ai

GROUPS = {"可比力量表现": ("STR-",), "每日训练候选": ("STR-25", "STR-26", "STR-27", "STR-28", "STR-29", "STR-30"),
          "停滞与调整试验": ("STR-18", "STR-19", "STR-20", "STR-21", "STR-22", "STR-23", "STR-24"),
          "身体状态": ("STATE-", "LOAD-"), "长期能量背景": ("BODY-", "ENERGY-"),
          "复盘与个体学习": ("REPORT-", "PRED-", "QAL-")}


def _render_period_training(metrics):
    st.write("本周期训练执行")
    work_metric, plan_metric = metrics["STR-01"], metrics["STR-09"]
    work, plan = work_metric["value"], plan_metric["value"]
    if work is None:
        st.info("本周期尚无可计数的已完成工作组记录；缺少记录不代表没有训练。")
    else:
        st.dataframe([{
            "已记录完成工作组": work["completed_work_parent_sets"],
            "已完成工作组片段": work["segments"],
            "完成但资料不足的工作组": work["unknown_work_sets"],
        }], hide_index=True, use_container_width=True)
    st.caption("工作组按原组身份计数，递减片段另列；不同负荷只汇总执行数量，不合成力量或能力变化。")
    if plan is None:
        st.info("未记录本周期的冻结计划，不能计算原计划完成比例；实际工作组仍单独列出。")
    else:
        st.dataframe([{
            "原计划组数": plan["planned"], "已完成计划组": plan["completed"],
            "已跳过计划组": plan["skipped"], "尚未确认完成的计划组": plan["unknown"],
            "额外完成组": plan["extra_sets"], "已完成占原计划": plan["completed_fraction_of_plan"],
        }], hide_index=True, use_container_width=True)
        st.caption("原计划分母保留开始时冻结的所有目标组（包括计划热身）；额外完成组不加入完成比例。尚未确认完成不等于失败。")
        endpoints = []
        for endpoint, counts in plan.get("target_attainment", {}).items():
            endpoints.append({
                "目标项": {"load": "负荷", "reps": "次数", "rir": "RIR",
                           "duration_s": "时长（秒）", "distance_m": "距离（米）"}.get(endpoint, endpoint),
                "原计划组数": counts["planned_n"], "有明确目标组数": counts["target_n"],
                "已满足": counts["met_n"], "未满足": counts["not_met_n"],
                "尚不能判断": counts["unknown_n"], "未设此项目标": counts["no_target_n"],
            })
        if endpoints:
            st.write("原计划各项目标的记录核对")
            st.dataframe(endpoints, hide_index=True, use_container_width=True)
            st.caption("目标核对与整组完成分开；没有明确目标或实际记录不足时保持未知，不表示策略产生了训练效果。")
            if any(endpoint in plan.get("target_attainment", {}) for endpoint in ("duration_s", "distance_m")):
                st.caption("时长与距离按原计划的明确数值核对；超过目标数值也不自动视为满足。")
    st.caption(f"工作组资料状态：{work_metric['data_status']}；计划执行可判定 {plan_metric['valid_n']}/{plan_metric['total_n']} 组。完整记录来源、窗口及缺项随本周期结果下载。")


def render_analysis(repo, value):
    from healthzip.science import definitions
    names = definitions()
    result = value.get("v13")
    if result is None:
        from healthzip.analytics.v13 import analyze
        result = analyze(repo, value.get("analysis_window_days", 30), timezone_name=value.get("analysis_timezone", "Asia/Shanghai"))
    st.subheader("训练分析")
    st.caption(f"数据截止 {result['cutoff_time']} · 版本 {result['algorithm_version']}。未知保留为空；模型有效性与数据可用性分别显示。")
    from healthzip.ui.reference_selection import render_reference_selection
    result = render_reference_selection(repo, result)
    from healthzip.ui.sleep_selection import render_sleep_selection
    result = render_sleep_selection(repo, result)
    from healthzip.ui.joint_health import render_joint_health
    render_joint_health(result, key="analysis_joint")
    reviews = value.get("workflow_reviews")
    if result.get("selection_context") != value.get("v13", {}).get("selection_context"):
        reviews = None
    for review in reviews or []:
        descriptive = review["supplements"].get("long_term_review", {})
        if descriptive.get("start_long_term_review"):
            st.info("所选周期的同条件记录未超过比较起点，已自动启动长期复核；未判定生理停滞。")
            for series in descriptive["series"]:
                if series["start_long_term_review"]:
                    st.write(f"{series['n']} 次参考记录；实际使用 {series['rir_used_n']} 次 RIR 差值比较。")
                    st.dataframe(series["comparisons"], hide_index=True)
            with st.expander("自动复核的支持、反证与未知 · " + review["run_id"][:8]):
                st.write(review["hypotheses"])
                st.write(review["knowledge"])
    from healthzip.ui.workflow_page import render_workflows
    render_workflows(repo, result)
    metrics = result["metrics"]
    if isinstance(metrics, list):
        metrics = {x["metric_id"]: x for x in metrics}
    tasks = result.get("strength_tasks", [])
    if tasks:
        st.write("各动作与测量协议分别分析")
        st.dataframe([{"动作": task["exercise_name"], "任务": task["task_id"][:12],
            "协议": str(task["protocol"]), "协议完整": task["protocol_complete"],
            "参考场次": task["metrics"]["STR-11"]["n_sessions"],
            "趋势": str(task["metrics"]["STR-19"]["value"]),
            "状态": task["metrics"]["STR-19"]["data_status"]} for task in tasks], use_container_width=True)
        described = [{"动作": task["exercise_name"], "负荷": series["normalized_load"], "单位": series["normalized_unit"],
                      "有效参考": series["metric"]["valid_n"], "观察起点": series["first_observed_at"],
                      "观察终点": series["last_observed_at"], "同负荷描述": str(series["metric"]["value"])}
                     for task in tasks for series in task["metrics"]["STR-19"].get("series_results", [])]
        if described:
            st.dataframe(described, use_container_width=True)
            st.caption("不同负荷分别描述。计划次数没变化不等于能力停滞；缺测量校准时仍可记录事实和选择适用试验。")
        with st.expander("登记并查看任务区间"):
            st.caption("每个共享分析家族分配总错误预算。重复查看同一任务、同一数据和指标复用登记；数据或指标变化会分配下一次预算。缺少真实校准仍不确认停滞。")
            cutoff_mode = result.get("cutoff_mode", "explicit")
            window_binding = (result["window_start"], result["window_end"], result["cutoff_time"]) if cutoff_mode == "explicit" else (
                result["window_start"][:10], result["window_end"][:10])
            signature = (str(result["data_version"]), result["timezone"], result.get("period"), cutoff_mode, window_binding,
                         tuple(sorted((task["task_id"], task["input_data_hash"]) for task in tasks)))
            if st.session_state.get("analysis_look_signature") != signature:
                st.session_state["analysis_look_signature"] = signature
                st.session_state["analysis_look_snapshot"] = result
            look_snapshot = st.session_state["analysis_look_snapshot"]
            st.caption(f"本次查看冻结截止：{look_snapshot['cutoff_time']}。相同记录与日历窗口下重绘页面复用此快照。")
            task_labels = {task["exercise_name"] + " · " + task["task_id"][:12]: task["task_id"] for task in tasks}
            task_label = st.selectbox("测量任务", list(task_labels), key="analysis_look_task")
            task_id = task_labels[task_label]
            frozen_task = next(task for task in look_snapshot["strength_tasks"] if task["task_id"] == task_id)
            series = frozen_task["metrics"]["STR-19"].get("series_results", [])
            series_id = None
            selected_series = None
            if series:
                by_series = {s["outcome_series_id"]: s for s in series}
                series_id = st.selectbox("同负荷描述序列", list(by_series), key="analysis_look_series",
                    format_func=lambda identity: f"{by_series[identity]['normalized_load']} {by_series[identity]['normalized_unit']} · {by_series[identity]['metric']['valid_n']} 条")
                selected_series = by_series[series_id]
            family_id = st.text_input("共享分析家族标识", value="local_strength_monitoring", key="analysis_look_family")
            alpha = st.number_input("该家族总错误概率预算（统计设计）", min_value=0.001, max_value=0.5, value=0.05, step=0.005, key="analysis_look_alpha")
            metric_label = st.selectbox("查看内容", ["趋势变化区间", "停滞候选复核"], key="analysis_look_metric")
            metric_id = {"趋势变化区间": "STR-20", "停滞候选复核": "STR-22"}[metric_label]
            if st.button("登记本次查看并计算", key="analysis_look_submit"):
                from healthzip.analytics.v13 import view_task_interval
                try:
                    viewed = view_task_interval(repo, look_snapshot, task_id, family_id=family_id, alpha_total=alpha,
                                                metric_id=metric_id, outcome_series_id=series_id)
                    st.session_state["analysis_last_look"] = viewed
                except ValueError as exc:
                    st.error(str(exc))
            if st.session_state.get("analysis_last_look"):
                viewed = st.session_state["analysis_last_look"]
                receipt = viewed.get("look_allocation") or viewed.get("look_audit", {}).get("value") or {}
                frozen_task = next(task for task in look_snapshot["strength_tasks"] if task["task_id"] == task_id)
                look_number = receipt.get("look_number", 0)
                bound_alpha = receipt.get("alpha_look", 0) * look_number * (look_number + 1)
                matches = (receipt.get("data_version") == str(look_snapshot["data_version"])
                           and receipt.get("task_id") == task_id and receipt.get("metric_id") == metric_id
                           and receipt.get("family_id") == family_id and abs(bound_alpha - alpha) < 1e-15
                           and receipt.get("cutoff_time") == look_snapshot["cutoff_time"]
                           and receipt.get("outcome_series_id") == series_id
                           and receipt.get("data_hash") == (selected_series or frozen_task)["data_snapshot_hash"])
                if matches:
                    st.write("实际区间与登记依据", viewed["value"])
                    st.caption("；".join(viewed["reason_codes"]))
                    st.json(viewed)
                else:
                    st.caption("已有查看结果与当前家族、预算、任务或窗口不一致；请为当前选择登记查看。")
    for tab, (title, prefixes) in zip(st.tabs(list(GROUPS)), GROUPS.items()):
        with tab:
            selected = [x for k, x in metrics.items() if any(k.startswith(p) for p in prefixes)]
            summaries = {
                "可比力量表现": ["STR-01", "STR-09", "STR-12"],
                "每日训练候选": ["STR-25", "STR-27"],
                "停滞与调整试验": ["STR-19", "STR-23", "STR-26"],
                "身体状态": ["STATE-SLEEP-24H", "STATE-RHR", "STATE-SDNN"],
                "长期能量背景": ["BODY-MASS-TREND", "ENERGY-DEVICE-TOTAL"],
                "复盘与个体学习": ["REPORT-RECOMMENDATION-FOLLOWUP", "REPORT-PERIOD-COVERAGE"],
            }
            for metric_id in summaries[title]:
                x = metrics[metric_id]
                if metric_id == "REPORT-RECOMMENDATION-FOLLOWUP":
                    from healthzip.ui.followup_report import render_followup_report
                    render_followup_report(x["value"])
                else:
                    st.write(names[metric_id]["title"], x["value"] if x["value"] is not None else "资料不足，尚不能判断")
                st.caption(f"有效记录 {x['valid_n']}/{x['total_n']} · {x['unit'] or ''} · {'；'.join(x['reason_codes'])}")
            with st.expander("高级：完整指标、窗口、来源和计算依据"):
                st.dataframe([{"指标": names[x["metric_id"]]["title"], "结果": str(x["value"]) if x["value"] is not None else "未知",
                               "单位": x["unit"], "数据状态": x["data_status"], "证据身份": x["evidence_status"],
                               "有效/总数": f"{x['valid_n']}/{x['total_n']}", "原因": "；".join(x["reason_codes"])} for x in selected], use_container_width=True)
                for x in selected:
                    st.json(x)
            if title == "每日训练候选":
                st.caption("候选需要明确的用户计划、器械步长、可比记录与审核依据。身体信号不会自动换算成重量。")
            if title == "复盘与个体学习":
                st.caption("模拟评测只代表研究实现可运行；没有真实时间外验证时不声称个人预测有效。")
    with st.expander("本周 / 本月复盘"):
        from healthzip.workflows import load_run
        from healthzip.workflows.period_report import create_report, load_report
        period_label = st.selectbox("复盘周期", ["本周", "本月"])
        period = {"本周": "week", "本月": "month"}[period_label]
        report_key = "joint_period_" + str(repo.path.resolve()) + "_" + period
        if st.button("生成当前周期复盘"):
            try:
                from healthzip.analytics.v13 import analyze
                report_context = dict(result.get("selection_context") or {})
                current_context = st.session_state.get("analysis_contexts", {}).get(
                    str(repo.path.resolve()), report_context.get("workflow_context_id"))
                if current_context is not None:
                    report_context["workflow_context_id"] = current_context
                report_snapshot = analyze(repo, value.get("analysis_window_days", 30),
                    cutoff_time=result["cutoff_time"] if result.get("cutoff_mode") == "explicit" else None,
                    timezone_name=result.get("timezone", "Asia/Shanghai"), context=report_context,
                    retrospective=result.get("retrospective", False))
                frozen_report = create_report(repo, report_snapshot, period=period)
                st.session_state[report_key] = frozen_report["report_id"]
            except (ValueError, OSError, RuntimeError) as exc:
                st.error(f"本次报告尚未冻结，请重新生成：{exc}")
        if st.session_state.get(report_key):
            # This explicit advanced view displays and exports the full frozen
            # metric snapshot. The default report reader uses the small view.
            frozen_report = load_report(repo, st.session_state[report_key], include_details=True)
            period_result = frozen_report["current"]
            period_reviews = [load_run(repo, identity) for identity in frozen_report["workflow_run_ids"]]
            from healthzip.ui.coach_summary import render_report_downloads
            from healthzip.workflows.coach_summary import coach_summary_for_report, summary_markdown

            with st.expander("周期分析、建议依据与后续结果"):
                summary = coach_summary_for_report(repo, frozen_report)
                if summary:
                    st.markdown(summary_markdown(summary, frozen_report["report_id"]))
                    with st.expander("查看完整冻结正文"):
                        st.markdown(frozen_report["markdown"])
                else:
                    st.markdown(frozen_report["markdown"])
                render_report_downloads(repo, frozen_report, report_key, summary=summary,
                                        legacy_label="下载周期复核报告", evidence_label="下载周期复核报告")
            for review in period_reviews:
                descriptive = review["supplements"].get("long_term_review", {})
                if descriptive.get("start_long_term_review"):
                    st.info("本期截至当前的记录对照已启动长期复核；负荷、次数和已记录 RIR 共同参与。")
                    with st.expander("长期复核的比较记录与因素详情"):
                        st.json(descriptive)
                        st.json(review["hypotheses"])
            from healthzip.ui.body_workspace import local_window_label
            window = frozen_report.get("reading_view", {}).get("window")
            if window:
                st.caption(local_window_label(window["start"], window["end"], window["timezone"]))
            else:
                st.caption(local_window_label(period_result["window_start"], period_result["window_end"], period_result["timezone"]))
            render_joint_health(period_result, key="period_joint")
            _render_period_training(period_result["metrics"])
            period_layers = []
            for task in period_result.get("strength_tasks", []):
                if task.get("task_metrics_scope") == "requested_only":
                    # This frozen report retains ordinary actual facts and
                    # their missing-reference result. Specialist models were
                    # not requested; the full analysis entry still computes
                    # all task metrics and all genuinely eligible series.
                    continue
                classifications = {s["outcome_series_id"]: (s["metric"].get("value") or {}).get("classification")
                                   for s in task["metrics"]["STR-22"].get("series_results", [])}
                for series in task["metrics"]["STR-19"].get("series_results", []):
                    point = series["metric"].get("value") or {}
                    interpretation = {"material_progress": "模型条件下实质进步", "decline": "模型条件下下降",
                                      "no_material_change_candidate": "模型条件下无实质变化候选"}.get(
                                          classifications.get(series["outcome_series_id"]), "尚不能确认")
                    period_layers.append({"动作": task["exercise_name"], "负荷": series["normalized_load"],
                        "单位": series["normalized_unit"], "负荷口径": series["load_basis"],
                        "有效参考": series["metric"]["valid_n"], "来源记录数": len(set(series["source_record_ids"])),
                        "观察起点": series["first_observed_at"], "观察终点": series["last_observed_at"],
                        "每日变化": point.get("slope_per_day"), "变化单位": series["outcome_unit"] + "/day",
                        "停滞判断": interpretation})
            if period_layers:
                st.write("本周期各负荷可比表现")
                st.dataframe(period_layers, use_container_width=True)
                st.caption("各负荷分别描述本周期的记录；计划次数未变不代表能力停滞。缺少适用校准时不能确认停滞，完整来源和协议保留在本周期下载结果中。")
            else:
                st.info("本周期尚无可比负荷序列；可能缺少参考组、测量协议或有效观察，不代表没有训练或已经停滞。")
            for mid, metric in period_result["metrics"].items():
                if mid.startswith("REPORT-"):
                    if mid == "REPORT-RECOMMENDATION-FOLLOWUP":
                        from healthzip.ui.followup_report import render_followup_report
                        render_followup_report(metric["value"])
                    else:
                        st.write(names[mid]["title"], metric["value"])
                    st.caption(f"状态 {metric['data_status']} · {metric['valid_n']}/{metric['total_n']} · {'；'.join(metric['reason_codes'])}")
            st.download_button("下载本周期完整结果", data=json.dumps({**period_result, "workflow_reviews": period_reviews,
                "joint_report": frozen_report}, ensure_ascii=False, indent=2),
                               file_name=f"healthzip-{period}.json", mime="application/json")
    with st.expander("AI 解释（可选）"):
        def remember_consent():
            from healthzip.ui.health_explanation import set_network_consent

            set_network_consent(st.session_state["_review_network_consent"])
        allow = st.checkbox("允许把当前结构化证据发送至已配置 AI 服务",
                            value=bool(st.session_state.get("health_explanation_network_consent", False)),
                            key="_review_network_consent", on_change=remember_consent)
        question = st.text_input("解释问题", "请解释可用记录与仍缺少的信息。")
        render_optional_ai({"metrics": metrics}, key="review_ai_" + str(repo.path.resolve()),
                           question=question, allow_network=allow)
    from healthzip.ui.metric_evidence import render_metric_evidence
    from healthzip.ui.source_observations import render_source_observations
    observations = result.get('observations', {})
    render_source_observations(observations)
    render_metric_evidence({**metrics, **observations}, workspace=repo.path)

