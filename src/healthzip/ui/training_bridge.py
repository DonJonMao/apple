"""Local, receipt-based commands for the strength-only Streamlit component.

The browser owns display and unsent input. The training workbench validates
and applies commands. Only a committed receipt updates the selected session.
No REST token, private path, scientific permission or new database is involved.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import sqlite3
from datetime import date, datetime, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

from healthzip.db.publication import PublicationPending
from healthzip.training.catalog_media import local_media, media_for
from healthzip.training.catalog_terms import EQUIPMENT_LABELS
from healthzip.training.daily_history import select_daily_history
from healthzip.training.ontology import muscle_target_registry, outcome_domain_registry
from healthzip.training.semantics import TrainingError, json_text, timestamp
from healthzip.training.service import TrainingService
from healthzip.training.workbench import _add_exercises as _add_exercises
from healthzip.training.workbench import execute_command

REGIONS = {
    "chest": "胸", "back": "背", "shoulders": "肩", "arms": "上臂/前臂",
    "glutes": "臀", "legs": "腿", "calves": "小腿", "core": "躯干/核心",
    "whole_body": "全身/搬运",
}
LOAD_LABELS = {
    "unknown": "口径待确认", "external_total_kg": "外部总重",
    "plates_per_side_kg": "单边配重", "per_dumbbell_kg": "每只哑铃",
    "dumbbells_total_kg": "哑铃合计", "single_implement_kg": "单件器械",
    "machine_setting": "器械刻度", "bodyweight_no_external": "自重",
    "added_load_kg": "额外负重", "assistance_setting": "助力大小",
    "band_configuration": "弹力带设置",
}


def _scope(repo, user_id):
    # Opaque local identity for browser recovery; paths never enter the component.
    return hashlib.sha256(f"{repo.workspace_uuid}\0{repo.activation_id}\0{user_id}".encode()).hexdigest()[:24]


@lru_cache(maxsize=128)
def _thumbnail(path, digest):
    try:
        from PIL import Image

        with Image.open(path) as original:
            thumb = original.convert("RGB")
            thumb.thumbnail((128, 128))
            output = io.BytesIO()
            thumb.save(output, format="JPEG", quality=80)
        return "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode("ascii")
    except Exception:
        # Optional image codecs can raise errors outside OSError/ValueError
        # (for example Pillow's decompression-bomb guard). A failed preview
        # must never prevent editing or saving a real training record.
        return None


def _media(svc, exercise_id):
    """Only verified, currently permitted local assets; never download on render."""
    result = []
    thumbnail = None
    try:
        media = media_for(svc.conn, exercise_id)
    except Exception:
        # Catalog metadata is an optional presentation dependency. A corrupt
        # object or unavailable media query becomes the neutral placeholder;
        # training reads and mutations retain their normal error boundaries.
        return None, []
    for item in media:
        if not isinstance(item, dict):
            continue
        public = {key: item.get(key) for key in (
            "media_id", "media_type", "fetch_status", "attribution_text", "author",
            "license", "original_work_url", "changes",
        )}
        public["available"] = False
        if item.get("local_path") and item.get("blob_hash"):
            try:
                path, mime = local_media(svc.conn, item["blob_hash"])
                if item["media_type"] == "image":
                    url = _thumbnail(str(path), item["blob_hash"])
                    public["image"] = url
                    public["available"] = bool(url)
                    if url:
                        public["changes"] = "界面缩略图：调整尺寸并转为 JPEG；原图保留"
                    thumbnail = thumbnail or url
                else:
                    public["available"] = True
                # Video remains available through the original local media detail
                # view; do not base64-embed potentially huge files in each rerun.
                public["mime"] = mime
            except Exception:
                public["available"] = False
        result.append(public)
    return thumbnail, result


def _catalog_item(svc, item, *, include_media=True):
    thumbnail, media = _media(svc, item["exercise_id"]) if include_media else (None, [])
    return {
        "id": item["exercise_id"], "exercise_id": item["exercise_id"],
        "name": item.get("name") or item.get("name_zh"),
        "name_en": item.get("name_en"), "definition_version": item["definition_version"],
        "recording_mode": item["recording_mode"],
        "default_load_basis": item.get("default_load_basis", "unknown"),
        "equipment_type": item.get("equipment_type"),
        "equipment_label": EQUIPMENT_LABELS.get(item.get("equipment_type"), "其他／待确认"),
        "regions": item.get("display_regions", []), "favorite": bool(item.get("favorite")),
        "last_used_at": item.get("last_used_at"), "custom": bool(item.get("custom")),
        "search_terms": [str(name).casefold() for name in [item.get("name", ""),
            item.get("name_en", ""), item["exercise_id"], *item.get("aliases_zh", []),
            *item.get("user_aliases", [])] if name],
        "thumbnail": thumbnail, "media": media,
    }


def _session(svc, identity):
    from healthzip.training.offline_basis import decision_state

    with svc.repo.transaction():
        session = svc.get_session(identity)
        for item in session["exercises"]:
            for row in item["sets"]:
                if row.get("conflicted"):
                    row["decisions"] = {
                        key: decision_state(svc, key)["decision_basis"]
                        for (key,) in svc.conn.execute(
                            "SELECT id FROM training_conflict WHERE user_id=? AND entity_type='set' "
                            "AND entity_id=? AND resolved_by_event_id IS NULL", (svc.user_id, row["set_uuid"])
                        )
                    }
    equipment = {entry["id"]: entry["label"] for entry in svc.list_equipment()} if any(
        item["condition"].get("equipment_instance_id") for item in session["exercises"]) else {}
    adoptions = {}
    for record in svc.repo.rows(
        "SELECT a.result_json FROM training_event a WHERE a.user_id=? AND a.entity_type='session_review_adoption' "
        "AND a.action='apply_session_review_option' AND a.status='applied' AND json_extract(a.result_json,'$.session_id')=? "
        "AND NOT EXISTS(SELECT 1 FROM training_event t WHERE t.user_id=a.user_id AND t.entity_type='set' "
        "AND t.entity_id=json_extract(a.result_json,'$.set_uuid') AND t.action='update_set_target' "
        "AND t.status='applied' AND t.rowid>a.rowid) ORDER BY a.rowid",
        (svc.user_id, session["id"]),
    ):
        result = json.loads(record[0])
        receipt = result["adoption"]
        adoptions[receipt["target_set_uuid"]] = (receipt, result.get("condition"))
    for item in session["exercises"]:
        for row in item["sets"]:
            receipt, original = adoptions.get(row["set_uuid"], (None, None))
            if (receipt and receipt.get("plan_after") == row["planned"] and receipt["instance_id"] == item["id"]
                    and receipt["revision_after"] <= row["revision"]):
                row["adopted_from"] = receipt["plan_before"]
                if original:
                    row["adopted_scope"] = {
                        "side": original.get("side"),
                        "equipment": equipment.get(original.get("equipment_instance_id")),
                        "position": receipt.get("target_work_position"),
                        "changed": any(original.get(k) != item["condition"].get(k)
                                       for k in ("side", "equipment_instance_id", "condition_key")),
                    }
        item["equipment_instance_label"] = equipment.get(item["condition"].get("equipment_instance_id"))
        item["thumbnail"], item["media"] = _media(svc, item["catalog_id"])
        item["load_label"] = LOAD_LABELS.get(item["condition"].get("load_basis"), "口径待确认")
        item["equipment_label"] = EQUIPMENT_LABELS.get(item["exercise"].get("equipment_type"), "其他／待确认")
        mapping = item.get("reviewed_anatomy_snapshot") or {}
        item["mapping_targets"] = [
            {"label": _review_registry_labels()["muscles"].get(row["target_id"], "已审核目标"),
             "version": row["mapping_version"]}
            for row in mapping.get("participations", [mapping])
            if row.get("target_id") and row.get("mapping_version") and row.get("review_status") == "approved"
        ]
        item["completed_sets"] = 0 if session.get("deleted_at") else sum(
            row.get("completion_state") == "completed" and not row.get("deleted_at")
            for row in item["sets"]
        )
    from healthzip.training.free_recording import attach_options

    attach_options(svc, session, datetime.now(timezone.utc).isoformat())
    return session


def _summary(svc, row, zone):
    actual_date = None
    if row.get("started_at"):
        try:
            actual_date = datetime.fromisoformat(row["started_at"].replace("Z", "+00:00")).astimezone(zone).date().isoformat()
        except ValueError:
            pass
    # session_date is an existing recorded date, not an import timestamp.
    actual_date = actual_date or row.get("session_date")
    exercises = svc.conn.execute(
        "SELECT definition_snapshot_json,condition_json FROM training_session_exercise "
        "WHERE session_id=? AND user_id=? ORDER BY position,id", (row["id"], svc.user_id),
    ).fetchall()
    names, regions = [], []
    for item in exercises:
        definition = json.loads(item["definition_snapshot_json"] or "{}")
        names.append(definition.get("name") or definition.get("name_zh") or "动作")
        regions.extend(definition.get("display_regions", []))
    count = svc.conn.execute(
        "SELECT COUNT(*) FROM strength_set WHERE session_id=? AND user_id=? "
        "AND deleted_at IS NULL AND completion_state='completed'", (row["id"], svc.user_id),
    ).fetchone()[0]
    return {**{key: row.get(key) for key in (
        "id", "session_uuid", "name", "started_at", "ended_at", "session_status", "revision", "deleted_at",
    )}, "date": actual_date, "completed_sets": 0 if row.get("deleted_at") else count,
        "child_digest": svc.child_digest(row["id"]),
        "exercise_count": len(exercises), "exercise_names": names,
        "regions": list(dict.fromkeys(regions))}


def _calendar_rows(svc, month, timezone_name):
    """Read the complete local calendar month, independent of history pagination.

    Existing timestamps retain their offsets, so UTC text comparisons would
    misclassify boundary records. SQLite julianday compares actual instants.
    Date-only legacy sessions use only their explicitly stored session_date.
    """
    first = date.fromisoformat(month + "-01")
    end = date(first.year + (first.month == 12), first.month % 12 + 1, 1)
    zone = ZoneInfo(timezone_name)
    start_at = datetime.combine(first, datetime.min.time(), zone).isoformat()
    end_at = datetime.combine(end, datetime.min.time(), zone).isoformat()
    rows = svc.conn.execute(
        "SELECT * FROM strength_session WHERE user_id=? AND deleted_at IS NULL AND "
        "((started_at IS NOT NULL AND julianday(started_at)>=julianday(?) "
        "AND julianday(started_at)<julianday(?)) OR "
        "(started_at IS NULL AND session_date>=? AND session_date<?)) "
        "ORDER BY julianday(started_at),id",
        (svc.user_id, start_at, end_at, first.isoformat(), end.isoformat()),
    ).fetchall()
    return [_summary(svc, dict(row), zone) for row in rows]


def _calendar_snapshot(svc, month, timezone_name):
    """A short WAL read snapshot; this never obtains a private-db write lock."""
    owns_transaction = not svc.conn.in_transaction
    if owns_transaction:
        svc.conn.execute("BEGIN")
    try:
        version = svc.data_version()
        rows = _calendar_rows(svc, month, timezone_name)
        if owns_transaction:
            svc.conn.commit()
        return rows, version
    except BaseException:
        if owns_transaction:
            svc.conn.rollback()
        raise


def calendar_sessions(svc, month, timezone_name="Asia/Shanghai"):
    """Complete month with internally consistent session and set counts."""
    return _calendar_snapshot(svc, month, timezone_name)[0]


def _knowledge_clock(root=".local/knowledge"):
    """Authority changes invalidate advice; its own retrieval audit cannot.

    The shared read-only clock retains its conservative file/WAL fallback for
    old libraries without complete revision tracking.
    """
    from healthzip.knowledge.revisions import knowledge_authority_clock

    return knowledge_authority_clock(root)


def _advice_dependencies(svc, state, instance_id):
    from healthzip.training.current import equipment_loads
    from healthzip.workflows.dependencies import input_version

    instance = svc.get_session_exercise(instance_id)
    return {"inputs": input_version(svc.repo, state.get("context_id")),
        "settings": equipment_loads(svc.repo, instance), "knowledge": _knowledge_clock(),
        "timezone": state.get("timezone_name", "Asia/Shanghai"),
        "window_days": int(state.get("window_days", 30))}


def _catalog(svc, payload):
    equipment = payload.get("equipment_type")
    result = svc.search_catalog(
        str(payload.get("query", "")), regions=payload.get("regions") or None,
        equipment=[equipment] if equipment else None, view=payload.get("view", "all"),
        offset=int(payload.get("offset", 0)), limit=int(payload.get("limit", 30)),
    )
    definitions = svc.search_exercises()
    # A bounded metadata index supports local names/aliases and filters. Media
    # stays on the requested page; unusually large catalogs keep server paging.
    search_index = ([_catalog_item(svc, item, include_media=False) for item in definitions]
        if len(definitions) <= 5000 else None)
    return {**result, "items": [_catalog_item(svc, item) for item in result["items"]],
            "query": payload.get("query", ""), "filters": payload,
            "search_index": search_index, "data_version": svc.data_version(),
            "catalog_version": _catalog_version(svc)}


def _catalog_version(svc):
    row = svc.conn.execute("SELECT value FROM schema_meta WHERE key='catalog_data_version'").fetchone()
    initialization = svc.conn.execute("SELECT value FROM schema_meta WHERE key='training_service_initialization'").fetchone()
    # Aliases/favorites are user preferences, without training-event revisions.
    # Include their actual committed values so another process cannot leave the
    # component's metadata snapshot valid after editing them.
    aliases = [tuple(value) for value in svc.conn.execute(
        "SELECT exercise_id,alias FROM exercise_alias WHERE user_id=? ORDER BY exercise_id,alias",
        (svc.user_id,))]
    preferences = [tuple(value) for value in svc.conn.execute(
        "SELECT exercise_id,favorite,last_used_at FROM exercise_preference WHERE user_id=? ORDER BY exercise_id",
        (svc.user_id,))]
    return hashlib.sha256(json.dumps([row[0] if row else "0", initialization[0] if initialization else None, aliases, preferences],
        ensure_ascii=False).encode()).hexdigest()


def advice_body_reading(advice):
    """Small display projection of signed body facts; never query newer records."""
    from healthzip.training.state_scope import scope_labels

    metrics = (advice.get("body") or {}).get("metrics") or {}
    local = {(row["metric"], ref): row for action in advice.get("actions", [advice])
             for row in (action.get("local_applicability") or {}).get("observations", ())
             for ref in row["record_refs"]}
    labels = scope_labels()
    cards = []
    for mid, title in (("STATE-SLEEP-24H", "向前 24 小时已观察睡眠"),
            ("STATE-RHR", "日静息心率"), ("STATE-SDNN", "心率变异性 SDNN"),
            ("BODY-MASS-DAILY", "体重"), ("STATE-FATIGUE", "疲劳自评"),
            ("STATE-SORENESS", "酸痛自评"), ("STATE-PAIN", "疼痛自评")):
        metric = metrics.get(mid)
        if not metric:
            continue
        value = metric.get("value")
        observations = []
        if mid == "STATE-SLEEP-24H" and value:
            observations.append({"value": value["observed_minutes"],
                "at": None, "description": "区间并集；不能当作已确认的完整主睡眠"})
        elif mid in {"STATE-RHR", "STATE-SDNN", "BODY-MASS-DAILY"} and value:
            for points in value.values():
                if points:
                    point = points[-1]
                    observations.append({"value": point["value"], "at": point["date"],
                        "description": " / ".join(str(p) if p is not None else "未知" for p in point["protocol"])})
        elif value:
            for point in value.get("observations", []):
                answer = local.get((mid, point.get("id")), {})
                details = [answer.get("response_label")]
                if mid == "STATE-FATIGUE":
                    details.append("总体疲劳")
                elif answer.get("scope_kind") == "unresolved":
                    details.extend(["部位待确认", point.get("muscle"), point.get("side")])
                else:
                    region = answer.get("muscle") or point.get("muscle")
                    side = answer.get("side") or point.get("side")
                    details.extend([labels.get(region, region),
                                    {"left": "左侧", "right": "右侧", "both": "双侧"}.get(side, side)])
                if mid != "STATE-FATIGUE":
                    details.append(point.get("location"))
                if mid == "STATE-PAIN":
                    details.append(point.get("movement_impact"))
                if revision := answer.get("source_revision_id"):
                    details.append(f"来源修订 {revision}")
                if arrived := point.get("available_at"):
                    details.append(f"记录到达 {arrived}")
                observations.append({"value": point["value"], "at": point.get("observed_at"),
                    "scale_version": point.get("scale_version"), "record_id": point.get("id"),
                    "description": " · ".join(str(x) for x in details if x)})
        unit = metric.get("unit")
        cards.append({"metric_id": mid, "title": title, "unit": unit,
            "display_unit": "" if unit in {"ordinal", "categorical"} else unit,
            "observations": observations, "valid_n": metric.get("valid_n"),
            "total_n": metric.get("total_n"), "window": metric.get("window"),
            "cutoff_time": metric.get("cutoff_time"), "source_record_ids": metric.get("source_record_ids", [])})
    return cards


def _session_body_reading(review):
    from healthzip.analytics.display_format import format_measurement

    metrics = (review.get("body") or {}).get("metrics") or {}
    references = (metrics.get("STATE-REFERENCE-MEDIAN", {}).get("value") or {}).get("streams", [])
    qualified = {row["stream"]: row for row in references if row.get("protocol_known")
                 and all(row.get("protocol") or []) and row.get("baseline_daily_n", 0) >= 2
                 and row.get("baseline_median") is not None and row.get("current_daily_value") is not None}
    cards = advice_body_reading(review)
    for card in cards:
        key = card["metric_id"]
        value = metrics[key].get("value")
        if not value:
            continue
        if key == "STATE-SLEEP-24H":
            streams = review["body"].get("sleep_streams", [])
            card["observations"][0]["at"] = (value.get("intervals") or [{}])[-1].get("end")
            if streams:
                card["observations"][0]["description"] += " · " + " / ".join(
                    str(field or "未记录") for row in streams for field in row)
        elif key in {"STATE-RHR", "STATE-SDNN", "BODY-MASS-DAILY"}:
            for observation, (stream, points) in zip(card["observations"], (
                    (stream, points) for stream, points in value.items() if points)):
                point = points[-1]
                samples = point.get("observations", [])
                times = sorted(sample["local_time"] for sample in samples if sample.get("local_time"))
                if len(times) == 1:
                    observation["at"] = times[0]
                elif times:
                    observation["description"] += f" · {len(times)} 次采样，{times[0]} 至 {times[-1]}"
                reference = qualified.get(stream)
                if reference and reference["current_date"] == point["date"]:
                    center = format_measurement(reference["baseline_median"], card["unit"])
                    observation["description"] += f" · 本人此前 {reference['baseline_daily_n']} 个记录日中位数 {center}"
                    observation["baseline"] = {**reference, "status": "available"}
                elif key in {"STATE-RHR", "STATE-SDNN"}:
                    saved = next((row for row in references if row["stream"] == stream), {})
                    observation["baseline"] = {**saved,
                        "status": "unknown_protocol" if not all(point["protocol"]) or
                        not saved.get("protocol_known") else "insufficient_same_stream_days"}
    additional = (review.get("body") or {}).get("review_baselines")
    if additional is not None:
        for key, title, unit, rows in (
            ("STATE-SLEEP-MAIN", "向前 24 小时内已确认的主睡眠", "min", [additional["main_sleep"]]),
            ("STATE-RMSSD", "心率变异性 RMSSD", "ms", additional["rmssd"]),
        ):
            cards.append({"metric_id": key, "title": title, "unit": unit,
                "observations": [{"value": row["value"], "at": row.get("at") or row["date"],
                    "description": " · ".join(str(part or "未记录") for part in row["protocol"]),
                    "baseline": row} for row in rows if row.get("value") is not None],
                "source_record_ids": [ref for row in rows for ref in row.get("current_source_ids", ())],
                "cutoff_time": review.get("cutoff_time"),
                "missing_reason": rows[0]["status"] if rows and rows[0].get("value") is None else
                                  "metric_not_available" if not rows else None})
    return cards


@lru_cache(maxsize=1)
def _review_registry_labels():
    return {
        "muscles": {row["target_id"]: row["label_zh"] for row in muscle_target_registry()["entities"]},
        "outcomes": {row["domain_id"]: row["label_zh"] for row in outcome_domain_registry()["domains"]},
    }


def _review_observations(entries):
    """Keep each actual comparison once, even when several targets share its groups."""
    rows = [a for entry in entries for a in entry.get("observation_actions", ())]
    sections = {"followup": [], "direct": []}
    seen = set()
    for row in sorted(rows, key=lambda item: not item.get("prior_source_id")):
        records = tuple((p["id"], p["revision"]) for p in row["records"])
        key = (row["exercise_id"], row["plan_status"], records or row["id"])
        if key in seen:
            continue
        seen.add(key)
        sections["followup" if row["prior_source_id"] else "direct"].append(row)
    return sections


def _session_review_reading(repo, session, state):
    """Project the persisted review without evaluating or issuing advice."""
    from healthzip.ai.muscle_judgment import existing_candidates
    from healthzip.training.session_review import load_review, review_reading_status, review_state
    from healthzip.ui.training_context import recording_context
    from healthzip.workflows.muscle_judgment_reading import state_reading, workbench_reading

    saved = review_state(repo, session["id"], context_id=state.get("context_id"))
    review = saved.get("review")
    prior_id = saved.get("previous_review_id")
    historical = load_review(repo, session["id"], prior_id) if (prior_id and prior_id != (review or {}).get("review_id")) else None

    def project(value):
        if not value:
            return None
        permission = review_reading_status(value)
        active = permission == "permitted" and saved["status"] == "ready" and value is review
        actions = []
        for action in value.get("actions", []):
            history = action.get("history") or {}
            action = {**action, "history": {key: history[key] for key in (
                "status", "latest_session", "records", "limitations", "reason_codes", "restriction_records",
                "latest_work_completions",
            ) if key in history}}
            if check := action.get("local_applicability"):
                action["state_reading"] = state_reading(check)
            if permission != "permitted":
                action.update(groups=[], daily_decisions={}, rule_authority={}, comparison_trajectories=[])
            # Only project selectors that the service recognizes. The actual
            # write validates the entire snapshot again in its transaction.
            action["option_selectors"] = existing_candidates([action], include_plan_checks=True) if (
                active and check and check.get("candidate_permitted") is True
                and check.get("instance_id") == action["instance_id"]) else []
            actions.append(action)
        coverage = value.get("muscle_coverage") if permission == "permitted" else None
        extra = None
        if active and state.get("session_explanation"):
            from healthzip.training.session_review import live_explanation

            extra = live_explanation(value, state["session_explanation"])
        root = value.get("knowledge_root", ".local/knowledge")
        judgment = workbench_reading(value.get("muscle_judgments"), root, active=active and not extra)
        # Use only the issued local version as the source for today's observation tasks.
        # An optional explanation cannot replace those tasks or create a new candidate.
        observations = _review_observations(judgment)
        if extra:
            judgment = workbench_reading(extra, root, active=False)
        projected = {key: field for key, field in value.items() if key != "muscle_judgments"}
        if permission != "permitted":
            projected.pop("today_reading", None)
        return {**projected, "actions": actions, "body_reading": _session_body_reading(value),
                "muscle_judgment_reading": judgment, "observations": observations,
                "explanation_attached": bool(extra),
                "muscle_coverage": coverage,
                "target_performance": value.get("target_performance") if permission == "permitted" else None,
                "reading_permission": permission,
                "labels": _review_registry_labels()}

    job = state.get("session_review_job_public") or {}
    projected = project(review)
    disputed = {r[0] for r in repo.conn.execute(
        "SELECT entity_id FROM training_conflict WHERE user_id=? AND entity_type='set' "
        "AND resolved_by_event_id IS NULL", (session["user_id"],)
    )}
    return {**saved, "review": projected, "historical_review": project(historical),
            "set_context": recording_context(session, review, disputed=disputed) if projected and projected["reading_permission"] == "permitted" else {},
            "job": job if job.get("session_id") == session["id"] else None}


def build_snapshot(repo, state, timezone_name="Asia/Shanghai"):
    """Build only the current requested inventory; advice/history are explicit."""
    svc = TrainingService(repo, initialize=False)
    zone = ZoneInfo(timezone_name)
    now = datetime.now(timezone.utc)
    today = now.astimezone(zone).date().isoformat()
    month = state.setdefault("month", today[:7])
    state.setdefault("selected_date", today)
    state["timezone_name"] = timezone_name
    version = svc.data_version()
    cached_catalog = state.get("catalog")
    if cached_catalog and (cached_catalog.get("data_version") != version
            or cached_catalog.get("catalog_version") != _catalog_version(svc)):
        state.pop("catalog", None)
    if (state.get("calendar_dirty", True) or state.get("calendar_month") != month
            or state.get("calendar_version") != version):
        state["calendar"], state["calendar_version"] = _calendar_snapshot(svc, month, timezone_name)
        state["calendar_month"] = month
        state["calendar_dirty"] = False
    if "regions" not in state or state.get("regions_catalog_version") != _catalog_version(svc):
        # Metadata only, without generating hundreds of media thumbnails/widgets.
        definitions = svc.search_exercises()
        region_ids = {region for item in definitions for region in item.get("display_regions", [])}
        state["regions"] = [{"id": key, "name": label} for key, label in REGIONS.items() if key in region_ids]
        state["equipment_types"] = [{"id": key, "name": EQUIPMENT_LABELS.get(key, "其他／待确认")}
            for key in sorted({item["equipment_type"] for item in definitions})]
        state["regions_catalog_version"] = _catalog_version(svc)
    identity = state.get("session_id")
    session = None
    if identity:
        try:
            session = _session(svc, identity)
        except TrainingError:
            state.pop("session_id", None)
    # Frozen detail results are never silently reused after a dependency change.
    if state.get("history_version") != version:
        state.pop("history", None)
    advice = state.get("advice")
    if advice:
        try:
            state["advice_stale"] = state.get("advice_stale", False) or (
                state.get("advice_dependencies") != _advice_dependencies(svc, state, advice["instance_id"]))
        except (ValueError, KeyError, OSError, sqlite3.Error):
            state["advice_stale"] = True
        advice = {**advice, "stale": bool(state.get("advice_stale")),
            "stale_message": "记录或依据已更新，请重新核对；以下保留原冻结时点" if state.get("advice_stale") else None,
            "body_reading": advice_body_reading(advice)}
    session_review = None
    if session and not session.get("deleted_at") and any(not item.get("deleted_at") for item in session["exercises"]):
        try:
            session_review = _session_review_reading(repo, session, state)
        except (ValueError, KeyError, OSError, sqlite3.Error):
            session_review = {"status": "unavailable", "review": None}
    # Draft text can survive reactivating the same physical file. Commands
    # and server state remain strictly bound to the current activation.
    state_file = (repo.conn.binding.state or {}).get("file") if repo.conn.binding else None
    draft_key = f"{repo.workspace_uuid}\0{state_file}\0{svc.user_id}"
    return {
        "db_scope": _scope(repo, svc.user_id), "user_id": svc.user_id,
        "draft_scope": hashlib.sha256(draft_key.encode()).hexdigest()[:24] if state_file else None,
        "timezone": timezone_name, "timezone_name": timezone_name, "now": now.isoformat(),
        "today": today, "month": month, "selected_date": state["selected_date"],
        "calendar": state.get("calendar", []),
        "active_sessions": [_summary(svc, row, zone) for row in svc.list_sessions(active_only=True)],
        "session": session, "templates": [{"id": item["id"], "name": item["name"]} for item in svc.list_templates()],
        "regions": state["regions"], "equipment_types": state["equipment_types"],
        "target_choices": {t["target_id"]: t["label_zh"] for t in muscle_target_registry()["entities"]},
        "catalog": state.get("catalog"), "history": state.get("history"),
        "advice": advice, "advice_job": state.get("advice_job_public"),
        "session_review": session_review,
        "receipt": state.get("receipt"), "data_version": version,
    }


def handle_command(repo, command, state):
    """Execute one explicit command and return its real durable acknowledgement."""
    if not isinstance(command, dict) or not isinstance(command.get("payload", {}), dict):
        return {"status": "error", "message": "操作格式无效"}
    identity, action, p = command.get("id"), command.get("action"), command.get("payload", {})
    if not isinstance(identity, str) or not 1 <= len(identity) <= 128:
        return {"status": "error", "message": "缺少稳定请求身份"}
    svc = TrainingService(repo)
    try:
        if command.get("db_scope", _scope(repo, svc.user_id)) != _scope(repo, svc.user_id):
            raise TrainingError("这条操作属于旧工作区，请回到原页面核对")
        if action == "calendar":
            month = str(p.get("month", state.get("month", "")))
            date.fromisoformat(month + "-01")
            state.update(month=month, calendar_dirty=True)
            if p.get("selected_date"):
                state["selected_date"] = date.fromisoformat(p["selected_date"]).isoformat()
            data = {"month": month}
        elif action == "session":
            data = svc.get_session(p["session_id"])
            state["session_id"] = data["session_uuid"]
        elif action == "catalog":
            data = state["catalog"] = _catalog(svc, p)
        elif action == "history":
            instance = svc.get_session_exercise(p["instance_id"])
            data = state["history"] = {**select_daily_history(svc, instance, cutoff_time=timestamp()),
                "instance_id": instance["id"]}
            data["instance_revision"] = instance["revision"]
            for row in data["records"]:
                row["copy_proposal"] = svc.copy_proposal(row, instance)
            state["history_version"] = svc.data_version()
        elif action == "advice":
            from healthzip.training.current import current_advice

            before_start = state.get("workbench_before_start", False)
            if before_start:
                from healthzip.training.session_review import require_review_open

                instance = svc.get_session_exercise(p["instance_id"])
                require_review_open(svc, instance["session_id"])
            dependencies = _advice_dependencies(svc, state, p["instance_id"])
            data = state["advice"] = {**current_advice(repo, p["instance_id"],
                context_id=state.get("context_id"), window_days=int(state.get("window_days", 30)),
                timezone_name=state.get("timezone_name", "Asia/Shanghai"),
                workbench_before_start=before_start), "instance_id": p["instance_id"]}
            state["advice_dependencies"] = dependencies
            state["advice_stale"] = dependencies != _advice_dependencies(svc, state, p["instance_id"])
        else:
            saved = execute_command(svc, identity, action, p, state, clock=datetime.now)
            data = saved.get("data", {})
            if data.get("session_uuid"):
                state["session_id"] = data["session_uuid"]
                if action == "copy_session":
                    state["selected_date"] = data["session_date"]
                    state["month"] = data["session_date"][:7]
            elif data.get("session_id"):
                state["session_id"] = svc._session(data["session_id"])["session_uuid"]
            state["calendar_dirty"] = True
            if action == "favorite" and state.get("catalog"):
                state["catalog"] = _catalog(svc, state["catalog"].get("filters") or {})
            receipt = {"id": identity, "action": action, "status": saved["status"],
                "data": data, "replayed": saved.get("replayed", False),
                "event_id": data.get("event_id")}
            if saved["status"] == "conflicted":
                receipt["message"] = data.get("message") or "记录已在另一处修改，你的输入已保留，请核对最新记录后重新保存"
            state["receipt"] = receipt
            return receipt
        receipt = {"id": identity, "action": action, "status": "saved", "data": data}
    except PublicationPending as exc:
        saved = repo.conn.execute(
            "SELECT 1 FROM training_event WHERE event_id=? AND user_id=? AND action='workbench_command' "
            "AND payload_json=?", (identity, svc.user_id, json_text({"action": action, "payload": p})),
        ).fetchone()
        receipt = {"id": identity, "action": action,
                   "status": "publication_pending" if saved else "blocked",
                   "message": ("记录已保存，正在确认，请勿重复录入。" + str(exc)) if saved else "上次操作待确认，本次未执行，请按原请求重试"}
    except TrainingError as exc:
        if action == "apply_session_review_option":
            svc.record_option_refusal(p, identity, str(exc))
        message = str(exc)
        for raw, friendly in {"load_value": "重量/刻度", "load_unit": "负荷单位",
            "duration_s": "时长秒数", "distance_m": "距离米数", "reps": "次数",
            "rir": "RIR", "event_id": "请求身份", "base_revision": "记录版本",
            "stack_level": "配重刻度", "level": "器械刻度"}.items():
            message = message.replace(raw, friendly)
        receipt = {"id": identity, "action": action, "status": "error", "message": message + "；输入已保留"}
    except sqlite3.IntegrityError:
        # A constraint failure before the business commit rolls the whole
        # command back. Post-commit confirmation raises PublicationPending.
        receipt = {"id": identity, "action": action, "status": "error",
                   "message": "此次保存已回滚，输入已保留，请按原编号重试"}
    except (OSError, RuntimeError, sqlite3.Error):
        if action in {"advice", "history", "calendar", "session", "catalog"}:
            receipt = {"id": identity, "action": action, "status": "error",
                       "message": "暂时无法读取，请重试，仍可正常保存实际训练"}
        else:
            receipt = {"id": identity, "action": action, "status": "unknown",
                       "message": "暂时无法确认操作结果，请按原编号重试，保留当前输入"}
    except (ValueError, KeyError, TypeError):
        # Do not expose SQL, UUIDs, filesystem paths or knowledge internals in
        # the normal product flow. Input values remain on the client for retry.
        receipt = {"id": identity, "action": action, "status": "error",
            "message": "保存未成功，请检查数值、单位和记录状态后重试；输入已保留"}
        if action == "advice":
            receipt["message"] = "本次建议暂不可用，仍可正常保存实际训练"
            state["advice_stale"] = True
    if action == "advice" and receipt["status"] == "error":
        state["advice_stale"] = True
    state["receipt"] = receipt
    return receipt
