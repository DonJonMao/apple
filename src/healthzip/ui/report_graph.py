"""Display the frozen working-set projection without access to the live training service."""

import base64
import gzip
import json
from datetime import datetime, timedelta
from functools import lru_cache
from html import escape
from pathlib import Path

import streamlit as st

from healthzip.workflows.report_graph import VERSION


@lru_cache(maxsize=1)
def reader_script():
    return Path(__file__).with_name("report_graph.js").read_text(encoding="utf-8")


def graph_html(report, summary, *, preview=False):
    graph = summary.get("graph")
    if not graph or graph["version"] not in {VERSION, "working-set-graph-1", "working-set-graph-2", "working-set-graph-3"}:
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
        if graph.get("version") in {"working-set-graph-3", VERSION}:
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
                    dates = "、".join(f"{m['date']} {m['value']:g} {m['unit']}" for m in latest
                                     if m.get("value") is not None)
                    if dates:
                        if tied:
                            dates = "同刻，先后不明 · " + dates
                        fallback.append(f"{row['name']} · 第 {row['position'] or '待核对'} 组 · {row['load']} · {dates}")
                fallback.extend(item["note"] for item in scope.get("attempts", ()))
        lines = "\n".join(x for x in fallback if isinstance(x, str))
        alternate = f' data-hz-summary="{base64.b64encode(lines.encode()).decode()}"'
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
    return bool(html)
