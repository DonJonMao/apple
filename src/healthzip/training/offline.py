"""Token endpoint adapter for the downloadable browser training recorder."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

from healthzip.db.publication import PublicationPending, check_training_receipt

from .offline_basis import (
    MissingPredecessor,
    _bind_predecessors,
    decision_state,
    receipt_basis,
    session_with_basis,
    validate_observation,
    with_basis,
)
from .semantics import TrainingError, json_text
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
    svc = TrainingService(repo)
    with repo.transaction():
        return _bootstrap(repo, svc)


def _bootstrap(repo, svc):
    from .catalog_import import public_catalog, published_snapshot
    from .catalog_media import media_for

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
    conflicts = svc.list_conflicts()
    return {
        "schema_version": "1.3.0",
        "protocol": 2, **_target(repo),
        "catalog": catalog,
        "catalog_snapshot_id": published_snapshot(repo.conn),
        "catalog_public_ids": [x["exercise_id"] for x in public_catalog(repo)["items"]],
        "catalog_definitions": definitions,
        "equipment": [with_basis(svc, "equipment", x) for x in svc.list_equipment()],
        "templates": [with_basis(svc, "template", x) for x in templates],
        "sessions": [session_with_basis(svc, svc.get_session(row["id"])) for row in sessions],
        "conflicts": conflicts,
        "previews": [decision_state(svc, c["id"]) for c in conflicts],
        "private_data": True,
    }


def _session_key(svc, args, by_exercise, by_set):
    # Use resolved identities, never an unverified scope supplied by the browser.
    key = args.get("session_id")
    exercise = args.get("session_exercise_id")
    set_id = args.get("set_id")
    if args.get("conflict_id"):
        subject = svc.conn.execute(
            "SELECT entity_type,entity_id FROM training_conflict WHERE user_id=? AND id=?",
            (svc.user_id, args["conflict_id"]),
        ).fetchone()
    elif args.get("original_event_id"):
        subject = svc.conn.execute(
            "SELECT entity_type,entity_id FROM training_event WHERE user_id=? AND event_id=?",
            (svc.user_id, args["original_event_id"]),
        ).fetchone()
    else:
        subject = None
    if subject and subject[0] == "set":
        set_id = subject[1]
    if subject and subject[0] == "session":
        key = subject[1]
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


def apply_deferred(svc, operation, arguments, *, created=None):
    """Both persistent queues have the same rules for delayed commands."""
    if operation not in OPERATIONS:
        raise TrainingError("此操作不能离线执行")
    if operation == "delete_session" and not arguments.get("expected_children"):
        raise TrainingError("删除请求缺少本场组版本，请刷新后重新确认")
    if operation == "add_set" and arguments.get("allow_completed_session"):
        raise TrainingError("离线页不能向已结束训练追加组，请复制到新训练")
    args = dict(arguments)
    expected = args.pop("expected_basis", None)
    with svc._transaction():
        # Check the observation and mutate under one writer lock. On a
        # retry the ledger verifies the original command, not current heads.
        saved = svc.conn.execute(
            "SELECT payload_json FROM training_event WHERE user_id=? AND event_id=?",
            (svc.user_id, args.get("event_id")),
        ).fetchone()
        if not saved:
            if operation == "add_set" and type(args.get("expected_exercise_revision")) is not int:
                if ("expected_exercise_revision" in args
                        or not created or args.get("session_exercise_id") not in created["exercise"]):
                    raise TrainingError("缺少动作版本，请保留输入并重新核对重量口径")
            if operation in {"end_session", "undo_event"} and type(args.get("base_revision")) is not int:
                raise TrainingError("缺少已核对的修订，请刷新后重新确认")
            validate_observation(svc, operation, args, expected, created)
        if (operation == "resolve_conflict" and isinstance(expected, dict)
                and (not saved or "decision_basis" in json.loads(saved[0]))):
            args["decision_basis"] = expected.get("decision")
        return receipt_basis(svc, getattr(svc, operation)(**args))


def _target(repo):
    return {"workspace_uuid": repo.workspace_uuid, "activation_id": repo.activation_id}


def _validate(event):
    if not isinstance(event, dict):
        raise TrainingError("事件必须是对象")
    identity, operation, args = event.get("event_id"), event.get("operation"), event.get("arguments")
    if not isinstance(identity, str) or not 1 <= len(identity) <= 150:
        raise TrainingError("每个事件必须具有稳定的客户端 event_id")
    if not isinstance(operation, str) or operation not in OPERATIONS or not isinstance(args, dict):
        raise TrainingError("未授权的训练操作或参数格式")
    if "user_id" in args or "device_id" in args or "decision_basis" in args:
        raise TrainingError("客户端不能扩展数据访问身份")
    if args.get("event_id", identity) != identity:
        raise TrainingError("事件ID不一致")
    basis = args.get("expected_basis")
    if isinstance(basis, dict):
        for item in [basis, basis.get("inventory")]:
            for ref in item.values() if isinstance(item, dict) else ():
                if (isinstance(ref, dict) and "after" in ref
                        and (set(ref) != {"after"} or not isinstance(ref["after"], str)
                             or not ref["after"] or ref["after"] == identity)):
                    raise TrainingError("无效的前驱依据")
    previous = event.get("previous_event_id")
    if previous is not None and (not isinstance(previous, str) or not previous or previous == identity):
        raise TrainingError("前驱事件编号无效")
    for key in ("set_id", "session_exercise_id", "session_id", "original_event_id", "conflict_id"):
        if key in args and not (isinstance(args[key], str) or
                                type(args[key]) is int and 0 < args[key] < 2**63):
            raise TrainingError("无效训练标识")


def _signature(svc, event):
    # Bind *what was seen*, not merely the normalized service arguments.
    args = event["arguments"]
    basis = args.get("expected_basis")
    # Before a crash the unsent copy may still name a predecessor by ID,
    # while a later copy has its exact server receipt inlined. They agree
    # only if that device's immutable receipt supplies the identical basis.
    if isinstance(basis, dict):
        try:
            args = {**args, "expected_basis": _bind_predecessors(svc, basis, True)}
        except (MissingPredecessor, KeyError):
            pass
    intent = [svc.device_id, event["operation"], args,
              event.get("previous_event_id"), event.get("replaces")]
    return hashlib.sha256(json_text(intent).encode()).hexdigest()


def _receive(svc, event, created, bound):
    identity, operation = event["event_id"], event["operation"]
    args = {**event["arguments"], "event_id": identity}
    with svc._transaction():
        signature = _signature(svc, event)
        receipt = {"event_id": identity, "digest": signature}
        prior = svc.conn.execute(
            "SELECT user_id,operation,status,arguments_json,last_error FROM training_outbox WHERE event_id=?",
            (identity,),
        ).fetchone()
        if prior and not prior["status"].startswith("mobile_"):
            if (prior["user_id"] != svc.user_id or prior["operation"] != operation
                    or prior["arguments_json"] != json_text(args)):
                return dict(receipt, status="failed", error="event_id 已用于其他电脑离线请求")
        elif prior:
            if prior["user_id"] != svc.user_id or json.loads(prior["arguments_json"])["digest"] != signature:
                return dict(receipt, status="failed", error="event_id 已用于其他请求，原始内容或所见依据不同")
            if prior["status"] == "mobile_rejected":
                return dict(receipt, status="failed", replayed=True, error=prior["last_error"])
        previous = event.get("previous_event_id")
        if previous and not svc.conn.execute(
            "SELECT 1 FROM training_event WHERE event_id=? AND user_id=? AND device_id=? AND status='applied'",
            (previous, svc.user_id, svc.device_id),
        ).fetchone():
            return dict(receipt, status="blocked", error="前一条离线记录尚未确认，请先核对原请求")
        try:
            result = apply_deferred(svc, operation, args, created=created)
        except MissingPredecessor as exc:
            return dict(receipt, status="blocked", error=str(exc))
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            receipt.update(status="failed", error=str(exc)[:500])
            # Unbound legacy packets and ID collisions have no safe scope for a rejection.
            if (not bound and "expected_basis" not in args) or svc.conn.execute(
                "SELECT 1 FROM training_event WHERE event_id=?", (identity,)
            ).fetchone():
                return receipt
        else:
            receipt.update(status="conflicted" if result["status"] == "conflicted" else "applied",
                           result=result)
        if not prior:
            # Store transport metadata only. Facts and applied results remain on training_event.
            proof = {"digest": signature, "device_id": svc.device_id,
                     "previous_event_id": previous, "replaces": event.get("replaces"), **_target(svc.repo)}
            status = "mobile_rejected" if receipt["status"] == "failed" else "mobile_received"
            svc._require_one(svc.conn.execute(
                "INSERT INTO training_outbox(event_id,user_id,operation,arguments_json,status,"
                "last_error,created_at) VALUES(?,?,?,?,?,?,?)",
                (identity, svc.user_id, operation, json_text(proof), status,
                 receipt.get("error"), svc._timestamp()),
            ))
    return receipt


def _current_set(svc, key):
    row = svc.get_set(key)
    row["conflicted"] = bool(svc.conn.execute(
        "SELECT 1 FROM training_conflict WHERE user_id=? AND entity_id=? AND entity_type='set' "
        "AND resolved_by_event_id IS NULL", (svc.user_id, row["set_uuid"] or str(row["id"])),
    ).fetchone())
    return with_basis(svc, "set", row)


def _view(svc, receipt, args):
    """Read current state separately. Replays retain the original decision and effect IDs."""
    result = receipt.get("result", {})
    receipt["undo_target"] = result.get("undo_target")
    conflict = args.get("conflict_id") or result.get("conflict_id")
    if conflict:
        receipt.update(decision_state(svc, conflict))
        receipt["current"] = receipt.get("authoritative")
    elif key := result.get("set_uuid") or args.get("set_id"):
        try:
            receipt["current"] = _current_set(svc, key)
        except TrainingError:
            pass
    elif key := result.get("session_uuid") or args.get("session_id"):
        try:
            receipt["current"] = with_basis(svc, "session", svc._session(key))
        except TrainingError:
            pass
    return receipt


def inspect_training(repo, query):
    """Lookup by stable IDs, including sessions outside the bootstrap window."""
    svc = TrainingService(repo)
    with repo.transaction():
        if query.get("session_uuid"):
            key = query["session_uuid"]
            if not svc._entity_row("session", key):
                return {**_target(repo), "session": None}
            return {**_target(repo), "session": session_with_basis(svc, svc.get_session(key))}
        if query.get("set_uuid"):
            return {**_target(repo), "current": _current_set(svc, query["set_uuid"])}
        identity = query.get("event_id")
        if not isinstance(identity, str) or not identity:
            raise TrainingError("缺少查询对象")
        proof = svc.conn.execute(
            "SELECT status,arguments_json,last_error FROM training_outbox WHERE user_id=? "
            "AND event_id=? AND status IN ('mobile_received','mobile_rejected')", (svc.user_id, identity),
        ).fetchone()
        receipt = {**_target(repo), "event_id": identity, "status": "missing"}
        if proof:
            receipt["proof"] = json.loads(proof["arguments_json"])
            receipt["digest"] = receipt["proof"]["digest"]
            if query.get("packet"):
                packet = query["packet"]
                _validate(packet)
                receipt["verified"] = (packet["event_id"] == identity and
                    receipt["digest"] == _signature(TrainingService(repo, device_id=query["device_id"]), packet))
            if proof["status"] == "mobile_rejected":
                return dict(receipt, status="failed", error=proof["last_error"])
        applied = svc.conn.execute(
            "SELECT status,result_json FROM training_event WHERE user_id=? AND event_id=?",
            (svc.user_id, identity),
        ).fetchone()
        if applied:
            try:
                check_training_receipt(repo.conn, identity)
            except PublicationPending as exc:
                return dict(receipt, status="publication_pending", publication="pending", error=str(exc))
            receipt.update(status=applied["status"], result=receipt_basis(svc, json.loads(applied["result_json"])))
            _view(svc, receipt, {})
        return receipt


def apply_event_batch(repo, events: list, *, device_id: str = "browser-local", protocol=1,
                      workspace_uuid=None, activation_id=None, transport=False) -> dict:
    if not isinstance(events, list) or len(events) > 100:
        raise TrainingError("每批最多100个训练事件")
    if not isinstance(device_id, str) or not device_id or len(device_id) > 100:
        raise TrainingError("无效 device_id")
    if type(protocol) is not int or protocol not in {1, 2}:
        raise TrainingError("不支持的训练协议")
    target = _target(repo)
    if protocol == 2 or workspace_uuid is not None or activation_id is not None:
        if workspace_uuid != repo.workspace_uuid or activation_id != repo.activation_id:
            raise TrainingError("工作区或启用代次不同。未执行本批，保留原请求并核对恢复缺口")
    json_text([device_id, events]).encode()
    unbound = protocol == 1 and workspace_uuid is None
    binding = repo.conn.binding
    for event in events:
        _validate(event)
        if (unbound and binding and binding.state and binding.state["generation"] > 1
                and not repo.conn.execute(
                    "SELECT 1 FROM training_event WHERE event_id=? AND device_id=?",
                    (event["event_id"], device_id),
                ).fetchone()):
            raise TrainingError("主库已切换。请在新版离线页核对旧请求和目标工作区后再同步")
    svc = TrainingService(repo, device_id=device_id)
    receipts, processed = [], []
    blocked, by_exercise, by_set = set(), {}, {}
    created = {"session": set(), "exercise": set()}
    for event in events:
        args, identity = event["arguments"], event["event_id"]
        key = _session_key(svc, args, by_exercise, by_set)
        receipt = {"event_id": identity}
        if None in blocked or key in blocked or (key is None and blocked):
            receipt.update(status="blocked", error="等待前一项处理完成")
        else:
            try:
                receipt = _receive(svc, event, created, not unbound)
                result = receipt.get("result", {})
                if result.get("status") == "saved" and not result.get("replayed"):
                    if event["operation"] == "add_exercise":
                        created["exercise"].add(result["id"])
                    elif event["operation"] == "start_session":
                        created["session"].add(result["session_uuid"])
                with repo.transaction():
                    _view(svc, receipt, args)
            except PublicationPending as exc:
                proof = svc.conn.execute(
                    "SELECT o.arguments_json FROM training_event e JOIN training_outbox o "
                    "ON o.event_id=e.event_id AND o.user_id=e.user_id WHERE o.status='mobile_received' "
                    "AND e.event_id=? AND e.user_id=? AND e.device_id=?", (identity, svc.user_id, device_id),
                ).fetchone()
                stored = proof and json.loads(proof[0])["digest"] == _signature(svc, event)
                receipt.update(status="publication_pending" if stored else "blocked",
                               error=("记录已保存，正在确认，请勿重复录入。" + str(exc)) if stored else "上次发布待确认，本次未执行")
            except sqlite3.DatabaseError:
                # Keep the single-operation, unbound v1 service exception contract.
                # HTTP callers receive a per-item receipt even on a partial batch.
                if unbound and len(events) == 1 and not transport:
                    raise
                receipt.update(status="unknown", error="结果待核实，请按原编号重试")
            except (sqlite3.Error, OSError, RuntimeError, ValueError, KeyError, TypeError, OverflowError):
                receipt.update(status="unknown", error="结果待核实，请按原编号重试")
            processed.append(receipt)
        received = receipt.get("result", {})
        receipt.update(request_event_id=identity, decision=receipt["status"], **target,
                       effects=received.get("effects", []), applied_event_ids=received.get("applied_event_ids", []),
                       publication={"publication_pending": "pending", "unknown": "unknown"}.get(
                           receipt["status"], "confirmed" if received else None))
        receipts.append(receipt)
        if receipt["status"] != "applied":
            blocked.add(key)
    response = {**target, "results": receipts if protocol == 2 else processed,
                "processed": len(processed), "submitted": len(events)}
    if protocol == 1:
        response["receipts"] = receipts  # v1 clients expect results to contain attempted items only.
    return response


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
