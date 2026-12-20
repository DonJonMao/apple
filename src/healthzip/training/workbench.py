"""Atomic workbench edits use the training event ledger and its write lock."""
import json
from copy import deepcopy
from datetime import datetime, timezone
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

from .daily_history import select_daily_history
from .semantics import TrainingError, numeric, timestamp

COPY_FIELDS = ("load_value", "load_unit", "reps", "duration_s", "distance_m")
TEXT_FIELDS = {"load_unit", "stop_reason", "set_type"}
MAIN_FIELDS = {*COPY_FIELDS, *TEXT_FIELDS, "body_mass_kg", "added_load_kg", "assistance_value", "rir", "rest_recorded_s"}


def command_event(command_id, purpose):
    return str(uuid5(NAMESPACE_URL, f"healthzip:workbench:{command_id}:{purpose}"))


def require_active(svc, session_id):
    session = svc._session(session_id)
    if session.get("deleted_at") or session["session_status"] not in {"draft", "in_progress", "paused"}:
        raise TrainingError("这场训练已结束或删除，请通过历史更正修改已有记录")
    return session


def add_exercises(svc, session_id, items, base_revision, event_id):
    session = svc._session(session_id)
    if not isinstance(items, list) or not 1 <= len(items) <= 50:
        raise TrainingError("请选择 1–50 个动作")
    identity = session["session_uuid"]

    def apply(current, eid, now):
        require_active(svc, identity)
        existing = {item["catalog_id"] for item in svc.get_session(identity)["exercises"]}
        added = []
        position = svc.conn.execute(
            "SELECT COALESCE(MAX(position),-1)+1 FROM training_session_exercise WHERE session_id=?",
            (current["id"],),
        ).fetchone()[0]
        for index, item in enumerate(items):
            exercise_id = item["exercise_id"] if isinstance(item, dict) else item
            repeat = isinstance(item, dict) and item.get("allow_repeat") is True
            if exercise_id in existing and not repeat:
                raise TrainingError("所选动作已在本场训练中，请明确选择“再次添加此动作”")
            exercise = svc.get_exercise(exercise_id)
            condition = {}
            # v1 commands predate the per-session choice. Preserve their
            # reviewed mapping contract. The current free picker defers reuse
            # until the chosen previous set has been explicitly confirmed.
            if not (isinstance(item, dict) and item.get("defer_conditions") is True):
                previous = svc.conn.execute(
                    "SELECT condition_json FROM training_session_exercise WHERE user_id=? "
                    "AND catalog_id=? AND definition_version=? ORDER BY rowid DESC LIMIT 1",
                    (svc.user_id, exercise_id, exercise["definition_version"]),
                ).fetchone()
                if previous:
                    candidate = json.loads(previous[0])
                    if candidate.get("load_basis_confirmed") is True:
                        condition = candidate
                        condition.pop("reviewed_anatomy_snapshot", None)
            instance_id = command_event(eid, f"exercise:{index}")
            # As in TrainingService.start_session, all rows of this single
            # atomic operation share its visibility timestamp. Nested public
            # mutations would have later timestamps than the parent snapshot.
            target = item.get("target_id") if isinstance(item, dict) else None
            plan = {"muscle_target_ids": [target]} if target is not None else {}
            svc._insert_exercise(current["id"], instance_id, exercise_id, condition,
                plan, position + index, exercise["definition_version"], bound_at=now,
                anatomy_from_plan=True, reuse_approved_anatomy=True)
            svc._insert_set(instance_id, command_event(eid, f"blank:{index}"), {}, {}, now)
            existing.add(exercise_id)
            added.append(instance_id)
        svc._advance_session_revision(current, now)
        return {**svc.get_session(identity), "added_instance_ids": added}

    return svc._mutate("add_exercises", "session", identity, {"exercises": items}, apply,
        event_id=event_id, base_revision=base_revision, before=lambda: svc._session(identity))


def _revision(payload):
    revision = payload.get("base_revision")
    if type(revision) is not int or revision < 1:
        raise TrainingError("缺少当前记录版本，请刷新记录后重试；本地输入仍会保留")
    return revision


def _add_exercises(svc, payload, event_id):
    return add_exercises(svc, payload["session_id"], payload.get("exercises"), _revision(payload), event_id)


def _click_time(value, session, received):
    """Use the clock captured by the click, including a delayed offline delivery."""
    if not value:
        raise TrainingError("缺少本组操作时刻，请核对后通过组详情补录")
    when = timestamp(value)
    actual = datetime.fromisoformat(when)
    if actual > datetime.fromisoformat(received) or (
        session.get("started_at") and actual < datetime.fromisoformat(session["started_at"])
    ):
        raise TrainingError("操作时间超出本场范围，请核对时钟或通过组详情补录")
    return when


def _set_start(svc, payload, event_id, received, *, cancel):
    row = svc.get_set(payload["set_id"])
    revision = _revision(payload)
    session = require_active(svc, row["session_id"])
    instance = svc.get_session_exercise(payload["instance_id"])
    if (row.get("deleted_at") or row.get("ended_at")
            or row["session_exercise_id"] != instance["id"]
            or instance.get("deleted_at") or instance.get("replaced_by_instance_id")):
        raise TrainingError("动作或组状态已变，请核对当前记录")
    if cancel:
        if row["completion_state"] != "in_progress" or not row.get("started_at"):
            raise TrainingError("仅可撤销正在进行的本组开始记录")
        changes = {"started_at": None, "completion_state": "draft"}
    else:
        when = _click_time(payload.get("started_at"), session, received)
        role = payload.get("set_type", row["set_type"])
        if row["completion_state"] == "in_progress" and row.get("started_at") == when and (
            row["revision"] == revision + 1 and row["set_type"] == role
        ):
            return {**row, "already_started": True}
        if row["completion_state"] != "draft" or row.get("started_at"):
            raise TrainingError("本组已有记录，请从详情核对时间")
        changes = {"started_at": when, "completion_state": "in_progress", "set_type": role}
    return svc.edit_set(row["set_uuid"], changes, base_revision=revision, event_id=event_id)


def _review_required(current, identity):
    return {"status": "conflicted", "current_revision": current["revision"], "conflict_id": identity}


def _resolve_set_conflict(svc, payload, current, event_id, changes=None):
    """Bind the user's choice to one edit and the version they actually reviewed."""
    revision = _revision(payload)
    identity = payload.get("conflict_id")
    if payload.get("instance_id") != current.get("session_exercise_id"):
        raise TrainingError("请回到原动作核对这组记录")
    if revision != current["revision"]:
        return _review_required(current, identity)
    if not identity and changes is None:
        # Older clients may report a rejected second completion without a persisted conflict.
        return current
    found = svc.conn.execute(
        "SELECT 1 FROM training_conflict c JOIN training_event e ON e.event_id=c.event_id "
        "WHERE c.id=? AND c.user_id=? AND c.entity_type='set' AND c.entity_id=? AND e.action='edit_set'",
        (identity, svc.user_id, current["set_uuid"]),
    ).fetchone()
    if not found:
        raise TrainingError("冲突与本组不符，请核对原组")
    from .offline_basis import decision_state

    basis = payload.get("decision_basis")
    if basis is not None and decision_state(svc, identity)["decision_basis"] != basis:
        return _review_required(current, identity)
    return svc.resolve_conflict(identity, choice="keep_current" if changes is None else "merge_explicit",
                                changes=changes, expected_revision=revision, event_id=event_id,
                                decision_basis=basis)


def _save_set(svc, payload, event_id, received):
    current = svc.get_set(payload["set_id"])
    if current.get("deleted_at"):
        raise TrainingError("此组已删除，请先撤销删除")
    session = svc._session(current["session_id"])
    if session.get("deleted_at"):
        raise TrainingError("所属训练已删除，请先撤销删除再更正记录")
    changes = deepcopy(payload.get("changes") or {})
    if set(changes) - MAIN_FIELDS:
        raise TrainingError("该字段请在组详情中保存")
    # The workbench accepts only a direct manual entry. Never source this
    # value from the timer, elapsed timestamps, a protocol or a previous set.
    if "rest_recorded_s" in changes:
        changes["rest_recorded_method"] = "manual" if changes["rest_recorded_s"] is not None else None
    if current.get("completion_state") == "completed":
        if not payload.get("correction"):
            # Another tab finished the draft after conflict review. Equal
            # values are not permission to discard an outstanding decision.
            if payload.get("conflict_id"):
                return _review_required(current, payload["conflict_id"])
            # A second completion is read-only, including after a lost receipt.
            if payload.get("complete"):
                equivalent = all(
                    (current.get(key) or None) == (value or None) if key in TEXT_FIELDS or key == "rest_recorded_method"
                    else numeric(current.get(key), key, integer=key == "reps") == numeric(value, key, integer=key == "reps")
                    for key, value in changes.items()
                )
                if not equivalent:
                    return svc._mutate(
                        "edit_set", "set", current["set_uuid"], changes, None,
                        event_id=event_id, base_revision=_revision(payload),
                        before=lambda: current, force_conflict=True,
                    )
                return {**current, "status": "saved", "already_completed": True}
            raise TrainingError("已完成组请使用“更正”保存修改")
    elif not payload.get("correction"):
        require_active(svc, current["session_id"])
    if payload.get("complete"):
        changes["completion_state"] = "completed"
        if "ended_at" in payload:
            changes["ended_at"] = _click_time(payload["ended_at"], session, received)
        elif payload.get("correction") and not current.get("ended_at") and not changes.get("ended_at"):
            raise TrainingError("请填写本组实际结束时间，本次尚未记为完成")
    elif current.get("completion_state") not in {"completed", "in_progress"}:
        changes["completion_state"] = "draft"
    # Service merges only supplied fields into the current actual record,
    # preserving hidden quality/pain/relations/times and planned targets.
    if payload.get("conflict_id"):
        return _resolve_set_conflict(svc, payload, current, event_id, changes)
    return svc.edit_set(current["set_uuid"], changes, base_revision=_revision(payload), event_id=event_id)


def _apply_session_review_option(svc, payload, state, event_id, *, checking):
    """Bind the active browser session; the write service rechecks the signed option."""
    current = state.get("session_id")
    if not current or svc._session(current)["id"] != svc._session(payload["session_id"])["id"]:
        raise TrainingError("当前训练已切换，请回到对应训练核对本组")
    _revision(payload)
    command = svc.check_session_review_option if checking else svc.apply_session_review_option
    return command(payload, current_session_id=current, context_id=state.get("context_id"), event_id=event_id)


def _dispatch(svc, action, p, state, event_id, received, clock):
    if action in {"apply_session_review_option", "check_session_review_option"}:
        return _apply_session_review_option(svc, p, state, event_id, checking=action == "check_session_review_option")
    if action == "start_session":
        # Never accept a selected calendar date as today's occurrence time.
        started = clock(ZoneInfo(state.get("timezone_name", "Asia/Shanghai")))
        title = str(p.get("name") or "")
        if not title and not p.get("template_id"):
            title = started.strftime("%m月%d日 %H:%M 训练")
        return svc.start_session(title, template_id=p.get("template_id") or None,
            started_at=started.isoformat(), event_id=event_id)
    if action == "copy_session":
        return svc.copy_session(p["source_session_id"],
            source_revision=p.get("source_revision"), expected_children=p.get("expected_children"),
            timezone_name=state.get("timezone_name", "Asia/Shanghai"),
            allow_active=p.get("allow_active") is True, event_id=event_id)
    if action == "record_conditions":
        from .free_recording import record_conditions

        return record_conditions(svc, p, state["session_id"], _revision(p), event_id,
                                 clock(timezone.utc).isoformat())
    if action == "add_exercises":
        return _add_exercises(svc, p, event_id)
    if action in {"add_set", "copy_history"}:
        instance = svc.get_session_exercise(p["instance_id"])
        require_active(svc, instance["session_id"])
        if instance["revision"] != _revision(p):
            return {"status": "conflicted", "current_revision": instance["revision"],
                    "message": "动作条件已变化，请保留输入并重新核对"}
        source = p.get("source_set_id") if action == "copy_history" else p.get("copy_from_set_id")
        if not source:
            if action == "copy_history":
                raise TrainingError("缺少要复制的历史组，请刷新历史")
            return svc.add_set(instance["id"], expected_exercise_revision=_revision(p), event_id=event_id)
        revision = p.get("source_revision")
        if action == "copy_history":
            history = select_daily_history(svc, instance, cutoff_time=timestamp())
            if source not in {item["set_uuid"] for item in history["records"]}:
                raise TrainingError("这条记录已不属于最近一次动作历史，请重新打开历史")
            cached = state.get("history") or {}
            if revision is None and cached.get("instance_id") == instance["id"]:
                # The original component supplied only a UUID. Its server-side
                # display snapshot, when available, binds that legacy click.
                revision = next((r["revision"] for r in cached["records"] if r["set_uuid"] == source), None)
        elif svc.get_set(source)["session_exercise_id"] != instance["id"]:
            raise TrainingError("复制上一组只能使用本动作实例的记录")
        return svc.copy_set_draft(source, revision, instance["id"], base_revision=_revision(p),
                                  confirm_conditions=p.get("confirm_conditions"), event_id=event_id)
    if action == "reorder_exercises":
        require_active(svc, p["session_id"])
        return svc.reorder_exercises(p["session_id"], p["instance_ids"],
            base_revision=_revision(p), event_id=event_id)
    if action in {"start_set", "cancel_set_start"}:
        return _set_start(svc, p, event_id, received, cancel=action == "cancel_set_start")
    if action == "keep_current_set":
        return _resolve_set_conflict(svc, p, svc.get_set(p["set_id"]), event_id)
    if action == "save_set":
        return _save_set(svc, p, event_id, received)
    if action == "abort_session":
        current = require_active(svc, p["session_id"])
        return svc.update_session(current["session_uuid"],
            {"session_status": "aborted", "ended_at": timestamp()},
            base_revision=_revision(p), event_id=event_id)
    if action == "update_session":
        current = svc._session(p["session_id"])
        changes = deepcopy(p.get("changes") or {})
        if set(changes) - {"name", "notes", "session_status", "ended_at"}:
            raise TrainingError("此入口仅编辑训练名称、备注或中断状态")
        if current.get("deleted_at"):
            raise TrainingError("请先撤销删除")
        if "notes" in changes:
            changes["feedback"] = {**(current.get("feedback") or {}), "notes": changes["notes"]}
        if "session_status" in changes:
            require_active(svc, p["session_id"])
            if changes["session_status"] not in {"paused", "in_progress", "aborted"}:
                raise TrainingError("结束训练请使用结束摘要确认入口")
            if changes["session_status"] == "aborted":
                changes.setdefault("ended_at", timestamp())
        if "ended_at" in changes and changes.get("session_status") != "aborted":
            raise TrainingError("更正训练时间请打开训练详情")
        return svc.update_session(p["session_id"], changes, base_revision=_revision(p), event_id=event_id)
    if action in {"end_session", "revise_session_feedback"}:
        current = svc._session(p["session_id"])
        closed = current.get("session_status") in {"completed", "aborted"} and not current.get("deleted_at")
        correcting = action == "revise_session_feedback"
        if correcting:
            if not closed or set(p) - {"session_id", "base_revision", "notes", "session_rpe",
                                       "duration_minutes", "rpe_scale"}:
                raise TrainingError("补记仅能更新已结束训练的反馈，不能改变组或结束时间")
        elif not closed:
            require_active(svc, p["session_id"])
        if closed and (not correcting or current["revision"] != _revision(p)):
            return {"status": "conflicted", "current_revision": current["revision"],
                    "current": current, "proposed": p,
                    "message": "训练已在另一处结束。本次反馈尚未保存，请核对已存内容后补记。"}
        minutes = numeric(p.get("duration_minutes"), "训练时长分钟")
        score = numeric(p.get("session_rpe", current.get("session_rpe")), "整场主观用力")
        feedback = deepcopy(current.get("feedback") or {})
        if "notes" in p:
            feedback["notes"] = p["notes"]
        duration_seconds = minutes * 60 if minutes is not None else None
        duration_protocol = "user_elapsed_including_rest" if minutes is not None else None
        if "duration_minutes" not in p:
            duration_seconds = current.get("duration_seconds")
            duration_protocol = current.get("duration_protocol")
        scale = p.get("rpe_scale", current.get("session_rpe_scale")) or "cr10"
        collected_at = (timestamp() if "session_rpe" in p else current.get("session_rpe_collected_at")) if score is not None else None
        if correcting:
            changes = {}
            if "notes" in p:
                changes.update(notes=p["notes"], feedback=feedback)
            if "session_rpe" in p or "rpe_scale" in p:
                changes.update(session_rpe=score, session_rpe_scale=scale if score is not None else None,
                               session_rpe_collected_at=collected_at)
            if "duration_minutes" in p:
                changes.update(duration_seconds=duration_seconds, duration_protocol=duration_protocol)
            if not changes:
                raise TrainingError("尚未填写需要补记的反馈")
            return svc.update_session(p["session_id"], changes, base_revision=_revision(p), event_id=event_id)
        discard = p.get("discard_drafts")
        if "discard_drafts" in p:
            # The workbench command holds a single write transaction. A new draft
            # or a remotely completed set invalidates the reviewed selection.
            live = {row["set_uuid"]: row["revision"] for row in svc.conn.execute(
                "SELECT set_uuid,revision FROM strength_set WHERE user_id=? AND session_id=? "
                "AND completion_state IN ('draft','in_progress') AND deleted_at IS NULL",
                (svc.user_id, current["id"]))}
            if (not isinstance(discard, dict) or any(type(v) is not int for v in discard.values())
                    or live != discard or current["revision"] != _revision(p)):
                return {"status": "conflicted", "message": "未完成组已变化，请重新核对结束摘要"}
            for identity, revision in live.items():
                result = svc.delete_set(identity, base_revision=revision,
                    event_id=command_event(event_id, "discard:" + identity))
                if result["status"] != "saved":
                    raise TrainingError("草稿在结束前已变更，请重新核对")
        result = svc.end_session(p["session_id"], base_revision=_revision(p), event_id=event_id,
            feedback=feedback, notes=p.get("notes"),
            session_rpe=score, rpe_scale=scale if score is not None else None,
            rpe_collected_at=collected_at, duration_seconds=duration_seconds,
            duration_protocol=duration_protocol)
        if discard is not None:
            if result["status"] != "saved":
                raise TrainingError("训练在结束前已变更，请重新核对")
            result["discarded_draft_count"] = len(discard)
        return result
    if action == "delete_set":
        return svc.delete_set(p["set_id"], base_revision=_revision(p), event_id=event_id)
    if action == "delete_session":
        if not p.get("expected_children"):
            raise TrainingError("缺少本场组版本，请重新打开训练核对后再删除")
        return svc.delete_session(p["session_id"], base_revision=_revision(p),
                                  expected_children=p["expected_children"], event_id=event_id)
    if action == "undo":
        return svc.undo_event(p["event_id"], base_revision=_revision(p), event_id=event_id)
    if action == "favorite":
        svc.favorite(p["exercise_id"], bool(p.get("enabled")))
        return {"status": "saved", "exercise_id": p["exercise_id"]}
    if action == "timer":
        current = require_active(svc, p["session_id"])
        if current["revision"] != _revision(p):
            return {"status": "conflicted", "current_revision": current["revision"]}
        return svc.rest_timer(p["session_id"], p["action"], target_seconds=p.get("target_seconds"))
    raise TrainingError("未知训练操作")


def execute_command(svc, identity, action, payload, state, *, clock=datetime.now):
    """Write and acknowledge one command before the UI changes selected session."""
    if not isinstance(identity, str) or not 1 <= len(identity) <= 128:
        raise TrainingError("缺少稳定请求身份")
    if not isinstance(action, str) or not isinstance(payload, dict):
        raise TrainingError("操作格式无效")

    def apply(old, eid, now):
        result = _dispatch(svc, action, payload, state, command_event(eid, "operation"), now, clock)
        return {"status": result.get("status", "saved"), "data": result}

    return svc._mutate("workbench_command", "ui_command", identity,
                       {"action": action, "payload": payload}, apply,
                       event_id=identity, invalidates=False)
