"""Read the report's frozen overview before opening detailed evidence."""
from __future__ import annotations

import streamlit as st

from healthzip.workflows.coach_summary import (
    CONCISE_VERSIONS,
    action_lines,
    body_navigation,
    body_sections,
    coach_summary_for_report,
    summary_markdown,
    summary_title,
    target_headline,
)
from healthzip.workflows.muscle_judgment_reading import _text


def render_coach_summary(summary, key, navigation):
    st.subheader(summary_title(summary))
    parts = summary["parts"]
    current_format = "track_facts" in summary
    if current_format:
        _render_track_summary(summary, concise=summary.get("version") in CONCISE_VERSIONS)
    else:
        _render_historical_parts(summary)
    sections = body_sections(summary)
    for heading, readings in sections:
        if readings:
            st.markdown(f"**{heading}**")
            for reading in readings:
                message = _text(reading["statement"]) if current_format else reading["statement"]
                if reading.get("status") == "coverage":
                    st.caption(message)
                else:
                    st.write(message)
    if limitation := summary.get("declaration_limitation"):
        st.caption(limitation)
    if navigation is None:
        return
    if current_format:
        from healthzip.workflows.coach_summary import next_observation_lines

        if update := summary.get("observation_update"):
            detail = [update["statement"], *(action["statement"] for action in update["actions"])]
            _render_observation("上次关注的更新", map(_text, detail))
        title, detail = next_observation_lines(summary)
        if title:
            _render_observation(_text(title), map(_text, detail))
    else:
        _render_historical_action(summary)
    if summary.get("track_facts") or any(part.get("tracks") or part.get("signed") for part in parts):
        st.button("查看动作趋势与原组", key="coach_actions:" + key,
                  on_click=navigation.update, args=({"panel": "肌群与动作"},))
    if any(readings for _, readings in sections) or summary.get("body_details"):
        location = body_navigation(summary)
        sleep = location["coach_sleep"]
        label = "查看身体记录与配对" if "body_details" in summary else "查看配对睡眠与原组" if sleep else "查看身体记录"
        st.button(label, key=("coach_sleep:" if sleep else "coach_body:") + key,
                  on_click=navigation.update, args=(location,))


def _render_historical_parts(summary):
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


def _render_historical_action(summary):
    action = summary["primary_action"]
    if action:
        title, detail = action_lines(action)
        _render_observation(title, detail)
        if action.get("alternative"):
            with st.expander("备选动作"):
                st.write(action["alternative"])
    if summary.get("derived_from_legacy"):
        st.caption("根据已冻结报告整理。")


def _render_observation(title, detail):
    st.markdown(f"**{title}**")
    for line in detail:
        st.write(line)


def _render_track_summary(summary, *, concise):
    from healthzip.workflows.coach_summary import part_interpretation, part_tracks

    parts = summary["parts"]
    if not parts:
        _render_historical_parts(summary)
    for part in parts:
        if len(parts) > 1:
            st.markdown(f"### {_text(part['target'])}")
        if finding := part.get("main_finding"):
            st.markdown(f"**{_text(finding['headline'])}**")
        key_rows, more_rows = part_tracks(summary, part)
        if concise:
            _render_quick_tracks(key_rows)
        else:
            for track in key_rows:
                _render_track_card(track)
        if more_rows:
            with st.expander(f"查看其余 {len(more_rows)} 条动作记录"):
                for track in more_rows:
                    _render_track_card(track)
        if interpretation := part_interpretation(part):
            if concise:
                st.caption(_text(interpretation))
            else:
                st.markdown("**如何理解**")
                st.write(_text(interpretation))


def _render_quick_tracks(rows):
    if not rows:
        return
    st.markdown("\n".join(f"- **{_text(track['label'])}** · {_text(track['overview'])}" for track in rows))


def _render_track_card(track):
    # Separate cards wrap long action names and series on narrow screens.
    with st.container(border=True):
        st.markdown(f"**{_text(track['label'])}** · {_text(track['observation'])}")
        st.caption(track["dates_label"])
        if detail := track.get("condition_reading"):
            st.caption(detail)


def render_coach_track_details(summary, report, key):
    """Use the exact original locations saved with each overview fact."""
    if not (tracks := summary.get("track_facts")):
        return
    from healthzip.workflows.coach_summary import original_group_link

    st.subheader("关键动作与原组")
    for track in tracks.values():
        with st.expander(_text(track["label"])):
            st.write(track["observation"])
            st.caption(track["dates_label"])
            if condition := track.get("condition_reading"):
                st.caption(condition)
            if not track.get("series_id"):
                continue
            points = [point for point in track["points"] if point.get("record_id") and point.get("session_id") is not None]
            if not points:
                continue
            choice = st.selectbox("原组日期", range(len(points)), index=len(points) - 1,
                                  format_func=lambda index: points[index]["date"],
                                  key=f"coach_track_origin:{key}:{track['id']}")
            point = points[choice]
            if link := original_group_link(report["report_id"], track["series_id"], point):
                st.link_button(f"打开 {point['date']} 原组", link)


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
    if summary.get("version") in CONCISE_VERSIONS:
        _render_coach_body_coverage(summary)
    lead = next((row.get("fact_id") for row in summary["body"] if row.get("fact_id")), None)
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
            with st.expander(reading["statement"], expanded=summary.get("version") in CONCISE_VERSIONS and lead == reading["fact_id"]):
                st.json(fact["pairs"], expanded=False)


def _render_coach_body_coverage(summary):
    status = {"missing": "缺记录", "unpairable": "可比记录不足", "comparable_no_match": "有配对，未见明确共同变化",
              "counterexample": "有对照", "supported": "与训练变化同时出现", "supported_with_counterexample": "有共同变化及反例",
              "background_only": "可作背景观察", "recorded_unpaired": "有记录，未配对"}
    reasons = {"timing": "记录时间对不上训练", "protocol": "缺少可核实的测量口径", "reference": "同口径个人参照不足",
               "coverage": "练前可比较的场次少", "unsupported": "现有的比较规则不能用来解释这几场"}
    metrics = (summary.get("body_state") or {}).get("metrics") or {}
    with st.expander("核对各项身体数据"):
        for row in metrics.values():
            if not row.get("label"):
                continue
            label = _text(row["label"])
            result = status.get(row["status"], "可比记录不足")
            n = row.get("session_count") or 0
            refs = row.get("reference_days") or {}
            coverage = f"，可核对 {n} 场" if n else ""
            if refs.get("outside") or refs.get("within"):
                coverage += f"，{refs.get('within', 0)} 日在通常范围内，{refs.get('outside', 0)} 日偏离"
            if why := [reasons[key] for key in row.get("reasons", ()) if key in reasons]:
                coverage += "，" + "、".join(why)
            st.write(f"{label} · {result}{coverage}。")
            for fact in row.get("background_facts", ()):
                if reading := fact.get("statement") or fact.get("reading"):
                    st.caption(_text(reading))
