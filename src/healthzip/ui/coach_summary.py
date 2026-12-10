"""Read the report's frozen overview before opening detailed evidence."""
from __future__ import annotations

import streamlit as st

from healthzip.workflows.coach_summary import (
    action_lines,
    body_navigation,
    body_sections,
    coach_summary_for_report,
    summary_markdown,
    summary_title,
    target_headline,
)


def render_coach_summary(summary, key, navigation):
    st.subheader(summary_title(summary))
    parts = summary["parts"]
    if not parts:
        st.write("本期缺少可明确归属的部位表现记录。")
        for item in summary.get("unattributed_facts", ()):
            st.write(item)
    elif len(parts) == 1:
        part = parts[0]
        st.markdown(f"**{target_headline(part)}**")
        st.write(part["scope"] + part["facts"])
    else:
        st.table([{"部位": part["target"], "本期状态": part["direction"],
                   "决定性事实": part["scope"] + part["facts"]} for part in parts[:4]])
        if len(parts) > 4:
            with st.expander(f"查看其余 {len(parts) - 4} 个部位"):
                st.table([{"部位": part["target"], "本期状态": part["direction"],
                           "决定性事实": part["scope"] + part["facts"]} for part in parts[4:]])
    sections = body_sections(summary)
    for heading, readings in sections:
        if readings:
            st.markdown(f"**{heading}**")
            for reading in readings:
                st.write(reading["statement"])
    if limitation := summary.get("declaration_limitation"):
        st.caption(limitation)
    if navigation is None:
        return
    action = summary["primary_action"]
    if action:
        title, detail = action_lines(action)
        st.markdown(f"**{title}**")
        for line in detail:
            st.write(line)
        if action.get("alternative"):
            with st.expander("备选动作"):
                st.write(action["alternative"])
    if summary.get("derived_from_legacy"):
        st.caption("根据已冻结报告整理。")
    if any(part["tracks"] or part["signed"] for part in parts):
        st.button("查看动作趋势与原组", key="coach_actions:" + key,
                  on_click=navigation.update, args=({"panel": "肌群与动作"},))
    if any(readings for _, readings in sections) or summary.get("body_details"):
        location = body_navigation(summary)
        sleep = location["coach_sleep"]
        label = "查看身体记录与配对" if "body_details" in summary else "查看配对睡眠与原组" if sleep else "查看身体记录"
        st.button(label, key=("coach_sleep:" if sleep else "coach_body:") + key,
                  on_click=navigation.update, args=(location,))


def render_report_downloads(repo, report, key, *, summary=None, legacy_label="下载这份复盘",
                            evidence_label="下载完整证据 Markdown"):
    if summary is None:
        summary = coach_summary_for_report(repo, report)
    if summary:
        st.download_button("下载简报 Markdown", summary_markdown(summary, report["report_id"]),
                           file_name=f"healthzip-{report['period']}-brief.md", mime="text/markdown",
                           key="coach_brief:" + key, on_click="ignore")
        if "coach_summary" in report:
            legacy_label = evidence_label
    st.download_button(legacy_label, report["markdown"], file_name=f"healthzip-{report['period']}.md",
                       mime="text/markdown", key="frozen_markdown:" + key, on_click="ignore")


def render_body_signals(repo, report):
    from healthzip.workflows.coach_summary import body_signal_readings
    from healthzip.workflows.report_objects import read_multi_period

    deviations = read_multi_period(repo, report, fields=("body_deviations",)).get("body_deviations")
    if not deviations:
        return
    st.subheader("与个人通常范围比较")
    st.caption("按同来源、同协议的前序有效日比较。")
    signals = body_signal_readings(deviations, collapse_by_metric=False)
    for signal in signals:
        st.write(signal["statement"])
        with st.expander("核对指标来源与原始读数"):
            for fact_id in signal["daily_fact_ids"]:
                day = deviations["daily_facts"][fact_id]
                st.write(day["date"])
                st.json(day["records"], expanded=False)
    for item in deviations["metrics"].values():
        st.caption(f"{item['label']} · {item['observed_valid_local_days']} 个有效日，"
                   f"{item['assessable_local_days']} 日有足够同口径参照。")


def render_coach_body_pairs(repo, report, summary):
    from healthzip.workflows.report_objects import read_muscle_judgment

    if "body_details" not in summary:
        return
    targets = {}
    for reading in [*summary["body"], *summary["body_details"]]:
        if reading.get("sleep_fact_id") or not reading.get("fact_id"):
            continue
        target = reading["target_id"]
        if target not in targets:
            entry = read_muscle_judgment(repo, report, target)
            targets[target] = {row["fact_id"]: row for row in [*(entry.get("body_observations") or ()),
                                                             *(entry.get("body_relationships") or ())]}
        if fact := targets[target].get(reading["fact_id"]):
            with st.expander(reading["statement"]):
                st.json(fact["pairs"], expanded=False)
