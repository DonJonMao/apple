"""Permanent, content-addressed report content in the existing workspace database.

These objects are historical records, never entries in an evictable cache.
Existing reports remain inline and are not migrated or recomputed.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from copy import deepcopy
from datetime import datetime, timezone

from . import report_multi_storage
from .report_integrity import (
    PreparedContent,
    check_analysis,
    check_frozen_publication,
    check_object,
    check_receipt,
    object_kind,
    read_manifest,
)
from .report_versions import READING_VERSION as OBSERVATION_VIEW_VERSION
from .report_versions import REPORT_VERSION, reading_version

LEGACY_FORMAT = "frozen-report-references-1"
FORMAT = "frozen-report-references-2"
WORKFLOW_FORMAT = "workflow-training-references-1"
READING_VERSION = "report-reading-view-4"
DAILY_PROJECTION = "frozen-body-daily-values-1"
PUBLICATION_PROJECTION = "frozen-body-publications-1"


def report_findings(payload):
    """Use recorded primary facts, including useful context-only observations."""
    from healthzip.analytics.health_context import joint_observations
    if payload.get("multi_period"):
        return payload["multi_period"].get("findings", [])
    current = payload["current"]
    context = current.get("joint_health_context") or {}
    dates = context.get("dates_by_metric", {})
    if any(dates.get(mid) for mid in ("STATE-RHR", "STATE-SDNN", "sleep")) or context.get("training_sessions"):
        return joint_observations(current)["statements"]
    observations = [q["observation"] for q in payload.get("questions", [])
                    if q.get("report_status") in {"available", "background_only"} and q.get("observation")]
    return list(dict.fromkeys(observations))[:3] or ["本期尚无可对齐的完整日身体比较；以下保留已记录事实与局部结果。"]


def reading_view(payload, *, multi_preview=None):
    """Explicit small frozen reading projection, not a recomputed analysis."""
    from healthzip.analytics.health_context import (
        joint_observations,
        sleep_comparison_metric,
        stream_labels,
    )
    if payload.get("multi_period"):
        multi = multi_preview if multi_preview is not None else compact_multi_period(payload["multi_period"])
        summary = multi.get("observation_summary")
        version = reading_version(summary)
        if version == OBSERVATION_VIEW_VERSION and summary.get("month_document"):
            # The signed graph, document and memberships live in the parent
            # preview. Refer to them by JSON Pointer instead of encoding the
            # same large tree in two fields of a single SQLite row.
            multi = {key: item for key, item in multi.items() if key != "observation_summary"}
            multi["observation_summary_ref"] = "/multi_period/observation_summary"
        return {"version": version,
            "window": multi.get("window", {}),
            "findings": multi.get("findings", []), "multi_period": multi, "charts": [],
            "global_metric_count": len(payload["current"].get("metrics", {}))}
    current = payload["current"]
    if not all(k in current for k in ("window_start", "window_end", "cutoff_time", "timezone")):
        return {"version": "report-reading-view-2", "window": {}, "findings": [], "charts": [],
                "limitation": "此冻结内容未提供标准周期阅读字段，原始内容仍可完整读取。"}
    observations = joint_observations(current)
    charts = []
    for mid, title, unit, scale in (("STATE-RHR", "静息心率", "bpm", 1),
            ("STATE-SDNN", "SDNN", "ms", 1), ("REPORT-STATE-SUMMARY", "已记录睡眠", "小时", 60)):
        metric = current.get("metrics", {}).get(mid, {})
        if mid == "REPORT-STATE-SUMMARY":
            metric = sleep_comparison_metric(metric)
        streams = []
        original_streams = metric.get("comparison", {}).get("streams", [])
        for stream, label in zip(original_streams, stream_labels(original_streams)):
            compact = {k: v for k, v in stream.items() if k not in {"current", "previous", "reference"}}
            compact["display_label"] = label
            for name in ("current", "previous", "reference"):
                period = stream.get(name, {})
                compact[name] = {k: v for k, v in period.items() if k not in {
                    "daily_points", "partial_daily_points", "source_record_ids", "exclusions", "records"}}
                for field in ("daily_points", "partial_daily_points"):
                    compact[name][field] = [{k: v for k, v in point.items() if k in {
                        "date", "value", "n", "raw_record_count", "conditions", "fact_id"}}
                        for point in period.get(field, [])]
            streams.append(compact)
        if any(s.get("current", {}).get("value") is not None or s.get("current", {}).get("partial_daily_points") for s in streams):
            charts.append({"metric_id": mid, "title": title, "unit": unit, "scale": scale,
                           "comparison": {"streams": streams}})
    tasks = current.get("strength_tasks", [])
    return {"version": "report-reading-view-2", "window": {"start": current["window_start"],
        "end": current["window_end"], "cutoff_time": current["cutoff_time"], "timezone": current["timezone"]},
        "findings": report_findings(payload), "charts": charts,
        "training": {"task_count": len(tasks),
            "source_record_count": len({i for task in tasks for i in task.get("source_record_ids", [])})},
        "global_metric_count": len(current.get("metrics", {})),
        "joint_fact_id": observations["context"].get("fact_id")}



def _body_reading_points(multi, series):
    """Project existing frozen day facts without recomputing or pooling streams."""
    from healthzip.science.contracts import canonical_hash
    if "point_projection" in series or "periods" not in series:
        # Historical inline content may already be a daily projection, or may
        # retain raw points only. Neither can be projected from absent periods.
        return series.get("point_projection"), deepcopy(series.get("points", []))
    if series.get("kind") == "estimate":
        points = []
        for original in series.get("points", []):
            point = {key: value for key, value in original.items() if key in {
                "date", "value", "n", "sample_count", "fact_id", "observed_at", "estimate_support", "source_record_ids", "record_refs", "complete_day", "day_status"}}
            observation = (original.get("observations") or [{}])[0]
            point.update({key: observation[key] for key in ("published_at", "timestamp_meaning") if key in observation})
            point.setdefault("fact_id", canonical_hash([PUBLICATION_PROJECTION, multi.get("fact_id"), series["series_id"], point]))
            points.append(point)
        return PUBLICATION_PROJECTION, points
    points = []
    for period in series.get("periods", []):
        for field, complete in (("daily_points", True), ("partial_daily_points", False)):
            for original in period.get(field, []):
                point = {key: value for key, value in original.items() if key in {"date", "value", "n", "fact_id"}}
                point.update(complete_day=complete, day_status="complete_local_day" if complete else "partial_local_day")
                if series.get("metric") == "sleep_stage":
                    from healthzip.analytics.sleep_strength import _sleep_observation_text
                    episodes = [observation for recorded in series.get("points", [])
                        if recorded.get("date") == point["date"]
                        for observation in recorded.get("observations", [])]
                    point["sleep_observation_text"] = "；".join(
                        _sleep_observation_text({**episode, "episode_complete": episode.get("episode_complete")})
                        if episode.get("classification") == "main" else
                        f"{'小睡' if episode.get('classification') == 'nap' else '未分类睡眠事件'}记录到 {episode['value']:g} 分钟"
                        for episode in episodes) or "睡眠分类与完整性未单列，见冻结原记录"
                point.setdefault("fact_id", canonical_hash([DAILY_PROJECTION, multi.get("fact_id"), series["series_id"], point]))
                points.append(point)
    points.sort(key=lambda point: point["date"])
    return DAILY_PROJECTION, points


def _series_preview(multi, kind, series):
    """One frozen chart projection; raw rows stay behind the original reference."""
    preview = {key: value for key, value in series.items() if key in {
        "title", "summary", "series_id", "unit", "exercise", "position", "comparison", "trajectory", "limitations", "metric", "source", "source_identity", "coverage", "measurement_condition"}}
    comparison = preview.get("comparison")
    if comparison:
        preview["comparison"] = {**comparison, "reference": {key: value for key, value in (comparison.get("reference") or {}).items() if key != "record_refs"}}
    if kind == "body":
        preview["kind"] = series.get("kind")
        preview["point_projection"], preview["points"] = _body_reading_points(multi, series)
        preview["raw_point_count"] = len(series.get("points", []))
        preview["observation_unit"] = ("source_record" if series.get("daily_original_records") else
            "source_publication" if series.get("kind") == "estimate" else "frozen_local_day_value")
    else:
        preview["periods"] = [{key: value for key, value in period.items() if key in {"start", "value"}}
            for period in series.get("periods", [])]
        condition = (series.get("points") or [{}])[0].get("condition") or {}
        preview["equipment_label"] = (series.get("equipment_label") or condition.get("equipment_name")
            or ("另有记录" if condition.get("equipment_instance_id") else None))
        preview["points"] = [{key: value for key, value in point.items() if key in {
            "date", "value", "rir", "rir_interval", "rir_qualifier", "load", "load_value", "reps", "period", "session_id", "fact_id", "complete_day", "day_status"}}
            for point in series.get("points", [])]
    return preview


def compact_multi_period(multi):
    """Ordinary reading carries trends; raw rows require an explicit detail read."""
    result = {key: value for key, value in multi.items() if key in {
        "version", "window", "periods", "findings", "coverage", "limitations", "focus", "focus_fact", "fact_id",
        "load_transitions", "sleep_strength_current_scope", "training_report_summary", "observation_summary", "report_plan"}}
    if "training_report_summary" in result:
        result["training_report_summary"] = {key: value for key, value in result["training_report_summary"].items()
                                             if key != "findings"}
    if "observation_summary" in result:
        summary = result["observation_summary"]
        result["observation_summary"] = {key: value for key, value in summary.items() if key != "records"}
        result["observation_summary"]["record_count"] = len(summary.get("records", ()))
    from collections import Counter
    coverage = multi.get("coverage") or {}
    result["coverage"] = {key: value for key, value in coverage.items() if key not in {"excluded_body_records", "conflicted_set_refs"}}
    excluded = coverage.get("excluded_body_records") or []
    result["coverage"]["excluded_body_record_count"] = len(excluded)
    result["coverage"]["excluded_body_reasons"] = dict(Counter(str(item.get("reason") or "未分类") if isinstance(item, dict) else str(item) for item in excluded))
    result["coverage"]["conflicted_set_count"] = len(coverage.get("conflicted_set_refs") or [])
    for kind in ("strength", "body"):
        source = multi.get(kind) or []
        result[kind + "_series_count"] = len(source)
        result[kind] = []
        for series in source[:12]:
            result[kind].append(_series_preview(multi, kind, series))
    context = multi.get("context") or {}
    result["context"] = {key: value for key, value in context.items() if key in {
        "summary", "statements", "observations", "limitations", "paired_count", "unmatched_count"}}
    for key in ("sleep_strength", "sleep_strength_current"):
        if key in multi:
            result[key] = compact_sleep_strength(multi[key]) if multi[key] is not None else None
    if "training_longitudinal_profile" in multi:
        profile = multi["training_longitudinal_profile"]
        result["training_longitudinal_profile"] = {
            key: profile[key] for key in ("fact_id", "algorithm_version", "coverage", "reason_codes",
                                          "muscle_exposure_status")
        }
    return result


def compact_sleep_strength(metric):
    """Keep every comparison identity; defer original nights and sets to detail."""
    value = metric.get("value") or {}
    preview = {key: item for key, item in metric.items() if key in {
        "metric_id", "algorithm_version", "method_version", "fact_id", "window", "cutoff_time",
        "unit", "data_status", "evidence_status", "valid_n", "total_n", "n_sessions",
        "count_domain", "reason_codes", "assumptions", "limitations", "knowledge_receipt"}}
    preview["value"] = {key: item for key, item in value.items() if key in {"summary", "contract"}}
    if "sleep_declaration_audit" in value:
        preview["value"]["sleep_declaration_audit"] = [{key: item for key, item in audit.items()
            if key in {"version", "selection_id", "analysis_run_id", "attribution_date", "timezone",
                "saved_at", "published_at", "status", "accepted", "reason_codes"}}
            for audit in value["sleep_declaration_audit"]]
    preview["value"]["groups"] = [{key: item for key, item in group.items() if key in {
        "fact_id", "series_id", "title", "exercise", "position", "load", "load_basis", "unit",
        "summary", "candidate_session_count", "paired_session_count", "distinct_sleep_nights",
        "distinct_sleep_events", "sleep_definition", "median_difference", "limitations",
        "sleep_episode_complete", "complete_main_sleep_count", "partial_sleep_session_count",
        "completeness_unknown_session_count"}} for group in value.get("groups", [])]
    preview["detail_projection"] = "comparison_identities_without_original_rows"
    return preview


def read_multi_period(repo, report, *, user_id="local", fields=None):
    """Read exact frozen members, or project the same fields from older reports."""
    reference = report.get("multi_period_details_ref")
    if reference:
        return _read_multi_period(repo, reference, user_id=user_id, fields=fields)
    multi = report.get("multi_period") or {}
    return multi if fields is None else {key: multi[key] for key in fields if key in multi}

def read_series_directory(repo, report):
    """Load the complete saved catalog only after an ordinary user's request."""
    reference = report.get("multi_period_directory_ref")
    if reference:
        return read_object(repo, reference)
    # Old reports retain exactly what they froze. Never query today's records
    # or persist a replacement for an incomplete historical directory.
    multi = read_multi_period(repo, report)
    entries = []
    for kind in ("strength", "body"):
        for series in multi.get(kind, []):
            preview = _series_preview(multi, kind, series)
            entries.append({"kind": kind, "series_id": series["series_id"],
                "label": _series_directory_label(preview), "inline_series": preview})
    return {"entries": entries, "scope": "saved_historical_content",
        "limitation": "此历史报告仅能列出实际冻结保存的轨迹；未保存的条目不从当前数据库补造。"}


def _series_directory_label(series):
    title = str(series.get("title") or series.get("exercise") or "实际记录")
    identity = series.get("source_identity")
    if identity:
        title += " · " + " / ".join(str(value or "未记录") for value in identity)
    condition = (series.get("measurement_condition") or {}).get("label")
    if condition:
        title += " · " + condition
    if series.get("equipment_label"):
        label = str(series["equipment_label"])
        if re.fullmatch(r"[a-f\d]{32,64}|[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12}", label, flags=re.IGNORECASE):
            label = "另有记录"
        title += " · 器械 " + label
    return title


def read_directory_series(repo, entry):
    """Resolve a server-selected catalog member, not arbitrary client identities."""
    if entry.get("reference"):
        return read_object(repo, entry["reference"])
    return entry["inline_series"]


def _save_series_directory(repo, multi, judgments=()):
    from .report_catalog import build_trajectory_directory

    records = (point for entry in judgments if entry["status"] == "completed"
               for point in (entry.get("personal_refs") or {}).values())
    directory = build_trajectory_directory(multi, lambda kind, value: save_object(repo, kind, value),
                                           judgment_records=records)
    return save_object(repo, "report-series-directory", directory)


def _save_training(repo, ordinary, *, include_preview=True, allow_nan=True):
    if isinstance(repo, PreparedContent):
        return _save_training_batch(repo, ordinary, include_preview=include_preview, allow_nan=allow_nan)
    # Standalone save_workflow historically leaves its successful writes
    # open for the caller to finish. Protect just this batch on failure.
    started = not repo.conn.in_transaction
    if started:
        repo.conn.execute("BEGIN")
    try:
        with repo.transaction():
            return _save_training_batch(repo, ordinary, include_preview=include_preview, allow_nan=allow_nan)
    except BaseException:
        if started:
            repo.conn.rollback()
        raise


def _save_training_batch(repo, ordinary, *, include_preview, allow_nan):
    # Each scientific group retains its own identity. This is storage sharing,
    # not pooling unknown conditions or choosing a best set.
    series = ordinary.get("series", [])
    kind = "ordinary-training-series"
    scope = _object_scope(repo, kind) if series else None
    groups = []
    for group in series:
        encoded = json.dumps(group, ensure_ascii=False, sort_keys=True, allow_nan=allow_nan)
        groups.append(_save_encoded_object(repo, kind, encoded, scope))
    header = {k: v for k, v in ordinary.items() if k != "series"}
    reference = save_object(repo, "ordinary-training", {**header, **({"series": groups} if "series" in ordinary else {})},
                            allow_nan=allow_nan)
    preview = None
    if include_preview:
        index = [{"series_id": group["series_id"], "summary": group["summary"],
                  "record_count": group["record_count"], "reference": reference}
                 for group, reference in zip(series, groups)]
        preview = {k: v for k, v in header.items() if k in {"version", "window", "record_count", "limitations", "identity"}}
        preview["index_ref"] = save_object(repo, "ordinary-training-index", index)
    # Scope is local to this write batch, never cached on the repository. A
    # retargeted path/replaced file must abort this batch instead
    # of committing objects with mixed workspace identities on its connection.
    if scope is not None and _object_scope(repo, kind) != scope:
        raise ValueError("frozen_report_workspace_changed_during_batch")
    return reference, preview


def save_workflow(repo, result):
    """Freeze a storage copy inside the caller's existing workflow transaction."""
    ordinary = result.get("supplements", {}).get("ordinary_training")
    if not ordinary:
        return result
    reference, _ = _save_training(repo, ordinary, include_preview=False, allow_nan=False)
    return {**result, "storage_format": WORKFLOW_FORMAT,
            "supplements": {**result["supplements"], "ordinary_training": reference}}


def read_workflow(repo, stored):
    """Restore the unchanged public workflow contract, including legacy rows."""
    if "storage_format" not in stored:
        return stored
    if stored["storage_format"] != WORKFLOW_FORMAT:
        raise ValueError("unsupported_workflow_storage_format")
    ordinary = read_object(repo, stored["supplements"]["ordinary_training"])
    if "series" in ordinary:
        references = ordinary["series"]
        identities = list(dict.fromkeys(group["$frozen_object"] for group in references))
        rows = repo.rows("SELECT object_id,payload_json FROM report_content_object WHERE user_id='local' "
                         "AND object_id IN (SELECT value FROM json_each(?))", (json.dumps(identities),)) if identities else []
        groups = {row["object_id"]: row["payload_json"] for row in rows}
        if len(groups) != len(identities):
            raise ValueError("frozen_report_content_missing")
        # Restore list order, including repeated references, with independent
        # mutable values. The parser retains stdlib integer/float semantics.
        ordinary["series"] = [json.loads(groups[group["$frozen_object"]]) for group in references]
    return {**{key: value for key, value in stored.items() if key != "storage_format"},
            "supplements": {**stored["supplements"], "ordinary_training": ordinary}}


def _object_scope(repo, kind):
    return json.dumps([str(repo.path.resolve()), repo.path.stat().st_ino, "local", kind])


def _save_encoded_object(repo, kind, encoded, scope):
    if isinstance(repo, PreparedContent):
        return repo.stage(kind, encoded)
    digest = hashlib.sha256((scope + "\0").encode())
    digest.update(encoded if isinstance(encoded, bytes) else encoded.encode())
    identity = digest.hexdigest()
    repo.conn.execute("INSERT OR IGNORE INTO report_content_object VALUES(?,?,?,?,?)",
                      (identity, "local", kind, encoded.decode() if isinstance(encoded, bytes) else encoded,
                       datetime.now(timezone.utc).isoformat()))
    return {"$frozen_object": identity}


def save_object(repo, kind, payload, *, allow_nan=True):
    """Append-only immutable content. The caller owns the commit boundary."""
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=allow_nan)
    return _save_encoded_object(repo, kind, encoded, _object_scope(repo, kind))


def _read_object_json(repo, reference, user_id):
    identity = reference["$frozen_object"]
    kind = object_kind(identity)
    row = repo.one("SELECT payload_json FROM report_content_object WHERE object_id=? AND user_id=? "
                   "AND (? IS NULL OR kind=?)", (identity, user_id, kind, kind))
    if row is None:
        raise ValueError("frozen_report_content_missing")
    if kind is not None:
        check_object(identity, kind, row[0].encode())
    return row[0]


def read_object(repo, reference, *, fast_compatible=False, user_id="local"):
    from .period_report import _decode_content

    return _decode_content(_read_object_json(repo, reference, user_id), fast_compatible)


def _save_multi_period(repo, multi, *, _inspection=None):
    # SQLite counts the complete row, including its object ID and metadata.
    row_budget = repo.conn.getlimit(sqlite3.SQLITE_LIMIT_LENGTH) - 1024
    if row_budget <= 0:
        raise ValueError("frozen_multi_period_storage_limit_too_small")
    legacy_kind = "report-multi-period"
    inspection = _inspection or report_multi_storage.JsonInspection(multi, members=multi)
    try:
        encoded = report_multi_storage.monolithic_encoding(multi,
            budget=min(row_budget, report_multi_storage.MONOLITHIC_BYTES), _inspection=inspection)
        if encoded is not None:
            return _save_encoded_object(repo, legacy_kind, encoded, _object_scope(repo, legacy_kind))
        kind = report_multi_storage.PART_KIND
        scope = _object_scope(repo, kind)
        budget = min(report_multi_storage.PART_BYTES, row_budget)
        manifest = report_multi_storage.make_manifest(multi, budget=budget,
            store=lambda encoded: _save_encoded_object(repo, kind, encoded, scope), _inspection=inspection)
        if _object_scope(repo, kind) != scope:
            raise ValueError("frozen_report_workspace_changed_during_batch")
        return save_object(repo, report_multi_storage.FORMAT, manifest)
    finally:
        inspection.release_encodings()


def _read_multi_period(repo, reference, *, user_id="local", fast_compatible=False, fields=None):
    from .period_report import _decode_content

    stored = read_object(repo, reference, user_id=user_id, fast_compatible=fast_compatible)
    if report_multi_storage.is_manifest(stored):
        return report_multi_storage.restore_members(stored, fields=fields,
            fetch=lambda ref: _read_object_json(repo, ref, user_id).encode(),
            decode=lambda encoded: _decode_content(encoded, fast_compatible))
    return stored if fields is None else {key: stored[key] for key in fields if key in stored}


def save_content(repo, payload, *, commit=True):
    if isinstance(repo, PreparedContent):
        return _save_content(repo, payload)
    if not commit and not repo.conn.in_transaction:
        raise ValueError("report_content_requires_caller_transaction")
    with repo.transaction(immediate=True):
        return _save_content(repo, payload)


def _save_content(repo, payload):
    from .observation_followup import report_observation_index
    # Content and multi members are owned by this save and remain unchanged.
    # Replacement references below are put in new content/preview mappings.
    # Inspect only numeric compatibility and JSON keys, with no subtree
    # features. Encodings are prepared lazily when multi storage needs them.
    inspection = report_multi_storage.JsonInspection(payload, members=payload.get("multi_period"))
    fast_compatible = inspection.fast_compatible
    # The canonical analysis already has an immutable persisted identity. Do not
    # serialize another copy in each report or in the content object.
    content = {key: value for key, value in payload.items() if key != "current"}
    content["current_ref"] = {"table": "analysis_run", "id": payload["analysis_run_id"]}
    if "explanation_inputs" in payload:
        content["explanation_inputs"] = save_object(repo, "month-explanation-inputs", payload["explanation_inputs"])
    judgments = payload.get("muscle_judgments", ())
    if judgments:
        content["muscle_judgments"] = [save_object(repo, "muscle-judgment", entry)
                                       if entry["status"] == "completed" or entry.get("descriptive_facts") else entry
                                       for entry in judgments]
    questions = []
    ordinary_objects = {}
    question_previews = []
    for question in content.get("questions", []):
        frozen = dict(question)
        if question.get("ordinary_training"):
            ordinary = question["ordinary_training"]
            # Request-local identical objects may be shared by the producer.
            # This only avoids encoding twice; stored identity is content based.
            if id(ordinary) not in ordinary_objects:
                ordinary_objects[id(ordinary)] = _save_training(repo, ordinary)
            frozen["ordinary_training"] = ordinary_objects[id(ordinary)][0]
        evidence = dict(question.get("evidence") or {})
        if "evidence_spans" in evidence:
            evidence["evidence_spans"] = [save_object(repo, "evidence-span", span) for span in evidence["evidence_spans"]]
        frozen["evidence"] = evidence
        reference = save_object(repo, "report-question", frozen)
        questions.append(reference)
        preview = {k: v for k, v in question.items() if k in {
            "id", "title", "topic_status", "report_status", "observation", "steps", "limitations", "fact_id",
            "analysis_version", "analysis_identity", "window", "source_filter", "goal_context"}}
        preview["evidence"] = {k: v for k, v in evidence.items() if k != "evidence_spans"}
        preview["details_ref"] = reference
        preview["row_count"] = len(question.get("rows", []))
        if question.get("ordinary_training"):
            preview["ordinary_training"] = ordinary_objects[id(question["ordinary_training"])][1]
        question_previews.append(preview)
    content["questions"] = questions
    multi_reference = None
    if payload.get("multi_period"):
        multi_reference = _save_multi_period(repo, payload["multi_period"], _inspection=inspection)
        content["multi_period"] = multi_reference
    calendar = payload.get("calendar_facts")
    if calendar:
        content["calendar_facts"] = {**calendar, "days": {day: save_object(repo, "report-calendar-day", value)
                                                            for day, value in calendar["days"].items()}}
    identity = save_object(repo, FORMAT, content)["$frozen_object"]
    small = {k: v for k, v in payload.items() if k not in {"current", "questions", "objective_comparisons"}}
    if "explanation_inputs" in content:
        small["explanation_inputs"] = content["explanation_inputs"]
    if judgments:
        from .muscle_judgment_reading import headline

        small["muscle_judgments"] = [
            {**{key: value for key, value in entry.items() if key not in {
                "personal_refs", "input_record_refs", "source_refs", "audit", "source_selection", "descriptive_facts", "body_reference_facts"}},
             "details_ref": reference} if "$frozen_object" in reference else entry
            for entry, reference in zip(judgments, content["muscle_judgments"], strict=True)]
        # Compute once from the verified complete evidence. The compact view
        # intentionally omits personal_refs and the detailed trajectories.
        for preview, entry in zip(small["muscle_judgments"], judgments, strict=True):
            if (payload["period"] in {"month", "week"} and preview.get("details_ref")
                    and entry.get("scope_inventory") and entry.get("status") == "completed"):
                preview["signed_headline"] = headline(entry)
    if calendar:
        small["calendar_facts"] = {**content["calendar_facts"], "periods": [{**entry, "exposure": {
            key: value for key, value in entry["exposure"].items() if key != "parent_sets"}}
            for entry in calendar["periods"]]}
    if multi_reference:
        from .report_catalog import build_report_finding_links

        small["multi_period"] = compact_multi_period(payload["multi_period"])
        small["multi_period_details_ref"] = multi_reference
        small["multi_period_directory_ref"] = _save_series_directory(repo, payload["multi_period"], judgments)
        small["finding_links"] = build_report_finding_links(payload["multi_period"])
    elif payload["period"] == "day" and calendar:
        from .report_catalog import build_day_trajectory_directory

        directory = build_day_trajectory_directory(calendar["days"][payload["report_date"]],
            lambda kind, value: save_object(repo, kind, value))
        small["trajectory_directory_ref"] = save_object(repo, "report-series-directory", directory)
    small.update(questions=question_previews, reading_view=reading_view(payload, multi_preview=small.get("multi_period") if multi_reference else None))
    reading = save_object(repo, "report-reading-view", small)["$frozen_object"]
    history = {"cutoff_time": payload.get("cutoff_time"), **{
        key: (payload.get("record_coverage") or {}).get(key) for key in ("first_training_date", "last_training_date")},
        "completed_judgments": sum(entry.get("status") == "completed" for entry in judgments),
        "total_judgments": len(judgments), "preceding_fact_report_id": payload.get("preceding_fact_report_id")}
    return {"storage_format": FORMAT, "content_ref": identity,
            **({"history": history} if payload.get("period") == "month" or payload.get("week_start") else {}),
            "reading_ref": reading,
            "observation_index": report_observation_index(judgments, content.get("muscle_judgments", ())),
            "version": payload["version"], "period": payload["period"],
            **({"month_selection": payload["month_selection"]} if "month_selection" in payload else {}),
            **({"archive_kind": payload["archive_kind"]} if "archive_kind" in payload else {}),
            **({"report_date": payload["report_date"]} if payload.get("report_date") else {}),
            **({"week_start": payload["week_start"]} if payload.get("week_start") else {}),
            **({"report_month": payload["report_month"]} if payload.get("report_month") else {}),
            "content_decoder": "orjson-compatible-1" if fast_compatible else "stdlib"}


def read_content(repo, manifest):
    from .period_report import _decode_content
    fast_compatible = manifest.get("content_decoder") == "orjson-compatible-1"
    raw = _read_object_json(repo, {"$frozen_object": manifest["content_ref"]}, "local")
    content = _decode_content(raw, fast_compatible)
    resolved = {}
    def resolve(reference):
        identity = reference["$frozen_object"]
        if identity not in resolved:
            resolved[identity] = read_object(repo, reference, fast_compatible=fast_compatible)
        return resolved[identity]
    if isinstance(content.get("multi_period"), dict) and "$frozen_object" in content["multi_period"]:
        content["multi_period"] = _read_multi_period(repo, content["multi_period"], fast_compatible=fast_compatible)
    if "explanation_inputs" in content:
        content["explanation_inputs"] = resolve(content["explanation_inputs"])
    if "muscle_judgments" in content:
        content["muscle_judgments"] = [resolve(entry) if "$frozen_object" in entry else entry
                                       for entry in content["muscle_judgments"]]
    if calendar := content.get("calendar_facts"):
        calendar["days"] = {day: resolve(value) if "$frozen_object" in value else value
                             for day, value in calendar["days"].items()}
    content["questions"] = [resolve(q) if "$frozen_object" in q else q for q in content.get("questions", [])]
    for question in content.get("questions", []):
        ordinary = question.get("ordinary_training") or {}
        if "$frozen_object" in ordinary:
            question["ordinary_training"] = resolve(ordinary)
            if "series" in question["ordinary_training"]:
                question["ordinary_training"]["series"] = [resolve(group) if "$frozen_object" in group else group
                    for group in question["ordinary_training"]["series"]]
        evidence = question.get("evidence") or {}
        if "evidence_spans" in evidence:
            evidence["evidence_spans"] = [resolve(span) if "$frozen_object" in span else span
                                          for span in evidence["evidence_spans"]]
    reference = content.pop("current_ref")
    current = repo.one("SELECT result_json FROM analysis_run WHERE run_id=?", (reference["id"],))
    if current is None:
        raise ValueError("frozen_report_analysis_missing")
    if manifest.get("validation"):
        check_analysis(reference["id"], current[0].encode())
    return {**content, "current": _decode_content(current[0], fast_compatible)}


def read_reading(repo, manifest, *, reading_cache=None):
    if reading_cache is not None and manifest.get("reading_ref") and not manifest.get("validation"):
        # The history UI owns one read-only projection per Streamlit session.
        # Always re-read the local object and require exact content equality.
        # Metadata, user selection and Markdown never come from this cache.
        ref = manifest["reading_ref"]
        raw = _read_object_json(repo, {"$frozen_object": ref}, "local")
        key = (str(repo.path.resolve()), ref, manifest.get("content_decoder"), raw)
        if reading_cache.get("key") == key:
            return reading_cache["view"]
        from .period_report import _decode_content
        reading_cache.clear()
        decoded = _decode_content(raw, manifest.get("content_decoder") == "orjson-compatible-1")
        if len(raw) > 512 * 1024:
            reading_cache.update(key=key, view=decoded)
        return decoded
    if manifest.get("reading_ref"):
        return read_object(repo, {"$frozen_object": manifest["reading_ref"]},
                           fast_compatible=manifest.get("content_decoder") == "orjson-compatible-1")
    content = read_object(repo, {"$frozen_object": manifest["content_ref"]},
                          fast_compatible=manifest.get("content_decoder") == "orjson-compatible-1")
    multi_reference = content.get("multi_period")
    if isinstance(multi_reference, dict) and set(multi_reference) == {"$frozen_object"}:
        # Older manifests may have the complete immutable graph but no reading
        # object. The header already references every original. Do not restore
        # analyses, questions or the large multi-period object on open/refresh.
        # The original Markdown remains the ordinary body; chart catalog/detail
        # reads resolve this exact frozen reference only after a user's request.
        small = {key: value for key, value in content.items() if key not in {"current_ref", "multi_period", "questions"}}
        questions = _legacy_question_previews(repo, content.get("questions", []),
            include_claim_metadata="current_claim_refs" not in content)
        return {**small, "questions": questions, "multi_period": {},
            "multi_period_details_ref": multi_reference,
            "reading_view": {"version": READING_VERSION, "multi_period": {}, "findings": [], "window": {}, "charts": []},
            "legacy_read_projection": "frozen-reference-header-only-1",
            "legacy_read_requires_full_restore": False}
    # Old reports retain their frozen format. They are never silently rewritten.
    content = read_content(repo, manifest)
    return {**content, "legacy_read_requires_full_restore": True}


def read_muscle_judgment(repo, report, target_id):
    """Read a target member of this report, with no current-training queries."""
    for entry in report.get("muscle_judgments", ()):
        if entry.get("target_id") == target_id:
            return read_object(repo, entry["details_ref"]) if "details_ref" in entry else entry
    return None


def _legacy_question_previews(repo, questions, *, include_claim_metadata):
    """Read only saved labels and rights identities, never original question rows."""
    references = [question["$frozen_object"] for question in questions
        if isinstance(question, dict) and set(question) == {"$frozen_object"}]
    if not references:
        return questions
    encoded = json.dumps(list(dict.fromkeys(references)))
    rows = repo.rows("SELECT object_id,json_extract(payload_json,'$.id') AS question_id,"
        "json_extract(payload_json,'$.title') AS title,json_extract(payload_json,'$.observation') AS observation,"
        "json_extract(payload_json,'$.report_status') AS report_status,"
        "json_extract(payload_json,'$.evidence.applicability_context') AS applicability_context "
        "FROM report_content_object WHERE user_id='local' AND object_id IN (SELECT value FROM json_each(?))", (encoded,))
    if len(rows) != len(set(references)):
        raise ValueError("frozen_report_content_missing")
    previews = {row["object_id"]: {"id": row["question_id"], "title": row["title"] or "冻结问题",
        "observation": row["observation"] or "", "report_status": row["report_status"],
        "details_ref": {"$frozen_object": row["object_id"]},
        "evidence": {"applicability_context": json.loads(row["applicability_context"] or "{}")}}
        for row in rows}
    if include_claim_metadata:
        # Some early headers predate current_claim_refs. Retain just the claim
        # identities, required premises and original applicability needed by the
        # existing current-rights checker. Statements, spans and rows stay lazy.
        for field in ("items", "restricted_items", "claim_reviews"):
            claims = repo.rows("SELECT original.object_id,json_extract(item.value,'$.claim_id') AS claim_id,"
                "COALESCE(json_extract(item.value,'$.version'),json_extract(item.value,'$.claim_version')) AS version,"
                "json_extract(item.value,'$.required_claim_refs') AS required_claim_refs "
                "FROM report_content_object AS original,json_each(original.payload_json,?) AS item "
                "WHERE original.user_id='local' AND original.object_id IN (SELECT value FROM json_each(?))",
                ("$.evidence." + field, encoded))
            for claim in claims:
                previews[claim["object_id"]]["evidence"].setdefault(field, []).append({
                    "claim_id": claim["claim_id"], "version": claim["version"],
                    "required_claim_refs": json.loads(claim["required_claim_refs"] or "[]")})
    return [previews[question["$frozen_object"]] if isinstance(question, dict) and set(question) == {"$frozen_object"}
        else question for question in questions]


def read_question(repo, preview):
    """Only the explicitly requested question; trajectories have a separate index."""
    if "details_ref" not in preview:
        return preview
    question = read_object(repo, preview["details_ref"])
    if preview.get("ordinary_training"):
        question["ordinary_training"] = preview["ordinary_training"]
    return question


def _check_audit_projections(manifest, objects):
    """A portable audit contains both frozen projections of the same issue."""
    check_frozen_publication(manifest, objects.get(manifest.get("content_ref")))
    if manifest.get("reading_ref"):
        check_frozen_publication(manifest, objects.get(manifest["reading_ref"]))


def audit_bundle(repo, report_id):
    """Self-contained manifest and unique objects, resolved only from frozen bytes."""
    header, markdown = read_manifest(repo, report_id)
    manifest = {**header, "markdown": markdown}
    objects, runs, analyses = {}, {}, {}

    def fetch(reference):
        identity = reference["$frozen_object"]
        if identity not in objects:
            objects[identity] = read_object(repo, reference)
        return objects[identity]

    def collect(value):
        if isinstance(value, dict):
            if set(value) == {"$frozen_object"}:
                identity = value["$frozen_object"]
                if identity not in objects:
                    stored = fetch(value)
                    if report_multi_storage.is_manifest(stored):
                        report_multi_storage.collect_audit_parts(stored, fetch)
                    else:
                        collect(stored)
            else:
                for child in value.values():
                    collect(child)
        elif isinstance(value, list):
            for child in value:
                collect(child)

    if manifest.get("storage_format") in {FORMAT, LEGACY_FORMAT}:
        reference = {"$frozen_object": manifest["content_ref"]}
        collect(reference)
        if manifest.get("reading_ref"):
            collect({"$frozen_object": manifest["reading_ref"]})
        _check_audit_projections(manifest, objects)
        content = objects[manifest["content_ref"]]
        current = content["current_ref"]["id"]
        frozen = repo.one("SELECT result_json FROM analysis_run WHERE run_id=?", (current,))
        if frozen is None:
            raise ValueError("frozen_report_analysis_missing")
        if manifest.get("validation"):
            check_analysis(current, frozen[0].encode())
        analyses[current] = json.loads(frozen[0])
    else:
        content = manifest
    for identity in (*content.get("workflow_run_ids", []), *content.get("historical_run_ids", [])):
        frozen = repo.one("SELECT result_json,analysis_run_id FROM workflow_run WHERE run_id=? AND user_id='local'", (identity,))
        if frozen is None:
            raise ValueError("frozen_report_workflow_missing")
        runs[identity] = json.loads(frozen[0])
        collect(runs[identity])
        if frozen[1] not in analyses:
            analysis = repo.one("SELECT result_json FROM analysis_run WHERE run_id=?", (frozen[1],))
            if analysis is None:
                raise ValueError("frozen_report_workflow_analysis_missing")
            analyses[frozen[1]] = json.loads(analysis[0])
    format_name = ("healthzip-frozen-audit-3" if any(run.get("storage_format") == WORKFLOW_FORMAT for run in runs.values())
                   else "healthzip-frozen-audit-2")
    return {"format": format_name, "report_manifest": manifest,
            "content_objects": objects, "workflow_runs": runs, "analysis_objects": analyses,
            "scope": "frozen observations, methods and selected evidence; not a fresh recommendation"}


def _resolve_bundle_objects(bundle, value, *, share_references=True):
    resolved = {}

    def resolve(value):
        if isinstance(value, dict):
            if set(value) == {"$frozen_object"}:
                identity = value["$frozen_object"]
                if identity not in resolved:
                    stored = bundle["content_objects"][identity]
                    resolved[identity] = (report_multi_storage.restore_audit_members(stored, bundle["content_objects"])
                                          if report_multi_storage.is_manifest(stored) else resolve(stored))
                elif not share_references:
                    # Workflow consumers receive the same independent mutable
                    # values as load_run, even when a series occurs twice.
                    return deepcopy(resolved[identity])
                return resolved[identity]
            return {key: resolve(child) for key, child in value.items()}
        if isinstance(value, list):
            return [resolve(child) for child in value]
        return value
    return resolve(value)


def reconstruct_workflow(bundle, run_id):
    """Restore one workflow from either audit format, without current records."""
    if bundle.get("format") not in {"healthzip-frozen-audit-2", "healthzip-frozen-audit-3"}:
        raise ValueError("unsupported_frozen_audit_format")
    result = _resolve_bundle_objects(bundle, bundle["workflow_runs"][run_id], share_references=False)
    if "storage_format" in result:
        if result.pop("storage_format") != WORKFLOW_FORMAT:
            raise ValueError("unsupported_workflow_storage_format")
    return result


def report_metadata(manifest):
    """Expose identical report metadata in database and offline reconstruction.

    An empty observation lookup index accelerates searches in storage but does
    not add content to a report that had no observation. Nonempty frozen indexes
    keep their original references for subsequent, separate follow-up reads.
    """
    return {key: value for key, value in manifest.items()
            if key not in {"storage_format", "content_ref", "reading_ref", "content_decoder"}
            and not (key == "observation_index" and isinstance(value, dict) and not value.get("entries"))}


def reconstruct_report(bundle):
    """Rebuild the public report offline, without the original database or web."""
    manifest = bundle["report_manifest"]
    if manifest.get("version") == REPORT_VERSION:
        # A new issue cannot be downgraded to an inline legacy document.
        # The canonical receipt survives a sorted JSON export. Markdown is a
        # separate database column, added to the header only for transport.
        if manifest.get("storage_format") != FORMAT or not manifest.get("reading_ref"):
            raise ValueError("frozen_report_publication_mismatch")
        saved = {key: value for key, value in manifest.items() if key != "markdown"}
        check_receipt(saved, saved.get("report_id"), saved.get("created_at"))
    if manifest.get("storage_format") not in {FORMAT, LEGACY_FORMAT}:
        check_frozen_publication(manifest, manifest)
        return dict(manifest)
    _check_audit_projections(manifest, bundle["content_objects"])
    content = _resolve_bundle_objects(bundle, bundle["content_objects"][manifest["content_ref"]])
    reference = content.pop("current_ref")
    content["current"] = bundle["analysis_objects"][reference["id"]]
    return {**content, **report_metadata(manifest)}
