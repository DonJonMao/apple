"""Read the signed observation summary; details never query current actuals."""
from __future__ import annotations

import streamlit as st


def render_observation_report(repo, report, summary, key, *, original_records=None):
    from html import escape

    from healthzip.workflows.report_reading import (
        observation_action_reading,
        observation_load_label,
    )

    st.markdown('<span hidden data-hz-monthly-summary="' + escape(summary.get("version", "observation-reading-1"), quote=True)
                + '" data-hz-report-id="'
                + escape(report["report_id"], quote=True) + '" data-reading-view="'
                + escape((report.get("reading_view") or {}).get("version", "legacy"), quote=True) + '"></span>', unsafe_allow_html=True)
    st.caption(f"{report.get('report_month') or summary['window']['start'][:7]} 月报 · "
               f"实际训练记录截至 {summary.get('last_training_date') or '暂无记录'}")
    st.markdown("### 本月判断")
    first = True
    multi_target = len(summary["targets"]) > 1
    for target in summary["targets"]:
        st.write(target["label"])
        overview = target["findings"][:1] if multi_target else target["findings"]
        for line in overview:
            if first:
                st.markdown('<div data-hz-monthly-first-finding="true">' + escape(line) + '</div>', unsafe_allow_html=True)
                first = False
            else:
                st.write(line)
        if multi_target and len(target["findings"]) > 1:
            with st.expander(target["label"] + "的其他动作变化与范围"):
                for line in target["findings"][1:]:
                    st.write(line)
                st.caption(target["limitation"])
        else:
            st.caption(target["limitation"])
    if not summary["targets"]:
        st.write("本月没有相关实际记录；已有历史记录另列，不据此判断没有训练。")
    counts = summary["coverage"]
    st.caption(f"本期 {counts['sessions']} 场、{counts['recorded_work_sets']} 个已记录工作组；不是局部肌肉有效组计数。")
    st.markdown("### 身体背景")
    for line in summary["body"]:
        st.write(line)
    if not summary["body"]:
        st.write("没有足以配对的身体记录，缺失不等于状态正常。")
    st.markdown("### 下一步")
    for line in (summary.get("overall_review") or {}).get("reading", ()):
        st.write(line)
    for action in summary["actions"]:
        st.write(observation_action_reading(action))
    if summary["actions"]:
        st.write("当天感受接近平常、无相关不适且热身无明显异常时，按现有计划和规则观察；"
                 "明显疲劳或热身异常时使用已有调整规则，没有合法数值候选就不给减量比例。"
                 "动作不适时不为复测继续该任务；状态未知先核对，本场未安排则继续待观察。")
        st.caption("各动作分别更新：回升增加回升事实，持平不等于恢复，继续减少增加下行记录；单次变化不能确定原因。")
    with st.expander("关键记录与实际 RIR"):
        records = summary.get("records", ())
        if "records" not in summary:
            if st.button("读取关键记录", key=key + ":read_key_records"):
                st.session_state[key + ":key_records_open"] = True
            if st.session_state.get(key + ":key_records_open") and repo is not None:
                from healthzip.workflows.report_objects import read_multi_period

                records = read_multi_period(repo, report, fields=("observation_summary",))["observation_summary"]["records"]
        st.dataframe([{"日期": p["date"], "动作": p["exercise"], "工作组位": p["set_position"],
                       "负荷": observation_load_label(p), "实际值": p["value"],
                       "自报RIR": p["rir"]} for p in records], hide_index=True, width="stretch")
    if repo is not None and summary["actions"]:
        if st.button("核对关注动作的冻结原组", key=key + ":observation_originals"):
            st.session_state[key + ":observation_originals_open"] = True
        if st.session_state.get(key + ":observation_originals_open"):
            from healthzip.ui.review_page import _render_selected_training_sets
            from healthzip.workflows.report_objects import read_multi_period

            options = {a["baseline"]["id"]: a for a in summary["actions"]}
            chosen = st.selectbox("关注动作原组", list(options),
                                  format_func=lambda identity: options[identity]["exercise"] + " · " + options[identity]["baseline"]["date"],
                                  key=key + ":observation_original")
            action = options[chosen]
            baseline = action["baseline"]
            frozen = read_multi_period(repo, report, fields=("raw_training_records",))
            rows = [r for r in frozen.get("raw_training_records", ()) if str(r.get("set_uuid")) == chosen
                    and r.get("revision") == baseline["revision"]]
            st.caption(f"原组修订 {baseline['revision']} · {chosen}")
            _render_selected_training_sets({"session_id": baseline["session_id"], "date": baseline["date"],
                                            "timezone": summary["window"]["timezone"]}, rows, report["report_id"])
    judgments = report.get("muscle_judgments") or []
    if repo is not None and judgments:
        from healthzip.ui.muscle_judgment import render_report_judgments

        with st.expander("综合解释与依据"):
            render_report_judgments(repo, report, key + ":model")
    if original_records:
        original_records()
    with st.expander("完整证据与计算口径"):
        if st.button("查看完整证据与计算口径", key=key + ":read_full_evidence"):
            st.session_state[key + ":full_evidence_open"] = True
        if st.session_state.get(key + ":full_evidence_open"):
            content = report["markdown"].partition("<summary>完整证据、逐组记录与计算口径</summary>")[2]
            st.markdown(content.removesuffix("</details>") if content else report["markdown"])
    st.caption("报告及导出为签发时的冻结内容；新实绩更新新的报告或练前回顾。")
    if previous := report.get("preceding_fact_report_id"):
        from urllib.parse import urlencode

        st.link_button("查看先行保存的事实版", "?" + urlencode({"workspace": "review", "report": previous}))
