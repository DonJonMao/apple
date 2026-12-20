"""Optional original questionnaires with explicit observation/availability times."""

import json
from datetime import datetime, timezone
from uuid import uuid4

from healthzip.db.publication import training_visibility

SCALE_VERSION = "healthzip_original_ordinal_5_v1"
ANCHORS = {"0": "无", "1": "轻微", "2": "中等", "3": "明显", "4": "很强"}


def _action_scope(value):
    """Validate the voluntary local mapping. Unselected does not mean unaffected."""
    if not isinstance(value, dict) or set(value) - {"session_id", "affected", "unrelated", "other", "uncertain"}:
        raise ValueError("本场动作选择无效，请重新选择")
    session_id = value.get("session_id")
    affected = value.get("affected", [])
    unrelated = value.get("unrelated", [])
    other = value.get("other", False)
    uncertain = value.get("uncertain", False)
    if (not session_id or not isinstance(session_id, (str, int)) or isinstance(session_id, bool)
            or not all(type(x) is bool for x in (other, uncertain))
            or not all(isinstance(group, list) and all(isinstance(x, str) and x for x in group)
                       for group in (affected, unrelated))
            or set(affected) & set(unrelated) or (uncertain and unrelated)):
        raise ValueError("受影响、暂不确定与明确无关的选择有冲突，请重新核对")
    return {"session_id": session_id, "affected": sorted(set(affected)), "unrelated": sorted(set(unrelated)),
            "other": other, "uncertain": uncertain}


def read_action_scope(raw):
    if raw is None:
        return None
    try:
        value = json.loads(raw)
        bindings = value.pop("conditions", {}) if isinstance(value, dict) else {}
        if not isinstance(bindings, dict):
            raise ValueError("动作条件记录不完整")
        return {**_action_scope(value), "conditions": bindings}
    except (ValueError, TypeError):
        # Damaged or unrecognized associations cannot clear an active symptom.
        return {"uncertain": True}


def action_binding(repo, item, *, cutoff_time=None):
    """Bind a symptom to the recorded task, including a change away and back.

    The instance revision also counts sorting and unrelated edits. Only a change
    of the physical key in an applied event invalidates the prior answer.
    """
    from healthzip.science.contracts import instant

    condition = item["condition"]
    last_change = None
    visible, args = training_visibility(repo.conn, cutoff_time) if cutoff_time else ("1", ())
    for event in repo.rows(
            "SELECT event_id, recorded_at, before_json, after_json FROM training_event "
            "WHERE user_id=? AND entity_type='session_exercise' AND entity_id=? "
            f"AND action='update_condition' AND status='applied' AND {visible} ORDER BY rowid DESC",
            (condition.get("user_id", "local"), item["id"], *args)):
        if cutoff_time and instant(event["recorded_at"]) > instant(cutoff_time):
            continue
        before, after = (json.loads(event[field] or "{}").get("condition", {})
                         for field in ("before_json", "after_json"))
        if not before.get("condition_key") or before["condition_key"] != after.get("condition_key"):
            last_change = event["event_id"]
            break
    return {"catalog_id": item["catalog_id"], "definition_version": item["definition_version"],
            "side": condition.get("side"), "equipment_instance_id": condition.get("equipment_instance_id"),
            "condition_key": condition.get("condition_key"), "last_condition_change": last_change}


def binding_matches(link, instance_id, binding):
    return bool(binding and binding.get("condition_key")
                and link.get("conditions", {}).get(instance_id) == binding)


def save_state(repo, *, observed_at=None, fatigue=None, soreness=None, pain=None,
               muscle=None, side=None, location=None, movement_impact=None, event_id=None,
               soreness_muscle=None, soreness_side=None, soreness_location=None,
               pain_muscle=None, pain_side=None, pain_location=None, pain_actions=None,
               expected_action_conditions=None):
    """Store each answered metric with its own scope in one ledger transaction.

    The old UI labelled the single free-text field as soreness. Never copy
    that field to a second answer. A single pain answer can still use the old
    API's explicit muscle, side and location. The first answer ID remains the
    submission receipt; each answer has a traceable source revision.
    """
    now = datetime.now(timezone.utc).isoformat()
    observed = observed_at or now
    point = datetime.fromisoformat(observed.replace("Z", "+00:00"))
    if point.tzinfo is None:
        raise ValueError("observation_timezone_required")
    for value in (fatigue, soreness):
        if value is not None and (isinstance(value, bool) or value not in range(5)):
            raise ValueError("ordinal_response_outside_anchors")
    if pain not in {None, "reported", "denied", "unknown"}:
        raise ValueError("pain_response_invalid")
    if fatigue is None and soreness is None and pain is None:
        raise ValueError("no_answer_recorded")
    identity = event_id or str(uuid4())
    legacy = (muscle, side, location)
    soreness_scope = (soreness_muscle, soreness_side, soreness_location)
    pain_scope = (pain_muscle, pain_side, pain_location)
    empty = (None, None, None)
    if legacy != empty:
        if soreness is not None and soreness_scope == empty:
            soreness_scope = legacy
        elif pain is not None and soreness is None and pain_scope == empty:
            pain_scope = legacy
        elif soreness is not None or pain is not None:
            raise ValueError("conflicting_state_scope")
    if pain_actions is not None and pain != "reported":
        raise ValueError("仅在报告不适时关联动作")
    association = _action_scope(pain_actions) if pain_actions is not None else None
    common = {"day": point.date().isoformat(), "observed_at": observed, "available_at": now,
              "temporal_provenance": "locally_observed", "scale_version": SCALE_VERSION,
              "anchors": json.dumps(ANCHORS, ensure_ascii=False)}
    primary = "state-event:" + identity
    entries = []
    for key, value, scope in (("fatigue", fatigue, legacy if soreness is None and pain is None else empty),
                              ("soreness", soreness, soreness_scope), ("pain", pain, pain_scope)):
        if value is None:
            continue
        label, laterality, detail = scope
        entries.append({**common, "fingerprint": primary if not entries else f"state-{key}:" + identity,
                        "fatigue": None, "soreness": None, "pain": None, key: value,
                        "muscle": label, "side": laterality, "location": detail,
                        "action_scope_json": json.dumps(association, sort_keys=True) if key == "pain" and association else None,
                        "movement_impact": movement_impact if key == "pain" else None})
    with repo.transaction(immediate=True):
        previous = {row["fingerprint"]: row for row in repo.rows(
            "SELECT * FROM subjective_log WHERE fingerprint IN (?,?,?)",
            (primary, "state-soreness:" + identity, "state-pain:" + identity))}
        if previous:
            # Idempotent retransmission must not rebind an old answer to the
            # current exercise or retroactively fill a legacy snapshot.
            if association:
                entry = entries[-1]
                old = previous.get(entry["fingerprint"])
                if old:
                    scope = read_action_scope(old["action_scope_json"]) or {}
                    scope.pop("conditions", None)
                    if association == scope:
                        entry["action_scope_json"] = old["action_scope_json"]
            if observed_at is not None and any(row["observed_at"] != observed_at for row in previous.values()):
                raise ValueError("event_id_reused_with_different_observation_time")
            if (association is None and len(previous) == 1 and primary in previous and len(entries) > 1
                    and not any((soreness_muscle, soreness_side, soreness_location, pain_muscle, pain_side, pain_location))):
                # A retry of a pre-4.18 combined submission returns its original ID.
                entries = [{**common, "fingerprint": primary, "fatigue": fatigue, "soreness": soreness, "pain": pain,
                            "muscle": muscle, "side": side, "location": location, "movement_impact": movement_impact}]
            if len(previous) != len(entries) or any(
                entry["fingerprint"] not in previous or any(
                    previous[entry["fingerprint"]][k] != v for k, v in entry.items()
                    if k not in {"available_at", "observed_at", "day"}) for entry in entries):
                raise ValueError("event_id_reused_with_different_state")
            return int(previous[primary]["id"])
        if association:
            from healthzip.training.service import TrainingService

            session = TrainingService(repo, initialize=False).get_session(association["session_id"])
            live = {item["id"]: item for item in session["exercises"] if not item.get("deleted_at")
                    and not item.get("replaced_by_instance_id")}
            selected = association["affected"] + association["unrelated"]
            if (session.get("deleted_at") or session["session_status"] not in {"draft", "in_progress", "paused"}
                    or association["session_id"] != session["id"]
                    or not set(selected).issubset(live)):
                raise ValueError("本场动作已变化，请重新核对不适范围")
            bindings = {key: action_binding(repo, live[key]) for key in selected}
            if expected_action_conditions is not None and any(
                    expected_action_conditions.get(key) != binding for key, binding in bindings.items()):
                raise ValueError("动作侧别、器械或设置已变化，请按当前条件重新核对不适范围")
            entries[-1]["action_scope_json"] = json.dumps({**association, "conditions": bindings}, sort_keys=True)
        columns = list(entries[0])
        repo.conn.executemany(
            f"INSERT INTO subjective_log({','.join(columns)}) VALUES ({','.join(':' + c for c in columns)})", entries)
        return int(repo.one("SELECT id FROM subjective_log WHERE fingerprint=?", (primary,))[0])
