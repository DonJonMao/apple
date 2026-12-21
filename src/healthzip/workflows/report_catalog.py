"""Read the full catalogue and original records of an authorized frozen report."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from zoneinfo import ZoneInfo

from healthzip.analysis_settings import DEFAULT_BASELINE_DAYS, baseline_length, explicit_selections
from healthzip.science.contracts import Window, canonical_hash, instant

from .report_integrity import (
    check_analysis,
    check_object,
    checked_header,
    checked_manifest,
    object_kind,
    publication_joins,
    verified_history,
)
from .report_versions import DIRECTORY_VERSION, MULTI_VERSION, observation_generation

KINDS = {"strength": "力量", "body": "身体", "activity": "运动"}
PERFORMANCE = {"progressing_signal": "可比表现观察改善", "declining_signal": "可比表现观察下降",
               "no_clear_change": "可比表现未见明确变化", "possible_plateau_supported": "可能平台期（有条件的模型结果）",
               "insufficient_data": "覆盖不足", "possible_plateau_unconfirmed": "平台期未确认"}
TARGET_PERFORMANCE = {
    "single_exercise_only": "仅有一个动作的历史", "single_comparable_exercise": "多个动作中仅一个有足够同任务历史",
    "concordant_improvement": "多动作观察改善方向一致",
    "concordant_observed_decline": "多动作观察值均下降，持续性依据不足",
    "declining_signal": "多动作有持续下降信号（有条件的模型结果）",
    "insufficient_coverage": "比较覆盖不足", "heterogeneous": "各动作表现分化",
    "concordant_no_clear_change": "未见明确的共同变化", "target_assignment_ambiguous": "目标归属待核对",
}
EVIDENCE = {"descriptive": "保留原值", "insufficient": "比较依据不足", "available": "可比记录",
            "unavailable": "未保存证据", "partial": "部分覆盖", "applicable": "适用的可靠性依据",
            "unresolved": "缺少同协议误差依据", "model_conditional": "有条件的模型结果",
            "insufficient_comparable_workouts": "可比运动记录不足"}
LEGACY_LIMITATION = "历史报告仅能读取当时保存的原组或样本。未保存的条件、目标与原值不从当前记录补入。"
DAY_LEGACY_LIMITATION = "该版训练日未保存完整的原始明细。"
DAY_DIRECTORY_VERSION = 4


def performance_series_reading(series):
    direction = series.get("description", {}).get("direction")
    if direction is None:
        return None
    observed = {"increase": "观察值上升", "decrease": "观察值下降", "mixed": "观察值有升有降",
                "unchanged": "多次可比训练未见明确进步", "insufficient_data": "可比日期不足"}
    difference = series.get("measurement_error_comparison") or {}
    error = {"exceeds": "首末变化超过重复性界限", "within": "首末变化在重复性界限内"}
    model = (series.get("model_conditional_trend") or {}).get("classification")
    practical = {"material_progress": "达到预设实际意义范围的改善标准", "decline": "达到预设实际意义范围的下降标准",
                 "no_material_change_candidate": "模型区间落在预设等效范围内", "uncertain": "实际意义尚不确定"}
    missing_error = ("缺少可用的两次测量重复性界限" if series.get("reliability_status") == "applicable"
                     else EVIDENCE["unresolved"])
    return (observed[direction], error.get(difference.get("status"), missing_error),
            practical.get(model, "实际意义依据不足"))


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


def month_parameters(analysis):
    """Freeze only effective options. Never let an unknown selection claim the default address."""
    raw = analysis.get("selection_context")
    if raw is not None and not isinstance(raw, dict):
        raise ValueError("invalid_month_selection")
    context = dict(raw or {})
    if baseline_length(context) == DEFAULT_BASELINE_DAYS:
        context.pop("baseline_days", None)
    if context.keys() - {
        "baseline_days", "baseline_window", "baseline_canonical_type", "baseline_completed_days",
        "report_plan_session_id", "comparison_window", "source_filter", "workflow_context_id",
        "sleep_selection", "reference_selection",
    }:
        raise ValueError("unsupported_month_selection")
    if "source_filter" in analysis:
        sources = list(analysis.get("source_filter") or ())
        if context.get("source_filter") and set(context["source_filter"]) != set(sources):
            raise ValueError("contradictory_source_filters")
        context["source_filter"] = sources
    return context


def month_kind(analysis, display_count, mode):
    context = month_parameters(analysis)
    custom = (mode != "strict" or analysis.get("retrospective") or display_count not in (None, 6)
              or any(context.values()) or explicit_selections(context))
    return "custom" if custom else "official"


def frozen_month_kind(repo, header, month, user_id="local", *, analysis_bytes=None):
    """A calendar label alone never gives a legacy preview archive rights."""
    from .calendar_facts import month_window
    from .report_objects import read_multi_period

    window = header["report_window"]
    expected = month_window(month, header["cutoff_time"], window["timezone"])
    if (header["period"] != "month" or header["report_month"] != month or not header["fact_evidence"]
            or not header["publication_snapshot"] or any(
                window[key] != expected[key] for key in ("start", "end", "complete", "observed_end"))):
        return "unverified"
    multi = header.get("multi_period") or {}
    if not multi.get("periods") and header.get("multi_period_details_ref"):
        multi = read_multi_period(repo, header, user_id=user_id, fields=("periods", "window", "report_plan"))
    periods, settings = multi["periods"], multi["window"]
    count, mode = settings["display_count"], header["history_basis"]["mode"]
    if (type(count) is not int or count < 2 or count != len(periods) or mode not in ("strict", "retrospective")
            or settings["period"] != "month" or settings["timezone"] != window["timezone"]
            or any(periods[-1][key] != window[key] for key in ("start", "end", "complete", "observed_end"))):
        return "unverified"
    explicit = header.get("archive_kind")
    selection = {"source_filter": settings["source_filter"], "report_plan_session_id": multi.get("report_plan")}
    if "month_selection" in header:
        selection.update(header["month_selection"])
    elif explicit != "custom":
        # Even a signed revision-17 owner can have a non-default reference.
        # Recover the actual bounds from its authenticated analysis, not live settings.
        from healthzip.science.state import comparison_windows

        run_id = header["analysis_run_id"]
        if analysis_bytes is None:
            row = repo.one("SELECT CAST(result_json AS BLOB) FROM analysis_run WHERE run_id=?", (run_id,))
            if not row:
                return "unverified"
            analysis_bytes = row[0]
        check_analysis(run_id, analysis_bytes)
        current = json.loads(analysis_bytes)
        selection.update(current["selection_context"])
        bounds = current["metrics"]["STATE-RHR"]["comparison"]["windows"]
        prior = {"start": periods[-2]["start"], "end": periods[-2]["fair_end"]}
        expected = comparison_windows(Window(window["start"], window["end"], header["cutoff_time"],
                                             window["timezone"]), previous=prior)
        if any(instant(bounds[name][key]) != instant(expected[name][key])
               for name in ("previous", "reference") for key in ("start", "end")):
            selection["comparison_window"] = bounds["previous"]
    kind = month_kind({"selection_context": selection}, count, mode)
    if kind == "official" and not window["complete"]:
        kind = "partial"
    if explicit == "custom":  # Explicit non-default options can only narrow eligibility.
        return "custom"
    return kind if explicit in (None, kind) else "unverified"


def month_membership(repo, user_id, month=None):
    """Classify addressed calendar issues once for catalogue and history readers."""
    from .period_report import _decode_content

    joins, state = publication_joins(repo)
    # Stream one authenticated preview at a time. Join the addressed analysis
    # only for older issues without the signed selection. Do not materialize
    # the full trajectory, user-supplied document or all monthly bodies.
    rows = repo.conn.execute(f"""WITH issues AS (
        SELECT r.report_id,r.user_id,r.payload_json,r.markdown,r.created_at,{state} AS state,
            coalesce(a.report_month, CASE WHEN json_valid(payload_json) THEN
                CASE WHEN json_extract(payload_json,'$.period')='month'
                THEN coalesce(json_extract(payload_json,'$.report_month'),'') END END) AS address,
            CASE WHEN json_valid(payload_json) THEN coalesce(json_extract(payload_json,'$.reading_ref'),
                json_extract(payload_json,'$.content_ref')) END AS ref, a.report_id AS original
        FROM joint_period_report r {joins} LEFT JOIN month_archive a USING(user_id,report_id)
        WHERE r.user_id=? AND address IS NOT NULL AND (? IS NULL OR address=?))
        SELECT i.*,o.kind,o.payload_json AS header,CAST(ar.result_json AS BLOB) AS analysis
        FROM issues i LEFT JOIN report_content_object o ON o.user_id=i.user_id AND o.object_id=i.ref
        LEFT JOIN analysis_run ar ON ar.run_id=CASE WHEN json_valid(i.payload_json)
            THEN CASE WHEN json_type(i.payload_json,'$.month_selection') IS NULL
            THEN coalesce(json_extract(i.payload_json,'$.validation.analysis_id'),
                CASE WHEN json_valid(o.payload_json) THEN json_extract(o.payload_json,'$.analysis_run_id') END,
                json_extract(i.payload_json,'$.analysis_run_id')) END END""",
        (user_id, month, month))
    kinds, candidates, owners = {}, defaultdict(list), {}
    for row in rows:
        identity, address, original = row["report_id"], row["address"], row["original"]
        if original:
            owners[address] = identity
        explicit = None
        try:
            manifest, _ = checked_manifest(identity, row["payload_json"], row["markdown"], row["created_at"], row["state"])
            explicit = manifest.get("archive_kind")
            header = manifest
            if ref := row["ref"]:
                if row["header"] is None or object_kind(ref) not in (None, row["kind"]):
                    raise ValueError("frozen_report_content_missing")
                check_object(ref, row["kind"], row["header"].encode())
                header = _decode_content(row["header"], manifest.get("content_decoder") == "orjson-compatible-1")
            kind = frozen_month_kind(repo, checked_header(manifest, header), address, user_id,
                                     analysis_bytes=row["analysis"] or b"")
        except (ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError):
            kind = "unverified"
        if original and kind != "official":
            kind = "unverified"
        if kind == "official" and explicit and original != identity:
            kind = "missing"
        if kind not in ("custom", "partial"):
            candidates[address].append(identity)
        kinds[identity] = kind
    for address, group in candidates.items():
        # A damaged sibling still leaves a history gap. It cannot displace a
        # verified directory owner. Multiple old claims remain ambiguous.
        if address in owners:
            kinds.update({rid: "unverified" for rid in group if rid != owners[address]})
        elif len(group) > 1:
            kinds.update(dict.fromkeys(group, "ambiguous"))
    return kinds


def archived_month_id(repo, month, *, user_id="local"):
    # An immutable address only locates the original. The reader verifies
    # its kind on the very same signed projection it returns to the caller.
    owner = repo.one("SELECT report_id FROM month_archive WHERE user_id=? AND report_month=?", (user_id, month))
    if owner:
        return owner[0]
    kinds = month_membership(repo, user_id, month)
    for identity, kind in kinds.items():
        if kind == "official":
            return identity
    for kind in kinds.values():
        if kind == "missing":
            raise ValueError("frozen_report_archive_missing")
        if kind not in ("partial", "custom"):
            raise ValueError(f"frozen_report_legacy_month_{kind}")
    return None


def month_request(repo, key, *, user_id="local"):
    row = repo.one("SELECT report_id,receipt_json FROM month_request WHERE user_id=? AND request_key=?",
                   (user_id, key))
    if not row:
        return None
    return _checked_month_request(row, key, user_id)


def _checked_month_request(row, key, user_id):
    entry = json.loads(row[1])
    if (not isinstance(entry, dict) or entry.pop("digest", None) != canonical_hash(entry)
            or entry.get("report_id") != row[0] or entry.get("user_id") != user_id
            or entry.get("request_key") != key):
        raise ValueError("frozen_report_month_receipt_mismatch")
    return entry


def month_explanations(repo, report, *, user_id="local"):
    """A separate optional reading. Never put a new explanation into the original."""
    for data in _attachments(repo, user_id, report["report_id"]):
        if data["receipt_digest"] != report["receipt_digest"]:
            raise ValueError("frozen_report_explanation_mismatch")
        yield data


def _attachments(repo, user_id, identity=None):
    rows = repo.conn.execute("""SELECT m.report_id,m.receipt_json,m.request_key,o.payload_json,o.object_id,
            json_extract(r.payload_json,'$.receipt_digest')
        FROM month_request m JOIN joint_period_report r USING(report_id,user_id)
        LEFT JOIN report_content_object o ON o.user_id=m.user_id AND o.kind='month-explanation'
            AND o.object_id=json_extract(m.receipt_json,'$.explanation.$frozen_object')
        WHERE m.user_id=? AND (? IS NULL OR m.report_id=?)
            AND json_extract(m.receipt_json,'$.explanation') IS NOT NULL ORDER BY m.rowid DESC""",
        (user_id, identity, identity))
    for row in rows:
        entry = _checked_month_request(row, row[2], user_id)
        if not row[3] or entry["receipt_digest"] != row[5]:
            raise ValueError("frozen_report_explanation_mismatch")
        check_object(row[4], "month-explanation", row[3].encode())
        data = json.loads(row[3])
        if (data["report_id"] != row[0] or data["receipt_digest"] != row[5]
                or data["request_key"] != row[2]):
            raise ValueError("frozen_report_explanation_mismatch")
        yield data


def independent_explanations(repo, cases, user_id):
    """Only presence is disclosed. Never admit an attachment as a signed comparison."""
    cutoffs = {case["target_id"]: instant(case["scope"]["cutoff_time"]) for case in cases}
    targets = set()
    for attachment in _attachments(repo, user_id):
        for item in attachment["muscle_judgments"]:
            target = item.get("target_id")
            if (target in cutoffs and item.get("status") == "completed"
                    and instant(attachment["created_at"]) <= cutoffs[target]):
                targets.add(target)
    return targets


def report_history_page(repo, *, query="", date_from=None, date_to=None, timezone_name="Asia/Shanghai",
                        period=None, page=1, page_size=30, user_id="local"):
    """Filter every authorized frozen Markdown body before stable SQL pagination."""
    first, last = _date_range(date_from, date_to)
    zone = ZoneInfo(timezone_name)
    scope = "CASE WHEN json_valid(payload_json) THEN json_extract(payload_json,'$.report_date') END"
    month_scope = "CASE WHEN json_valid(payload_json) THEN json_extract(payload_json,'$.report_month') END"
    period_field = "CASE WHEN json_valid(payload_json) THEN json_extract(payload_json,'$.period') END"
    week = "CASE WHEN json_valid(payload_json) THEN json_extract(payload_json,'$.week_start') END"
    day = f"COALESCE({scope},{week},{month_scope} || '-01',report_local_day(created_at))"
    repo.conn.create_function("report_local_day", 1, lambda value: _local_date(value, zone), deterministic=True)
    repo.conn.create_function("report_text_fold", 1, lambda value: (value or "").casefold(), deterministic=True)
    filters, parameters = ["user_id=?"], [user_id]
    if getattr(repo.conn, "publication_ready", False):
        filters.append("""EXISTS(SELECT 1 FROM report_publication m LEFT JOIN fact_publication p USING(sequence)
            WHERE m.report_id=joint_period_report.report_id AND (m.sequence IS NULL OR p.published_us IS NOT NULL))""")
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
    rows = repo.rows(f"SELECT report_id,created_at,{period_field} AS period,{day} AS report_date,{month_scope} AS report_month "
                     ",CASE WHEN json_valid(payload_json) THEN json_extract(payload_json,'$.history') END AS history "
                     ",CASE WHEN json_valid(payload_json) THEN json_extract(payload_json,'$.archive_kind') END AS archive_kind "
                     f"FROM joint_period_report WHERE {where} ORDER BY created_at DESC,report_id DESC LIMIT ? OFFSET ?",
                     (*parameters, page_size, (result["page"] - 1) * page_size))
    items = []
    for row in rows:
        item = dict(row)
        if not item.get("archive_kind"):
            item.pop("archive_kind", None)
        history = item.pop("history")
        if history:
            item["history"] = json.loads(history)
        items.append(item)
    return {**result, "items": items}


def read_report_session_review(repo, report_id, day, session_id, *, user_id="local"):
    """Read the review bound to this frozen session, with current reading rights."""
    from healthzip.training.semantics import TrainingError
    from healthzip.training.session_review import load_review, review_reading_status

    from .report_objects import read_object

    header = verified_history(repo, report_id, user_id)
    days = (header.get("calendar_facts") or {}).get("days") or {}
    detail = days.get(day)
    if not detail:
        raise ValueError("report_day_not_found")
    if "$frozen_object" in detail:
        detail = read_object(repo, detail, user_id=user_id)
    session = next((row for row in detail.get("sessions", ())
                    if str(row["session_id"]) == str(session_id)), None)
    if session is None:
        raise ValueError("report_session_not_found")
    binding = session.get("binding") or {}
    if binding.get("status") != "locked" or not binding.get("review_id"):
        return {"status": "unbound", "review_id": None, "actions": []}

    identity = binding["review_id"]
    try:
        review = load_review(repo, session["session_id"], identity, user_id=user_id)
    except TrainingError:
        return {"status": "unavailable", "review_id": identity, "actions": []}
    if review_reading_status(review) != "permitted":
        return {"status": "restricted", "review_id": identity, "actions": []}
    actions = [_issued_action_options(action) for action in review.get("actions", ())]
    actions = [action for action in actions if action["options"]]
    return {"status": "permitted" if actions else "no_numerical_options",
            "review_id": identity, "generated_at": review.get("generated_at"), "actions": actions}


def _issued_action_options(action):
    plan = action.get("original_plan") or []
    slots = {row["set_uuid"]: row.get("set_number") for row in plan if row.get("set_uuid")}
    options = []
    for group_position, group in enumerate(action.get("groups", ()), 1):
        set_uuid = group.get("set_uuid")
        for option_position, option in enumerate(group.get("options", ()), 1):
            if option.get("load") is None or option.get("reps") is None:
                continue
            basis = option.get("basis") or {}
            reasons = [basis.get(key) for key in ("weight_origin", "repetitions_origin", "rir_origin")]
            reasons.extend(rule.get("application_logic") for rule in basis.get("rules", ()))
            reasons.extend(option.get("limitations") or ())
            options.append({"set_uuid": set_uuid, "set_number": slots.get(set_uuid) or group_position,
                "option_number": option_position, "strategy": option.get("strategy"), "load": option["load"],
                "load_unit": option.get("load_unit"), "reps": option["reps"], "rir": option.get("rir"),
                "reasons": list(dict.fromkeys(reason for reason in reasons if reason))})
    return {"instance_id": action["instance_id"], "name": action.get("exercise_name"), "options": options}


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
    from healthzip.analytics.workouts import activity_name

    endpoints = {"duration_seconds": "时长", "distance_m": "距离", "pace": "配速", "speed_m_s": "速度"}
    profile = multi.get("training_longitudinal_profile") or {}
    for activity in profile.get("non_strength_activity_profiles", []):
        raw = {str(row["record_id"]): row for row in activity.get("observations", [])}
        for series in activity.get("series", []):
            title = " · ".join((activity_name(activity.get("modality")),
                                endpoints.get(series["endpoint"], series["endpoint"])))
            points = [{**point, "date": _local_date(point["started_at"], zone),
                       "observations": [{**raw[ref], "id": ref}] if (ref := str(point["record_id"])) in raw else []}
                      for point in series.get("observations", [])]
            yield {**series, "title": title, "source_identity": [series.get(field) for field in (
                "source_name", "device", "source_version")], "points": points,
                "limitations": activity.get("limitations", []), "evidence_status": activity.get("quality")}


def _original_rows(series, kind, raw_training, raw_body, body_revisions):
    rows = {}
    point_fields = ("date", "value", "recorded_load", "recorded_unit", "reps", "rir", "rir_interval", "occurred_at")
    if kind == "strength" and series.get("daily_original_records"):
        point_fields += ("goal",)
    for point in series.get("points", []):
        refs = _record_refs(point)
        if kind == "strength":
            observations = [(ref, raw_training.get(ref.removeprefix("strength_set:")), point.get("session_id")) for ref in refs]
        elif kind == "activity":
            raw = {str(row.get("record_id") or row.get("id")): row for row in point.get("observations", [])}
            observations = [(ref, raw.get(ref), None) for ref in refs]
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
            source_refs = [str(item) for item in (row or {}).get("source_record_ids") or [ref]]
            if kind == "activity" and (provider_id := (row or {}).get("source_record_id")) is not None:
                source_refs = list(dict.fromkeys([*source_refs, str(provider_id)]))
            rows.setdefault((ref, point.get("date"), session_id), {
                "record_ref": ref, "date": point.get("date"), "session_id": session_id,
                "point": {name: point[name] for name in point_fields if name in point},
                "source_record_refs": source_refs, "row": row,
            })
    if series.get("daily_original_records") and kind == "strength":
        return sorted(rows.values(), key=lambda r: ((r["row"] or {}).get("set_number") or 0, r["record_ref"]))
    return sorted(rows.values(), key=lambda r: (r["date"] or "", str(r["session_id"]), r["record_ref"]))


def _judgment_originals(by_series, raw_training, save):
    """Freeze citations that extend beyond the ordinary report trajectory."""
    result = {}
    for series_id, points in by_series.items():
        for identity, point in points.items():
            raw = raw_training.get(identity)
            if not raw or raw.get("revision") != point["revision"] or str(raw["session_id"]) != str(point["session_id"]):
                continue
            series = {"series_id": series_id, "title": point["exercise"], "measurement_mode": point["mode"],
                      "unit": point["unit"], "points": [{**point, "record_id": identity}]}
            rows = _original_rows(series, "strength", raw_training, {}, {})
            receipt = {"series": series, "rows": rows}
            result.setdefault(series_id, {})[identity] = save("report-judgment-original", receipt)
    return result


def build_trajectory_directory(multi, save=None, *, daily_activities=(), judgment_records=()):
    """Build metadata once per freeze, with full detail behind each series reference."""
    from .report_objects import _series_directory_label, _series_preview

    exposure, domains, states, evidence = _strength_metadata(multi)
    raw_training = {str(row["set_uuid"]): row for row in multi.get("raw_training_records", []) if row.get("set_uuid")}
    raw_body = {str(row["id"]): row for row in multi.get("raw_body_records", []) if row.get("id") is not None}
    body_revisions = multi.get("body_source_revisions") or {}
    zone = ZoneInfo((multi.get("window") or {}).get("timezone") or "Asia/Shanghai")
    cited = defaultdict(dict)
    if save:
        for point in (*judgment_records, *(multi.get("observation_summary") or {}).get("records", ())):
            if point.get("record_kind") != "body" and point.get("series_id") and point.get("id") and point.get("revision"):
                cited[point["series_id"]][str(point["id"])] = point
    entries = []
    for kind, series_list in (("strength", multi.get("strength", [])), ("body", multi.get("body", [])),
                              ("activity", daily_activities or _activity_series(multi, zone))):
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
                    if kind == "strength" and series.get("daily_original_records"):
                        quality = {"descriptive"}
                    elif kind == "strength":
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
            if kind == "strength" and (remaining := cited.get(series["series_id"])):
                for original in detail["rows"]:
                    identity = original["record_ref"]
                    if (point := remaining.get(identity)) and original["date"] == point["date"] and (
                            str(original["session_id"]) == str(point["session_id"])) and (
                            (original.get("row") or {}).get("revision") == point["revision"]):
                        del remaining[identity]
            if save:
                entry["reference"] = save("report-series-reading", preview)
                entry["detail_reference"] = save("report-series-details", detail)
            else:
                entry.update(inline_series=preview, inline_detail=detail)
            entries.append(entry)
    version = DIRECTORY_VERSION if multi.get("version") == MULTI_VERSION else 2
    directory = {"version": version, "entries": entries, "scope": "complete_frozen_report" if save else "saved_historical_content",
                 "limitation": None if save else LEGACY_LIMITATION}
    if save and (originals := _judgment_originals(cited, raw_training, save)):
        directory["judgment_originals"] = originals
    return directory


def _day_body_series(day_date, records):
    from healthzip.analytics.display_format import (
        body_record_unit,
        body_record_value,
        is_body_category,
    )
    from healthzip.science.body_catalog import METRIC_CATALOG

    series = {}
    for row in records:
        if (ref := row.get("id")) is None:
            continue
        metric = row.get("canonical_type") or row.get("metric_type")
        source = [row.get("source_name") or row.get("source"), row.get("device") or row.get("device_id"),
                  row.get("source_version")]
        unit = body_record_unit(row)
        title = (METRIC_CATALOG.get(metric) or {}).get("title") or "来源观测"
        identity = canonical_hash(["report-day-body-1", day_date, metric, source, unit])
        track = series.setdefault(identity, {"series_id": identity, "title": title,
            "metric": metric, "unit": unit, "source_identity": source if any(source) else None,
            "daily_original_records": True, "points": []})
        value = body_record_value(row, "value", "normalized_value")
        point = {"date": day_date, "record_id": ref, "occurred_at": row.get("event_end")}
        if type(value) in (int, float) and not is_body_category(row):
            point["value"] = value
        track["points"].append(point)
    return list(series.values())


def build_day_trajectory_directory(day, save=None):
    """Index records from the frozen day without recomputing training comparisons."""
    from healthzip.analytics.workouts import activity_name
    from healthzip.science.semantics import analysis_task

    if day is None:
        return {"version": DAY_DIRECTORY_VERSION, "entries": [], "scope": "saved_historical_content",
                "limitation": DAY_LEGACY_LIMITATION}
    day_date = day["date"]
    records, strength, activities, goal_bindings = [], {}, {}, {}
    for ordinal, session in enumerate(day.get("sessions", ()), 1):
        session_label = f"第 {ordinal} 场 {session.get('name') or '力量训练'}"
        groups = [*session.get("actions", ()), {"groups": session.get("unassigned_groups", ())}]
        for action in groups:
            exercise = action.get("name") or "动作名称未记录"
            goals = action.get("goals") or {}
            selection = goals.get("outcome_selection")
            for row in action.get("groups", ()):
                if not row.get("set_uuid"):
                    continue
                records.append(row)
                condition = row.get("condition") or action.get("condition") or {}
                # The same protocol fields used by weekly trajectories, without
                # requiring a group position to create a descriptive series.
                protocol = analysis_task({"condition": condition})["protocol"]
                protocol.pop("set_position")
                role = row.get("set_type")
                identity = canonical_hash(["report-day-strength-1", day_date, session["session_id"],
                    action.get("instance_id") or row.get("session_exercise_id"), role, condition.get("condition_key"), protocol])
                tempo = protocol.get("tempo")
                labels = [exercise, session_label, {"warmup": "热身", "work": "工作组"}.get(role, "实际记录")]
                if tempo:
                    labels.append({"slow": "慢节奏", "regular": "普通节奏"}.get(tempo, tempo))
                series = strength.setdefault(identity, {"series_id": identity, "title": " · ".join(labels),
                    "exercise": exercise, "exercise_id": action.get("exercise_id"), "protocol": protocol,
                    "daily_original_records": True, "session_id": session["session_id"], "set_type": role, "points": []})
                point = {"date": day_date, "session_id": session["session_id"],
                         "record_id": row["set_uuid"], "condition": condition}
                if selection and selection.get("domain_id"):
                    point["goal"] = {**selection, "outcome_scope": goals.get("outcome_scope")}
                    goal_bindings[row["set_uuid"]] = point["goal"]
                series["points"].append(point)
    for row in day.get("activities", ()):
        if not (ref := row.get("record_id")):
            continue
        modality = row.get("activity_type") or row.get("workout_type")
        identity = canonical_hash(["report-day-activity-1", day_date, modality])
        series = activities.setdefault(identity, {"series_id": identity,
            "title": f"{activity_name(modality)} · 原始运动记录", "points": [], "evidence_status": "descriptive"})
        series["points"].append({"date": day_date, "record_id": ref, "observations": [row]})
    body = (day.get("body") or {}).get("records", ())
    data = {"window": day.get("window"), "strength": list(strength.values()), "raw_training_records": records,
        "body": _day_body_series(day_date, body), "raw_body_records": body,
        "training_longitudinal_profile": {"goal_bindings": goal_bindings,
            "muscle_exposure_parent_sets": (day.get("exposure") or {}).get("parent_sets", [])}}
    directory = build_trajectory_directory(data, save, daily_activities=list(activities.values()))
    work_ids = {row["set_uuid"] for row in records if row.get("set_type") == "work"}
    coverage = day.get("training") or {}
    incomplete = ("sessions" not in day or "activities" not in day
                  or any(ref not in work_ids for ref in coverage.get("work_set_ids", ()))
                  or coverage.get("work_set_count", 0) > len(work_ids))
    return {**directory, "version": DAY_DIRECTORY_VERSION, "limitation": DAY_LEGACY_LIMITATION if incomplete else None}


def _multi(repo, header, user_id):
    from .report_objects import read_multi_period

    return read_multi_period(repo, header, user_id=user_id)


def _directory(repo, report_id, user_id):
    from .report_objects import read_object

    header = verified_history(repo, report_id, user_id)
    is_day = header.get("period") == "day"
    ref = header.get("trajectory_directory_ref") or header.get("multi_period_directory_ref")
    directory = read_object(repo, ref, user_id=user_id) if ref else {}
    if directory.get("version") in ({DAY_DIRECTORY_VERSION} if is_day else {2, DIRECTORY_VERSION}):
        return directory
    if not is_day and directory and directory.get("version") not in (None, 1):
        raise ValueError("unsupported_report_directory_version")
    if is_day:
        day = header.get("report_date")
        saved = ((header.get("calendar_facts") or {}).get("days") or {}).get(day)
        if saved:
            # Project older indices from their own frozen day using current reading rules.
            frozen = read_object(repo, saved, user_id=user_id) if "$frozen_object" in saved else saved
            return build_day_trajectory_directory(frozen)
        if directory.get("version") == 2:
            return directory
        if not (header.get("multi_period_details_ref") or header.get("multi_period")):
            return build_day_trajectory_directory(None)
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
    judgment_original = directory.get("judgment_originals", {}).get(series_id, {}).get(str(record_ref))
    if judgment_original:
        receipt = read_object(repo, judgment_original, user_id=user_id)
        row, = receipt["rows"]
        if ((date and row["date"] != date) or (session_id is not None and str(row["session_id"]) != str(session_id))
                or row["record_ref"] != str(record_ref) or receipt["series"]["series_id"] != series_id):
            raise ValueError("report_original_record_not_found")
        series = receipt["series"]
        return {**_page_items([row], page, page_size), "series": {k: v for k, v in series.items() if k != "points"},
                "points": series["points"], "label": series["title"], "kind": "strength",
                "limitation": None, "judgment_evidence_only": True}
    entry = next((item for item in directory["entries"] if item["series_id"] == series_id), None)
    if entry is None:
        raise ValueError("report_trajectory_not_found")
    ref = entry.get("detail_reference")
    detail = read_object(repo, ref, user_id=user_id) if ref else entry["inline_detail"]
    originals = detail["rows"]
    if entry["kind"] == "activity" and any((row.get("row") or {}).get("record_id") not in (None, row["record_ref"])
                                              for row in originals):
        # Old directories could index the external provider's ID as the
        # canonical Workout. Re-pair from their own frozen series observations.
        originals = _original_rows(detail["series"], "activity", {}, {}, {})
    rows = [row for row in originals if (not date or row["date"] == date)
            and (session_id is None or str(row["session_id"]) == str(session_id))
            and (record_ref is None or str(record_ref) == row["record_ref"] or str(record_ref) in row["source_record_refs"])]
    if record_ref is not None and not rows:
        raise ValueError("report_original_record_not_found")
    limitation = directory["limitation"] or (LEGACY_LIMITATION if any(row["row"] is None for row in rows) else None)
    series = detail["series"]
    return {**_page_items(rows, page, page_size), "series": {k: v for k, v in series.items() if k != "points"},
            "points": series.get("points", []), "label": entry["label"], "kind": entry["kind"], "limitation": limitation}


def _observation_links(summary):
    """Preserve every signed working set, including both ends of body pairs.

    A single series can contribute multiple visits on one date. A location
    keyed only by series or day would lose those distinct original records.
    """
    records = {point["id"]: point for point in summary.get("records", ())}
    version = observation_generation(summary["version"]) if summary.get("version") else 0
    doc = summary.get("month_document")
    if doc or summary.get("next_checks"):
        for bucket in ("reference_records", "stopped_sets"):
            for point in summary.get(bucket, ()):
                records[point["id"]] = dict(point, series_id=point.get("series_id") or point["session_exercise_id"])
    for index, evidence in enumerate(summary.get("evidence", ())):
        observations = []
        labels = {}
        for position, ref in enumerate(dict.fromkeys(evidence["refs"])):
            point = records[ref]
            location = {field: point[field] for field in (
                "series_id", "date", "session_id", "revision", "local_time", "set_position")}
            if version >= 5:
                location.update({field: point.get(field) for field in (
                    "exercise_id", "session_exercise_id", "occurred_at", "available_at", "source_event_id")})
                location["target_id"] = evidence.get("target_id")
                if evidence.get("body_revisions"):
                    location["body_revisions"] = evidence["body_revisions"][position]
            if evidence.get("body_refs"):
                location.update(metric=evidence["metric"], body_refs=evidence["body_refs"][position])
            observations.append({**location, "record_ref": ref})
            labels[point["series_id"]] = point.get("display_exercise") or point["exercise"]
        if observations:
            if summary.get("period") == "week" and evidence["role"] == "body":
                observations.reverse()
            yield {"statement": evidence["text"], "observation_role": evidence["role"],
                   **({"fact_id": doc["evidence"][index]} if doc else {}),
                   "series_ids": list(labels), "series_labels": labels, "observations": observations}


def _finding_location(points):
    """A date-only link opens every original in a tie, without choosing one by UUID."""
    times = [(instant(at), p) for p in points if (at := p.get("occurred_at") or p.get("event_end"))]
    if times:
        last_at, chosen = max(times, key=lambda item: item[0])
        if chosen.get("session_id") is not None or "ambiguous_time" in chosen.get("comparison_limitations", ()):
            refs = [ref for when, p in times if when == last_at for ref in _record_refs(p)]
            if len(refs) > 1:
                return {"date": chosen["date"], "session_id": None, "record_ref": None, "tied_refs": refs}
    else:
        chosen = max(points, key=lambda p: (p.get("occurred_at") or p.get("observed_at")
                     or p.get("date") or "", str(p.get("session_id"))), default={})
    refs = _record_refs(chosen)
    return {"date": chosen.get("date"), "session_id": chosen.get("session_id"),
            "record_ref": refs[0] if refs else None}


def build_report_finding_links(multi):
    from .report_objects import _series_directory_label

    strength = {str(series["series_id"]): series for series in multi.get("strength", [])}
    body = {str(series["series_id"]): series for series in multi.get("body", [])}
    index = {**strength, **body}
    groups = multi.get("reading_strength_groups") or [
        {"statement": series.get("summary"), "series_ids": [identity]} for identity, series in strength.items()]
    current = (multi.get("training_report_summary") or {}).get("findings", [])
    actions = [entry for entry in current if entry.get("kind") == "current_action"]
    targets = [entry for entry in current if entry.get("kind") != "current_action"]
    groups = [*groups[:1], *targets[:1], *actions, *targets[1:], *groups[1:]]
    groups = [*groups, *({"statement": series.get("summary"), "series_ids": [identity]} for identity, series in body.items())]
    links = list(_observation_links(multi.get("observation_summary") or {}))
    for group in groups:
        statement = group.get("statement")
        identities = [identity for identity in group.get("series_ids", []) if identity in index]
        if not statement or not identities:
            continue
        if locations := group.get("series_locations"):
            ordered = [sid for sid in identities if sid in locations]
            if ordered:
                links.append({"statement": statement, "series_ids": ordered,
                              "series_labels": {sid: _series_directory_label(index[sid]) for sid in ordered},
                              "series_locations": locations, **locations[ordered[0]]})
                continue
        # The strength statement's representative position is first, the same
        # position used by strength_findings. It supplies exact drilldown.
        first = index[identities[0]].get("points", [])
        points = [p for p in first if p.get("value") is not None and (
            p.get("comparison_eligible", True) or "ambiguous_time" in p.get("comparison_limitations", ())
        )]
        labels = {identity: _series_directory_label(index[identity]) for identity in identities}
        link = {"statement": statement, "series_ids": identities, "series_labels": labels,
                **_finding_location(points or first)}
        if bounds := group.get("current_window"):
            start, until = instant(bounds["start"]), instant(bounds["observed_end"])
            locations = {}
            for identity in identities:
                current = [p for p in index[identity]["points"]
                           if (at := p.get("occurred_at") or p.get("event_end")) and start <= instant(at) < until
                           and _record_refs(p)]
                if current:
                    locations[identity] = _finding_location(current)
            if locations:
                ordered = [sid for sid in identities if sid in locations]
                link.update(locations[ordered[0]], series_ids=ordered, series_locations=locations)
        links.append(link)
    return links


def report_finding_links(repo, report, *, user_id="local"):
    """Use stored links and restore legacy originals only on explicit drilldown."""
    header = verified_history(repo, report["report_id"], user_id)
    if "finding_links" in header:
        return header["finding_links"]
    return build_report_finding_links(_multi(repo, header, user_id))
