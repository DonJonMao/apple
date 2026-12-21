"""Explicit management actions; normal navigation never imports or writes analysis."""
from __future__ import annotations

import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import streamlit as st

from healthzip.ai.client import AIConfig
from healthzip.config import DEFAULT_DB_PATH
from healthzip.db import workspace as selection
from healthzip.db.repository import Repository
from healthzip.importers.apple_xml import import_apple_zip
from healthzip.importers.apple_zip import inspect_zip
from healthzip.importers.incremental import sync_folder


def _save_network_consent():
    from healthzip.ui.health_explanation import set_network_consent

    set_network_consent(st.session_state["_setting_network_consent"])


def import_feedback(result, *, sync=False):
    """Return a public receipt without paths, free-form exceptions or raw XML."""
    categories = result.get("category_counts")
    breakdown = ""
    if categories:
        general, cycle = categories["general"], categories["cycle"]
        breakdown = (f"其他健康与运动新增 {general['added']}、已存在 {general['existing']}。"
                     f"周期新增 {cycle['added']}、已存在 {cycle['existing']}、未选择 {cycle['unselected']}。"
                     f"暂不支持 {categories['unsupported']} 条。")
        children = categories.get("new_children", {})
        if any(children.values()):
            breakdown += f"另增运动统计 {children['statistics']} 条、运动事件 {children['events']} 条。"
        energy = categories.get("workout_energy", {})
        if energy.get("backfilled"):
            breakdown += f"已补齐 {energy['backfilled']} 条运动能量，场次和时长不重复计算。"
        if energy.get("equivalent"):
            breakdown += "另存了相同能量的原值或版本，场次和时长未重复计算。"
        if energy.get("measurement_pending"):
            breakdown += "同场运动的距离或时长有分歧。场次只计一次，请在运动记录中核对。"
        if energy.get("measurement_updated"):
            breakdown += "已保存同场运动的测量修订，场次未重复计算。"
        if energy.get("interval_corrected"):
            breakdown += "同一运动有时间修订，已按来源版本保留最新记录。"
        if energy.get("interval_pending"):
            breakdown += "同一标识有不同时间记录，核对前不汇总。请在导入与同步中核对对应记录。"
        if energy.get("pending"):
            breakdown += "导入时运动能量有分歧或单位、数值不明，核对前暂不汇总。请在「训练 → 运动记录」中选择对应日期核对。"
    if result.get("status") == "already_imported":
        return "info", "此前已导入，未重复写入。" + breakdown
    batches = result.get("batches", []) if sync else [result]

    def total(key, fallback=None):
        return sum(int(row.get(key, row.get(fallback, 0)) or 0) for row in batches)

    added, duplicate = total("new", "records_inserted"), total("duplicate", "records_deduplicated")
    updated, deleted = total("updated", "records_updated"), total("deleted")
    if total("kept"):
        breakdown += f"已按核对结果保留本机记录 {total('kept')} 条。"
    seen, skipped = total("records_seen"), total("records_skipped")
    issues = total("invalid", "errors_count") + len(result.get("errors") or [])
    failed = issues or result.get("status") in {"partial_failed", "failed"}
    if not seen and not added and not duplicate:
        if failed:
            cause = "文件解析未完成" if result.get("status") == "partial_failed" else "读取未完成"
            return "warning", cause + "，未新增记录。请检查文件是否完整、可读，格式是否正确。"
        if sync:
            if not result.get("files_seen"):
                return "info", "未找到可同步的 JSON 或 JSONL 文件。请检查所选目录。"
            if batches and all(row.get("status") == "unchanged" for row in batches):
                return "info", "文件未变化，未重复写入。"
        return "info", "未读到数据记录。请确认导出内容和日期范围。"

    parts = [f"读取 {seen:,} 条"] if seen else []
    hints = []
    if skipped:
        # A backfill can retain historical unknown types. Count this read only.
        reasons = result.get("skipped_by_reason", {})
        unknown = reasons.get("unknown_type", 0)
        if "skipped_by_reason" not in result:
            unknown = min(skipped, sum(result.get("unknown_type_counts", {}).values()))
        if unknown:
            parts.append(f"暂不支持 {unknown:,} 条")
            hints.append("请保留原包以便后续重新导入。")
        cycle = reasons.get("cycle_disabled", 0)
        if cycle:
            parts.append(f"未选周期数据，跳过 {cycle:,} 条")
        invalid = reasons.get("invalid_timestamp", 0)
        if invalid:
            parts.append(f"时间无效，跳过 {invalid:,} 条")
        other = skipped - unknown - cycle - invalid
        if other:
            parts.append(f"另跳过 {other:,} 条")
    children_added = bool(categories and any(categories.get("new_children", {}).values()))
    parts.append(f"新增 {added:,} 条" if added else ("未新增主记录" if children_added else "未新增"))
    for field, label in ((duplicate, "重复"), (updated, "更新"), (deleted, "删除")):
        if field:
            parts.append(f"{label} {field:,} 条")
    if failed:
        parts.append(f"{issues} 项需要检查" if issues else "部分未完成")
        if sync and any(row.get("conflicts") for row in batches):
            hints.append("无法确认先后的变更未写入。请查看同步核对明细。")
        else:
            hints.append("请检查数据格式、时间和文件完整性。")
    message = "，".join(parts) + "。" + "".join(hints) + breakdown
    if failed:
        return "warning", "本次读取未完成。" + message
    return ("info" if skipped or not (added or updated or deleted or children_added) else "success"), message


def import_summary(result, *, sync=False):
    style, message = import_feedback(result, sync=sync)
    getattr(st, style)(("增量同步 · " if sync else "Apple Health · ") + message)
    if not sync:
        return
    if result.get("errors"):
        st.warning("以下文件未读完，请核对错误行的字段、嵌套结构和完整性，然后重新扫描。")
        for error in result["errors"][:20]:
            st.text(error)
    for batch in result.get("batches", []):
        if not batch.get("conflicts"):
            continue
        with st.expander(f"同步核对明细 · 批次 {batch['batch_id']}"):
            st.caption("每批最多显示 20 条。处理后请重新扫描。核对码只对应本次看到的原记录和变更。")
            for conflict in batch["conflicts"]:
                st.text(conflict["guidance"])
                if "current" in conflict:
                    st.text(f"本机　{conflict['current']}\n传入　{conflict['incoming']}")
                st.json({k: v for k, v in conflict.items()
                         if k not in {"guidance", "confirm_change", "keep_current", "current", "incoming"} and v is not None})
                if conflict["confirm_change"]:
                    st.caption("采用传入变更")
                    st.code(conflict["confirm_change"], language=None)
                    st.caption("保留本机记录并完成核对")
                    st.code(conflict["keep_current"], language=None)


def _open_pending_energy(day, target):
    from healthzip.ui.calendar_cards import clear_card
    from healthzip.ui.navigation import select_destination

    clear_card()
    select_destination("运动")
    st.session_state.update(pending_workout=target, body_period="自定义", body_use_custom_dates=True,
                            body_custom_dates=(day, day), body_replay=False)


def _pending_energy_link(repo, timezone_name):
    from datetime import timezone

    from healthzip.analytics.workouts import completed_in_window
    from healthzip.science.contracts import instant

    zone = ZoneInfo(timezone_name)
    now = datetime.now(timezone.utc)
    floor = datetime.min.replace(tzinfo=timezone.utc)
    pending = []
    for item in repo.rows("""SELECT * FROM (
                 SELECT w.id,start_utc,end_utc,source_name,
                     (SELECT available_at FROM source_revision WHERE table_name='workout'
                      AND record_id=w.id ORDER BY revision_id DESC LIMIT 1) AS available_at,
                     (coalesce(json_extract(apple_energy_json,'$.reason')='pending',0)
                      OR (energy_value IS NULL AND coalesce(json_extract(apple_fields_json,'$.active.reason')='pending',0))) AS energy,
                     json_extract(apple_fields_json,'$.distance.reason') AS distance,
                     json_extract(apple_fields_json,'$.duration.reason') AS duration
                 FROM workout w WHERE source_kind='apple_zip' AND record_status='active')
                 WHERE energy OR distance='pending' OR duration='pending'"""):
        row = dict(item)
        if completed_in_window(row, floor, now, now):
            pending.append({**row, "local": instant(row["start_utc"]).astimezone(zone)})
    if not pending:
        return
    days = sorted({r["local"].date() for r in pending}, reverse=True)
    day = (st.selectbox("待核对的运动日期", days, format_func=lambda d: d.isoformat())
           if len(days) > 1 else days[0])
    choices = {r["id"]: r for r in sorted(pending, key=lambda r: (instant(r["start_utc"]), r["id"]))
               if r["local"].date() == day}
    labels = {key: f"{r['local']:%H:%M %z} · {r['source_name'] or '来源未注明'} · 本机记录 {key}"
              for key, r in choices.items()}
    target = (st.selectbox("待核对的运动", list(choices), format_func=labels.get)
              if len(choices) > 1 else next(iter(choices)))
    st.caption(f"当前资料中有 {len(pending)} 场运动的测量待核对。按开始日期查看 {day:%Y/%m/%d}。")
    label = "核对运动能量" if choices[target]["energy"] else "核对运动记录"
    st.button(label, key="open_pending_energy", on_click=_open_pending_energy, args=(day, (str(repo.path), target)))


def render_settings():
    st.subheader("设置")
    st.caption("管理当前数据工作区、导入来源和可选解释服务。")
    section = st.radio("设置内容", ["基础资料", "导入与同步", "模型与资料库", "数据诊断"], horizontal=True, key="settings_section")
    if section in {"基础资料", "数据诊断"} and not st.session_state.get("activation_id"):
        st.info("请先在“导入与同步”中启用已有库或新建工作区。")
        return
    if section == "基础资料":
        from healthzip.ui.basic_profile import render_basic_profile
        repo = Repository(st.session_state["database_path"], expected_activation=st.session_state.get("activation_id"))
        try:
            render_basic_profile(repo, st.session_state.get("analysis_timezone", "Asia/Shanghai"))
        finally:
            repo.close()
        from healthzip.ui.preferences import load_preferences, persist_widget
        workspace = st.session_state["database_path"]
        key = "cycle_enabled:" + str(Path(workspace).resolve())
        st.checkbox("在身体中显示周期与症状", value=bool(load_preferences(workspace).get("cycle_enabled")), key=key,
                    on_change=persist_widget, args=(workspace, key, "cycle_enabled"))
        return
    if section == "数据诊断":
        from healthzip.quality.coverage import inventory
        repo = Repository(st.session_state["database_path"], expected_activation=st.session_state.get("activation_id"))
        try:
            st.json(inventory(repo))
        finally:
            repo.close()
        return
    if section == "模型与资料库":
        _render_model_settings()
        if st.toggle("打开本地资料库管理", key="settings_library"):
            from healthzip.ui.knowledge_page import render_knowledge
            render_knowledge()
        return
    st.caption("保存工作区设置会启用已有副本。新建须选择空路径。原库自动保全，未发送的手机草稿请单独导出。")
    if Path(st.session_state["database_path"]).is_file():
        st.json(selection.inspect(st.session_state["database_path"]), expanded=False)
    with st.form("workspace_settings"):
        database = st.text_input("SQLite 路径", st.session_state.get("database_path", str(DEFAULT_DB_PATH)))
        zone = st.text_input("分析时区", st.session_state.get("analysis_timezone", "Asia/Shanghai"))
        existing = st.form_submit_button("保存工作区设置", type="primary")
        create = st.form_submit_button("新建并启用工作区")
        if existing or create:
            try:
                state = selection.activate(database, zone, expected=st.session_state.get("activation_id"),
                                           create=create, settings=True)
            except (ZoneInfoNotFoundError, ValueError, OSError, sqlite3.Error, selection.WorkspaceError) as exc:
                st.error(f"设置未保存：{exc}")
            else:
                from healthzip.ui.calendar_cards import clear_card
                clear_card()
                from healthzip.ui.health_explanation import set_network_consent
                set_network_consent(False)
                st.session_state["activation_id"] = state["activation_id"]
                st.session_state["database_path"] = state["path"]
                st.session_state["analysis_timezone"] = zone
                st.success("工作区与时区已保存；浏览器训练草稿按工作区隔离。")
    if not st.session_state.get("activation_id"):
        st.info("请先启用已有库或新建工作区。")
        return
    st.write("导入与同步")
    scope = str(Path(st.session_state["database_path"]).resolve())
    results = st.session_state.setdefault("workspace_import_results", {}).setdefault(scope, {})
    with st.form("apple_import"):
        uploaded_archive = st.file_uploader("上传 Apple Health ZIP", type=["zip"], key="apple_import_upload")
        archive = st.text_input("Apple Health ZIP 路径", "")
        st.caption("可上传导出压缩包或填写本机路径；上传文件优先使用，沿用同一流式导入。")
        include_cycle = st.checkbox("保留周期数据导入（可选）", value=False)
        submitted = st.form_submit_button("流式导入")
    if submitted:
        results.pop("import", None)
        try:
            repo = Repository(st.session_state["database_path"], expected_activation=st.session_state.get("activation_id"))
            try:
                with st.spinner("正在导入；保留原始来源与时间…"):
                    if uploaded_archive is not None:
                        with tempfile.TemporaryDirectory(prefix="healthzip-upload-", dir=repo.path.parent) as folder:
                            temporary = Path(folder) / "apple-health.zip"
                            uploaded_archive.seek(0)
                            with temporary.open("wb") as destination:
                                while block := uploaded_archive.read(1024 * 1024):
                                    destination.write(block)
                            inspect_zip(temporary)
                            results["import"] = import_apple_zip(temporary, repo, include_cycle=include_cycle).as_dict()
                    else:
                        inspect_zip(archive)
                        results["import"] = import_apple_zip(archive, repo, include_cycle=include_cycle).as_dict()
            finally:
                repo.close()
        except Exception as exc:
            results["import"] = {"status": "failed", "errors": [str(exc)]}
    if results.get("import"):
        import_summary(results["import"])
        if results["import"].get("status") != "failed":
            from healthzip.ui.weight_review import render_weight_review
            repo = Repository(st.session_state["database_path"], expected_activation=st.session_state.get("activation_id"))
            try:
                zone_name = st.session_state.get("analysis_timezone", "Asia/Shanghai")
                render_weight_review(repo, zone_name)
                _pending_energy_link(repo, zone_name)
            finally:
                repo.close()
    _review_intervals()
    with st.form("incremental_sync"):
        folder = st.text_input("手机增量同步目录（JSON/JSONL）", "")
        source = st.text_input("同步来源名称", "phone_export")
        confirmation = st.text_input("单条变更核对码（选填）", "")
        st.caption("不同设备请保持各自固定的来源名称。首次扫描请留空核对码。")
        sync = st.form_submit_button("扫描增量数据")
    if sync:
        results.pop("sync", None)
        repo = None
        try:
            repo = Repository(st.session_state["database_path"], expected_activation=st.session_state.get("activation_id"))
            with st.spinner("正在检查增量文件…"):
                results["sync"] = sync_folder(folder, repo, source_name=source or "phone_export",
                                              confirm_change=confirmation.strip() or None)
        except Exception as exc:
            results["sync"] = {"status": "failed", "errors": [str(exc)]}
        finally:
            if repo is not None:
                repo.close()
    if results.get("sync"):
        import_summary(results["sync"], sync=True)


def _review_intervals():
    from contextlib import closing

    from healthzip.db.apple_intervals import pending_intervals, resolve_interval

    database = Path(st.session_state["database_path"])
    if not database.is_file():
        return
    with closing(Repository(database, expected_activation=st.session_state.get("activation_id"))) as repo:
        for review in pending_intervals(repo):
            reason = ("起止时间有分歧" if len({(r["start_utc"], r["end_utc"]) for r in review["rows"]}) > 1
                      else "设备或测量记录有分歧")
            if review["reason"] == "ambiguous_workout_device":
                ids = "、".join(map(str, review["pending"]))
                st.warning(f"记录 {ids} 缺少设备，未计入。请核对其对应的设备记录，其他设备仍独立计入。")
            elif review["reason"] == "ambiguous_workout_identifier":
                ids = "、".join(map(str, review["pending"]))
                st.warning(f"记录 {ids} 的标识可对应多场运动，未计入。请核对对应记录，其他场次仍独立计入。")
            else:
                st.warning(f"同一运动标识的{reason}。请对照原件核对后选择计入的场次，其余版本保留供复核。")
            labels = {}
            for row in review["rows"]:
                labels[row["id"]] = (
                    f"记录 {row['id']} · {row['source_name'] or '来源未注明'} · {row['device'] or '设备未注明'}"
                    f" · {row['source_record_id'] or '未注明 UUID'}"
                    f" · {row['start_utc']} 至 {row['end_utc']} · {row['activity_type']}"
                    f" · {row['energy_value'] if row['energy_value'] is not None else '能量未定'} {row['energy_unit'] or ''}"
                )
            for uid in review["pending"]:
                if uid not in review["choices"]:
                    st.caption(labels[uid])
            if not review["choices"]:
                st.info("缺少可确认的版本，请先核对来源。原始记录均已保留。")
                continue
            token = review["token"]
            choice = st.radio("计入哪一场运动", review["choices"], format_func=labels.get,
                              index=None, key="interval:" + token)
            if st.button("确认运动时间版本", disabled=choice is None, key="accept_interval:" + token):
                try:
                    resolve_interval(repo, token, choice)
                except ValueError:
                    st.warning("运动记录已变化，请刷新并重新核对。")
                else:
                    st.rerun()


def _render_model_settings():
    st.write("模型解释")
    config = AIConfig.from_env()
    st.caption("已配置模型服务。" if config else "尚未配置模型服务；事实、图表与训练记录均可正常使用。")
    st.checkbox("允许将解释所需的最小结构化摘要发送到已配置模型服务",
                value=st.session_state.get("health_explanation_network_consent", False),
                key="_setting_network_consent", on_change=_save_network_consent)
    with st.expander("配置说明"):
        st.write("服务使用环境变量 HEALTHZIP_AI_BASE_URL、HEALTHZIP_AI_MODEL、HEALTHZIP_AI_API_KEY。"
                 "端点支持 JSON Schema 时，可设置 HEALTHZIP_AI_MUSCLE_JUDGMENT_SCHEMA=selection，让模型选择可核对的比较依据。"
                 "修改后重启本地服务。密钥不在页面回显或写入报告。")
        st.caption("授权在当前浏览会话内持续有效，可随时取消。周报、月报和练前回顾只发送研判所需的去标识记录，以及在本地资料库中获准发往当前模型的段落。")
