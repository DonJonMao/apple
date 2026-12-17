"""User-confirmed physical conditions for free training, separate from plans."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

from .daily_history import session_review_history_facts
from .semantics import TrainingError

BASIS = {
    "barbell": ("external_total_kg", "plates_per_side_kg"),
    "smith": ("plates_per_side_kg", "external_total_kg"),
    "dumbbell": ("per_dumbbell_kg", "dumbbells_total_kg", "single_implement_kg"),
    "kettlebell": ("single_implement_kg", "external_total_kg"),
    "bodyweight": ("bodyweight_no_external", "added_load_kg"),
    "bodyweight_with_load": ("added_load_kg", "bodyweight_no_external"),
    "assisted_machine": ("assistance_setting",),
    "elastic_band": ("band_configuration",),
    "plate_loaded_machine": ("machine_setting", "plates_per_side_kg", "external_total_kg"),
    "selectorized_machine": ("machine_setting",),
    "cable": ("machine_setting",),
}
MISSING = {
    "equipment_instance_id": "器械", "load_basis": "重量口径", "side": "侧别",
    "repetition_semantics": "次数含义", "rom_protocol": "动作幅度",
    "mechanically_relevant_settings": "动作设置",
}
# Deliberately excludes daily declarations, plans, anatomy bindings and actuals.
CONDITIONS = (
    "equipment_instance_id", "load_basis", "load_basis_confirmed", "side",
    "repetition_semantics", "rom_protocol", "settings", "settings_confirmed",
    "symmetric_loading", "effective_bar_mass_kg", "implement_count", "assistance_method",
    "variant_id", "reference_protocol",
)
DISPLAY = (
    "set_uuid", "set_number", "revision", "load_value", "load_unit", "rir",
    "rir_qualifier", "reps", "duration_s", "distance_m", "completion_state",
    "quality_status", "stop_reason", "pain_flag", "set_type", "ended_at",
)


def _choices(exercise):
    default = exercise.get("default_load_basis")
    choices = BASIS.get(exercise["equipment_type"], (default,) if default else ())
    return list(dict.fromkeys(["unknown", *choices]))


def _physical(condition):
    return {k: condition[k] for k in CONDITIONS if k in condition}


def _options(item, prepared, equipment, zone):
    exercise = item["exercise"]
    kind = exercise["equipment_type"]
    choices = _choices(exercise)
    options = [e for e in equipment if e["equipment_type"] == kind]
    counts = Counter(row["label"] for row in options)
    labels = {row["id"]: row["label"] + (f" · {i}" if counts[row["label"]] > 1 else "")
              for i, row in enumerate(options, 1)}
    grouped = defaultdict(list)
    for row in prepared["history_by_exercise"].get(item["catalog_id"], ()):
        session = prepared["history_sessions"].get(row["session_id"], {})
        if (row["session_id"] == item["session_id"] or row.get("deleted_at")
                or session.get("deleted_at") or row.get("completion_state") not in {"completed", "aborted"}):
            continue
        if row.get("ended_at"):
            grouped[row["session_exercise_id"]].append(row)
    candidates = []
    for iid, rows in grouped.items():
        records = sorted(rows, key=lambda r: (r.get("set_number") or 0, r["set_uuid"]))
        first = records[0]
        condition = first.get("condition") or {}
        previous = prepared["historical_instances"].get(iid, {})
        missing = condition.get("missing_comparability_fields") or []
        last = max(datetime.fromisoformat(r["ended_at"]) for r in records).astimezone(zone)
        candidates.append({
            "at": last.isoformat(), "position": previous.get("position"),
            "equipment": labels.get(condition.get("equipment_instance_id")),
            "missing": [MISSING.get(key, "其他动作条件") for key in missing],
            "editable": _physical(condition),
            "reusable": bool(condition.get("condition_key") and not missing
                             and condition.get("equipment_instance_id") in labels
                             and condition.get("definition_version") == item["definition_version"]
                             and condition.get("load_basis") in choices
                             and not any(r.get("conflicted") for r in records)),
            "rows": [{k: r.get(k) for k in DISPLAY} for r in records],
        })
    candidates.sort(key=lambda x: datetime.fromisoformat(x["at"]), reverse=True)
    # Keep distinct prior equipment/side choices, and each instance on the
    # latest date. Earlier same-context attempts remain in the history view.
    seen, selected = set(), []
    for entry in candidates:
        cond = entry["editable"]
        key = tuple(cond.get(k) for k in ("equipment_instance_id", "side", "load_basis"))
        same_day = entry["at"][:10] == candidates[0]["at"][:10]
        # Missing information alone is not a second machine or another side.
        known = key[0] or key[1] in {"left", "right", "both", "alternating"}
        if same_day or (known and key not in seen):
            selected.append(entry)
            seen.add(key)
    condition = item["condition"]
    return {"basis": choices, "equipment": labels, "sources": selected,
            "missing": [MISSING.get(k, "其他动作条件") for k in condition.get("missing_comparability_fields", ())],
            "already_recorded": any(r["completion_state"] in {"completed", "aborted", "in_progress"}
                                    for r in item["sets"] if not r.get("deleted_at"))}


def attach_options(svc, session, cutoff):
    if (session.get("template_id") or session.get("deleted_at")
            or session.get("session_status") not in {"in_progress", "paused", "draft"}):
        return
    # Picking a target alone declares attribution, never a prescribed task.
    free = [item for item in session["exercises"]
            if not set(item.get("planned") or {}).difference({"muscle_target_ids"})
            and not any(r.get("planned") for r in item["sets"])]
    if not free:
        return
    prepared = session_review_history_facts(svc, cutoff_time=cutoff)
    equipment = svc.list_equipment()
    zone = ZoneInfo(session.get("timezone_name") or "Asia/Shanghai")
    for item in free:
        item["free_recording"] = _options(item, prepared, equipment, zone)


def record_conditions(svc, payload, session_id, revision, event_id, cutoff):
    """Run inside the bridge transaction. Re-read source and destination before binding."""
    session = svc.get_session(session_id)
    attach_options(svc, session, cutoff)
    item = next((x for x in session["exercises"] if x["id"] == payload["instance_id"]), None)
    options = item and item.get("free_recording")
    if not options or options["already_recorded"]:
        raise TrainingError("只能为本场尚未开始的自由动作确认条件。已有实绩请通过替换动作新建条件")
    versions = {r["set_uuid"]: r["revision"] for r in item["sets"] if not r.get("deleted_at")}
    if item["revision"] != revision or versions != payload.get("set_revisions"):
        raise TrainingError("动作或草稿已更新，请重新核对")
    source = None
    if payload.get("source"):
        source = next((s for s in options["sources"] if s["rows"][0]["set_uuid"] == payload["source"]), None)
        if not source or source["rows"][0]["revision"] != payload.get("source_revision"):
            raise TrainingError("所选原组已经变更，请重新查看")
    if payload["mode"] == "reuse":
        if not source or not source["reusable"]:
            raise TrainingError("上次条件尚未确认，不能直接沿用")
        condition = dict(source["editable"])
    elif payload["mode"] == "edit":
        condition = dict(source["editable"]) if source and source["reusable"] else _physical(item["condition"])
        changes = payload["changes"]
        allowed = {"load_basis", "equipment_instance_id", "side", "repetition_semantics",
                   "rom_protocol", "description", "new_equipment"}
        if not isinstance(changes, dict) or set(changes) - allowed:
            raise TrainingError("请只提交本次动作条件")
        basis = changes.get("load_basis", condition.get("load_basis")) or "unknown"
        if basis not in options["basis"]:
            raise TrainingError("这个动作不支持所选重量口径")
        condition.update(load_basis=basis, load_basis_confirmed=basis != "unknown")
        for key in ("side", "repetition_semantics", "rom_protocol", "equipment_instance_id"):
            if key in changes:
                condition[key] = (changes[key] or "").strip() or None
        if condition.get("side") not in {None, "unknown", "both", "left", "right", "alternating"}:
            raise TrainingError("请核对侧别")
        if condition.get("repetition_semantics") not in {
            None, "unknown", "simultaneous", "per_limb", "alternating_total", "not_applicable"
        }:
            raise TrainingError("请核对怎样计算次数")
        if "description" in changes:
            text = changes["description"].strip()
            condition.update(settings={"description": text}, settings_confirmed=bool(text))
        label = (changes.get("new_equipment") or "").strip()
        if label:
            equipment = svc.create_equipment(label, item["exercise"]["equipment_type"],
                event_id=str(uuid5(NAMESPACE_URL, "healthzip:free-equipment:" + event_id)))
            condition["equipment_instance_id"] = equipment["id"]
    else:
        raise TrainingError("请选择本次条件的确认方式")
    return svc.update_condition(item["id"], condition, base_revision=revision, event_id=event_id)
