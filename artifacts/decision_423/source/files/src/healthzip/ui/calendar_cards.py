"""Session navigation between a calendar card and its scoped, read-only detail."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import streamlit as st

from healthzip.analytics.workspace_summary import SUMMARY_VERSION, workspace_summary
from healthzip.science.contracts import canonical_hash
from healthzip.ui.navigation import ROUTES, select_destination

PERIODS = {"week": "本周", "month": "本月"}
METRICS = {
    "心率": "STATE-RHR",
    "睡眠": "REPORT-STATE-SUMMARY",
    "体重": "BODY-MASS-DAILY",
    "有氧": "OBS-VO2-REPORTED",
}


def primary_fact(facts):
    """Prefer coverage, then recency. A tied device stays stable under reordering."""
    return max(
        (f for f in facts if f.get("value") is not None),
        key=lambda f: (
            f.get("observed_days", 0),
            (f.get("dates") or [""])[-1],
            tuple(str(x) for x in f.get("source_identity", [])),
        ),
        default=None,
    )


def statistic(fact):
    if fact["statistic_kind"] == "median":
        return "日值中位数"
    return "观测平均值" if fact["aggregation"] == "equal_weight_source_observations" else "日值平均"


def context(repo, section, item, zone, fact):
    # Only an opaque fingerprint enters the URL. Never accept facts, a database
    # path or a cutoff from a link. On refresh resolve against visible revisions.
    end = item["window"]["end"]
    identity = {
        "version": SUMMARY_VERSION,
        "workspace": (str(repo.path.resolve()), repo.path.stat().st_ino),
        "zone": zone,
        "period": item["period"],
        "start": item["window"]["start"],
        "day": datetime.fromisoformat(end).astimezone(ZoneInfo(zone)).date().isoformat(),
        "section": section,
        "partial": item["window"]["partial"],
        "records": fact["source_revisions"],
        "metric": fact.get("metric_id"),
        "source": fact.get("source_identity"),
        "statistic": fact.get("statistic_kind"),
    }
    token = ".".join((ROUTES[section], item["period"], canonical_hash(identity)))
    return {
        "token": token,
        "section": section,
        "period": item["period"],
        "timezone": zone,
        "window": item["window"],
        "fact": fact,
    }


def open_card(card):
    clear_card()
    section = card["section"]
    st.session_state["body_period"] = PERIODS[card["period"]]
    if section in METRICS:
        from healthzip.ui.body_workspace import _SUMMARIES

        st.session_state["body_metric:" + section] = _SUMMARIES[section]
    select_destination(section)
    st.session_state["calendar_card"] = card
    st.session_state["apply_card_source"] = True
    st.query_params["card"] = card["token"]


def _return_overview(period):
    st.session_state["overview_period_choice"] = PERIODS[period]
    select_destination("总览")


def resolve_card(repo, section, period, zone):
    """Keep the clicked instant within this session and invalidate on revision."""
    token = st.query_params.get("card")
    if not token:
        return None
    if (
        section not in ROUTES
        or period not in PERIODS
        or not token.startswith(f"{ROUTES[section]}.{period}.")
    ):
        clear_card()
        return None
    latest = workspace_summary(repo, section, timezone_name=zone, period=period)["periods"][0]
    if section == "运动":
        candidates = [latest["workouts"]] if "workouts" in latest else []
    else:
        candidates = [row for row in latest["facts"] if row.get("metric_id") == METRICS[section]]
    for fact in candidates:
        current = context(repo, section, latest, zone, fact)
        if current["token"] != token:
            continue
        saved = st.session_state.get("calendar_card")
        if not saved or saved["token"] != token:
            st.session_state["calendar_card"] = saved = current
            st.session_state["apply_card_source"] = st.query_params.get("card_source") != "manual"
        return saved
    st.warning("原卡片的来源、记录或统计范围已变化。请返回总览核对最新数据。")
    return_button(period)
    return False


def clear_card():
    st.session_state.pop("calendar_card", None)
    st.session_state.pop("apply_card_source", None)
    for key in ("card", "card_source"):
        if key in st.query_params:
            del st.query_params[key]


def return_button(period):
    st.button("返回总览卡片", key="return_calendar_card", on_click=_return_overview, args=(period,))


def render_card(card, analysis):
    """Echo the range statistic. The complete-day comparator remains independent."""
    fact = card["fact"]
    section = card["section"]
    end = datetime.fromisoformat(card["window"]["end"]).astimezone(ZoneInfo(card["timezone"]))
    with st.container(border=True, key="calendar_fact"):
        st.caption(f"{fact['source']} · {PERIODS[card['period']]}截至当前 · {statistic(fact)}")
        st.markdown(f"**{fact['value']:.1f} {fact['unit']}** · {fact['observed_days']} 天")
        metric = analysis["workspace_scope"]["metrics"][fact["metric_id"]]
        current = next(
            (
                s["current"]
                for s in metric.get("comparison", {}).get("streams", [])
                if s.get("protocol") == fact["source_identity"]
            ),
            None,
        )
        if current:
            parts = []
            divisor = 60 if section == "睡眠" else 1
            if current["value"] is not None:
                dates = current["dates"]
                span = "–".join(
                    dict.fromkeys(day[5:].replace("-", "/") for day in (dates[0], dates[-1]))
                )
                parts.append(
                    f"{span} · {len(dates)} 个完整日中位数 {current['value'] / divisor:g} {fact['unit']}"
                )
            for point in current.get("partial_daily_points", []):
                if point["date"] == end.date().isoformat():
                    parts.append(f"今日 {point['value'] / divisor:g} {fact['unit']}，单列")
            if parts:
                st.markdown("  \n".join(parts))
        with st.expander(f"核对卡片记录 · {end:%m/%d %H:%M} · {card['timezone']}"):
            st.caption(
                "按来源、设备和测量条件分别统计，包含截至该时刻的记录。缺失不补零。可切换到全部来源查看其他条件。"
            )
            st.dataframe(
                [
                    {
                        "记录日期": p["date"],
                        fact["unit"]: p["value"],
                        "原始记录及修订": "、".join(
                            f"{i} · {fact['source_revisions'][i]}" for i in p["ids"]
                        ),
                    }
                    for p in fact["points"]
                ],
                hide_index=True,
            )
