"""Read the full catalogue and original records of an authorized frozen report."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from zoneinfo import ZoneInfo

from healthzip.science.contracts import instant

KINDS = {"strength": "力量", "body": "身体", "activity": "有氧"}
PERFORMANCE = {"progressing_signal": "改善信号", "declining_signal": "下降信号",
               "no_clear_change": "未见明确变化", "possible_plateau_supported": "可能平台期（证据支持）",
               "insufficient_data": "覆盖不足", "possible_plateau_unconfirmed": "平台期未确认"}
EVIDENCE = {"descriptive": "保留原值", "insufficient": "比较依据不足", "available": "可比记录",
            "unavailable": "未保存证据", "partial": "部分覆盖", "applicable": "适用的可靠性依据",
            "unresolved": "可靠性待核对", "model_conditional": "有条件的模型结果",
            "insufficient_comparable_workouts": "可比运动记录不足"}
LEGACY_LIMITATION = "历史报告仅能读取当时保存的原组或样本。未保存的条件、目标与原值不从当前记录补入。"


def _date_range(date_from, date_to):
    first, last = [date.fromisoformat(str(value)).isoformat() if value else None for value in (date_from, date_to)]
    if first and last and first > last:
        raise ValueError("report_date_range_reversed")
    return first, last


def _page(total, page, page_size):
    if type(page) is not int or page < 1 or type(page_size) is not int or not 1 <= page_size <= 100:
        raise ValueError("invalid_report_page")
    count = max(1, (total + page_size - 1) // page_size)
    return {"total": total, "page": min(page, count), "page_count": count, "page_size": page_size}


def _page_items(rows, page, page_size):
    result = _page(len(rows), page, page_size)
    offset = (result["page"] - 1) * page_size
    return {**result, "items": rows[offset:offset + page_size]}


def _local_date(value, zone):
    if not value:
        return None
    try:
        return date.fromisoformat(value).isoformat() if len(value) == 10 else instant(value).astimezone(zone).date().isoformat()
    except (ValueError, TypeError):
        return None


def report_history_page(repo, *, query="", date_from=None, date_to=None, timezone_name="Asia/Shanghai",
                        period=None, page=1, page_size=30, user_id="local"):
    """Filter every authorized frozen Markdown body before stable SQL pagination."""
    first, last = _date_range(date_from, date_to)
    zone = ZoneInfo(timezone_name)
    scope = "CASE WHEN json_valid(payload_json) THEN json_extract(payload_json,'$.report_date') END"
    period_field = "CASE WHEN json_valid(payload_json) THEN json_extract(payload_json,'$.period') END"
    day = f"COALESCE({scope},report_local_day(created_at))"
    repo.conn.create_function("report_local_day", 1, lambda value: _local_date(value, zone), deterministic=True)
    repo.conn.create_function("report_text_fold", 1, lambda value: (value or "").casefold(), deterministic=True)
    filters, parameters = ["user_id=?"], [user_id]
    for condition, value in ((f"{day}>=?", first), (f"{day}<=?", last), (f"{period_field}=?", period),
                             ("instr(report_text_fold(markdown),?)>0", query.strip().casefold())):
        if value:
            filters.append(condition)
            parameters.append(value)
    # The searchable text is exactly the ordinary frozen report body. Source
    # excerpts reside in permission-gated objects and never enter this query.
    where = " AND ".join(filters)
    total = repo.one(f"SELECT count(*) FROM joint_period_report WHERE {where}", parameters)[0]
    result = _page(total, page, page_size)
    rows = repo.rows(f"SELECT report_id,created_at,{period_field} AS period,{day} AS report_date "
                     f"FROM joint_period_report WHERE {where} ORDER BY created_at DESC,report_id DESC LIMIT ? OFFSET ?",
                     (*parameters, page_size, (result["page"] - 1) * page_size))
    return {**result, "items": [dict(row) for row in rows]}


def _report_header(repo, report_id, user_id):
    from .report_objects import FORMAT, LEGACY_FORMAT, read_object

    row = repo.one("SELECT payload_json FROM joint_period_report WHERE report_id=? AND user_id=?", (report_id, user_id))
    if row is None:
        raise ValueError("joint_report_not_found")
    manifest = json.loads(row[0])
    if manifest.get("storage_format") not in {FORMAT, LEGACY_FORMAT}:
        return manifest
    if manifest.get("reading_ref"):
        return read_object(repo, {"$frozen_object": manifest["reading_ref"]}, user_id=user_id)
    content = read_object(repo, {"$frozen_object": manifest["content_ref"]}, user_id=user_id)
    value = content.get("multi_period") or {}
    return ({**content, "multi_period_details_ref": value} if "$frozen_object" in value else content)


def _record_refs(point):
    refs = point.get("record_refs") or point.get("source_record_ids") or [point.get("record_id") or point.get("id")]
    return [str(ref) for ref in refs if ref is not None]


def _strength_metadata(multi):
    profile = multi.get("training_longitudinal_profile") or {}
    exposure, domains, states, evidence = [defaultdict(set) for _ in range(4)]
    for observation in profile.get("muscle_exposure_parent_sets", []):
        targets = {target for target, role in observation.get("target_roles", {}).items() if role in {"direct", "indirect"}}
        for ref in observation.get("source_record_ids", []):
            exposure[str(ref).removeprefix("strength_set:")].update(targets)
    for action in profile.get("action_performance_profiles", []):
        for ref in action.get("source_record_ids", []):
            if action.get("state") and not action.get("outcome_series"):
                states[str(ref)].add(action["state"])
        for series in action.get("outcome_series", []):
            for point in series.get("points", []):
                if not point.get("record_id"):
                    continue
                ref = str(point["record_id"])
                if series.get("reliability_status"):
                    evidence[ref].add(series["reliability_status"])
                if series.get("state"):
                    states[ref].add(series["state"])
                if point.get("goal", {}).get("domain_id"):
                    domains[ref].add(point["goal"]["domain_id"])
    for ref, goal in profile.get("goal_bindings", {}).items():
        if goal.get("domain_id"):
            domains[str(ref)].add(goal["domain_id"])
    for target in profile.get("user_intent_target_profiles", []):
        if target.get("outcome_domain"):
            for action in target.get("included_exercises", []) + target.get("excluded_exercises", []):
                for ref in action.get("source_record_ids", []):
                    domains[str(ref)].add(target["outcome_domain"])
    return exposure, domains, states, evidence


def _activity_series(multi, zone):
    modalities = {"running": "跑步", "swimming": "游泳", "elliptical": "椭圆机"}
    endpoints = {"duration_seconds": "时长", "distance_m": "距离", "pace": "配速", "speed_m_s": "速度"}
    profile = multi.get("training_longitudinal_profile") or {}
    for activity in profile.get("non_strength_activity_profiles", []):
        raw = {str(row["record_id"]): row for row in activity.get("observations", [])}
        for series in activity.get("series", []):
            title = " · ".join((modalities.get(activity.get("modality"), "有氧"),
                                endpoints.get(series["endpoint"], series["endpoint"])))
            points = [{**point, "date": _local_date(point["started_at"], zone),
                       "observations": [{**raw[ref], "id": ref}] if (ref := str(point["record_id"])) in raw else []}
                      for point in series.get("observations", [])]
            yield {**series, "title": title, "source_identity": [series.get(field) for field in (
                "source_name", "device", "source_version")], "points": points,
                "limitations": activity.get("limitations", []), "evidence_status": activity.get("quality")}


def _original_rows(series, kind, raw_training, raw_body, body_revisions):
    rows = {}
    for point in series.get("points", []):
        refs = _record_refs(point)
        if kind == "strength":
            observations = [(ref, raw_training.get(ref.removeprefix("strength_set:")), point.get("session_id")) for ref in refs]
        else:
            detail = point.get("observations") or point.get("episodes") or []
            observations = [(str(identity), row, None) for row in detail if (identity := row.get("source_record_id")
                            or row.get("id") or row.get("episode_id")) is not None]
            named = {ref for ref, _, _ in observations}
            observations.extend((ref, raw_body.get(ref), None) for ref in refs if ref not in named
                                and (not observations or ref in raw_body))
        for ref, row, session_id in observations:
            if kind == "body" and row and ref in body_revisions:
                row = {**row, "source_revision_id": body_revisions[ref]}
            rows.setdefault((ref, point.get("date"), session_id), {
                "record_ref": ref, "date": point.get("date"), "session_id": session_id,
                "point": {name: point[name] for name in ("date", "value", "recorded_load", "recorded_unit",
                          "reps", "rir", "rir_interval", "occurred_at") if name in point},
                "source_record_refs": [str(item) for item in (row or {}).get("source_record_ids") or [ref]], "row": row,
            })
    return sorted(rows.values(), key=lambda r: (r["date"] or "", str(r["session_id"]), r["record_ref"]))


def build_trajectory_directory(multi, save=None):
    """Build metadata once per freeze, with full detail behind each series reference."""
    from .report_objects import _series_directory_label, _series_preview

    exposure, domains, states, evidence = _strength_metadata(multi)
    raw_training = {str(row["set_uuid"]): row for row in multi.get("raw_training_records", []) if row.get("set_uuid")}
    raw_body = {str(row["id"]): row for row in multi.get("raw_body_records", []) if row.get("id") is not None}
    body_revisions = multi.get("body_source_revisions") or {}
    zone = ZoneInfo((multi.get("window") or {}).get("timezone") or "Asia/Shanghai")
    entries = []
    for kind, series_list in (("strength", multi.get("strength", [])), ("body", multi.get("body", [])),
                              ("activity", _activity_series(multi, zone))):
        for series in series_list:
            preview = _series_preview(multi, kind, series) if kind != "activity" else series
            if kind == "strength":
                preview = {**preview, "exercise_id": series.get("exercise_id"), "protocol": series.get("protocol")}
            indexed, muscle_ids, outcome_ids, status_ids, evidence_ids = set(), set(), set(), set(), set()
            for point in series.get("points", []):
                for ref in (_record_refs(point) or [""]):
                    training_ref = ref.removeprefix("strength_set:")
                    targets, goals, performance, quality = (exposure[training_ref], domains[training_ref],
                                                            states[training_ref], evidence[training_ref])
                    if kind == "strength" and not goals:
                        goals = {"unspecified"}
                    if kind == "strength" and not performance:
                        performance = {"insufficient_data"}
                    if kind == "strength":
                        quality = quality | ({"available"} if point.get("comparison_eligible") else {"insufficient"})
                    else:
                        quality = {series.get("evidence_status") or "descriptive"}
                    muscle_ids.update(targets)
                    outcome_ids.update(goals)
                    status_ids.update(performance)
                    evidence_ids.update(quality)
                    indexed.add((point.get("date") or "", tuple(sorted(targets)), tuple(sorted(goals)),
                                 tuple(sorted(performance)), tuple(sorted(quality))))
            dates = [entry[0] for entry in indexed if entry[0]]
            entry = {"kind": kind, "series_id": series["series_id"], "exercise_id": series.get("exercise_id"),
                     "exercise": series.get("exercise"), "label": _series_directory_label(preview),
                     "muscle_target_ids": sorted(muscle_ids), "outcome_domain_ids": sorted(outcome_ids),
                     "performance_statuses": sorted(status_ids), "evidence_statuses": sorted(evidence_ids),
                     "date_start": min(dates, default=None), "date_end": max(dates, default=None), "index": sorted(indexed)}
            detail = {"series": series, "rows": _original_rows(series, kind, raw_training, raw_body, body_revisions)}
            if save:
                entry["reference"] = save("report-series-reading", preview)
                entry["detail_reference"] = save("report-series-details", detail)
            else:
                entry.update(inline_series=preview, inline_detail=detail)
            entries.append(entry)
    return {"version": 2, "entries": entries, "scope": "complete_frozen_report" if save else "saved_historical_content",
            "limitation": None if save else LEGACY_LIMITATION}


def _multi(repo, header, user_id):
    from .report_objects import read_object

    ref = header.get("multi_period_details_ref")
    return read_object(repo, ref, user_id=user_id) if ref else header.get("multi_period") or {}


def _directory(repo, report_id, user_id):
    from .report_objects import read_object

    header = _report_header(repo, report_id, user_id)
    ref = header.get("multi_period_directory_ref")
    if ref:
        directory = read_object(repo, ref, user_id=user_id)
        if directory.get("version") == 2:
            return directory
    return build_trajectory_directory(_multi(repo, header, user_id))


def _facets(entries):
    from healthzip.training.ontology import muscle_target_registry, outcome_domain_registry

    muscles = {e["target_id"]: e["label_zh"] for e in muscle_target_registry()["entities"]}
    goals = {e["domain_id"]: e["label_zh"] for e in outcome_domain_registry()["domains"]}
    result = {"exercises": {e["exercise_id"]: e.get("exercise") or e["label"] for e in entries if e.get("exercise_id")}}
    for facet, field, labels in (("kinds", "kind", KINDS), ("muscle_targets", "muscle_target_ids", muscles),
                                ("outcome_domains", "outcome_domain_ids", goals),
                                ("performance_statuses", "performance_statuses", PERFORMANCE),
                                ("evidence_statuses", "evidence_statuses", EVIDENCE)):
        keys = {e[field] for e in entries} if field == "kind" else {value for e in entries for value in e[field]}
        result[facet] = {key: labels.get(key, key) for key in sorted(keys)}
    return result


def trajectory_page(repo, report_id, *, kind=None, query="", date_from=None, date_to=None, muscle_target=None,
                    exercise_id=None, outcome_domain=None, performance_status=None, evidence_status=None,
                    page=1, page_size=20, user_id="local"):
    """Apply all active filters to the full frozen collection before paging."""
    first, last = _date_range(date_from, date_to)
    needle = query.strip().casefold()
    directory = _directory(repo, report_id, user_id)
    source = directory["entries"]
    entries = []
    for entry in source:
        if ((kind and kind != entry["kind"]) or (exercise_id and exercise_id != entry["exercise_id"])
                or (needle and needle not in entry["label"].casefold())):
            continue
        if any((first, last, muscle_target, outcome_domain, performance_status, evidence_status)) and not any(
            (not first or day >= first) and (not last or (day and day <= last))
            and (not muscle_target or muscle_target in targets) and (not outcome_domain or outcome_domain in goals)
            and (not performance_status or performance_status in states) and (not evidence_status or evidence_status in evidence)
            for day, targets, goals, states, evidence in entry["index"]
        ):
            continue
        entries.append({key: value for key, value in entry.items() if key not in {
            "index", "reference", "detail_reference", "inline_series", "inline_detail"}})
    entries.sort(key=lambda item: (item["label"].casefold(), item["series_id"]))
    return {**_page_items(entries, page, page_size), "facets": _facets(source), "limitation": directory["limitation"]}


def trajectory_detail(repo, report_id, series_id, *, date=None, session_id=None, record_ref=None,
                      page=1, page_size=50, user_id="local"):
    """Resolve an original record only through its membership in the selected report."""
    from .report_objects import read_object

    date, _ = _date_range(date, None)
    directory = _directory(repo, report_id, user_id)
    entry = next((item for item in directory["entries"] if item["series_id"] == series_id), None)
    if entry is None:
        raise ValueError("report_trajectory_not_found")
    ref = entry.get("detail_reference")
    detail = read_object(repo, ref, user_id=user_id) if ref else entry["inline_detail"]
    rows = [row for row in detail["rows"] if (not date or row["date"] == date)
            and (session_id is None or str(row["session_id"]) == str(session_id))
            and (record_ref is None or str(record_ref) == row["record_ref"] or str(record_ref) in row["source_record_refs"])]
    if record_ref is not None and not rows:
        raise ValueError("report_original_record_not_found")
    limitation = directory["limitation"] or (LEGACY_LIMITATION if any(row["row"] is None for row in rows) else None)
    series = detail["series"]
    return {**_page_items(rows, page, page_size), "series": {k: v for k, v in series.items() if k != "points"},
            "points": series.get("points", []), "label": entry["label"], "kind": entry["kind"], "limitation": limitation}


def build_report_finding_links(multi):
    from .report_objects import _series_directory_label

    strength = {str(series["series_id"]): series for series in multi.get("strength", [])}
    body = {str(series["series_id"]): series for series in multi.get("body", [])}
    groups = multi.get("reading_strength_groups") or [
        {"statement": series.get("summary"), "series_ids": [identity]} for identity, series in strength.items()]
    groups = [*groups, *({"statement": series.get("summary"), "series_ids": [identity]} for identity, series in body.items())]
    links = []
    for group in groups:
        statement = group.get("statement")
        identities = [identity for identity in group.get("series_ids", []) if identity in strength or identity in body]
        if not statement or not identities:
            continue
        index = {**strength, **body}
        # The strength statement's representative position is first, the same
        # position used by strength_findings. It supplies exact drilldown.
        first = index[identities[0]].get("points", [])
        points = [point for point in first if point.get("comparison_eligible", True) and point.get("value") is not None]
        chosen = max(points or first, key=lambda p: (p.get("occurred_at") or p.get("observed_at") or p.get("date") or "", str(p.get("session_id"))), default={})
        refs = _record_refs(chosen)
        labels = {identity: _series_directory_label(index[identity]) for identity in identities}
        links.append({"statement": statement, "series_ids": identities, "series_labels": labels, "date": chosen.get("date"),
                      "session_id": chosen.get("session_id"), "record_ref": refs[0] if refs else None})
    return links


def report_finding_links(repo, report, *, user_id="local"):
    """Use stored links and restore legacy originals only on explicit drilldown."""
    header = _report_header(repo, report["report_id"], user_id)
    if "finding_links" in header:
        return header["finding_links"]
    return build_report_finding_links(_multi(repo, header, user_id))
