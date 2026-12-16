"""Explicit source review, separate from the read-only historical window."""

from datetime import datetime
from zoneinfo import ZoneInfo

import streamlit as st

from healthzip.db.apple_history import pending_weights, resolve_weight
from healthzip.ui.theme import open_workspace


def _open_review():
    st.session_state["body_replay"] = False
    open_workspace("体重")


def render_weight_review(repo, timezone_name, *, details=False):
    groups = pending_weights(repo)
    if not groups:
        return
    zone = ZoneInfo(timezone_name)
    dates = sorted(
        {
            datetime.fromisoformat(group["measured"]).astimezone(zone).date().isoformat()
            for group in groups
        }
    )
    st.warning(
        "体重待核对 · "
        + "、".join(dates)
        + "。同一来源的记录标识和测量时刻重合，无法确定是否为订正。冲突点暂不参与统计，其他有效测量仍计入。"
    )
    if not details:
        st.button("核对体重记录", key="open_weight_review", on_click=_open_review)
        return
    for group in groups:
        measured = datetime.fromisoformat(group["measured"]).astimezone(zone)
        with st.container(border=True):
            st.write(f"{group['source']} · {measured:%Y/%m/%d %H:%M:%S} · {timezone_name}")
            if group["identity"] == "uuid":
                st.caption("这几条测量的来源 UUID 相同，未提供同步标识。")
            st.caption(
                f"请对照原设备或 Apple 健康中的实测。设备 {group['device'] or '未注明'}，版本号仅供查证。"
            )
            labels = {}
            for index, variant in enumerate(group["variants"], 1):
                received = datetime.fromisoformat(variant["received"]).astimezone(zone)
                value = f"{variant['raw']} {variant['unit'] or '单位未注明'}"
                st.write(
                    f"{index} · {value} · 原版本 {variant['version'] or '未注明'} · {received:%m/%d %H:%M:%S} 导入"
                )
                if variant["kg"] and variant["kg"] > 0:
                    labels[variant["fingerprint"]] = f"按 {value} 统计（记录 {index}）"
            if len(labels) == len(group["variants"]):
                labels["independent"] = "全部保留为独立测量"
            if not labels:
                st.info("这些测量的单位或数值均无法核对。请核实来源后重新导入。")
                continue
            key = group["token"]
            selection = st.radio(
                "核对后选择",
                list(labels),
                format_func=labels.get,
                index=None,
                key="mass_choice:" + key,
            )
            st.caption("仅更新当前统计。保留原始记录和旧报告。")
            if st.button("确认体重选择", disabled=selection is None, key="mass_confirm:" + key):
                try:
                    resolve_weight(repo, key, selection)
                except ValueError:
                    st.warning("记录或单位已变化，未应用选择。请刷新并重新核对。")
                else:
                    st.session_state["resolved_weight"] = str(repo.path)
                    st.rerun()
