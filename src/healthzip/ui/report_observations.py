"""Read the signed observation summary; details never query current actuals."""
from __future__ import annotations

from collections import Counter
from html import escape
from urllib.parse import urlencode

import streamlit as st

from healthzip.analytics.display_format import local_timestamp
from healthzip.science.contracts import canonical_hash
from healthzip.workflows.monthly_facts import VERSION, resolve_route, route_for
from healthzip.workflows.report_reading import (
    number,
    observation_action_reading,
    observation_load_label,
    outcome_unit_label,
    record_sections,
    rir_label,
)
from healthzip.workflows.report_versions import observation_generation


def render_observation_report(repo, report, summary, key, *, original_records=None):
    if summary.get("brief"):
        _brief(report, summary)
        _details(repo, report, summary, key)
        if repo is not None and summary.get("action_groups"):
            from healthzip.ui.review_page import _render_focus_records, _render_multi_period_chart

            with st.expander("其他轨迹与原场次"):
                _render_multi_period_chart(report["multi_period"], key, repo=repo, report=report)
                st.write(report["multi_period"]["focus"])
                _render_focus_records(repo, report, key)
    else:
        _legacy(repo, report, summary, key)
    _appendix(repo, report, key, original_records)


def _legacy(repo, report, summary, key):
    from healthzip.workflows.report_reading import _legacy_load_label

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
                       "负荷": _legacy_load_label(p), "实际值": p["value"],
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


def _appendix(repo, report, key, original_records):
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
        st.link_button("查看先行保存的事实版", "?" + urlencode({"workspace": "review", "report": previous}))


def _report_url(report, finding=None):
    query = {"workspace": "review", "report": report["report_id"]}
    if finding is not None:
        query["finding"] = finding
    return "?" + urlencode(query)


def _anchor(report, finding, label):
    return (f'<a class="hz-observation-link" target="_self" href="{escape(_report_url(report, finding))}">'
            f'{escape(label)}</a>')


def _fact_anchor(report, doc, key, text):
    if not key:
        return escape(text)
    selection = route_for(report["report_id"], doc, key)
    url = escape(_report_url(report, selection))
    return (f'<a class="hz-observation-claim" target="_self" data-hz-fact="{key}" '
            f'href="{url}">{escape(text)}</a>')


def _backgrounds(report, summary):
    """Separate report-bound routes keep normal history out of the alert picker."""
    for part in summary.get("next_checks", ()):
        for track in part["tracks"]:
            prior = track.get("background")
            if prior:
                yield "background-" + canonical_hash([report["report_id"], track]), track, prior


def _claim_links(report, summary, role):
    if doc := summary.get("month_document"):
        return "".join(_fact_anchor(report, doc, part["fact_id"], part["text"])
                       for part in doc["layout"][role])
    if role == "action" and "next_checks" in summary:
        claims = iter(i for i, c in enumerate(summary["brief_claims"]) if c["role"] == role)
        return "".join(_anchor(report, f"claim-{next(claims)}", p["text"]) if p["tracks"]
                       else escape(p["text"]) for p in summary["next_checks"])
    return _historical_links(report, summary, role)


def _historical_links(report, summary, role):
    """Pre-document editions and weekly readings used positional links."""
    line = summary["brief"][role]
    spans = []
    for index, claim in enumerate(summary.get("brief_claims", ())):
        if claim["role"] != role or not claim["text"]:
            continue
        start = line.find(claim["text"])
        while start >= 0 and any(a <= start < b for a, b, *_ in spans):
            start = line.find(claim["text"], start + 1)
        if start >= 0:
            spans.append((start, start + len(claim["text"]), index, claim["evidence"]))
    if not any(e and e != summary["brief_links"][role] for _, _, _, e in spans):
        return _anchor(report, role, line)
    fragments, offset = [], 0
    for start, end, index, links in sorted(spans):
        if start < offset:
            continue
        fragments.append(escape(line[offset:start]))
        text = escape(line[start:end])
        if links:
            url = escape(_report_url(report, f"claim-{index}"))
            text = f'<a class="hz-observation-claim" target="_self" href="{url}">{text}</a>'
        fragments.append(text)
        offset = end
    fragments.append(escape(line[offset:]))
    label = {"body": "看配对", "finding": "看原组", "action": "看依据"}[role]
    fragments.append(f'<a class="hz-observation-link" target="_self" aria-label="{label}" '
                     f'href="{escape(_report_url(report, role))}"></a>')
    return "".join(fragments)


def _brief(report, summary, *, preview=False):
    """One signed first screen, also used while the explanation is pending."""
    from .report_graph import render_graph

    try:
        generation = observation_generation(summary.get("version"))
    except ValueError:
        st.warning("无法识别本版复盘，请查看签发原文。")
        return
    chart = render_graph(report, summary, preview=preview)
    brief = summary["brief"]
    month = report.get("report_month") or summary["window"]["start"][:7]
    until = summary.get("last_training_date")
    last = f"实绩截至 {until}" if until else "本月暂无实绩"
    if not until and generation >= 10:
        last = "本月暂无已完成力量工作组"
    meta = summary.get("period_label") or (month + " 月报　·　" + last)
    version = (report.get("reading_view") or {}).get("version", "legacy")
    identity = "data-hz-fact-preview" if preview else "data-hz-report-id"
    roles = ({role for role, links in summary["brief_links"].items() if links}
             if "brief_links" in summary else {e["role"] for e in summary["evidence"] if e["refs"]})

    def content(role):
        line = brief[role]
        if preview and summary.get("month_document"):
            return escape(line)
        return _claim_links(report, summary, role) if role in roles or summary.get("month_document") else escape(line)

    # Only escaped, signed strings are interpolated. The group links are also
    # ordinary keyboard-accessible URLs to the exact frozen version.
    marker = "" if chart else (f'data-hz-monthly-summary="{escape(summary["version"])}" '
                                f'{identity}="{escape(report["report_id"])}" data-reading-view="{escape(version)}"')
    original = (
        f'<article class="hz-month" {marker}>'
        f'<div class="hz-month-meta">{escape(meta)}</div>'
        f'<h2 data-hz-monthly-first-finding="true" data-hz-brief="finding">{content("finding")}</h2>'
        f'<p data-hz-brief="body">{content("body")}</p>'
        '<section><h3>下一步</h3>'
        f'<p data-hz-brief="action">{content("action")}</p>'
        f'<p data-hz-brief="safety">{escape(brief["safety"])}</p></section>'
        f'<p data-hz-brief="update">{escape(brief["update"])}</p>'
        '</article>')
    if chart:
        original = '<details class="hz-signed-text"><summary>阅读签发原文与逐句依据</summary>' + original + '</details>'
    st.markdown(original, unsafe_allow_html=True)
    if summary.get("workout_only") or (summary.get("overview") or {}).get("gaps"):
        label = "到训练页记录工作组" if summary.get("workout_only") else "到训练页核对动作条件"
        st.markdown(f'<a href="?workspace=strength" target="_self">{label}</a>', unsafe_allow_html=True)
    if summary.get("unplotted"):
        with st.expander(summary["overview"]["extent"]):
            for item in summary["unplotted"]:
                st.text(f"{item['at']} · {item['exercise']} · {item['actual']} · {item['reason']}")
                st.text(f"原组 {item['id']} · 修订 {item['revision']} · 实例 {item['instance']}")
    # Include originals for text-only reports and attempts without a completed
    # series. The immutable record is sufficient, including after a correction.
    if generation >= 9 and summary.get("stopped_sets"):
        with st.expander("中止尝试与原组修订"):
            for item in summary["stopped_sets"]:
                st.text(f"{item['date']} {item['local_time']} · {item['exercise']} · {item['status']}")
                if "actual_label" in item:
                    st.text(f"第 {item['set_position']} 组 · {observation_load_label(item)} · {item['actual_label']} · 自报 RIR {rir_label(item)}")
                st.text(f"原组 {item['id']} · 修订 {item['revision']} · 实例 {item['session_exercise_id']}")


def render_fact_preview(preview, *, pending):
    """The immutable fact report stays usable after an explanation failure."""
    status = "事实版已保存，正在生成综合解释。" if pending else "综合解释未完成，已保存的事实版仍可阅读和下载。"
    st.markdown(f'<div role="status" aria-live="polite">{status}</div>', unsafe_allow_html=True)
    summary = (preview.get("multi_period") or {}).get("observation_summary") or {}
    if summary.get("brief"):
        _brief(preview, summary, preview=True)
    else:
        for line in (preview.get("reading_view") or {}).get("findings", ()):
            st.write(line)
    st.link_button("打开已保存的事实版", _report_url(preview))
    st.download_button("下载已保存的事实版", preview["markdown"], file_name="healthzip-facts.md",
                       mime="text/markdown", on_click="ignore")


def _value(row):
    if row.get("value") is None:
        return "未记录"
    return number(row["value"]) + " " + outcome_unit_label(row["unit"])


def _point_label(row, *, document=False):
    name = row.get("display_exercise") or row["exercise"]
    if document:
        side = {"left":"左侧","right":"右侧"}.get(row.get("side"))
        name = " · ".join(filter(None, (row["exercise"], side)))
    return (f"{row['date']} {row['local_time']} · {name} · 第 {row['set_position']} 组"
            f" · {observation_load_label(row)} · {_value(row)}")


def _records(repo, report, summary):
    if "records" in summary:
        return summary["records"]
    from healthzip.workflows.report_objects import read_multi_period

    return read_multi_period(repo, report, fields=("observation_summary",))["observation_summary"]["records"]


def _chart(points, key):
    """Plot signed point times. Markers do not imply continuity across gaps."""
    import plotly.graph_objects as go

    if not points:
        return
    labels = [p["date"][5:] + " " + p["local_time"] for p in points]
    figure = go.Figure(go.Scatter(x=[p["date"] + "T" + p["local_time"] for p in points], y=[p["value"] for p in points],
                       mode="markers", marker={"color": "#128779", "size": 9}, text=labels,
                       hovertemplate="%{text} · %{y}<extra></extra>"))
    figure.update_layout(height=205, margin={"l": 8, "t": 8, "b": 8, "r": 8},
                         yaxis_title=outcome_unit_label(points[0]["unit"]),
                         xaxis={"tickformat": "%m/%d", "nticks": 5})
    st.plotly_chart(figure, theme=None, key=key, config={"displayModeBar": False, "scrollZoom": False})


def _details(repo, report, summary, key):
    coverage = summary["coverage"]
    count = f"{coverage['sessions']} 场 · {coverage['recorded_work_sets']} 个已记录工作组"
    if nights := coverage.get("distinct_main_sleep_nights"):
        count += f" · {nights} 个主睡眠夜"
    targets = [*summary["targets"], *summary.get("action_groups", ())]
    if targets:
        if summary.get("comparison_sleep_nights"):
            count += f"。首屏对照共用 {summary['comparison_sleep_nights']} 个主睡眠夜，同晚只计一次"
        st.caption(count + "。工作组数不能直接换算为局部有效组，也不能说明耐受情况。")
    if summary.get("action_groups"):
        st.caption("未确认部位的训练按动作展示。可点「看原组」确认部位，不填也能记录和复盘。")
    findings = {(item.get("target_id"), item.get("series_id")): i
                for i, item in enumerate(summary["evidence"]) if item["role"] == "finding" and not item.get("claim_only")}
    records = None
    for n, target in enumerate(targets):
        title = (target["label"] + " · 展开上次实绩、周内与上周同期对照" if summary.get("period") == "week"
                 else target.get("headline") or (target["label"] + " · 动作变化和对照条件"))
        panel = st.expander(title, key=f"{key}:muscle:{n}", on_change="rerun")
        if not panel.open:
            continue
        with panel:
            st.write(target["conclusion"])
            st.caption(target["limitation"])
            if records is None:
                records = _records(repo, report, summary)
            for index, (series, line) in enumerate(zip(target["series_ids"], target["findings"], strict=True)):
                identifier = findings[(target["target_id"], series)]
                st.write(line)
                refs = set(summary["evidence"][identifier]["refs"])
                points = [p for p in records if p["series_id"] == series and p["id"] in refs]
                _chart(sorted(points, key=lambda p: (p["date"], p["local_time"])), f"{key}:curve:{n}:{index}")
                if doc := summary.get("month_document"):
                    identifier = route_for(report["report_id"], doc, doc["evidence"][identifier])
                st.markdown(_anchor(report, identifier, "核对这个动作的原组和修订"), unsafe_allow_html=True)
    if summary["body"]:
        with st.expander("身体证据与反例"):
            doc = summary.get("month_document")
            readings = (summary.get("body_review") or {}).get("readings", []) if doc else []
            for line in summary["body"][:-len(readings)] if readings else summary["body"]:
                st.write(line)
            for row in readings:
                st.write(row["text"])
                for index in row.get("evidence", ()) if len(row.get("evidence", ())) <= 2 else ():
                    st.markdown(_fact_anchor(report, doc, doc["evidence"][index],
                                             summary["evidence"][index]["text"]), unsafe_allow_html=True)
            if doc and doc.get("body_groups"):
                titles = {"sleep": "全部睡眠对照", "falls": "有睡眠对照的回落", "joint": "睡眠与心率共同对照",
                          "latest": "摘要最近一对睡眠", "counterexamples": "摘要睡眠反例"}
                anchors = []
                for name, title in titles.items():
                    if group := doc["body_groups"].get(name):
                        count = len(doc["facts"][group]["sources"]) // (2 if name == "joint" else 1)
                        anchors.append(_anchor(report, route_for(report["report_id"], doc, group),
                                               f"{title} · {count} 对"))
                st.markdown("　".join(anchors), unsafe_allow_html=True)
            for line in (summary.get("overall_review") or {}).get("reading", ()):
                st.write(line)
            if any(item["role"] == "body" for item in summary["evidence"]):
                selection = (route_for(report["report_id"], doc, doc["all"]["body"]) if doc else
                             "all-body" if "brief_links" in summary else "body")
                st.markdown(_anchor(report, selection, "核对配对两场的身体记录"), unsafe_allow_html=True)
    statements = dict.fromkeys(item["statement"] for receipt in (report.get("sleep_strength_evidence") or {}).values()
                               for item in (receipt or {}).get("statements", ()) if item.get("statement"))
    multi = report.get("multi_period") or {}
    has_pairs = summary.get("action_groups") and any(
        ((multi.get(name) or {}).get("value") or {}).get("groups")
        for name in ("sleep_strength", "sleep_strength_current"))
    if (statements or has_pairs) and repo is not None:
        from healthzip.ui.review_page import _render_sleep_strength_observations

        with st.expander("睡眠研究的适用范围与原始引证"):
            for statement in statements:
                st.write(statement)
            _render_sleep_strength_observations(repo, report, report["multi_period"], key)
    if summary["actions"]:
        actions = st.expander("计划、执行与后续复核", key=key + ":plans", on_change="rerun")
        if actions.open:
            with actions:
                _actions(summary)
    if summary.get("record_count") or summary.get("records"):
        table = st.expander("关键记录与实际 RIR", key=key + ":key_records", on_change="rerun")
        if table.open:
            with table:
                st.caption("RIR 表示自报还能做几次。表内保留原工作组位和负荷口径，可横向滚动。")
                if records is None:
                    records = _records(repo, report, summary)
                for label, group in record_sections(records):
                    if label != "关键记录":
                        st.markdown(f"**{label} · {len(group)} 组**")
                    st.dataframe([{"日期与时刻": p["date"] + " " + p["local_time"], "动作": p["display_exercise"],
                                   "实际值": _value(p), "工作组位": p["set_position"], "负荷": observation_load_label(p),
                                   "自报 RIR": rir_label(p), "修订": p["revision"]} for p in group],
                                 hide_index=True, width="stretch")
                doc = summary.get("month_document")
                selection = (route_for(report["report_id"], doc, doc["all"]["finding"]) if doc else
                             "all-finding" if "brief_links" in summary else "finding")
                st.markdown(_anchor(report, selection, "逐组核对原始记录"), unsafe_allow_html=True)


def _actions(summary):
    for action in summary["actions"]:
        st.write(observation_action_reading(action))
        if plan := action.get("plan"):
            with st.expander(f"{action['exercise']} · 计划与原组条件"):
                st.json({"已选计划": plan, "基线": action["baseline"],
                         "原组条件": action.get("comparison_condition")}, expanded=False)
        if prior := action.get("prior_observation"):
            if prior.get("kind") in {"week", "month"}:
                st.markdown(_anchor({"report_id": prior["source_id"]}, None, "查看上一次签发的报告"),
                            unsafe_allow_html=True)
            with st.expander(f"{action['exercise']} · 此前依据和新记录"):
                new = action.get("new_actuals") or (action.get("followup") or {}).get("points") or []
                revision = (action.get("baseline_revision_change") or {}).get("current")
                for label, row in [("上次签发", prior["baseline"]), ("本次订正", revision),
                                   *(("新增实绩", point) for point in new)]:
                    if row:
                        stamp = (local_timestamp(row["occurred_at"], summary["window"]["timezone"])
                                 if row.get("occurred_at") else row["date"])
                        st.write(f"{label} · {stamp} · {_value(row)} · 修订 {row['revision']}")
                        st.caption(f"原组 {row['id']}")
                st.json({"上次依据": prior["baseline"], "订正": revision, "本期新增": new}, expanded=False)


def _body_originals(point, location, zone):
    shown = False
    for row in [*(point.get("sleep") or ()), *(point.get("physiology") or ())]:
        refs = row.get("record_refs") or [row.get("record_ref")]
        if "body_refs" in location and (refs != location["body_refs"]
                or location["metric"] != row.get("metric", "main_sleep_minutes")):
            continue
        shown = True
        when = row.get("ended_at") or row.get("observed_at")
        stamp = local_timestamp(when, zone) if when else "时刻未记录"
        available = local_timestamp(row["available_at"], zone) if row.get("available_at") else "未知"
        if "minutes" in row:
            value = f"主睡眠 {number(row['minutes'])} 分钟"
        else:
            metric = {"resting_heart_rate_bpm": "静息心率", "hrv_sdnn_ms": "SDNN"}.get(row.get("metric"), "身体记录")
            value = f"{metric} {number(row['value'])} {row.get('unit') or ''}"
        protocol = row.get("protocol") or row.get("source_protocol") or ()
        source = " / ".join(str(field or "未记录") for field in protocol) or "来源与协议未记录"
        st.write(f"{value} · {stamp}")
        st.caption(f"到达 {available} · {source} · " + "、".join(map(str, refs)))
        with st.expander(f"{value} · 来源与修订"):
            st.json(row, expanded=True)
    if not shown:
        st.warning("未找到这条配对使用的身体记录，请核对完整证据。")


def _confirm_target(repo, point, key):
    """Resolve live identity only on request. No edits to the historical report."""
    from healthzip.training.service import TrainingService

    state_key = f"{key}:confirm:{point['id']}:{point['revision']}"
    panel = st.expander("确认部位（可选）", key=state_key, on_change="rerun")
    if not panel.open:
        return
    with panel:
        _edit_target(TrainingService(repo), point)


def _edit_target(service, point):
    from healthzip.training.semantics import TrainingError
    from healthzip.ui.training_workbench import _target_attribution_editor

    try:
        live = service.get_set(point["id"])
    except TrainingError:
        live = {}
    if (live.get("revision") != point["revision"] or live.get("deleted_at")
            or live.get("session_exercise_id") != point["session_exercise_id"]
            or str(live.get("session_id")) != str(point["session_id"])):
        st.warning("这份报告签发后原组已有变化，请先核对当前记录。")
        return
    _target_attribution_editor(service, live, confirmation_only=True)


def _selected_fact(records, report, summary, selection):
    """Resolve document addresses independently of page order and link text."""
    doc = summary["month_document"]
    if doc.get("version") != VERSION:
        return [], None
    key = resolve_route(report["report_id"], doc, selection)
    if not key:
        return [], None
    fact = doc["facts"][key]
    role = fact["role"]
    part = next((p for p in doc["layout"][role] if p["fact_id"] == key), None)
    ids = {i: n for n, i in enumerate(doc["evidence"])}
    if role == "body":
        keys = [key] if fact["kind"] == "body_pair" else fact["sources"]
        selected = []
        for child in keys:
            item = doc["facts"][child]
            evidence = summary["evidence"][ids[child]]
            observations = []
            for pos, ref in enumerate(item["refs"]):
                observations.append(dict(record_ref=ref, session_id=records[ref]["session_id"], metric=evidence["metric"],
                    revision=evidence["revisions"][pos], body_refs=evidence["body_refs"][pos],
                    body_revisions=evidence["body_revisions"][pos]))
            selected.append(dict(statement=evidence["text"], observation_role=role, observations=observations,
                                 source_protocol=evidence.get("source_protocol")))
        return selected, part
    locations = []
    for ref in fact["refs"]:
        p = records[ref]
        locations.append(dict(record_ref=ref, session_id=p["session_id"], date=p["date"], revision=p["revision"],
                              target_id=None if ref in doc["ordinary"] else True))
    label = summary["evidence"][ids[key]]["text"] if key in ids else ""
    return [dict(statement=label, observations=locations, observation_role=role)], part


def _distinct_options(options, label):
    """Streamlit resolves formatted options by text. Equal captions need distinct addresses."""
    captions = {key: label(key) for key in options}
    counts = Counter(captions.values())
    return {key: caption if counts[caption] == 1 else f"第 {i} 项 · {caption}"
            for i, (key, caption) in enumerate(captions.items(), 1)}


def render_evidence(repo, report, key, selection):
    """Resolve only signed links and records of the requested report."""
    from healthzip.ui.review_page import _render_selected_training_sets
    from healthzip.workflows.report_objects import read_multi_period

    summary = report["multi_period"]["observation_summary"]
    links = [link for link in report.get("finding_links", ()) if link.get("observation_role")]
    by_category = selection in {"finding", "body", "action"}
    label = "周报" if summary.get("period") == "week" else "月报"
    st.markdown(_anchor(report, None, f"← 返回{label}概览"), unsafe_allow_html=True)
    claim = None
    index_text = selection.removeprefix("claim-")
    points = {p["id"]: p for p in _records(repo, report, summary)}
    for bucket in ("reference_records", "stopped_sets"):
        points.update((p["id"], p) for p in summary.get(bucket, ()))
    if selection.startswith("background-"):
        selected = []
        for route, _, prior in _backgrounds(report, summary):
            if selection == route:
                claim = {"text": "背景 · 正常记录，与受限原组分开核对。"}
                selected.append(dict(statement=claim["text"], observation_role="action", observations=[
                    dict(record_ref=u, session_id=points[u]["session_id"], date=points[u]["date"], revision=rev)
                    for u, rev in zip(prior["refs"], prior["revisions"], strict=True)
                ]))
    elif "month_document" in summary:
        selected, claim = _selected_fact(points, report, summary, selection)
    elif (selection.startswith("claim-") and index_text.isascii() and index_text.isdecimal()
            and len(index_text) <= 8 and int(index_text) < len(summary.get("brief_claims", ()))):
        claim = summary["brief_claims"][int(index_text)]
        selected = [links[i] for i in claim["evidence"]
                    if 0 <= i < len(links) and links[i]["observation_role"] == claim["role"]]
    elif by_category and "brief_links" in summary:
        selected = [links[index] for index in summary["brief_links"].get(selection, ())
                    if 0 <= index < len(links) and links[index]["observation_role"] == selection]
    elif by_category or selection in ("all-finding", "all-body"):
        selected = [link for link in links if link["observation_role"] == selection.removeprefix("all-")]
    elif selection.isascii() and selection.isdecimal() and len(selection) <= 8 and int(selection) < len(links):
        selected = [links[int(selection)]]
    else:
        selected = []
    if not selected:
        st.info(f"这份{label}没有保存所选结论的原始依据。")
        return
    role = selected[0]["observation_role"]
    st.subheader({"finding": "动作实绩", "body": "身体配对与反例", "action": "观察依据"}[role])
    if claim:
        st.write(claim["text"])
    elif by_category:
        st.write(summary["brief"][role])

    protocols = {source: i for i, source in enumerate(
        dict.fromkeys(tuple(s.get("source_protocol") or ()) for s in selected), 1)}

    def label(index):
        if role == "body":
            statement = selected[index]["statement"]
            source = selected[index].get("source_protocol")
            prefix = detail = ""
            if source and len(protocols) > 1:
                prefix = f"来源 {protocols[tuple(source)]} · "
                detail = "".join(f"{field} · " for field in source[:2] if field)
            if not (summary.get("month_document") or {}).get("body_groups"):
                return prefix + detail + statement
            first, last = selected[index]["observations"]
            a, b = points[first["record_ref"]], points[last["record_ref"]]
            metric = {"main_sleep_minutes": "睡眠", "resting_heart_rate_bpm": "心率",
                      "hrv_sdnn_ms": "SDNN"}.get(first["metric"], "身体")
            dates = f"{a['date'][5:]}→{b['date'][5:]}"
            slot = f"第 {a['set_position']} 组" if a["set_position"] else "组位待核"
            return f"{prefix}{dates} · {slot} · {metric} · {detail}{observation_load_label(a)} · {statement}"
        locations = selected[index]["observations"]
        point = points[locations[0]["record_ref"]]
        name = point["display_exercise"] + f" · 第 {point['set_position']} 组"
        # Actions open at their newest signed group. A date range still
        # reads from the earliest to the latest date, independent of menu order.
        dates = [entry["date"] for entry in locations]
        offset = 5 if min(dates)[:4] == max(dates)[:4] else 0
        start, end = min(dates)[offset:], max(dates)[offset:]
        return f"{name} · {start}" if start == end else f"{name} · {start} 至 {end}"

    if len(selected) > 1:
        labels = _distinct_options(range(len(selected)), label)
        chosen = st.selectbox("选择要核对的结论", range(len(selected)),
                              format_func=labels.__getitem__, key=f"{key}:finding:{selection}")
    else:
        chosen = 0
    link = selected[chosen]
    if role != "action" and link["statement"]:
        st.write(link["statement"])
    locations = {item["record_ref"]: item for item in link["observations"]}
    evidence = [points[ref] for ref in locations]
    varied_slots = len({p["set_position"] for p in evidence}) > 1
    varied_equipment = len({p.get("equipment_instance_id") for p in evidence}) > 1

    def point_option(ref):
        point = points[ref]
        label = _point_label(point, document="month_document" in summary)
        if "month_document" in summary:
            # Put the fields that distinguish these particular choices first on narrow screens.
            mark = (summary.get("graph") or {}).get("marks", {}).get(ref, {})
            device = mark.get("device_label") or str(point.get("equipment_instance_id") or "器械未记")
            hints = [f"第 {point['set_position']} 组" if varied_slots else "", device if varied_equipment else ""]
            label = " · ".join(filter(None, [*hints, label, f"修订 {point['revision']}", ref[:8]]))
        return label

    options = _distinct_options(locations, point_option)
    reference = st.selectbox("核对原组的日期与时刻", list(locations), format_func=options.__getitem__,
                             key=f"{key}:record:{selection}:{chosen}")
    point = points[reference]
    location = locations[reference]
    if role == "action":
        for route, track, prior in _backgrounds(report, summary):
            if reference in track["refs"]:
                label = f"另看背景 · {prior['dates'][0]} 第 {prior['position']} 组正常记录"
                st.markdown(_anchor(report, route, label), unsafe_allow_html=True)
    frozen = read_multi_period(repo, report, fields=("raw_training_records",))
    rows = [row for row in frozen.get("raw_training_records", ())
            if row.get("set_uuid") == reference and row.get("revision") == point["revision"] == location["revision"]
            and str(row.get("session_id")) == str(point["session_id"])
            and str(point["session_id"]) == str(location.get("session_id", point["session_id"]))]
    if len(rows) != 1:
        st.warning("无法匹配所选原组的签发修订，请从完整证据核对。")
        return
    zone = summary["window"]["timezone"]
    st.write(_point_label(point, document="month_document" in summary))
    st.caption(f"原组修订 {point['revision']} · {reference}")
    order = point.get("exercise_position")
    rest = point.get("rest_seconds")
    context = f"动作顺序第 {order + 1} 项" if order is not None else "动作顺序未记录"
    if point.get("prior_completed_work_sets") is not None:
        context += f" · 此前已完成 {point['prior_completed_work_sets']} 个工作组"
    context += f" · 实际休息 {number(rest)} 秒" if rest is not None else " · 实际休息未记录"
    st.caption(context)
    if not point.get("comparison_eligible"):
        st.caption("此组的比较条件受限。原始记录保留，不用于直接判断升降。")
    _render_selected_training_sets({**point, "timezone": zone}, rows, report["report_id"])
    if ("target_id" in location and location["target_id"] is None
            and point["phase"] == "in_period" and summary.get("action_groups")):
        _confirm_target(repo, point, key)
    if role == "body":
        for item in evidence:
            if "month_document" not in summary or item["id"] != reference:
                st.write(_point_label(item, document="month_document" in summary))
            _body_originals(item, locations[item["id"]], zone)
    else:
        related = [a for a in summary["actions"] if a["baseline"]["id"] in locations
                   and (role == "action" or a.get("prior_observation"))]
        _actions({**summary, "actions": related})
        if role == "action":
            return
        _chart(evidence, f"{key}:originals:{chosen}")
        for item in evidence:
            if "month_document" in summary and item["id"] == reference:
                continue
            st.write(_point_label(item, document="month_document" in summary))
