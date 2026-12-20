"""Token endpoint adapter for the downloadable browser training recorder."""

from __future__ import annotations

import json
from pathlib import Path

from .semantics import TrainingError
from .service import TrainingService

OPERATIONS = {
    "create_exercise",
    "create_equipment",
    "create_template",
    "update_template",
    "start_session",
    "add_exercise",
    "add_set",
    "edit_set",
    "delete_set",
    "update_session",
    "end_session",
    "delete_session",
    "undo_event",
    "resolve_conflict",
    "recommendation_feedback",
    "reorder_exercises",
}


def browser_bootstrap(repo) -> dict:
    from .catalog_import import public_catalog, published_snapshot
    from .catalog_media import media_for

    svc = TrainingService(repo)
    sessions = svc.list_sessions(limit=30)
    templates = svc.list_templates()
    # A presentation can change without changing the physical definition version.
    # Keep each template's frozen view; the browser uses its own item snapshot first.
    definitions = [
        item.get("exercise_snapshot")
        or svc.get_exercise(item["exercise_id"], item["definition_version"])
        for template in templates
        for item in template["items"]
    ]
    catalog = svc.search_exercises()
    for item in catalog:
        item["media"] = [
            {k: v for k, v in media.items() if k not in {"local_path", "error"}}
            for media in media_for(repo.conn, item["exercise_id"])
        ]
    return {
        "schema_version": "1.3.0",
        "catalog": catalog,
        "catalog_snapshot_id": published_snapshot(repo.conn),
        "catalog_public_ids": [x["exercise_id"] for x in public_catalog(repo)["items"]],
        "catalog_definitions": definitions,
        "equipment": svc.list_equipment(),
        "templates": templates,
        "sessions": [svc.get_session(row["id"]) for row in sessions],
        "conflicts": svc.list_conflicts(),
        "private_data": True,
    }


def _decision_state(svc, conflict_id):
    """Fresh snapshot even for an old session omitted by the bootstrap cache."""
    row = svc.conn.execute(
        "SELECT entity_type, entity_id, resolved_by_event_id FROM training_conflict "
        "WHERE user_id=? AND id=?", (svc.user_id, conflict_id)
    ).fetchone()
    if not row or row["entity_type"] not in {"set", "session"}:
        return {}
    read = svc.get_set if row["entity_type"] == "set" else svc._session
    return {"authoritative": read(row["entity_id"]),
            "resolved": row["resolved_by_event_id"] is not None}


def _session_key(svc, args, by_exercise, by_set):
    # Use resolved identities, never an unverified scope supplied by the browser.
    key = args.get("session_id")
    exercise = args.get("session_exercise_id")
    set_id = args.get("set_id")
    try:
        if key is None and exercise:
            key = by_exercise.get(exercise) or svc.get_session_exercise(exercise)["session_id"]
        if key is None and set_id:
            key = by_set.get(set_id) or svc.get_set(set_id)["session_id"]
        if key is not None:
            key = svc._session(key)["session_uuid"] or str(key)
    except TrainingError:
        pass  # A start event can introduce a new session UUID.
    if exercise:
        by_exercise[exercise] = key
    if set_id:
        by_set[set_id] = key
    return key


def apply_deferred(svc, operation, arguments, *, created=()):
    """Both persistent queues have the same rules for delayed commands."""
    if operation not in OPERATIONS:
        raise TrainingError("此操作不能离线执行")
    if operation == "delete_session" and not arguments.get("expected_children"):
        raise TrainingError("删除请求缺少本场组版本，请刷新后重新确认")
    if operation == "add_set" and arguments.get("allow_completed_session"):
        raise TrainingError("离线页不能向已结束训练追加组，请复制到新训练")
    if operation == "add_set" and type(arguments.get("expected_exercise_revision")) is not int:
        # An older client can only replay an exact receipt (checked by the
        # ledger), or reference the original exercise created in this batch.
        if "expected_exercise_revision" in arguments or (
            arguments.get("session_exercise_id") not in created and not svc.conn.execute(
                "SELECT 1 FROM training_event WHERE user_id=? AND event_id=? AND action='add_set'",
                (svc.user_id, arguments.get("event_id")),
            ).fetchone()
        ):
            raise TrainingError("缺少动作版本，请保留输入并重新核对重量口径")
    if operation in {"end_session", "undo_event"} and type(arguments.get("base_revision")) is not int:
        raise TrainingError("缺少已核对的修订，请刷新后重新确认")
    return getattr(svc, operation)(**arguments)


def apply_event_batch(repo, events: list, *, device_id: str = "browser-local") -> dict:
    if not isinstance(events, list) or len(events) > 100:
        raise TrainingError("每批最多100个训练事件")
    if not isinstance(device_id, str) or not device_id or len(device_id) > 100:
        raise TrainingError("无效 device_id")
    svc = TrainingService(repo, device_id=device_id)
    results = []
    blocked, by_exercise, by_set = set(), {}, {}
    created = set()
    for event in events:
        if not isinstance(event, dict):
            raise TrainingError("事件必须是对象")
        identity, operation, arguments = (
            event.get("event_id"),
            event.get("operation"),
            event.get("arguments"),
        )
        if not isinstance(identity, str) or not identity or len(identity) > 150:
            raise TrainingError("每个事件必须具有稳定的客户端 event_id")
        if operation not in OPERATIONS or not isinstance(arguments, dict):
            raise TrainingError("未授权的训练操作或参数格式")
        if "user_id" in arguments or "device_id" in arguments:
            raise TrainingError("客户端不能扩展数据访问身份")
        if "event_id" in arguments and arguments["event_id"] != identity:
            raise TrainingError("事件ID不一致")
        try:
            key = _session_key(svc, arguments, by_exercise, by_set)
        except (TypeError, ValueError, OverflowError) as exc:
            raise TrainingError("无效训练标识") from exc
        if key in blocked or (key is None and blocked):
            continue
        receipt = {"event_id": identity}
        try:
            result = apply_deferred(svc, operation, {**arguments, "event_id": identity}, created=created)
            if operation == "add_exercise" and result.get("status") == "saved":
                created.add(result["id"])
            state = "conflicted" if result.get("status") == "conflicted" else "applied"
            receipt.update(status=state, result=result)
        except (TrainingError, ValueError, TypeError, KeyError) as exc:
            receipt.update(status="failed", error=str(exc)[:500])
        if operation == "resolve_conflict" or receipt["status"] == "conflicted":
            conflict_id = arguments.get("conflict_id") or receipt.get("result", {}).get("conflict_id")
            if isinstance(conflict_id, str):
                receipt.update(_decision_state(svc, conflict_id))
        results.append(receipt)
        if receipt["status"] != "applied":
            if key is None:
                break  # Unknown dependencies must wait for an explicit decision.
            blocked.add(key)
    return {"results": results, "processed": len(results), "submitted": len(events)}


def recorder_html(repo=None, *, include_packaged_media=True) -> bytes:
    """Embed installed public catalog; seed fallback only before any installation."""
    from .catalog_import import public_catalog
    from .catalog_media import MEDIA_STATUS_LABELS, media_for
    from .catalog_terms import CHINESE_NAME_STATUS_LABELS, EQUIPMENT_LABELS, PATTERN_LABELS

    template = Path(__file__).parents[1] / "ui" / "offline_recorder.html"
    seed = json.loads(Path(__file__).with_name("exercise_catalog_seed.json").read_text())
    public_data = (
        public_catalog(repo)
        if repo is not None
        else {"items": seed["exercises"], "snapshot_id": seed["catalog_version"]}
    )
    public = [
        {
            key: item.get(key)
            for key in (
                "exercise_id",
                "definition_version",
                "name_zh",
                "recording_mode",
                "equipment_type",
                "default_load_basis",
                "display_regions",
                "movement_patterns",
                "side",
                "variant_notes",
                "aliases_zh",
                "name_en",
                "source",
                "names",
                "description",
                "description_language",
            )
        }
        for item in public_data["items"]
    ]
    if repo is not None:
        for item in public:
            item["media"] = [
                {
                    **{k: v for k, v in media.items() if k not in {"local_path", "error"}},
                    **(
                        {"package_path": "media/" + media["blob_hash"]}
                        if include_packaged_media and media["local_path"] else {}
                    ),
                }
                for media in media_for(repo.conn, item["exercise_id"])
            ]
    payload = json.dumps(public, ensure_ascii=False).replace("<", "\\u003c")
    return (
        template.read_text()
        .replace("__PUBLIC_CATALOG_JSON__", payload)
        .replace("__CATALOG_SNAPSHOT_JSON__", json.dumps(public_data["snapshot_id"]))
        .replace(
            "__MEDIA_STATUS_LABELS_JSON__", json.dumps(MEDIA_STATUS_LABELS, ensure_ascii=False)
        )
        .replace(
            "__CHINESE_NAME_STATUS_LABELS_JSON__",
            json.dumps(CHINESE_NAME_STATUS_LABELS, ensure_ascii=False),
        )
        .replace("__EQUIPMENT_LABELS_JSON__", json.dumps(EQUIPMENT_LABELS, ensure_ascii=False))
        .replace("__PATTERN_LABELS_JSON__", json.dumps(PATTERN_LABELS, ensure_ascii=False))
        .replace(
            "__REGION_LABELS_JSON__",
            json.dumps({x["id"]: x["label"] for x in seed["display_regions"]}, ensure_ascii=False),
        )
        .encode("utf-8")
    )
