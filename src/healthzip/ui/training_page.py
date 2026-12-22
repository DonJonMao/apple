"""Narrow-screen training workflow backed by the private Repository."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from functools import lru_cache
from uuid import uuid4

import streamlit as st

from healthzip.db.publication import PublicationPending
from healthzip.db.repository import Repository
from healthzip.db.workspace import WorkspaceError
from healthzip.training.semantics import LOAD_BASES, TrainingError, numeric
from healthzip.training.service import TrainingService
from healthzip.ui.training_workbench import _act, render_workbench

LOAD_LABELS = {
    "unknown": "尚不明确",
    "external_total_kg": "含杆/器械的外部总重",
    "plates_per_side_kg": "单边配重片",
    "per_dumbbell_kg": "每只哑铃",
    "dumbbells_total_kg": "哑铃合计",
    "single_implement_kg": "单件器械重量",
    "machine_setting": "本台器械刻度",
    "bodyweight_no_external": "自重（无额外负重）",
    "added_load_kg": "额外负重",
    "assistance_setting": "助力大小",
    "band_configuration": "弹力带设置",
}
STOP_LABELS = {
    "unknown": "未记录",
    "plan_target": "完成计划",
    "target_rir": "达到目标余力",
    "volitional_failure": "力竭",
    "fatigue": "疲劳",
    "technical_limit": "动作技术限制",
    "pain": "疼痛/不适",
    "other": "其他",
}
REGIONS = {
    "chest": "胸",
    "back": "背",
    "shoulders": "肩",
    "arms": "上臂/前臂",
    "glutes": "臀",
    "legs": "腿",
    "calves": "小腿",
    "core": "躯干/核心",
    "whole_body": "全身/搬运",
}


def _set_target_fields(mode):
    measured = (
        [("reps_min", "target_low", "本组目标次数下限"),
         ("reps_max", "target_high", "本组目标次数上限")]
        if mode == "repetitions" else
        [("duration_s", "target_quantity", "本组目标时长（秒）")]
        if mode == "duration" else
        [("distance_m", "target_quantity", "本组目标距离（米）")]
    )
    return measured + [
        ("rir", "target_rir", "本组目标 RIR"),
        ("rest_seconds", "target_rest", "本组目标休息（秒）"),
        ("load_value", "target_load", "本组目标重量 / 刻度"),
    ]


def _now():
    return datetime.now(timezone.utc).isoformat()


_LEGACY_FIELDS = {
    "exercise_name": "原始动作名", "weight_kg": "原始 weight_kg（不代表已确认含杆总重）",
    "reps": "原始次数", "rir": "原始 RIR", "rpe": "原始 RPE（量表保持未知）", "notes": "备注",
}


def _set_form_fields(row, mode):
    if mode == "legacy":
        return ({key: key for key in _LEGACY_FIELDS},
                {key: "" if row.get(key) is None else str(row[key]) for key in _LEGACY_FIELDS})
    measured = {"repetitions": "reps", "duration": "duration_s", "distance": "distance_m"}[mode]
    suffixes = {
        "load_value": "load_value",
        measured: measured,
        "rir": "rir",
        "load_unit": "unit",
        "stop_reason": "stop",
        "set_type": "type",
        "quality_status": "quality",
        "rir_qualifier": "rir_qualifier",
        "rpe": "rpe",
        "rpe_scale": "rpe_scale",
        "pain_flag": "pain",
        "started_at": "start",
        "ended_at": "end",
        "relation_kind": "relation",
        "parent_set_uuid": "parent_set",
        "relation_group_id": "relation_id",
        "quality_note": "note",
    }
    suffixes.update(
        {
            field: "extra_" + field
            for field in (
                "body_mass_kg",
                "added_load_kg",
                "assistance_value",
                "duration_s",
                "distance_m",
                "rest_recorded_s",
                "rest_recorded_method",
            )
            if field != measured
        }
    )
    select_fields = {
        "load_unit",
        "stop_reason",
        "set_type",
        "quality_status",
        "rir_qualifier",
        "rpe_scale",
        "pain_flag",
        "relation_kind",
    }
    defaults = {"stop_reason": "unknown", "set_type": "work"}
    values = {}
    for field in suffixes:
        value = row.get(field)
        if field in defaults:
            value = value or defaults[field]
        if field == "pain_flag" and value is not None:
            value = bool(value)
        values[field] = value if field in select_fields else ("" if value is None else str(value))
    for field, suffix, _ in _set_target_fields(mode):
        key = "planned." + field
        suffixes[key] = suffix
        value = (row.get("planned") or {}).get(field)
        values[key] = "" if value is None else str(value)
    for field in ("load_unit", "load_basis"):
        key = "planned." + field
        suffixes[key] = "target_" + field
        values[key] = (row.get("planned") or {}).get(field)
    return suffixes, values


def _form_dirty(prefix, baseline):
    dirty = set()
    numeric_fields = {
        "weight_kg",
        "load_value",
        "reps",
        "rir",
        "rpe",
        "body_mass_kg",
        "added_load_kg",
        "assistance_value",
        "duration_s",
        "distance_m",
        "rest_recorded_s",
        "planned.reps_min",
        "planned.reps_max",
        "planned.rir",
        "planned.duration_s",
        "planned.distance_m",
        "planned.rest_seconds",
        "planned.load_value",
    }
    for field, suffix in baseline["suffixes"].items():
        before = baseline["values"][field]
        current = st.session_state.get(prefix + "_" + suffix, before)
        if current == before:
            continue
        if field in numeric_fields:
            try:
                if numeric(current, field) == numeric(before, field):
                    continue
            except ValueError:
                pass
        dirty.add(field)
    return dirty


def _form_target(repo):
    return str(repo.path.resolve()), repo.workspace_uuid, repo.activation_id


def _bind_set_form(repo, row, mode, prefix):
    key = "training_form:" + prefix
    baseline = st.session_state.get(key)
    target = _form_target(repo)
    if baseline and (baseline.get("target") != target or baseline.get("id") != row["id"]):
        baseline = None
    if baseline:
        if "held" in baseline:
            baseline["sync"] = {**baseline["values"], **baseline.pop("held")}
        for field, value in baseline.pop("sync", {}).items():
            st.session_state[prefix + "_" + baseline["suffixes"][field]] = value
    if baseline and baseline["revision"] != row["revision"]:
        st.warning("本组已有新版本。当前输入仍按原版本核对，确认放弃输入后可重新读取。")
        if st.button("放弃本组输入并重新读取", key=prefix + "_refresh"):
            baseline = None
    if baseline is None:
        suffixes, values = _set_form_fields(row, mode)
        baseline = {
            "id": row["id"], "target": target,
            "revision": row["revision"],
            "suffixes": suffixes,
            "values": values,
            "mode": mode,
        }
        st.session_state[key] = baseline
        for field, suffix in suffixes.items():
            st.session_state[prefix + "_" + suffix] = values[field]
    return baseline


def _accept_set_form(row, prefix, mode, submitted):
    old = st.session_state["training_form:" + prefix]
    keep = _form_dirty(prefix, old) - set(submitted)
    held = {k: v for k, v in old.get("held", {}).items() if k not in submitted}
    suffixes, values = _set_form_fields(row, mode)
    st.session_state["training_form:" + prefix] = {
        "id": row["id"], "target": old["target"],
        "revision": row["revision"],
        "suffixes": suffixes,
        "values": values,
        "mode": mode,
        "sync": {**{key: value for key, value in values.items() if key not in keep}, **held},
    }


def _hold_inputs(prefix, baseline):
    # Streamlit drops widget keys once an old form is no longer drawn.
    changed = {field: st.session_state[prefix + "_" + baseline["suffixes"][field]]
               for field in _form_dirty(prefix, baseline)}
    if changed:
        baseline["held"] = changed
    if baseline.get("pending") or baseline.get("held"):
        data = {"记录": prefix, "编号": baseline["id"], "原修订": baseline["revision"], "输入": baseline.get("held", {})}
        if pending := baseline.get("pending"):
            st.warning("请求结果待确认。请保留原编号，勿重复提交。关闭原标签页前请先复制。")
            data.update(工作区=baseline["target"][1], 启用代次=baseline["target"][2], 原请求=pending)
        else:
            st.warning("记录或工作区已变化。请在关闭原标签页前复制尚未核对的输入。")
        st.code(json.dumps(data, ensure_ascii=False, indent=2), language="json")


def _deleted_form(repo, prefix):
    key = "training_form:" + prefix
    baseline = st.session_state.get(key)
    if baseline and baseline.get("target") == _form_target(repo):
        _hold_inputs(prefix, baseline)
        if not baseline.get("held") and not baseline.get("pending"):
            del st.session_state[key]


def show_retired_inputs():
    """Only the original tab can copy its values while the router refuses all writes."""
    activation = st.session_state.get("activation_id")
    if not activation:
        return
    for key in list(st.session_state):
        if key.startswith("training_form:"):
            baseline = st.session_state[key]
            if baseline.get("target", (None,))[-1] == activation:
                _hold_inputs(key.removeprefix("training_form:"), baseline)


def _submit_draft(svc, prefix, baseline, request):
    try:
        result = svc.edit_set(**request)
    except PublicationPending:
        baseline["pending"] = request
        return
    baseline.pop("pending", None)
    if result.get("status") == "conflicted":
        st.session_state["training_notice"] = "草稿有版本冲突，请复核。"
    else:
        _accept_set_form(result, prefix, baseline["mode"], request["changes"])
    return result


def _draft_change(target, set_id, widget_key, field, prefix):
    # Streamlit executes callbacks before app.py can check the workspace.
    database, _, activation = target
    try:
        baseline = st.session_state.get("training_form:" + prefix)
        if not baseline or baseline.get("target") != target or st.session_state.get(
                "activation_id", activation) != activation:
            raise WorkspaceError("记录所属工作区已变化，请保留本次输入并重新打开。")
        if baseline.get("pending"):
            return
        value = st.session_state[widget_key]
        changes = {field: None if value == "" else value}
        if field == "load_value":
            changes["load_unit"] = st.session_state.get(prefix + "_unit")
        with closing(Repository(database, expected_activation=activation)) as repo:
            if _form_target(repo) != target:
                raise WorkspaceError("工作区已更换，未保存本次修改。")
            # Only matched receipts from preceding fields can advance this form.
            _submit_draft(TrainingService(repo), prefix, baseline, {
                "set_id": set_id, "changes": changes, "base_revision": baseline["revision"],
                "event_id": str(uuid4()),
            })
    except (WorkspaceError, PublicationPending, ValueError, sqlite3.Error, OSError) as exc:
        st.session_state["training_notice"] = str(exc)


def _selector(svc, key):
    from healthzip.training.catalog_terms import EQUIPMENT_LABELS, PATTERN_LABELS

    query = st.text_input("搜索动作或别名", key=key + "_query")
    regions = st.multiselect("部位", list(REGIONS), format_func=REGIONS.get, key=key + "_regions")
    catalog = svc.search_exercises()
    with st.expander("更多动作筛选"):
        view = st.selectbox(
            "动作列表",
            ["all", "recent", "favorites", "custom"],
            format_func=lambda x: {
                "all": "全部",
                "recent": "最近",
                "favorites": "收藏",
                "custom": "自定义",
            }[x],
            key=key + "_view",
        )
        equipment = st.multiselect(
            "器械筛选",
            sorted({x["equipment_type"] for x in catalog}),
            format_func=lambda x: EQUIPMENT_LABELS.get(x, x),
            key=key + "_equipment",
        )
        patterns = st.multiselect(
            "动作模式",
            sorted({p for x in catalog for p in x.get("movement_patterns", [])}),
            format_func=lambda x: PATTERN_LABELS.get(x, x),
            key=key + "_patterns",
        )
    matches = svc.search_exercises(
        query, regions=regions, equipment=equipment, patterns=patterns, view=view
    )
    st.caption(f"找到 {len(matches)} 个动作。分类用于查找；肌群映射未经审核不用于定量剂量。")
    if not matches:
        st.info("可清除筛选或在“动作维护”中新建动作。")
        return None
    if len(matches) > 50:
        page = st.number_input(
            "动作结果页",
            min_value=1,
            max_value=(len(matches) + 49) // 50,
            value=1,
            step=1,
            key=key + "_page",
        )
        matches = matches[(page - 1) * 50 : page * 50]
    ids = [x["exercise_id"] for x in matches]
    names = {
        x["exercise_id"]: x["name"]
        + " · "
        + EQUIPMENT_LABELS.get(x["equipment_type"], x["equipment_type"])
        for x in matches
    }
    with st.expander("浏览动作列表与示范"):
        preview_selection = _catalog_results(svc, matches, key)
    if preview_selection is not None:
        st.session_state[key + "_choice"] = preview_selection
    selected = st.selectbox("选择动作", ids, format_func=names.get, key=key + "_choice")
    item = next(x for x in matches if x["exercise_id"] == selected)
    if st.button("取消收藏" if item["favorite"] else "收藏动作", key=key + "_favorite"):
        svc.favorite(selected, not item["favorite"])
        st.rerun()
    _exercise_detail(svc, item, key)
    if item["recording_mode"] == "unknown":
        st.info(
            "此动作的记录模式尚未核对。请选择实际记录方式，保存为你的个人记录定义；来源动作身份继续保留。"
        )
        modes = {"repetitions": "次数", "duration": "时长", "distance": "距离"}
        mode = st.selectbox(
            "本次动作记录方式", list(modes), format_func=modes.get, key=key + "_adopt_mode"
        )
        equipment = st.selectbox(
            "实际器械类别",
            list(EQUIPMENT_LABELS),
            index=list(EQUIPMENT_LABELS).index(item["equipment_type"])
            if item["equipment_type"] in EQUIPMENT_LABELS
            else 0,
            format_func=EQUIPMENT_LABELS.get,
            key=key + "_adopt_equipment",
        )
        basis = st.selectbox(
            "个人定义负荷口径",
            sorted(LOAD_BASES),
            format_func=LOAD_LABELS.get,
            key=key + "_adopt_basis",
        )
        if st.button("保存个人记录定义", key=key + "_adopt"):
            adopted = _act(
                svc.create_exercise,
                item["name"] + "（我的记录）",
                mode,
                equipment,
                basis,
                regions=item.get("display_regions"),
                derived_from={
                    "exercise_id": item["exercise_id"],
                    "definition_version": item["definition_version"],
                    "source": item.get("source"),
                },
            )
            if adopted:
                st.session_state[key + "_adopted"] = {
                    "source": item["exercise_id"],
                    "id": adopted["exercise_id"],
                }
        adopted = st.session_state.get(key + "_adopted", {})
        if adopted.get("source") == item["exercise_id"]:
            return svc.get_exercise(adopted["id"])
        return None
    return item


@lru_cache(maxsize=512)
def _catalog_thumbnail(path, blob_hash):
    from PIL import Image

    try:
        from healthzip.ui.training_bridge import jpeg_preview

        return jpeg_preview(Image, path, (96, 72), 75)
    except (OSError, ValueError):
        return None


def _catalog_results(svc, items, key):
    from healthzip.training.catalog_media import MEDIA_STATUS_LABELS, media_for
    from healthzip.training.catalog_terms import EQUIPMENT_LABELS

    rows = []
    for item in items:
        media = media_for(svc.repo.conn, item["exercise_id"])
        image = next((x for x in media if x["media_type"] == "image" and x["local_path"]), None)
        thumbnail = _catalog_thumbnail(image["local_path"], image["blob_hash"]) if image else None
        status = (
            "；".join(
                dict.fromkeys(
                    MEDIA_STATUS_LABELS.get(x["fetch_status"], "媒体状态未知") for x in media
                )
            )
            if media
            else "暂无动作示范"
        )
        rows.append(
            {
                "动作": item["name"],
                "器械": EQUIPMENT_LABELS.get(item["equipment_type"], item["equipment_type"]),
                "部位": "、".join(REGIONS.get(x, x) for x in item.get("display_regions", []))
                or "部位待确认",
                "缩略图": thumbnail,
                "示范状态": status,
            }
        )
    identities = tuple(x["exercise_id"] for x in items)
    selection = st.dataframe(
        rows,
        hide_index=True,
        height=360,
        use_container_width=True,
        column_config={"缩略图": st.column_config.ImageColumn("缩略图", width="small")},
        key=key + "_results",
        on_select="rerun",
        selection_mode="single-row",
    )
    previous = st.session_state.get(key + "_preview_selection")
    current = (identities, tuple(selection.selection.rows))
    st.session_state[key + "_preview_selection"] = current
    if previous == current or not current[1]:
        return None
    # A page/search change is not a new row selection. Keep the ordinary
    # selector's identity handling when old table state is still present.
    if previous and previous[0] != identities:
        return None
    index = current[1][0]
    return identities[index] if 0 <= index < len(identities) else None


def _exercise_detail(svc, item, key):
    from healthzip.training.catalog_media import MEDIA_STATUS_LABELS
    from healthzip.training.catalog_terms import CHINESE_NAME_STATUS_LABELS

    details = svc.exercise_details(item["exercise_id"], item["definition_version"])
    media = details["media"]
    images = [x for x in media if x["media_type"] == "image" and x["local_path"]]
    if images:
        st.image(images[0]["local_path"], width=120, caption="动作示范 · 来源 wger")
    with st.expander("动作详情、示范与来源"):
        st.write(details.get("name_en") or details["name"])
        zh = details.get("names", {}).get("zh-CN", {})
        if zh:
            st.caption(
                "中文名称："
                + CHINESE_NAME_STATUS_LABELS.get(
                    zh.get("review_status"), CHINESE_NAME_STATUS_LABELS["unknown"]
                )
            )
            if zh.get("untranslated_terms"):
                st.caption("保留待翻译术语：" + ", ".join(zh["untranslated_terms"]))
        if details.get("description"):
            st.text(details["description"])
            st.caption("以上为上游动作说明，不能替代已核对教材指导。")
        if images:
            index = st.selectbox(
                "示范图片",
                range(len(images)),
                format_func=lambda x: f"图片 {x + 1}",
                key=key + "_image",
            )
            st.image(images[index]["local_path"], caption=images[index]["attribution_text"])
        for video in (x for x in media if x["media_type"] == "video" and x["local_path"]):
            st.video(
                video["local_path"],
                format=video.get("verified_file", {}).get("mime", "video/mp4"),
                autoplay=False,
            )
            st.caption(video["attribution_text"])
        if not media:
            st.info("暂无动作示范：来源没有此动作的图片或视频。")
        for entry in media:
            st.caption(
                f"{'图片' if entry['media_type'] == 'image' else '视频'} · "
                f"{MEDIA_STATUS_LABELS.get(entry['fetch_status'], '媒体状态未知')} · "
                f"{entry['attribution_text']}"
            )
            license_url = (entry.get("license") or {}).get("url")
            if license_url:
                st.markdown(f"[媒体许可]({license_url})")
        tags = details.get("upstream_muscle_tags", {})
        if tags:
            st.write(
                "来源分类（仅供导航）",
                {
                    k: [x.get("name_en") or x["name"] for x in tags.get(k, [])]
                    for k in ("primary", "secondary")
                },
            )
            st.caption("教材核对的肌肉关系：尚未建立；不计算刺激权重、有效组数或恢复百分比。")
        if details.get("source"):
            st.json(details["source"])


def _condition_form(svc, exercise, key, existing=None, *, compact=False):
    old = existing or {}
    bases = sorted(LOAD_BASES)
    selected_basis = old.get("load_basis") or exercise.get("default_load_basis", "unknown")
    basis = st.selectbox(
        "重量口径",
        bases,
        index=bases.index(selected_basis),
        format_func=LOAD_LABELS.get,
        key=key + "_basis",
    )
    confirmed = st.checkbox(
        "我确认上述重量口径", value=bool(old.get("load_basis_confirmed")), key=key + "_confirmed"
    )
    if compact:
        st.caption("按你实际记录的重量口径选择并确认；不清楚可选“尚不明确”。其他条件未知可留空。")
    details = st.expander("器械与更多动作条件（可选）") if compact else st.container()
    with details:
        return _condition_details(svc, exercise, key, old, basis, confirmed)


def _condition_details(svc, exercise, key, old, basis, confirmed):
    compatible = [
        x for x in svc.list_equipment() if x["equipment_type"] == exercise["equipment_type"]
    ]
    labels = {x["id"]: x["label"] for x in compatible}
    choices = [None, *labels]
    chosen = old.get("equipment_instance_id")
    instance = st.selectbox(
        "实际器械",
        choices,
        index=choices.index(chosen) if chosen in choices else 0,
        format_func=lambda x: labels.get(x, "未选择"),
        key=key + "_instance",
    )
    label = st.text_input("新器械名称（如健身房靠窗史密斯）", key=key + "_new_machine")
    loads = st.text_input("器械可用档位（可选，逗号分隔）", key=key + "_available_loads")
    source = st.text_input("档位依据（用户确认或厂家说明，可选）", key=key + "_step_source")
    if st.button("添加器械", key=key + "_add_machine"):

        def create():
            config = {}
            if loads.strip():
                config = {
                    "available_loads": [numeric(x.strip(), "档位") for x in loads.split(",")],
                    "step_basis": basis,
                    "step_source": source.strip(),
                }
            return svc.create_equipment(label, exercise["equipment_type"], configuration=config)

        if _act(create):
            st.rerun()
    sides = ["unknown", "both", "left", "right", "not_applicable"]
    side = st.selectbox(
        "侧别", sides, index=sides.index(old.get("side") or "unknown"), key=key + "_side",
        format_func=dict(zip(sides, ("待确认", "双侧", "左侧", "右侧", "不适用"), strict=True)).get,
    )
    semantics = ["unknown", "simultaneous", "per_limb", "alternating_total", "not_applicable"]
    reps = st.selectbox(
        "次数含义",
        semantics,
        index=semantics.index(old.get("repetition_semantics") or "unknown"),
        format_func=dict(zip(semantics, ("待确认", "双侧同步", "每侧计数", "交替总数", "不适用"), strict=True)).get,
        key=key + "_repmeaning",
    )
    rom = st.text_input(
        "动作幅度（未知可留空）", value=old.get("rom_protocol") or "", key=key + "_rom"
    )
    previous_settings = old.get("settings") or {}
    previous_text = previous_settings.get(
        "description",
        json.dumps(previous_settings, ensure_ascii=False) if previous_settings else "",
    )
    settings = st.text_input(
        "角度、座椅、握法等设置（不适用可填不适用）", value=previous_text, key=key + "_settings"
    )
    settings_ok = st.checkbox(
        "已确认影响比较的器械和动作设置",
        value=bool(old.get("settings_confirmed")),
        key=key + "_settings_ok",
    )
    old_protocol = old.get("reference_protocol")
    protocol_note = old.get("reference_protocol_note") or (
        old_protocol if isinstance(old_protocol, str) else ""
    )
    structured = old_protocol if isinstance(old_protocol, dict) else {}
    protocol = {}
    with st.expander("结构化参考测量协议（未知字段留空）"):
        st.caption(
            "协议标识和版本与策略、用力、节奏及休息规则共同定义一次测量任务；说明文字不替代这些字段。修改规则请更新版本。"
        )
        for field, suffix, label in (
            ("protocol_id", "id", "协议标识"),
            ("version", "version", "协议版本"),
            ("reference_policy_id", "policy", "参考组选择规则"),
            ("effort_protocol", "effort", "用力终止规则"),
            ("tempo", "tempo", "动作节奏规则"),
            ("rest_protocol", "rest", "参考组前休息规则"),
        ):
            value = st.text_input(
                label, value=structured.get(field) or "", key=key + "_protocol_" + suffix
            )
            protocol[field] = value.strip() or None
    note = st.text_input(
        "参考协议备注（可选，不作为可比性条件）",
        value=protocol_note,
        key=key + "_protocol",
    )
    symmetric = (
        st.checkbox(
            "两侧对称配重", value=bool(old.get("symmetric_loading")), key=key + "_symmetric"
        )
        if basis == "plates_per_side_kg"
        else None
    )
    bar = (
        st.text_input(
            "已知有效杆重 kg（未知留空）",
            value=""
            if old.get("effective_bar_mass_kg") is None
            else str(old["effective_bar_mass_kg"]),
            key=key + "_bar",
        )
        if basis == "plates_per_side_kg"
        else ""
    )
    count = (
        st.text_input(
            "实际使用哑铃只数（未知留空，不自动乘二）",
            value="" if old.get("implement_count") is None else str(old["implement_count"]),
            key=key + "_implement_count",
        )
        if basis == "per_dumbbell_kg"
        else ""
    )
    return {
        **old,
        "equipment_instance_id": instance,
        "load_basis": basis,
        "load_basis_confirmed": confirmed,
        "side": side,
        "repetition_semantics": reps,
        "rom_protocol": rom or None,
        "settings": previous_settings
        if settings == previous_text
        else ({"description": settings} if settings else {}),
        "settings_confirmed": settings_ok,
        "symmetric_loading": symmetric,
        "effective_bar_mass_kg": numeric(bar, "杆重"),
        "implement_count": numeric(count, "哑铃只数", integer=True),
        "reference_protocol": protocol if any(protocol.values()) else None,
        "reference_protocol_note": note or None,
    }


def _target_choices(key, targets):
    from healthzip.training.ontology import muscle_target_registry

    labels = {row["target_id"]: row["label_zh"] for row in muscle_target_registry()["entities"]}
    existing = targets.get("muscle_target_ids", [])
    options = list(dict.fromkeys([*labels, *existing]))
    chosen = st.multiselect("动作训练目标（可选）", options, default=existing,
                            format_func=lambda value: labels.get(value, value), key=key)
    if chosen or "muscle_target_ids" in targets:
        return {**targets, "muscle_target_ids": chosen}
    return targets


def _targets(key, mode="repetitions"):
    count = st.number_input("计划组数", min_value=1, value=1, key=key + "_count")
    low = (
        st.text_input("目标次数下限（可留空）", key=key + "_low") if mode == "repetitions" else None
    )
    high = (
        st.text_input("目标次数上限（可留空）", key=key + "_high")
        if mode == "repetitions"
        else None
    )
    quantity = (
        st.text_input(
            "目标时长秒数（可留空）" if mode == "duration" else "目标距离米数（可留空）",
            key=key + "_quantity",
        )
        if mode != "repetitions"
        else None
    )
    rir = st.text_input("目标 RIR（可留空）", key=key + "_rir")
    rest = st.text_input("目标休息秒数（可留空）", key=key + "_rest")
    return {
        "sets": [
            {
                "set_type": "work",
                "reps_min": int(low) if low else None,
                "reps_max": int(high) if high else None,
                "rir": float(rir) if rir else None,
                "rest_seconds": float(rest) if rest else None,
                **(
                    {
                        "duration_s" if mode == "duration" else "distance_m": float(quantity)
                        if quantity
                        else None
                    }
                    if mode != "repetitions"
                    else {}
                ),
            }
            for _ in range(int(count))
        ]
    }


def _set_editor(repo, svc, row, instance, key_prefix="set"):
    from healthzip.workflows.longitudinal import with_work_positions

    identity = row["set_uuid"] or row["id"]
    prefix = f"{key_prefix}_{identity}"
    baseline = st.session_state.get("training_form:" + prefix)
    if baseline and baseline.get("pending") and baseline.get("target") == _form_target(repo):
        _hold_inputs(prefix, baseline)
        if st.button("按原请求核对结果", key=prefix + "_check_request"):
            if _submit_draft(svc, prefix, baseline, baseline["pending"]):
                st.rerun()
        return
    if row.get("deleted_at"):
        _deleted_form(repo, prefix)
        st.caption(f"第 {row['set_number']} 组已删除；可在历史事件中撤销。")
        return
    state = row.get("completion_state")
    state_label = {"draft": "待记录", "in_progress": "进行中", "completed": "已完成",
                   "aborted": "已中止", "failed": "失败", "skipped": "已跳过"}.get(state, "历史记录")
    types = {"work": "工作组", "warmup": "热身组", "assessment": "测试组", "other": "其他组"}
    kind = row.get("set_type") or "work"
    if kind == "work":
        current = next((r for r in with_work_positions(instance["sets"]) if r["id"] == row["id"]), row)
        ordinal = current.get("set_position", row["set_number"])
    else:
        ordinal = 1 + sum(1 for r in instance["sets"] if r.get("set_type") == kind
                          and not r.get("deleted_at") and r["set_number"] < row["set_number"])
    st.markdown(f"**第 {ordinal} 个{types[kind]} · {state_label}**")
    planned = row.get("planned") or {}
    mode = instance["condition"]["measurement_mode"]
    if planned:
        if mode == "repetitions":
            st.caption(
                f"目标 {planned.get('reps_min') or '—'}–{planned.get('reps_max') or '—'} 次；RIR {planned.get('rir') if planned.get('rir') is not None else '未设'}"
            )
        else:
            st.caption(
                f"目标 {planned.get('duration_s' if mode == 'duration' else 'distance_m') or '—'} {'秒' if mode == 'duration' else '米'}"
            )
    baseline = _bind_set_form(repo, row, mode, prefix)
    revision = baseline["revision"]
    fields = [
        ("load_value", "重量 / 刻度"),
        (
            {"repetitions": "reps", "duration": "duration_s", "distance": "distance_m"}[mode],
            {"repetitions": "实际完成次数", "duration": "持续秒数", "distance": "距离（米）"}[mode],
        ),
        ("rir", "实际 RIR（未知留空）"),
    ]
    for field, label in fields:
        key = prefix + "_" + field
        st.text_input(
            label,
            value="" if row.get(field) is None else str(row[field]),
            key=key,
            on_change=_draft_change,
            args=(baseline["target"], identity, key, field, prefix),
        )
    units = [None, "kg", "lb", "stack_level", "level"]
    if row.get("load_unit") not in units:
        units.append(row["load_unit"])
    unit = st.selectbox(
        "实际单位",
        units,
        format_func=lambda value: {None: "单位待确认", "stack_level": "配重刻度", "level": "刻度"}.get(value, value),
        placeholder="单位待确认",
        index=units.index(row.get("load_unit")),
        key=prefix + "_unit",
        on_change=_draft_change,
        args=(baseline["target"], identity, prefix + "_unit", "load_unit", prefix),
    )
    stop = st.selectbox(
        "停止原因",
        list(STOP_LABELS),
        format_func=STOP_LABELS.get,
        index=list(STOP_LABELS).index(row.get("stop_reason") or "unknown"),
        key=prefix + "_stop",
        on_change=_draft_change,
        args=(baseline["target"], identity, prefix + "_stop", "stop_reason", prefix),
    )
    kind = st.selectbox(
        "组类型",
        list(types),
        format_func=types.get,
        key=prefix + "_type",
        index=list(types).index(kind),
    )
    quality = st.selectbox(
        "动作质量",
        [None, "acceptable", "technique_limited", "unknown"],
        format_func=lambda x: {
            None: "未记录",
            "acceptable": "达到本次动作要求",
            "technique_limited": "技术限制",
            "unknown": "无法判断",
        }[x],
        placeholder="未记录",
        key=prefix + "_quality",
        index=[None, "acceptable", "technique_limited", "unknown"].index(row.get("quality_status")),
    )
    with st.expander("组前休息、余力、量表、体重与助力"):
        def extra_field(field, label):
            return st.text_input(
                label + "（未知留空）",
                value="" if row.get(field) is None else str(row[field]),
                key=prefix + "_extra_" + field,
            )

        additional = {
            "rest_recorded_s": extra_field("rest_recorded_s", "主动记录的组前休息秒数"),
            "rest_recorded_method": extra_field("rest_recorded_method", "主动休息记录方法（如秒表或回忆）"),
        }
        rest = row.get("rest_actual_s")
        derived = f"根据相邻两组时间推算，休息了 {rest:g} 秒" if rest is not None else "相邻两组时间不足以推算休息"
        st.caption(f"{derived}。手动记录的休息单独保存。")
        rir_qualifier = st.selectbox(
            "RIR 记录含义",
            [None, "exact", "at_least"],
            format_func=lambda x: {None: "未注明", "exact": "估计为该值", "at_least": "至少该值"}[
                x
            ],
            index=[None, "exact", "at_least"].index(row.get("rir_qualifier")),
            placeholder="未记录",
            key=prefix + "_rir_qualifier",
        )
        rpe = st.text_input(
            "逐组 RPE（可空）",
            value="" if row.get("rpe") is None else str(row["rpe"]),
            key=prefix + "_rpe",
        )
        scale = st.selectbox(
            "逐组 RPE 量表",
            [None, "cr10", "borg6_20", "rir_rpe10"],
            index=[None, "cr10", "borg6_20", "rir_rpe10"].index(row.get("rpe_scale")),
            placeholder="未记录",
            key=prefix + "_rpe_scale",
        )
        for field, label in (
            ("body_mass_kg", "体重 kg"),
            ("added_load_kg", "额外负重 kg"),
            ("assistance_value", "独立记录助力大小"),
            ("duration_s", "实际持续秒数"),
            ("distance_m", "实际距离米"),
        ):
            if field in {x[0] for x in fields}:
                continue
            additional[field] = extra_field(field, label)
        pain = st.selectbox(
            "此组疼痛/不适",
            [None, True, False],
            format_func=lambda x: {None: "未记录", True: "有", False: "明确没有"}[x],
            index=[None, True, False].index(
                None if row.get("pain_flag") is None else bool(row["pain_flag"])
            ),
            placeholder="未记录",
            key=prefix + "_pain",
        )
    with st.expander("时间、特殊组和补充信息"):
        started = st.text_input(
            "实际开始时间（含时区）", value=row.get("started_at") or "", key=prefix + "_start"
        )
        ended = st.text_input(
            "实际结束时间（补录时填写）", value=row.get("ended_at") or "", key=prefix + "_end"
        )
        relation = st.selectbox(
            "组间关系",
            [None, "drop", "superset"],
            format_func=lambda x: {None: "普通组", "drop": "递减组", "superset": "超级组"}[x],
            placeholder="未记录",
            key=prefix + "_relation",
            index=[None, "drop", "superset"].index(row.get("relation_kind")),
        )
        parent_set = st.text_input(
            "递减组的前序组 UUID（可空）",
            value=row.get("parent_set_uuid") or "",
            key=prefix + "_parent_set",
        )
        relation_id = st.text_input(
            "关联组名称", value=row.get("relation_group_id") or "", key=prefix + "_relation_id"
        )
        note = st.text_input(
            "动作质量 / 不适备注", value=row.get("quality_note") or "", key=prefix + "_note"
        )
        st.caption("可选专项测量：仅在需要特定测量协议时预先指定参考组。日常历史与建议使用普通实际记录。")
        selection = row.get("reference_selection") or {}
        if row.get("reference_set"):
            st.caption("已预先指定参考组：" + ("系统按计划顺序指定；这是产品采样规则，不保证数值建议适用。"
                if selection.get("origin") == "system_plan_protocol" else "用户明确指定／历史预指定记录。"))
        if row.get("completion_state") == "draft" and (not row.get("reference_set") or selection.get("origin") == "system_plan_protocol"):
            if st.button("将这组预先指定为参考组", key=prefix + "_reference"):
                saved = _act(
                    svc.edit_set, identity, {"reference_set": True}, base_revision=revision
                )
                if saved:
                    _accept_set_form(saved, prefix, mode, {"reference_set"})
                    st.rerun()
    updates = {field: st.session_state[prefix + "_" + field] or None for field, _ in fields}
    updates.update(
        load_unit=unit,
        stop_reason=stop,
        set_type=kind,
        relation_kind=relation,
        relation_group_id=relation_id or None,
        parent_set_uuid=parent_set or None,
        quality_note=note or None,
        quality_status=quality,
        rir_qualifier=rir_qualifier,
        rpe=rpe or None,
        rpe_scale=scale,
        pain_flag=pain,
        **{k: v or None for k, v in additional.items()},
    )
    if st.button("保存字段更正", key=prefix + "_save_fields"):
        updates.update(started_at=started or None, ended_at=ended or None)
        dirty = _form_dirty(prefix, baseline)
        patch = {key: value for key, value in updates.items() if key in dirty}
        if patch:
            saved = _act(svc.edit_set, identity, patch, base_revision=revision)
            if saved:
                _accept_set_form(saved, prefix, mode, patch)
                st.rerun()
        else:
            st.info("没有修改实际字段；当前记录保持不变。")
    if row.get("completion_state") in {"draft", "in_progress"}:
        with st.expander("本组目标（与实际完成分开）"):
            st.caption("目标可留空；只修改本组的有效目标，原计划与实际记录分别保留。负荷单位和口径须明确填写，不从实际值推定。")
            targets = {}
            for field, suffix, label in _set_target_fields(mode):
                targets[field] = st.text_input(label, key=prefix + "_" + suffix) or None
            for field, label, options in (
                ("load_unit", "本组目标负荷单位", [None, "kg", "lb", "stack_level", "level"]),
                ("load_basis", "本组目标负荷口径", [None, *LOAD_LABELS]),
            ):
                existing = planned.get(field)
                if existing not in options:
                    options.append(existing)
                targets[field] = st.selectbox(
                    label, options, key=prefix + "_target_" + field,
                    format_func=lambda value: "未明确" if value is None else LOAD_LABELS.get(value, value),
                )
            if st.button("保存本组目标", key=prefix + "_target_save"):
                saved = _act(
                    svc.update_set_target,
                    identity,
                    {**planned, **targets},
                    base_revision=revision,
                )
                if saved:
                    _accept_set_form(
                        saved, prefix, mode, {"planned." + field for field in targets}
                    )
                    st.rerun()
    for label, state in [
        ("开始这一组", "in_progress"),
        ("保存实际记录（确认完成）", "completed"),
        ("失败尝试 / 中止", "aborted"),
        ("跳过", "skipped"),
    ]:
        if st.button(label, key=prefix + "_" + state, type="primary" if state == "completed" else "secondary",
                     disabled=state == "completed" and row.get("completion_state") == "completed"):
            dirty = _form_dirty(prefix, baseline)
            updates = {key: value for key, value in updates.items() if key in dirty}
            updates["completion_state"] = state
            updates["started_at"] = started or (_now() if state == "in_progress" else None)
            if ended or state not in {"completed", "aborted"}:
                updates["ended_at"] = ended or None
            result = _act(
                svc.edit_set,
                identity,
                updates,
                base_revision=revision,
                event_id=str(uuid4()),
            )
            if result:
                _accept_set_form(result, prefix, mode, updates)
                st.rerun()
    if st.button("复制为下一组草稿", key=f"{prefix}_copy_{revision}_{instance['revision']}"):
        if _act(svc.copy_set_draft, identity, revision, instance["id"],
                base_revision=instance["revision"], planned=planned):
            st.rerun()
    if st.button("删除这一组（可撤销）", key=prefix + "_delete"):
        if _act(svc.delete_set, identity, base_revision=revision):
            st.rerun()


def render_training(repo):
    """Render exactly one daily view; secondary editors are loaded on demand."""
    if state := render_workbench(repo):
        try:
            _secondary(repo, state)
        except (ValueError, KeyError, OSError, sqlite3.Error):
            st.error("这条训练记录暂时无法打开，请返回工作台重新选择；本地输入仍会保留。")


def _secondary(repo, state):
    from healthzip.ui.training_workbench import (
        _instance_order,
        _pre_state,
        _target_attribution_editor,
    )

    svc = TrainingService(repo)
    if st.button("← 返回训练工作台", key="strength_secondary_back"):
        state.pop("legacy", None)
        state.pop("history", None)
        state.pop("advice", None)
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
        _set_editor(repo, svc, row, instance)
        _target_attribution_editor(svc, row)
    elif view == "instance_settings":
        instance = svc.get_session_exercise(target.get("instance_id") or target.get("id"))
        st.subheader(instance["exercise"]["name"] + " · 动作设置")
        _instance_controls(svc, instance)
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
                if _act(save_equipment_loads, repo, instance["id"],
                            [x.strip() for x in text.split(",") if x.strip()], load_unit=chosen):
                    st.success("档位已保存。")
    elif view == "pre_state":
        _pre_state(repo, state.get("session_id"), target.get("symptom_id"))
    elif view == "catalog_detail":
        item = svc.get_exercise(target.get("exercise_id") or target.get("id"))
        st.subheader(item["name"])
        _exercise_detail(svc, item, "strength_catalog_detail_" + item["exercise_id"])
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
            _templates(svc)
        elif selected == "动作与器械":
            _catalog(svc)
        elif selected == "历史记录与撤销":
            _history(svc)
        elif selected == "历史冲突":
            _conflicts(svc)
        elif selected == "导入导出":
            _exchange(svc)
            _legacy_history(svc)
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


def _templates(svc):
    templates = svc.list_templates()
    labels = {x["id"]: x["name"] for x in templates}
    selected = st.selectbox(
        "维护模板",
        [None, *labels],
        format_func=lambda x, labels=labels: labels.get(x, "新建模板"),
        key="edit_template",
    )
    current = svc.get_template(selected) if selected else None
    name = st.text_input(
        "模板名称", value=current["name"] if current else "", key=f"template_name_{selected}"
    )
    item = _selector(svc, "template_selector")
    if item:
        try:
            condition = _condition_form(svc, item, "template_condition")
            targets = _target_choices(
                f"template_goals_{selected}_{item['exercise_id']}",
                _targets("template_targets", item["recording_mode"]),
            )
        except ValueError:
            st.info("请输入有效的数字目标。")
            return
        if st.button("加入模板并保存", key="template_save"):
            items = list(current["items"]) if current else []
            items.append(
                {"exercise_id": item["exercise_id"], "condition": condition, "targets": targets}
            )
            result = (
                _act(svc.update_template, selected, name, items, base_revision=current["version"])
                if current
                else _act(svc.create_template, name, items)
            )
            if result:
                st.success("模板已保存。")
    if current:
        for i, entry in enumerate(current["items"]):
            st.write(
                f"{i + 1}. {svc.get_exercise(entry['exercise_id'], entry.get('definition_version'))['name']} · {len(entry.get('targets', {}).get('sets', []))} 组"
            )
            with st.expander(f"修改第 {i + 1} 个动作的目标与顺序"):
                goals = _target_choices(
                    f"template_goals_edit_{selected}_{current['version']}_{i}", entry.get("targets", {})
                )
                revised = st.data_editor(
                    entry.get("targets", {}).get("sets", []),
                    num_rows="dynamic",
                    key=f"template_targets_edit_{selected}_{i}",
                )
                if st.button("保存目标修改", key=f"template_targets_save_{selected}_{i}"):
                    items = list(current["items"])
                    items[i] = {**entry, "targets": {**goals, "sets": revised}}
                    if _act(
                        svc.update_template, selected, name, items, base_revision=current["version"]
                    ):
                        st.rerun()
                try:
                    condition = _condition_form(
                        svc,
                        svc.get_exercise(entry["exercise_id"], entry.get("definition_version")),
                        f"template_condition_edit_{selected}_{i}",
                        entry.get("condition"),
                    )
                except ValueError as exc:
                    st.info(str(exc))
                else:
                    if st.button("保存模板动作条件", key=f"template_condition_save_{selected}_{i}"):
                        items = list(current["items"])
                        items[i] = {**entry, "condition": condition}
                        if _act(
                            svc.update_template,
                            selected,
                            name,
                            items,
                            base_revision=current["version"],
                        ):
                            st.rerun()
                if i and st.button("上移", key=f"template_up_{selected}_{i}"):
                    items = list(current["items"])
                    items[i - 1], items[i] = items[i], items[i - 1]
                    if _act(
                        svc.update_template, selected, name, items, base_revision=current["version"]
                    ):
                        st.rerun()
            if st.button("移除此动作", key=f"template_remove_{selected}_{i}"):
                _act(
                    svc.update_template,
                    selected,
                    name,
                    [x for j, x in enumerate(current["items"]) if i != j],
                    base_revision=current["version"],
                )
                st.rerun()
        copy_name = st.text_input("复制后的名称", key="template_copy_name")
        if st.button("复制模板"):
            if _act(svc.copy_template, selected, copy_name):
                st.rerun()


def _catalog(svc):
    from healthzip.training.catalog_terms import EQUIPMENT_LABELS, PATTERN_LABELS

    with st.form("new_custom_exercise"):
        name = st.text_input("我的动作名称")
        mode = st.selectbox("记录模式", ["repetitions", "duration", "distance"])
        equipment = st.selectbox(
            "器械类别", list(EQUIPMENT_LABELS), format_func=EQUIPMENT_LABELS.get
        )
        basis = st.selectbox("自定义动作负荷口径", sorted(LOAD_BASES), format_func=LOAD_LABELS.get)
        regions = st.multiselect("自定义动作部位", list(REGIONS), format_func=REGIONS.get)
        patterns = st.multiselect(
            "自定义动作模式", list(PATTERN_LABELS), format_func=PATTERN_LABELS.get
        )
        side = st.selectbox(
            "自定义动作侧别",
            ["unknown", "both", "left", "right", "alternating"],
            format_func=lambda x: {
                "unknown": "待确认",
                "both": "双侧",
                "left": "左侧",
                "right": "右侧",
                "alternating": "交替",
            }[x],
        )
        notes = st.text_input("动作变式说明")
        submitted = st.form_submit_button("创建自定义动作")
    if submitted:
        if _act(
            svc.create_exercise,
            name,
            mode,
            equipment,
            basis,
            regions=regions,
            movement_patterns=patterns,
            side=side,
            variant_notes=notes,
        ):
            st.success("动作已保存。肌群映射保持待审核。")
    item = _selector(svc, "catalog_maintenance")
    if item:
        if not item.get("custom"):
            with st.expander("复制为我的动作变式"):
                variant_name = st.text_input(
                    "个人变式名称", value=item["name"] + "（我的变式）", key="catalog_copy_name"
                )
                variant_note = st.text_input("与来源动作的区别", key="catalog_copy_note")
                if st.button("保存个人变式", key="catalog_copy"):
                    _act(
                        svc.create_exercise,
                        variant_name,
                        item["recording_mode"],
                        item["equipment_type"],
                        item["default_load_basis"],
                        regions=item.get("display_regions"),
                        movement_patterns=item.get("movement_patterns"),
                        derived_from={
                            "exercise_id": item["exercise_id"],
                            "definition_version": item["definition_version"],
                        },
                        variant_notes=variant_note,
                    )
        alias = st.text_input("添加我的别名", key="new_alias")
        if st.button("保存别名"):
            _act(svc.add_alias, item["exercise_id"], alias)
        if item.get("custom"):
            rename = st.text_input("修改显示名称", value=item["name"], key="rename_custom")
            if st.button("保存名称"):
                _act(
                    svc.update_exercise,
                    item["exercise_id"],
                    {"name_zh": rename},
                    base_revision=item["revision"],
                )
            with st.expander("修改自定义动作的测量定义（创建新版本）"):
                mode = st.selectbox(
                    "新的记录模式",
                    ["repetitions", "duration", "distance"],
                    index=["repetitions", "duration", "distance"].index(item["recording_mode"]),
                    key="custom_edit_mode",
                )
                equipment = st.text_input(
                    "新的器械类别", value=item["equipment_type"], key="custom_edit_equipment"
                )
                basis = st.selectbox(
                    "新的负荷口径",
                    sorted(LOAD_BASES),
                    index=sorted(LOAD_BASES).index(item["default_load_basis"]),
                    format_func=LOAD_LABELS.get,
                    key="custom_edit_basis",
                )
                if st.button("保存测量定义新版本"):
                    if _act(
                        svc.update_exercise,
                        item["exercise_id"],
                        {
                            "recording_mode": mode,
                            "equipment_type": equipment,
                            "default_load_basis": basis,
                        },
                        base_revision=item["revision"],
                    ):
                        st.rerun()
        st.caption("显示分类与专业肌群映射独立。未审核关系不会自动折算有效组数。")


def _instance_controls(svc, instance):
    key = "instance_" + instance["id"]
    if instance.get("replaced_by_instance_id"):
        st.caption("此动作已替换；已完成记录与原条件仍保留。")
        return
    with st.expander("维护本次动作条件"):
        try:
            revised = _condition_form(
                svc, instance["exercise"], key + "_condition", instance["condition"]
            )
        except ValueError as exc:
            st.info(str(exc))
        else:
            if st.button("保存本次条件（执行后须新建条件）", key=key + "_condition_save"):
                if _act(
                    svc.update_condition,
                    instance["id"],
                    revised,
                    base_revision=instance["revision"],
                ):
                    st.rerun()
    with st.expander("替换动作或改用另一器械条件"):
        st.caption("替换保留此前已完成组；未执行组记为跳过，不把旧表现当新动作表现。")
        selected = _selector(svc, key + "_replacement")
        if selected:
            try:
                condition = _condition_form(svc, selected, key + "_replacement_condition")
                targets = _targets(key + "_replacement_targets", selected["recording_mode"])
            except ValueError as exc:
                st.info(str(exc))
            else:
                reason = st.text_input("替换原因", key=key + "_replacement_reason")
                if st.button("确认替换并保留原记录", key=key + "_replace"):
                    if _act(
                        svc.replace_exercise,
                        instance["id"],
                        selected["exercise_id"],
                        condition,
                        reason=reason,
                        targets=targets,
                        base_revision=instance["revision"],
                    ):
                        st.rerun()


def _exchange(svc):
    from healthzip.training.exchange import (
        export_training,
        import_review_code,
        import_training,
        preview_import,
    )

    with st.expander("训练 CSV / JSON 导入导出"):
        st.caption(
            "预览明确字段与负荷口径；旧 CSV 的未知口径保持未知。导出含私人记录，只保存在本机。"
        )
        path = st.text_input("本机训练导入文件路径", key="training_import_path")
        if st.button("预览导入与字段", key="training_import_preview"):
            result = _act(preview_import, path, repo=svc.repo)
            if result:
                st.session_state["training_import_preview_result"] = {
                    "path": path,
                    "preview": result,
                }
        saved = st.session_state.get("training_import_preview_result")
        if saved and saved["path"] == path:
            result = saved["preview"]
            st.write({k: v for k, v in result.items() if k != "sample_rows"})
            if result.get("sample_rows"):
                st.dataframe(result["sample_rows"], hide_index=True, use_container_width=True)
            verified = False
            choices = {}
            if result.get("pending"):
                st.warning("同日同动作已有旧记录，无法仅凭数值判断是否同组。请核对原行和历史组，未选行不导入。")
                code = import_review_code(result)
                for item in result.get("legacy_plan", result["plan"]):
                    if item["status"] == "pending":
                        line = item["line"]
                        labels = {"": "保留待核", "new": "另存新组", **{
                            x["fingerprint"]: f"同一组，保留原组 {x['id']}（修订 {x['revision']}）"
                            for x in item["candidates"] if x["fingerprint"]
                        }}
                        choice = st.selectbox(f"第 {line} 行", list(labels), format_func=labels.get,
                                              key=f"legacy_row_{code}_{line}")
                        if choice:
                            choices[str(line)] = choice
            if result.get("requires_legacy_review"):
                verified = st.checkbox("已在原库逐组核实口径一致、没有未决冲突",
                                       key="legacy_origin_" + import_review_code(result))
            if st.button("按此预览导入到本机", key="training_import_apply",
                         disabled=bool(result.get("requires_legacy_review") and not verified)):
                imported = _act(import_training, svc.repo, path, preview=result,
                                verified_legacy_source=verified, legacy_choices=choices or None)
                if imported is not None:
                    st.write(imported)
        output = st.text_input(
            "导出路径", value=".local/exports/training.json", key="training_export_path"
        )
        format = st.selectbox("导出格式", ["json", "csv"], key="training_export_format")
        if st.button("导出全部训练", key="training_export_all"):
            summary = {}
            exported = _act(export_training, svc.repo, output, format=format, summary=summary)
            if summary.get("blocked"):
                st.warning(f"以下场次未导出 {summary['blocked']}")
            if exported:
                st.success(f"可导出的场次已保存到 {exported}")


def _legacy_history(svc):
    rows = svc.legacy_records(include_deleted=True)
    if not rows:
        return
    with st.expander(f"旧格式原始训练记录（{len(rows)} 组）"):
        st.caption(
            "保留原始数值；负荷口径、完成状态和当时可用时间未知。分析中列出排除原因，不把它们补成已完成组或可比表现。没有会话的旧 CSV 仍保持没有会话。"
        )
        st.dataframe(
            [
                {
                    key: row.get(key)
                    for key in (
                        "id",
                        "session_id",
                        "set_date",
                        "exercise_name",
                        "weight_kg",
                        "reps",
                        "rir",
                        "load_basis",
                        "deleted_at",
                    )
                }
                for row in rows
            ],
            use_container_width=True,
            hide_index=True,
        )
        identity = st.selectbox(
            "选择旧记录更正", [row["id"] for row in rows], key="legacy_edit_record"
        )
        row = next(x for x in rows if x["id"] == identity)
        key = f"legacy_{identity}"
        restore_key = "training_restore:" + key
        if row.get("deleted_at"):
            _deleted_form(svc.repo, key)
            try:
                deletion, _ = svc._restore_source("set", row, svc._timestamp())
            except TrainingError as exc:
                st.warning(str(exc))
                return
            source = (_form_target(svc.repo), deletion["event_id"], row["revision"])
            previous = st.session_state.get(restore_key)
            st.session_state[restore_key] = source
            if st.button("恢复旧记录", key=key + "_restore"):
                if previous != source:
                    st.warning("删除事件已变化，请核对后再恢复。")
                elif _act(svc.undo_event, deletion["event_id"], base_revision=row["revision"]):
                    st.rerun()
            return
        st.session_state.pop(restore_key, None)
        baseline = _bind_set_form(svc.repo, row, "legacy", key)
        for field, label in _LEGACY_FIELDS.items():
            st.text_input(label, value=baseline["values"][field], key=key + "_" + field)
        if st.button("保存旧记录原始字段更正", key=key + "_save"):
            changes = {field: st.session_state[key + "_" + field] or None
                       for field in _form_dirty(key, baseline)}
            if not changes:
                st.info("原始字段没有变化。")
            elif saved := _act(svc.edit_legacy_set, identity, changes, base_revision=baseline["revision"]):
                _accept_set_form(saved, key, "legacy", changes)
                st.rerun()
        if st.button("删除旧记录（可撤销）", key=key + "_delete"):
            if _act(svc.delete_set, identity, base_revision=baseline["revision"]):
                _deleted_form(svc.repo, key)
                st.rerun()


def _session_details(svc, identity):
    """Explicit historical metadata editor; never part of the recording view."""

    session = svc.get_session(identity)
    st.subheader("训练信息与历史版本")
    _edit_session_history(svc, session, editor="details")
    if session["session_status"] in {"draft", "in_progress", "paused"}:
        status = "in_progress" if session["session_status"] == "paused" else "paused"
        if st.button("继续训练" if status == "in_progress" else "暂停训练",
                     key=f"session_status_{session['id']}_{session['revision']}"):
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


def _edit_session_history(svc, detail, *, editor="history"):
    """Bind input values and revision together, including across Streamlit reruns."""
    # A set may have the literal UUID "session", producing the prefix history_session.
    prefix = editor
    key = "training_form:" + prefix
    identity = detail["session_uuid"] or detail["id"]
    target = _form_target(svc.repo)
    baseline = st.session_state.get(key)
    if baseline and (baseline["id"] != identity or baseline["target"] != target):
        baseline = None
    if detail.get("deleted_at"):
        if baseline:
            _deleted_form(svc.repo, prefix)
        return
    fields = {"name": ("name", "更正训练名称"), "started_at": ("start", "更正训练开始时间（含时区）")}
    if editor == "details":
        fields = {"name": ("name", "训练名称"), "started_at": ("start", "真实开始时间（含时区）")}
    elif detail["session_status"] in {"completed", "aborted"}:
        fields["ended_at"] = ("end", "更正训练结束时间（含时区）")
    if not baseline:
        baseline = st.session_state[key] = {
            "id": identity, "target": target, "revision": detail["revision"],
            "values": {field: detail.get(field) or "" for field in fields},
            "suffixes": {field: f"session_{suffix}_{detail['id']}" for field, (suffix, _) in fields.items()},
        }
        for field, suffix in baseline["suffixes"].items():
            st.session_state[prefix + "_" + suffix] = baseline["values"][field]
    if baseline["revision"] != detail["revision"]:
        st.warning("这场训练已有新版本。请核对最新记录后重新编辑。")
        _hold_inputs(prefix, baseline)
        if st.button("重新读取训练信息", key=f"refresh_session_{identity}"):
            del st.session_state[key]
            st.rerun()
        return
    for field, (_, label) in fields.items():
        st.text_input(label, value=baseline["values"][field], key=prefix + "_" + baseline["suffixes"][field])
    if st.button("保存训练信息"):
        changes = {field: st.session_state[prefix + "_" + baseline["suffixes"][field]]
                   for field in _form_dirty(prefix, baseline)}
        if not changes:
            st.info("训练信息未改变。")
        elif any(not changes[k].strip() for k in ("started_at", "ended_at") if k in changes):
            st.error("请填写包含时区的实际时间，原记录未改。")
        elif _act(svc.update_session, identity, changes, base_revision=baseline["revision"]):
            del st.session_state[key]
            st.rerun()


def _history(svc):
    _exchange(svc)
    _legacy_history(svc)
    _conflicts(svc)
    total = svc.count_sessions(include_deleted=True)
    if not total:
        st.info("尚无训练记录。")
        return
    page_size = 50  # Display size only; every history page remains accessible.
    pages = (total + page_size - 1) // page_size
    page = 1
    if pages > 1:
        key = "training_history_page"
        st.session_state[key] = min(pages, max(1, st.session_state.get(key, 1)))
        page = st.number_input("训练历史页码", min_value=1, max_value=pages,
                               step=1, key=key)
        st.caption(f"共 {total} 次训练，每页最多 {page_size} 次；当前第 {page} / {pages} 页。")
    sessions = svc.list_sessions(include_deleted=True, limit=page_size,
                                 offset=(page - 1) * page_size)
    labels = {x["id"]: f"{x['session_date']} · {x['name']} · #{x['id']}" for x in sessions}
    if st.session_state.get("training_history_session") not in labels:
        st.session_state.pop("training_history_session", None)
    selected = st.selectbox("训练历史", list(labels), format_func=labels.get,
                            key="training_history_session")
    detail = svc.get_session(selected)
    if detail.get("deleted_at"):
        st.warning("这场训练已删除，以下保留历史记录／历史版本。当前统计排除这场训练，撤销删除后重新核对。")
    st.dataframe(
        [
            {
                k: x.get(k)
                for k in (
                    "set_uuid",
                    "exercise_name",
                    "completion_state",
                    "load_basis",
                    "load_value",
                    "reps",
                    "rir",
                    "stop_reason",
                    "deleted_at",
                )
            }
            for x in detail["sets"]
        ],
        use_container_width=True,
    )
    from healthzip.training.exchange import condition_review, repair_condition_owners

    review = condition_review(svc, detail)
    if review:
        st.warning("原组口径与动作设置有分歧，核对前不用于练前比较。分开定位会保留原值、编号及删除状态。")
        for row in review["repairs"]:
            recorded = LOAD_LABELS.get(row["stored_condition"]["load_basis"])
            parent = LOAD_LABELS.get(row["parent_condition"]["load_basis"])
            st.write(f"组 {row['set_uuid']} · {row['load_value']} {row['load_unit']} · 原组 {recorded} · 动作 {parent}")
        with st.expander("查看原组和动作的完整条件"):
            st.json(review["repairs"])
        if not detail.get("deleted_at") and st.button(
            "按原组口径分开定位", key=f"split_{selected}_{review['revision']}_{review['children']}"
        ):
            if _act(repair_condition_owners, svc, review):
                st.rerun()
    template_name = st.text_input("另存为模板名称")
    if st.button("按本次目标另存模板"):
        _act(svc.save_session_as_template, selected, template_name)
    with st.expander("历史逐组更正"):
        for instance in detail["exercises"]:
            if instance.get("catalog_active") is False:
                st.caption(instance["exercise"]["name"] + "：来源已停用，保留当时定义。")
            for row in instance["sets"]:
                _set_editor(svc.repo, svc, row, instance, key_prefix="history")
    if detail.get("session_status") in {"completed", "aborted"}:
        from healthzip.ui.current_training import render_objective_comparison
        from healthzip.ui.recommendation_page import render_candidates

        with st.expander("本次训练的客观对照", expanded=True):
            for instance in detail["exercises"]:
                st.write(instance["exercise"]["name"])
                render_objective_comparison(svc.repo, instance["id"])
        with st.expander("本次训练的建议与结束后反馈"):
            for instance in detail["exercises"]:
                render_candidates(
                    svc.repo, svc, detail, instance, allow_create=False, key_prefix="history_"
                )
    with st.expander("训练信息修订与删除"):
        _edit_session_history(svc, detail)
        key = f"delete_{selected}_{detail['revision']}_{detail['child_digest']}"
        if not detail.get("deleted_at") and st.button("删除此训练（可撤销）", key=key):
            if _act(svc.delete_session, selected, base_revision=detail["revision"],
                    expected_children=detail["child_digest"]):
                st.rerun()
    if detail.get("pending_time_sets"):
        st.warning(f"时间待补 {detail['pending_time_sets']} 组。请核对原始记录，未确定的时刻不用于时间趋势。")
    with st.expander("撤销与版本记录"):
        _session_events(svc, detail)


def _session_events(svc, detail):
    """Restrict both the displayed identity and the buttons to this session, including deletions."""
    identity = detail["session_uuid"] or str(detail["id"])
    rows = {str(r["set_uuid"] or r["id"]): r for r in detail["sets"]}
    # Drive the entity index with this session's IDs rather than scanning the user's audit log.
    events = svc.conn.execute(
        "WITH scope(kind, uid) AS (SELECT 'session', ? UNION ALL SELECT 'set', value FROM json_each(?)) "
        "SELECT e.event_id,e.recorded_at,e.entity_type,e.entity_id,e.action,e.status,"
        "json_type(e.result_json,'$.undo_target') AS undo_type FROM scope CROSS JOIN training_event e "
        "WHERE e.user_id=? AND e.entity_type=scope.kind AND e.entity_id=scope.uid "
        "ORDER BY e.rowid DESC",
        (identity, json.dumps(list(rows)), svc.user_id),
    ).fetchall()
    page_size = 30
    offset = 0
    if len(events) > page_size:
        pages = (len(events) + page_size - 1) // page_size
        page = st.number_input("本场操作页码", min_value=1, max_value=pages, step=1,
                               key=f"event_page_{detail['id']}")
        offset = (page - 1) * page_size
        st.caption(f"本场共 {len(events)} 条操作，第 {page} / {pages} 页。")
    labels = {
        "start_session": "开始训练", "update_session": "更新训练", "delete_session": "删除训练",
        "add_set": "添加组", "edit_set": "更正组", "delete_set": "删除组",
        "repair_condition_owner": "按原组口径分开定位",
        "undo_event": "撤销操作", "derive_rest": "重算实休", "update_set_target": "更正目标",
    }
    for event in events[offset:offset + page_size]:
        scope = detail["name"]
        if event["entity_type"] == "set":
            row = rows[event["entity_id"]]
            scope = f"{row['exercise_name']} · 第 {row['set_number']} 组"
        action = labels.get(event["action"], event["action"])
        applied = event["status"] == "applied"
        status = "已生效" if applied else "冲突"
        st.caption(f"{event['recorded_at']} · {scope} · {action} · {status}")
        if not applied or event["action"] == "derive_rest" or event["undo_type"] == "null":
            continue
        if detail.get("deleted_at") and event["entity_type"] == "set":
            continue
        if (event["entity_type"] == "set" and row.get("deleted_at") and not row.get("ended_at")
                and event["action"] == "delete_set"):
            end = st.text_input("恢复并补时，输入含时区的实际结束时间。留空则原时间待核。",
                                key="recover_end_" + event["event_id"])
            if end and st.button("恢复并补时（进行中组记为中止）", key="repair_" + event["event_id"]):
                if _act(svc.undo_event, event["event_id"], base_revision=row["revision"],
                        repair_time={"ended_at": end}):
                    st.rerun()
        if st.button("撤销此操作", key="undo_" + event["event_id"]):
            # The immutable event defines scope. The service checks intervening edits under lock.
            if _act(svc.undo_event, event["event_id"], base_revision=None):
                st.rerun()


def _conflicts(svc):
    from healthzip.training.offline_basis import decision_state

    for conflict in svc.list_conflicts():
        identity = conflict["id"]
        with svc.repo.transaction():
            preview = decision_state(svc, identity)
        if not preview or preview["resolved"]:
            continue
        current = preview["authoritative"] or {}
        key = f"{identity}_{current.get('revision')}"
        basis_key = f"seen_{svc.repo.activation_id}_{identity}"
        seen = st.session_state.get(basis_key)
        st.session_state[basis_key] = preview["decision_basis"]
        st.warning("有冲突的修改，当前事实尚未被覆盖。")
        st.write("当前版本", current)
        remove = preview["action"] == "delete_set"
        if preview["action"] == "review_concurrent_set":
            st.warning("同一动作组位有不同来源的新增记录。请逐组核对，确认或排除只影响当前这一组。")
        elif preview["action"] == "delete_session":
            st.warning("采纳将删除整场训练，以下原组将一起退出当前统计。")
        elif remove:
            st.warning(f"采纳将删除电脑端当前的 {current['exercise_name']} 第 {current['set_number']} 组，"
                       f"{current.get('load_value')} {current.get('load_unit')} × {current.get('reps')} 次。")
        else:
            st.write("提交的更改", preview["proposed"])
        if preview["preview_warning"]:
            st.warning(preview["preview_warning"])
        if preview["differences"]:
            st.write("排除前后" if "exclude_set" in preview["allowed_decisions"] else "采纳前后（当前值、待写值）",
                     preview["differences"])
        if preview["related_changes"]:
            st.write("关联变更", preview["related_changes"])
        if preview["affected_children"]:
            st.write("受影响的组", preview["affected_children"])
        if seen and seen != preview["decision_basis"]:
            st.warning("记录或待处理提议已改变，请核对最新内容后重新确认。")
        choice = st.selectbox(
            "选择保留的版本", preview["allowed_decisions"],
            format_func=lambda x: {
                "keep_current": "保留当前事实",
                "place_last": f"本组另计，放到第 {preview.get('append_number')} 组",
                "exclude_set": "仅排除此组（可撤销）",
                "apply_proposed": "确认删除整场" if preview["action"] == "delete_session" else (
                    "确认删除当前组" if remove else "应用提交的更改"),
                "keep_both": "同时保留两条，分开定位",
            }[x],
            key="conflict_choice_" + key,
        )
        if st.button("确认解决冲突", key="conflict_resolve_" + key):
            if seen == preview["decision_basis"] and _act(svc.resolve_conflict, identity, choice=choice, expected_revision=current.get("revision"),
                      decision_basis=seen):
                st.rerun()
    with st.expander("离线事件与重试"):
        st.write(svc.list_outbox())
        if st.button("重试待发送事件"):
            st.write(svc.replay_outbox())
