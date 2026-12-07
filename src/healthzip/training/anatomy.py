"""Freeze explicitly supplied anatomy review records without promoting source tags."""

import json
from datetime import datetime

from .mapping_contract import (
    MAPPING_SCHEMA_VERSION,
    USAGE_SCOPES,
    is_versioned_mapping,
    mapping_identity,
    resolve_mapping_applicability,
    validate_candidate_mapping,
)
from .ontology import PARTICIPATION_ROLES, muscle_target_ids
from .semantics import TrainingError, json_text, timestamp


class AnatomyReview:
    """Append review revisions to the existing per-user training event ledger."""

    kind = "anatomy_mapping"

    def __init__(self, service):
        self.service = service

    def get(self, mapping, *, cutoff_time=None):
        identity = mapping_identity(mapping)
        rows = self.service.conn.execute(
            "SELECT recorded_at,after_json FROM training_event "
            "WHERE user_id=? AND entity_type=? AND entity_id=? AND status='applied' "
            "ORDER BY rowid DESC",
            (self.service.user_id, self.kind, identity),
        )
        cutoff = datetime.fromisoformat(timestamp(cutoff_time))
        return next(
            (json.loads(row["after_json"]) for row in rows
             if datetime.fromisoformat(row["recorded_at"]) <= cutoff),
            None,
        )

    def propose(self, candidate, *, event_id=None):
        identity = mapping_identity(candidate)
        exercise = self.service.get_exercise(
            candidate.get("exercise_id"), candidate.get("exercise_definition_version")
        )
        candidate = validate_candidate_mapping(
            candidate, exercise["exercise_id"], exercise["definition_version"]
        )
        if candidate["review_status"] not in {"proposed", "unreviewed"} or any(
            candidate[key] is not None for key in ("reviewer_id", "reviewed_at", "available_at")
        ) or candidate["rights_status"] == "approved_for_product" or {
            "frozen_at", "review_event_id", "usage_scope",
        }.intersection(candidate):
            raise TrainingError("登记候选时不能预填批准、审核或冻结记录")

        def apply(current, _, now):
            if current is not None:
                raise TrainingError("已有映射版本不可重写；修改内容必须采用新版本")
            return {"mapping": {**candidate, "available_at": now}, "revision": 1}

        return self._change("propose_anatomy_mapping", identity, candidate, apply,
                            candidate, event_id=event_id)

    def review(self, mapping, *, base_revision, reviewer_id, reviewed_at, decision,
               evidence_refs, rights_status, effective_from, effective_to=None,
               source_library=None, usage_scope="local_noncommercial", event_id=None):
        identity = mapping_identity(mapping)
        _review_revision(base_revision)
        if decision not in {"in_review", "approved", "rejected"}:
            raise TrainingError("审核 decision 不合法")
        review = {
            "review_status": decision, "reviewer_id": reviewer_id,
            "reviewed_at": reviewed_at, "evidence_refs": evidence_refs, "rights_status": rights_status,
            "effective_from": effective_from, "effective_to": effective_to, "usage_scope": usage_scope,
        }

        def apply(current, event_id, now):
            old = current["mapping"]
            if old["review_status"] not in {"proposed", "unreviewed", "in_review"}:
                raise TrainingError("已审定映射必须采用新版本或显式撤销")
            receipt = {"review_event_id": event_id} if decision == "approved" else {}
            updated = validate_candidate_mapping(
                {**old, **review, **receipt, "available_at": now},
                old["exercise_id"], old["exercise_definition_version"],
                require_approval=decision == "approved",
            )
            if not updated["reviewer_id"] or not reviewed_at or not (
                datetime.fromisoformat(old["available_at"]) <= datetime.fromisoformat(updated["reviewed_at"])
                <= datetime.fromisoformat(now)
            ):
                raise TrainingError("须提供审核身份和有效的审核时间")
            if decision == "approved":
                _check_source_rights(source_library, updated)
            return {"mapping": updated, "revision": current["revision"] + 1}

        return self._change("review_anatomy_mapping", identity, review, apply, mapping,
                            event_id=event_id, base_revision=base_revision)

    def revoke(self, mapping, *, base_revision, reviewer_id, reason, event_id=None):
        identity = mapping_identity(mapping)
        _review_revision(base_revision)
        if any(not isinstance(v, str) or not v.strip() for v in (reviewer_id, reason)):
            raise TrainingError("撤销必须记录身份和原因")
        receipt = {"revoked_by": reviewer_id, "revocation_reason": reason}

        def apply(current, _, now):
            old = current["mapping"]
            if old["review_status"] != "approved":
                raise TrainingError("只有 approved 映射可以撤销")
            return {"mapping": {**old, "review_status": "revoked", "available_at": now}, "revocation": {
                **receipt, "revoked_at": now, "available_at": now,
            }, "revision": current["revision"] + 1}

        return self._change("revoke_anatomy_mapping", identity, receipt, apply, mapping,
                            event_id=event_id, base_revision=base_revision)

    def _change(self, action, identity, payload, apply, mapping, *, event_id, base_revision=None):
        return self.service._mutate(
            action, self.kind, identity, payload, apply, event_id=event_id,
            base_revision=base_revision, before=lambda: self.get(mapping), invalidates=False,
        )


def _check_source_rights(library, mapping):
    from healthzip.knowledge.rights import usage_rejection

    usage_scope = mapping["usage_scope"]
    if library is None or usage_scope not in USAGE_SCOPES:
        raise TrainingError("须使用 SourceLibrary 核对映射证据和许可用途")
    for ref in mapping["evidence_refs"]:
        span = library.span(ref["span_id"], include_metadata=False)
        if not span or any(span[key] != ref[key] for key in ("source_id", "version_id")):
            raise TrainingError("映射证据没有匹配的来源、版本和片段")
        allowed, reason = library.eligible(span, "fulltext")
        reason = reason if not allowed else usage_rejection(json.loads(span["rights_json"]), usage_scope)
        if reason:
            raise TrainingError(f"映射证据权限不足: {reason}")
        roles = library.source(ref["source_id"])["manifest"].get("corpus_roles", ["research"])
        if not {"core", "research"}.intersection(roles):
            raise TrainingError("目录或界面资料不能作为正式映射证据")


def _review_revision(value):
    if type(value) is not int or value < 1:
        raise TrainingError("映射审核须提供正整数基础修订号")


def bind_mapping(service, mapping, condition, bound_at, *, historical=False, from_plan=False):
    """Resolve an explicit reviewed version at adoption time, inside the write transaction."""
    exercise_id = condition["exercise_id"]
    definition_version = condition["definition_version"]
    if isinstance(mapping, dict) and "participations" in mapping and not historical:
        rows = [
            bound for row in _participation_requests(mapping)
            if (bound := bind_mapping(service, row, condition, bound_at, from_plan=from_plan)) is not None
        ]
        if not rows:
            return None
        _unique_participations(rows)
        return {"participations": rows, "frozen_at": rows[0]["frozen_at"]}
    if is_versioned_mapping(mapping) and not historical:
        review = AnatomyReview(service).get(mapping, cutoff_time=bound_at)
        if not review or review["mapping"]["review_status"] != "approved":
            if from_plan:
                return None
            raise TrainingError("mapping_not_approved")
        mapping = review["mapping"]
        if from_plan:
            at = datetime.fromisoformat(timestamp(bound_at))
            end = mapping["effective_to"]
            if (at < datetime.fromisoformat(mapping["effective_from"])
                    or end and at >= datetime.fromisoformat(end)
                    or resolve_mapping_applicability(mapping, condition)["status"] != "applicable"):
                return None
    return freeze_mapping(mapping, exercise_id, definition_version, bound_at,
                          preserve_time=historical, condition=condition)


def template_mapping_reference(mapping):
    """A plan can reference a review without minting a training freeze time."""
    if "participations" in mapping:
        return {"participations": [template_mapping_reference(row) for row in mapping["participations"]]}
    return {key: value for key, value in mapping.items() if key != "frozen_at"}


def freeze_mapping(
    mapping,
    exercise_id,
    definition_version,
    bound_at,
    *,
    preserve_time=False,
    condition=None,
):
    if mapping is None:
        return None
    if not isinstance(mapping, dict):
        raise TrainingError("肌肉关系须提供完整审核快照")
    result = json.loads(json_text(mapping))
    if "participations" in result:
        frozen_rows = [
            freeze_mapping(row, exercise_id, definition_version, bound_at,
                           preserve_time=preserve_time, condition=condition)
            for row in _participation_requests(result)
        ]
        _unique_participations(frozen_rows)
        if len({row["frozen_at"] for row in frozen_rows}) != 1:
            raise TrainingError("同一动作的参与关系必须共享冻结时间")
        return {"participations": frozen_rows, "frozen_at": frozen_rows[0]["frozen_at"]}
    if is_versioned_mapping(result):
        if preserve_time and "review_event_id" not in result and {
            "version", "definition_version", "applicability_status",
        }.issubset(result):
            return _restore_pre_review_snapshot(result, exercise_id, definition_version, bound_at)
        result = validate_candidate_mapping(
            result,
            exercise_id,
            definition_version,
            require_approval=True,
            historical=preserve_time,
        )
        match = resolve_mapping_applicability(result, condition)
        if match["status"] != "applicable":
            raise TrainingError(match["reason"])
        if preserve_time and not result.get("frozen_at"):
            raise TrainingError("历史肌肉关系缺少原冻结时间")
        frozen = timestamp(result["frozen_at"] if preserve_time else bound_at)
        at = datetime.fromisoformat(frozen)
        if not all(
            datetime.fromisoformat(result[key]) <= at
            for key in ("reviewed_at", "available_at", "effective_from")
        ) or at > datetime.fromisoformat(timestamp(bound_at)):
            raise TrainingError("映射未在冻结时生效或可见")
        if result["effective_to"] and at >= datetime.fromisoformat(result["effective_to"]):
            raise TrainingError("映射在冻结时已过期")
        return {**result, "frozen_at": frozen}

    required = ("mapping_id", "version", "reviewer", "reviewed_at")
    if result.get("review_status") != "approved" or any(not result.get(k) for k in required):
        raise TrainingError("肌肉关系缺少批准状态、版本或审阅记录；可不采用映射继续记录")
    if any(
        not isinstance(result[k], str) or not result[k].strip()
        for k in ("mapping_id", "reviewer")
    ) or isinstance(result["version"], bool):
        raise TrainingError("肌肉关系审阅者、身份和版本格式不完整")
    if result.get("exercise_id") != exercise_id or str(result.get("definition_version")) != str(
        definition_version
    ):
        raise TrainingError("肌肉关系适用动作身份或定义版本不符")
    if any(
        not isinstance(result.get(role), list)
        or any(not isinstance(x, str) or not x.strip() for x in result[role])
        for role in ("direct", "indirect")
    ):
        raise TrainingError("直接与间接肌肉关系须分别保存明确标识列表")
    refs = result.get("evidence_refs")
    if (
        not isinstance(refs, list)
        or not refs
        or not all(isinstance(x, (str, dict)) and bool(x) for x in refs)
    ):
        raise TrainingError("肌肉关系缺少实际来源定位引用")
    reviewed = timestamp(result["reviewed_at"])
    frozen = timestamp(result.get("frozen_at")) if preserve_time else timestamp(bound_at)
    if preserve_time and not result.get("frozen_at"):
        raise TrainingError("历史肌肉关系缺少原冻结时间")
    if not (
        datetime.fromisoformat(reviewed)
        <= datetime.fromisoformat(frozen)
        <= datetime.fromisoformat(timestamp(bound_at))
    ):
        raise TrainingError("肌肉关系审核或冻结时间晚于记录可用时间")
    result.update(reviewed_at=reviewed, frozen_at=frozen)
    return result


def _restore_pre_review_snapshot(mapping, exercise_id, definition_version, bound_at):
    """Preserve snapshots from the first Phase 1 build, before ledger-backed review."""
    mapping_identity(mapping)
    role = mapping.get("participation_role")
    target = mapping.get("target_id")
    if (
        mapping.get("mapping_schema_version") != MAPPING_SCHEMA_VERSION
        or mapping.get("exercise_definition_version") != definition_version
        or mapping["version"] != str(mapping["mapping_version"])
        or mapping.get("rights_status") != "approved_for_product"
        or not (mapping["applicability_status"] is True or mapping["applicability_status"] == "unresolved")
        or not isinstance(role, str) or role not in PARTICIPATION_ROLES
        or (role == "unknown" and target is not None)
        or (role != "unknown" and (not isinstance(target, str) or target not in muscle_target_ids(include_retired=True)))
    ):
        raise TrainingError("早期 Phase 1 肌肉关系快照缺少原版本或适用记录")
    recorded = freeze_mapping({
        "mapping_id": mapping["mapping_id"], "version": mapping["version"],
        "exercise_id": mapping.get("exercise_id"), "definition_version": mapping["definition_version"],
        "review_status": mapping.get("review_status"), "reviewer": mapping.get("reviewer_id"),
        "reviewed_at": mapping.get("reviewed_at"), "frozen_at": mapping.get("frozen_at"),
        "evidence_refs": mapping.get("evidence_refs"), "direct": [], "indirect": [],
    }, exercise_id, definition_version, bound_at, preserve_time=True)
    start = mapping.get("effective_from")
    if not start or datetime.fromisoformat(timestamp(start)) > datetime.fromisoformat(recorded["frozen_at"]):
        raise TrainingError("映射未在冻结时生效或可见")
    return mapping


def assert_mapping_version(conn, user_id, mapping):
    if mapping is None:
        return
    bindings = dict(_version_content(item) for item in mapping.get("participations", [mapping]))
    for (phase1, identity), content in bindings.items():
        if not phase1:
            continue
        approval = conn.execute(
            "SELECT after_json FROM training_event WHERE user_id=? AND entity_type=? AND entity_id=? "
            "AND action='review_anatomy_mapping' AND status='applied' "
            "AND json_extract(after_json,'$.mapping.review_status')='approved'",
            (user_id, AnatomyReview.kind, identity),
        ).fetchone()
        if approval and json.loads(approval["after_json"])["mapping"] != content:
            raise TrainingError("历史快照与已登记的肌肉关系版本不一致")
    for row in conn.execute(
        "SELECT condition_json FROM training_session_exercise WHERE user_id=?", (user_id,)
    ):
        old = json.loads(row["condition_json"]).get("reviewed_anatomy_snapshot")
        for item in old.get("participations", [old]) if old else ():
            identity, content = _version_content(item)
            if identity in bindings and bindings[identity] != content:
                raise TrainingError("已有肌肉关系版本不可重写；修改内容必须采用新版本")


def _version_content(mapping):
    phase1 = is_versioned_mapping(mapping)
    identity = mapping_identity(mapping) if phase1 else json_text([mapping["mapping_id"], str(mapping["version"])])
    return (phase1, identity), {k: v for k, v in mapping.items() if k != "frozen_at"}


def _unique_participations(rows):
    identities = {row["mapping_id"] for row in rows}
    targets = [row["target_id"] for row in rows if row["target_id"] is not None]
    if len(identities) != len(rows) or len(set(targets)) != len(targets):
        raise TrainingError("同一快照不能重复采用映射或解剖目标")


def _participation_requests(mapping):
    rows = mapping["participations"]
    if not isinstance(rows, list) or not rows or any(
        not is_versioned_mapping(row) or "participations" in row for row in rows
    ):
        raise TrainingError("参与关系快照必须包含明确的版本化映射")
    return rows
