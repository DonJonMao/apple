"""Display the frozen working-set projection without access to the live training service."""

import base64
import gzip
import json
from datetime import datetime, timedelta
from functools import lru_cache
from html import escape
from pathlib import Path

import streamlit as st

from healthzip.workflows.report_versions import graph_capabilities, graph_generation


@lru_cache(maxsize=1)
def reader_script():
    return Path(__file__).with_name("report_graph.js").read_text(encoding="utf-8")


def _plain_origins(graph):
    """An independent, small set index for browsers without gzip support."""
    caps = graph_capabilities(graph_generation(graph["version"]))
    marks = graph["marks"]
    selected = [ref for scope in graph["scopes"] for ref in scope.get("action_refs", ())]
    origins = []
    for ref in dict.fromkeys([*selected, *marks]):
        mark = marks[ref]
        count = mark["value"]
        actual = mark.get("actual_label") or (
            f"{count:g} {mark['unit']}" if count is not None else "未填"
        )
        label = (
            f"{mark['date']} {mark['local_time']} · {mark['exercise']} · "
            f"第 {mark['set_position'] or '待核对'} 组 · {mark['load']} · {actual} · "
            f"自报余力 {mark.get('rir_label') or '未填'}"
        )
        if caps["scoped"]:
            rest = mark.get("rest_seconds")
            label += f" · 实际休息 {rest:g} 秒" if rest is not None else " · 实际休息未填"
            label += " · 组开始 " + (mark.get("set_started_at") or "未记")
            night = graph["sleep"].get(mark.get("night"))
            if night:
                label += f" · 练前主睡眠 {night['minutes']:g} 分钟"
        if caps["status"] and mark.get("status"):
            label += " · " + mark["status"]
        origins.append([ref, mark["revision"], label])
    data = json.dumps(origins, ensure_ascii=False, separators=(",", ":"))
    return base64.b64encode(data.encode()).decode()


def _body_proof(summary, links):
    """Project only the signed, ordered comparisons for this specific paragraph."""
    pairs = [{field: summary["evidence"][i][field] for field in ("metric", "refs", "text")}
             for i in links]
    return {"refs": list(dict.fromkeys(u for pair in pairs for u in pair["refs"])), "pairs": pairs}


def graph_html(report, summary, *, preview=False):
    graph = summary.get("graph")
    if not graph:
        return ""
    try:
        caps = graph_capabilities(graph_generation(graph.get("version")))
    except ValueError:
        # No guessed fallback for an unsupported signed graph.
        return ""
    window = summary["window"]
    data = dict(
        **graph,
        period=summary["period"],
        start=window["start"][:10],
        end=(datetime.fromisoformat(window["observed_end"]) - timedelta(microseconds=1))
        .date()
        .isoformat(),
        last=summary["last_training_date"],
        coverage=summary["coverage"],
        brief=summary["brief"],
    )
    data["capabilities"] = caps
    if "action_focus" in summary:
        data["next_checks"] = summary["next_checks"]
        data["other_attempts"] = summary.get("other_attempts", [])
    if caps["scoped"]:
        data["timezone"] = window.get("timezone")
    if caps["document"] and (doc := summary.get("month_document")):
        data["complete"] = window["complete"]
        data["cutoff"] = window.get("cutoff_time")
        data["directory"] = doc["directory"]
        if "body_groups" in doc:
            data["body_proof"] = _body_proof(summary, summary.get("brief_links", {}).get("body", ()))
            data["scopes"] = [
                dict(scope, body_proof=_body_proof(summary, scope["local_body"]["evidence"]))
                if "local_body" in scope else scope for scope in graph["scopes"]
            ]
        if "next_checks" in summary:
            data["checks"] = doc["layout"]["action"]
        data["facts"] = {
            key: {"refs": item["refs"], "kind": item["kind"],
                  **({"values":item["values"]} if item["kind"] in {"slot","decline"} else {})}
            for key,item in doc["facts"].items()
            if item["kind"] in {"slot","task","rir","rest_seconds","decline","delta","companion",
                                "visit","order","card","notice","event","check"}
        }
    raw = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    compressed = len(raw) > 256 * 1024
    payload = (
        base64.b64encode(gzip.compress(raw.encode(), compresslevel=1, mtime=0)).decode()
        if compressed
        else escape(raw)
    )
    # Give the browser an independent text path even without gzip support.
    # Only fields from this frozen report may appear here.
    alternate = ""
    if compressed:
        brief = summary.get("brief") or {}
        fallback = [brief.get(k) for k in ("finding", "body", "action", "safety", "update")]
        if caps["indexed"]:
            # Keep the next step visible even if the chart contains many
            # tied or unconfirmed endpoints. Signed prose remains below.
            fallback = [brief.get(k) for k in ("action", "safety", "update")]
            for scope in graph["scopes"]:
                mode = "last" if summary["period"] == "week" else "month"
                fallback.extend((scope["titles"][mode], scope.get("notes", {}).get(mode)))
                fallback.extend(item["note"] for item in scope.get("attempts", ()))
            fallback.append(brief.get("body"))
            fallback = list(dict.fromkeys(fallback))
            alternate = f' data-hz-origins="{_plain_origins(graph)}"'
        elif caps["current"]:
            for scope in graph.get("scopes", ()):
                for row in scope.get("rows", ()):
                    tied = (row.get("last") or {}).get("tied_refs")
                    refs = row.get("refs", ())
                    tail = refs[-2:]
                    if tail and not tied:
                        group = row.get("break_groups", {}).get(tail[-1])
                        if group:
                            # Do not list an arbitrary member of the previous block.
                            tail = tail[-1:]
                    latest = [graph["marks"][ref] for ref in (tied or tail)]
                    dates = "、".join(
                        f"{m['date']} {m['value']:g} {m['unit']}"
                        for m in latest
                        if m.get("value") is not None
                    )
                    if dates:
                        if tied:
                            dates = "同刻，先后不明 · " + dates
                        fallback.append(
                            f"{row['name']} · 第 {row['position'] or '待核对'} 组 · {row['load']} · {dates}"
                        )
                fallback.extend(item["note"] for item in scope.get("attempts", ()))
        lines = "\n".join(x for x in fallback if isinstance(x, str))
        alternate += f' data-hz-summary="{base64.b64encode(lines.encode()).decode()}"'
    field = "data-hz-gzip" if compressed else "data-hz-view"
    identity = "data-hz-fact-preview" if preview else "data-hz-report-id"
    if compressed:
        # Publish the signed identity only once the chart and controls are usable.
        identity += "-pending"
    version = (report.get("reading_view") or {}).get("version", "preview")
    # Only bundled code runs. All signed data, including names, is an inert
    # HTML-escaped attribute. The reader uses text nodes and no network APIs.
    return (
        f'<article class="hz-decisions" {identity}="{escape(report["report_id"])}" '
        f'data-hz-monthly-summary="{escape(summary["version"])}" data-reading-view="{escape(version)}" '
        f'{field}="{payload}"{alternate}></article><script>{reader_script()}</script>'
    )


def render_graph(report, summary, *, preview=False):
    html = graph_html(report, summary, preview=preview)
    if html:
        st.html(html, unsafe_allow_javascript=True)
    elif summary.get("graph"):
        st.warning("此版本的图表无法打开。请核对签发原文。")
    return bool(html)
