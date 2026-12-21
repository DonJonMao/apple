"""Update pending observations using new actuals, preserving old signed facts."""
from __future__ import annotations

import json
from collections import Counter
from copy import deepcopy

from healthzip.analytics.report_observations import (
    ambiguity,
    observation_anchor,
    observation_condition_key,
    owns_observation_anchor,
    prior_work_unknown,
)
from healthzip.db.publication import (
    report_publication_time,
    training_publication_time,
    training_visibility,
)
from healthzip.science.contracts import canonical_hash, instant

INDEX_VERSION = "report-observation-index-3"
_PAGE_SIZE = 64


def _context(selection=None, context_id=None):
    selection = selection or {}
    return {"context_id": context_id, "source_filter": sorted(set(selection.get("source_filter") or ())),
            **{key: selection[key] for key in ("sleep_selection", "reference_selection") if selection.get(key)}}


def _goal_domains(attribution):
    return sorted({(item.get("domain"), item.get("goal_revision"))
                   for item in (attribution or {}).get("declarations", ())
                   if item.get("basis") == "declared_training_target"
                   and item.get("domain") not in (None, "unspecified")}, key=str)


def _observed_end(scope):
    """Keep the evidence horizon separate from the later visibility cutoff."""
    cutoff = scope.get("cutoff_time")
    end = scope.get("observed_end") or scope.get("period_end") or cutoff
    return min((value for value in (end, cutoff) if value), key=instant, default=None)


def observation_entry_index(entry, reference=None, *, fallback_context=None, action_count=None):
    """Small immutable eligibility metadata, never a second observation store."""
    scope = entry.get("scope") or {}
    context = scope.get("observation_context", fallback_context)
    return {"target_id": entry.get("target_id"), "cutoff_time": scope.get("cutoff_time"),
            "observed_end": _observed_end(scope),
            "timezone": scope.get("timezone"), "outcomes": sorted(entry.get("outcomes") or ()),
            "goal_domains": [list(item) for item in _goal_domains(entry.get("attribution"))],
            "context_fingerprint": canonical_hash(context) if context is not None else None,
            "action_count": len(entry.get("observation_actions") or ()) if action_count is None else action_count,
            "condition_keys": entry.get("condition_keys") if action_count is not None else
                              [a["condition_key"] for a in entry.get("observation_actions", ())],
            **({"details_ref": reference} if reference else {})}


def report_observation_index(entries, references):
    return {"version": INDEX_VERSION, "entries": [observation_entry_index(
            entry, reference if isinstance(reference, dict) and "$frozen_object" in reference else None)
            for entry, reference in zip(entries, references, strict=True) if entry.get("observation_actions")]}


def visible_before_session(case, issued_at):
    """An earlier reporting period does not imply an earlier signature."""
    started = case.get("_session_started_at")
    return "_session_started_at" not in case or bool(started and issued_at and instant(issued_at) < instant(started))


def _compatible(index, case):
    when = index.get("cutoff_time")
    observed_end, current_end = index.get("observed_end") or when, _observed_end(case["scope"])
    return bool(index.get("action_count") and index.get("target_id") == case["target_id"] and when
                and instant(when) < instant(case["scope"]["cutoff_time"])
                and observed_end and current_end and instant(observed_end) <= instant(current_end)
                and (not index.get("available_at") or instant(index["available_at"]) <= instant(case["scope"]["cutoff_time"]))
                and (not index.get("report_created_at")
                     or (index.get("late") and case["scope"]["kind"] != "pretraining")
                     or (instant(index["report_created_at"]) <= instant(case["scope"]["cutoff_time"])
                         and visible_before_session(case, index["report_created_at"])))
                and index.get("timezone") == case["scope"].get("timezone")
                and index.get("outcomes") == sorted(case.get("outcomes") or ())
                and index.get("goal_domains") == [list(item) for item in _goal_domains(case.get("attribution"))]
                and index.get("context_fingerprint") == canonical_hash(case["scope"]["observation_context"]))


def _candidate_rank(index):
    # Retain a contemporary observation even when a backfill has a later horizon.
    return (not (index.get("late") or index.get("context_only")), instant(index.get("observed_end") or index["cutoff_time"]),
            instant(index["cutoff_time"]))


def _earlier_copy(index, other):
    # An unchanged, content-addressed member at exactly the same horizon can
    # be printed more than once. Its first publication owns the question.
    return bool(index.get("details_ref") and index["details_ref"] == other.get("details_ref")
                and _candidate_rank(index) == _candidate_rank(other)
                and instant(index["report_created_at"]) < instant(other["report_created_at"]))


def _legacy_report_indexes(repo, identity, *, user_id="local"):
    """Project only header eligibility fields, resolving old references in SQL.

    JSON1 visits legacy bytes without sending their full trajectories, Markdown
    or source text to Python. An old report is never rewritten to add an index.
    """
    rows = repo.rows("""WITH header AS (
        SELECT COALESCE(reading.payload_json, content.payload_json, report.payload_json) AS payload,report.user_id
        FROM joint_period_report AS report
        LEFT JOIN report_content_object AS reading ON reading.user_id=report.user_id
          AND reading.object_id=json_extract(report.payload_json,'$.reading_ref')
        LEFT JOIN report_content_object AS content ON content.user_id=report.user_id
          AND content.object_id=json_extract(report.payload_json,'$.content_ref')
        WHERE report.user_id=? AND report.report_id=?
    ), members AS (
        SELECT header.payload AS header_payload,
          CASE WHEN json_type(member.value,'$.target_id') IS NOT NULL
               THEN member.value ELSE original.payload_json END AS entry,
          COALESCE(json_extract(member.value,'$.details_ref'),
            CASE WHEN json_extract(member.value,'$."$frozen_object"') IS NOT NULL THEN member.value END) AS reference
        FROM header, json_each(header.payload,'$.muscle_judgments') AS member
        LEFT JOIN report_content_object AS original ON original.user_id=header.user_id
          AND original.object_id=json_extract(member.value,'$."$frozen_object"')
    ) SELECT json_extract(entry,'$.target_id') AS target_id,
        json_extract(entry,'$.scope') AS scope, json_extract(entry,'$.outcomes') AS outcomes,
        json_extract(entry,'$.attribution') AS attribution,
        json_array_length(entry,'$.observation_actions') AS action_count, reference,
        (SELECT json_group_array(json_extract(a.value,'$.condition_key'))
           FROM json_each(entry,'$.observation_actions') a) AS condition_keys,
        COALESCE(json_extract(header_payload,'$.multi_period.window.source_filter'),
                 json_extract(header_payload,'$.reading_view.window.source_filter')) AS source_filter,
        json_extract(header_payload,'$.declaration.context_id') AS context_id
      FROM members WHERE json_array_length(entry,'$.observation_actions')>0""", (user_id, identity))
    for row in rows:
        entry = {"target_id": row["target_id"], "scope": json.loads(row["scope"] or "{}"),
                 "condition_keys": json.loads(row["condition_keys"]),
                 "outcomes": json.loads(row["outcomes"] or "[]"),
                 "attribution": json.loads(row["attribution"] or "{}")}
        fallback = (_context({"source_filter": json.loads(row["source_filter"])}, row["context_id"])
                    if row["source_filter"] is not None else None)
        yield observation_entry_index(entry, json.loads(row["reference"]) if row["reference"] else None,
                                      fallback_context=fallback, action_count=row["action_count"])


def history_instant(value):
    """An unreadable historical timestamp cannot rank a question or invalidate a fresh issue."""
    try:
        return instant(value)
    except (ValueError, OverflowError):
        return None


def prior_issues(repo, cutoff_time, mode, user_id="local"):
    """One publication-qualified list for selection, cache and commit checks."""
    cutoff = instant(cutoff_time)
    publication = report_publication_time(repo.conn, "r")
    rows = repo.conn.execute(f"""SELECT r.report_id,r.created_at,{publication},m.sequence,p.published_at,
        CASE WHEN json_valid(payload_json) THEN coalesce(json_extract(payload_json,'$.history.cutoff_time'),
            json_extract(payload_json,'$.observation_index.entries[0].cutoff_time'),
            json_extract(payload_json,'$.cutoff_time')) END,
        CASE WHEN json_valid(payload_json) THEN json_extract(payload_json,'$.receipt_digest') END
        FROM joint_period_report r LEFT JOIN report_publication m USING(report_id)
        LEFT JOIN fact_publication p USING(sequence)
        WHERE r.user_id=? AND CASE WHEN json_valid(payload_json)
        THEN json_extract(payload_json,'$.period') IN ('week','month')
          AND json_extract(payload_json,'$.archive_kind') IS NOT 'custom' ELSE 1 END ORDER BY r.rowid""",
        (user_id,))
    result = {}
    for rid, created, effective, sequence, published, when, digest in rows:
        horizon = history_instant(when)
        if horizon and horizon >= cutoff:
            continue
        signed = history_instant(effective)
        # A migrated header records preparation, not post-commit visibility.
        unverified = not (sequence and published and signed)
        if not unverified and signed > cutoff and mode == "strict":
            continue
        result[rid] = dict(created_at=created, published_at=published, sequence=sequence,
                           cutoff_time=when, receipt_digest=digest,
                           eligibility="unverified" if unverified else
                           "late" if signed > cutoff else "visible")
    revision = repo.one("SELECT value FROM schema_meta WHERE key='report_repair_revision'")
    return {"mode": mode, "revision": revision[0] if revision else None, "issues": result}


def _stored_entries(repo, row, user_id):
    # Validate the entire projected index before yielding even its first entry.
    # Selection still requires verified_history and the original frozen member.
    if row["index_type"] not in (None, "null", "object"):
        return None
    index = json.loads(row["observation_index"] or "{}")
    if index.get("version") != INDEX_VERSION:
        return _legacy_report_indexes(repo, row["report_id"], user_id=user_id)
    entries = index.get("entries")
    if not isinstance(entries, list):
        return None
    for entry in entries:
        if (not isinstance(entry, dict) or not isinstance(entry.get("target_id"), str)
                or not isinstance(entry.get("condition_keys"), list)
                or len(entry["condition_keys"]) != entry.get("action_count")
                or not all(isinstance(k, str) and k for k in entry["condition_keys"])
                or history_instant(entry.get("cutoff_time")) is None
                or history_instant(entry.get("observed_end")) is None):
            return None
    return entries


def _damaged_horizon(repo, row, user_id):
    """Bound the gap using the independently addressed reading, never as evidence."""
    from .report_objects import read_object

    cutoff = history_instant(row["history_cutoff"]) or history_instant(row["published_at"])
    end = None
    if isinstance(row["reading_ref"], str) and row["reading_ref"].startswith("r3:"):
        try:
            header = read_object(repo, {"$frozen_object": row["reading_ref"]}, user_id=user_id)
            window = header["multi_period"]["window"]
            cutoff = history_instant(window["cutoff_time"]) or cutoff
            end = history_instant(window["end"])
        except (KeyError, TypeError, ValueError):
            pass
    return {"invalid_index": True, "cutoff_time": cutoff, "observed_end": min(end, cutoff) if end and cutoff else cutoff,
            "report_created_at": row["published_at"]}


def _report_candidates(repo, *, user_id="local", basis=None):
    from .report_integrity import check_receipt

    # Check the compact receipt *before* filtering its entries. A valid-shaped
    # empty or retargeted index must not hide a newer, unverifiable question.
    published = report_publication_time(repo.conn)
    cursor = repo.conn.execute(f"""SELECT report_id,created_at,published_at,json_extract(payload_json,'$.period') AS period,
        json_type(payload_json,'$.observation_index') AS index_type,
        json_extract(payload_json,'$.history.cutoff_time') AS history_cutoff,
        json_extract(payload_json,'$.observation_index') AS observation_index,
        json_extract(payload_json,'$.reading_ref') AS reading_ref,
        CASE WHEN json_type(payload_json,'$.receipt_digest') IS NOT NULL
             OR json_extract(payload_json,'$.reading_ref') LIKE 'r3:%' THEN payload_json END AS receipt
        FROM (SELECT rowid AS sequence, report_id, created_at, {published} AS published_at,
                     CASE WHEN json_valid(payload_json) THEN payload_json END AS payload_json
              FROM joint_period_report WHERE user_id=?)
        WHERE payload_json IS NULL OR (json_extract(payload_json,'$.period') IN ('week','month')
              AND json_extract(payload_json,'$.archive_kind') IS NOT 'custom')
        ORDER BY sequence DESC""", (user_id,))
    while batch := cursor.fetchmany(_PAGE_SIZE):
        for row in batch:
            issue = (basis or {}).get("issues", {}).get(row["report_id"])
            if basis is not None and issue is None:
                continue
            if row["published_at"] is None or (issue and issue["eligibility"] == "unverified"):
                # A missing receipt is a gap. Silently skipping it would
                # promote an older, potentially superseded question.
                yield row["report_id"], _damaged_horizon(repo, row, user_id)
                continue
            try:
                if row["receipt"]:
                    check_receipt(json.loads(row["receipt"]), row["report_id"], row["created_at"])
                entries = _stored_entries(repo, row, user_id) if row["period"] else None
                if entries is not None:
                    entries = list(entries)
            except (ValueError, TypeError, KeyError):
                entries = None
            if entries is None or (row["history_cutoff"] is not None
                                   and history_instant(row["history_cutoff"]) is None):
                yield row["report_id"], _damaged_horizon(repo, row, user_id)
                continue
            for entry in entries:
                # Evidence can predate publication. Only a retrospective report
                # may use an observation that had not yet been signed at cutoff.
                yield row["report_id"], {**entry, "report_created_at": row["published_at"], "kind": row["period"],
                                         "late": bool(issue and issue["eligibility"] == "late")}


def _published_questions(repo, identity, *, user_id, header=None):
    """An intact older reading can document results without proving a focus."""
    from .report_integrity import verified_history

    if header is None:
        try:
            header = verified_history(repo, identity, user_id)
        except (ValueError, TypeError, KeyError):
            return {}
    from .monthly_actions import _points
    from .report_objects import read_multi_period

    summary = header.get("multi_period", {}).get("observation_summary", {})
    if summary.get("action_focus") and "records" not in summary:
        # Week previews omit rows. Resolve only this verified issue's frozen
        # observation member, never the current database or a display index.
        summary = read_multi_period(repo, header, user_id=user_id, fields=("observation_summary",))["observation_summary"]
    points = _points(summary)
    selected = {(f["target_id"], f["condition_key"], f["anchor"], f["revision"], f["series_id"])
                for f in summary.get("action_focus", ())}
    questions = {}
    for action in summary.get("actions", ()):
        baseline = observation_anchor(action)
        if baseline and baseline.get("id") and baseline.get("revision"):
            key = action["target_id"], action["condition_key"], baseline["id"], baseline["revision"]
            questions[key] = ((*key, action["series_id"]) in selected
                              and owns_observation_anchor(action, baseline, points.get(baseline["id"])))
    return questions


def _question_sources(issued, target_id, key, baseline, original, verified_questions):
    signature = target_id, key, baseline["id"], baseline["revision"]
    sources = []
    for source, questions in issued:
        if signature in questions:
            sources.append({**source, "was_focus": questions[signature]})
    # An intervening empty week can relay, but cannot replace, the original
    # signed question. Keep only the same original revision, never a prior
    # result that established a different baseline or was later corrected.
    parent = original.get("prior_observation") or {}
    if (original.get("status") == "awaiting_observation" and parent.get("was_focus")
            and _same_fields(parent["baseline"], baseline, ("id", "revision"))
            and not any(s["was_focus"] for s in sources)):
        sources.extend(s for s in parent["sources"] if s["was_focus"]
                       and not any(existing["source_id"] == s["source_id"] for existing in sources)
                       and verified_questions(s["source_id"]).get(signature))
    return sources


def _session_candidates(repo, cases, *, user_id="local"):
    """Read eligible pretraining headers without the historical global top 12."""
    from healthzip.training.session_review import _ISSUE, _KIND

    cutoff = max((case["scope"]["cutoff_time"] for case in cases), key=instant)
    visible, args = training_visibility(repo.conn, cutoff, "event")
    published = training_publication_time(repo.conn, "event")
    cursor = repo.conn.execute(f"""SELECT event.event_id,event.entity_id,{published} AS recorded_at,member.key AS member_index,
        json_extract(member.value,'$.target_id') AS target_id,
        json_extract(member.value,'$.scope') AS scope,json_extract(member.value,'$.outcomes') AS outcomes,
        json_extract(member.value,'$.attribution') AS attribution,
        (SELECT json_group_array(json_extract(a.value,'$.condition_key'))
           FROM json_each(member.value,'$.observation_actions') a) AS condition_keys,
        json_array_length(member.value,'$.observation_actions') AS action_count
        FROM training_event AS event,json_each(event.result_json,'$.review.muscle_judgments') AS member
        WHERE event.user_id=? AND event.entity_type=? AND event.action=? AND event.status='applied'
          AND json_extract(event.result_json,'$.status')='ready'
          AND julianday(event.recorded_at)<=julianday(?)+0.001/86400
          AND json_extract(member.value,'$.target_id') IN (SELECT value FROM json_each(?))
          AND json_array_length(member.value,'$.observation_actions')>0 AND {visible}
        ORDER BY event.rowid DESC""", (user_id, _KIND, _ISSUE, cutoff, json.dumps(sorted({c["target_id"] for c in cases})), *args))
    while batch := cursor.fetchmany(_PAGE_SIZE):
        for row in batch:
            if instant(row["recorded_at"]) > instant(cutoff):
                continue
            entry = {"target_id": row["target_id"], "scope": json.loads(row["scope"] or "{}"),
                     "condition_keys": json.loads(row["condition_keys"]),
                     "outcomes": json.loads(row["outcomes"] or "[]"),
                     "attribution": json.loads(row["attribution"] or "{}")}
            yield row["event_id"], {**observation_entry_index(entry, action_count=row["action_count"]),
                                     "session_uuid": row["entity_id"], "available_at": row["recorded_at"],
                                     "member_index": row["member_index"]}


def _read_selected(repo, kind, identity, index, *, user_id="local", header=None):
    from .report_objects import read_muscle_judgment

    if kind == "pretraining":
        from healthzip.training.session_review import read_judgment_member

        return read_judgment_member(repo, identity, index["target_id"], user_id=user_id)
    if header is None:
        from .report_integrity import verified_history

        header = verified_history(repo, identity, user_id)
    if user_id != "local":
        from .report_objects import read_object

        member = next((entry for entry in header.get("muscle_judgments", ())
                       if entry.get("target_id") == index["target_id"]), None)
        return read_object(repo, member["details_ref"], user_id=user_id) if member and member.get("details_ref") else member
    return read_muscle_judgment(repo, header, index["target_id"])


_IDENTITY = ("exercise_id", "set_position", "condition", "load", "load_unit", "load_basis", "mode", "unit")
_EXECUTION = ("exercise_position", "prior_completed_work_sets", "rir", "rir_interval", "rir_qualifier",
              "rest_seconds", "rest_recorded_method")
_POINT_FIELDS = ("id", "revision", "date", "occurred_at", "available_at", "value", "session_id",
                 "session_exercise_id", "set_started_at", "source_event_id", "rest_planned", "rest_inferred", "only_work_set", "comparison_eligible", "limitations", "phase", "local_time", *_IDENTITY, *_EXECUTION)


def _point_ref(point):
    return {k: point[k] for k in _POINT_FIELDS if k in point}


def _same_fields(left, right, fields):
    return all(left.get(k) == right.get(k) for k in fields)


def _matches_signed(point, current, *, recheck=False):
    """A pre-4.22 signature did not carry rest method or reserve qualifier."""
    if instant(point["occurred_at"]) != instant(current["occurred_at"]):
        return False
    fields = (*_IDENTITY, *_EXECUTION, "session_id", "session_exercise_id")
    if point["revision"] == current["revision"]:
        fields = (*fields, "value")
        # Only the same original revision can supply a newly frozen field.
        fields = tuple(k for k in fields if k in point or k not in {"rest_recorded_method", "rir_qualifier"})
    elif not recheck:
        return False
    return _same_fields(point, current, fields)


def _same_receipt(point, current, *, recheck=False):
    """A frozen end-only entry can be shown without validating its start position.

    The reporting view retains the session layout. A pre-session lookup at the
    actual onset cannot resolve that layout when the onset was never recorded.
    Only an unchanged, identical original may supply a descriptive receipt here.
    """
    if _matches_signed(point, current, recheck=recheck):
        return True
    if (point["id"] != current["id"] or (not recheck and point["revision"] != current["revision"])
            or current.get("exercise_position") is not None
            or any(p.get("set_started_at") or p.get("prior_completed_work_sets") is not None
                   for p in (point, current))):
        return False
    return _matches_signed({**point, "exercise_position": None}, current, recheck=recheck)


def _record_status(point, ambiguous):
    if (not point or point.get("value") is None or point.get("revision") is None
            or point["id"] in ambiguous):
        return "ineligible"
    if point.get("comparison_eligible"):
        return "eligible"
    # The training contract is stricter than a description of two recorded
    # numbers. A missing reference protocol never becomes a qualified retest.
    if set(point.get("limitations", ())) == {"review_training_protocol_incompatible"}:
        return "descriptive"
    return "ineligible"


def _adjacent(before, after):
    # A disputed/moved/aborted actual can be absent from a selected series.
    # Its original position in the complete weekly inventory still breaks it.
    return ("previous_actual_ref" not in after or
            (after.get("previous_actual_ref") == before["id"] and not after.get("previous_uncertain")))


def _recent(points, ambiguous):
    """Keep the latest uninterrupted execution separately from the old question."""
    end = points[-1]
    if _record_status(end, ambiguous) != "eligible":
        return []
    run = [end]
    for p in reversed(points[:-1]):
        if (not _adjacent(p, run[-1]) or _record_status(p, ambiguous) != "eligible" or prior_work_unknown(p, run[-1])
                or not _same_fields(end, p, (*_IDENTITY, *_EXECUTION))):
            break
        run.append(p)
    return [_point_ref(p) for p in reversed(run)]


def _execution_changes(anchor, later):
    return [field for field in _EXECUTION if any(anchor.get(field) != point.get(field) for point in later)
            or (field == "prior_completed_work_sets" and prior_work_unknown(anchor, *later))]


def _prior_higher_record(earlier, current, latest):
    """Retain a still-valid original as context, never a recovery threshold."""
    live = {(point["id"], point["revision"]): point for point in current}
    ambiguous = ambiguity(current)
    fields = (*_IDENTITY, *_EXECUTION)
    candidates = [point for point in earlier if (point["id"], point["revision"]) in live
                  and point.get("comparison_eligible") and point.get("value") is not None
                  and live[point["id"], point["revision"]].get("comparison_eligible")
                  and _same_fields(point, live[point["id"], point["revision"]], (*fields, "value", "session_id", "session_exercise_id"))
                  and point["id"] not in ambiguous and latest["id"] not in ambiguous
                  and point["value"] > latest["value"] and point["session_id"] != latest["session_id"]
                  and instant(point["occurred_at"]) < instant(latest["occurred_at"])
                  and all(point.get(field) == latest.get(field) for field in fields)]
    if not candidates:
        return None
    point = max(candidates, key=lambda item: (item["value"], instant(item["occurred_at"]), item["id"]))
    return {key: point.get(key) for key in ("id", "revision", "date", "occurred_at", "value", "unit", "session_id",
                                          *fields)}


def bind_observation_followups(repo, cases, *, selection=None, context_id=None, user_id="local", basis=None):
    from healthzip.analytics.report_observations import bind_action_plan

    if not cases:
        return
    for case in cases:
        case["scope"]["observation_context"] = _context(selection, context_id)
    prior = {}
    tied = {}
    publications = {}
    questions = {}
    headers = {}

    def history(identity):
        from .report_integrity import verified_history

        if identity not in headers:
            headers[identity] = verified_history(repo, identity, user_id)
        return headers[identity]

    by_target = {}
    for number, case in enumerate(cases):
        by_target.setdefault(case["target_id"], []).append((number, case))

    # The condition key binds exercise, side, protocol, load and work slot.
    # Another movement or a later set cannot extend a task's retest window.
    last_work = {}
    gaps = {}
    for number, case in enumerate(cases):
        if case["scope"]["kind"] == "pretraining":
            continue
        starts = case.get("_training_starts", {})
        for fact in case.get("descriptive_facts", ()):
            last_work[number, fact["condition_key"]] = max((
                instant(starts.get(str(p["session_id"])) or p.get("session_started_at") or p["occurred_at"])
                for p in fact.get("points", ()) if p.get("occurred_at") and p.get("session_id") is not None
            ), default=None)

    def prefer(index, incumbent):
        return (not incumbent or _candidate_rank(index) > _candidate_rank(incumbent[-1])
                or (index.get("report_created_at") and incumbent[-1].get("report_created_at")
                    and _earlier_copy(index, incumbent[-1])))

    def consider(kind, candidates):
        for identity, index in candidates:
            if index.get("invalid_index"):
                # Use exactly the same business-time order as intact candidates.
                # Physical insertion order cannot tell which gap supersedes a reissue.
                cutoff = index["cutoff_time"]
                signed = history_instant(index["report_created_at"])
                for number, case in enumerate(cases):
                    scope = case["scope"]
                    if cutoff and (cutoff >= instant(scope["cutoff_time"])
                                   or index["observed_end"] > instant(_observed_end(scope))):
                        continue
                    if scope["kind"] == "pretraining" and signed and not visible_before_session(case, signed):
                        continue
                    rank = _candidate_rank(index) if cutoff else (True, instant(_observed_end(scope)), instant(scope["cutoff_time"]))
                    gaps[number] = max(rank, gaps.get(number, rank))
                continue
            source_index = index
            for number, case in by_target.get(index.get("target_id"), ()):
                index = source_index
                # A refresh, state edit or plan change is another reading of
                # this session. It cannot itself supply a training baseline.
                if kind == "pretraining" and index.get("session_uuid") == case.get("_session_uuid"):
                    continue
                # Selecting an older report month later must not displace an
                # observation with a more recent business/evidence horizon.
                # For the same horizon, later-visible revisions remain useful.
                if not _compatible(index, case):
                    continue
                for key in source_index["condition_keys"]:
                    if not isinstance(key, str) or not key:
                        continue
                    task = number, key
                    index = source_index
                    if kind == "report":
                        work = last_work.get(task)
                        if work and index.get("report_created_at"):
                            issued_at = instant(index["report_created_at"])
                            horizon = instant(index.get("observed_end") or index["cutoff_time"])
                            end = instant(_observed_end(case["scope"]))
                            revision = basis["mode"] == "strict" and horizon == end
                            if issued_at >= work and (horizon <= work or (issued_at >= end and not revision)):
                                index = {**index, "context_only": True}
                        slots = publications.setdefault(task, {})
                        if prefer(index, slots.get(index["kind"])):
                            slots[index["kind"]] = identity, index
                    incumbent = prior.get(task)
                    candidate = kind, identity, index
                    if incumbent and _candidate_rank(index) == _candidate_rank(incumbent[-1]):
                        # Equal business time cannot break a tie between two
                        # different signed anchors. Verify only tied finalists.
                        if not index.get("details_ref") or index["details_ref"] != incumbent[-1].get("details_ref"):
                            peers = tied.setdefault(task, [incumbent])
                            peers.append(candidate)
                    elif incumbent and _candidate_rank(index) > _candidate_rank(incumbent[-1]):
                        tied.pop(task, None)
                    if prefer(index, incumbent):
                        prior[task] = candidate

    if basis is None:
        cutoff = max((case["scope"]["cutoff_time"] for case in cases), key=instant)
        basis = prior_issues(repo, cutoff, "strict", user_id)
    consider("report", _report_candidates(repo, user_id=user_id, basis=basis))
    if any(case["scope"]["kind"] == "pretraining" for case in cases):
        consider("pretraining", _session_candidates(repo, cases, user_id=user_id))

    members_read = {}

    def read_member(kind, identity, index):
        reference = kind, identity, index["target_id"]
        if reference not in members_read:
            try:
                members_read[reference] = _read_selected(
                    repo, kind, identity, index, user_id=user_id, header=history(identity) if kind == "report" else None)
            except (ValueError, KeyError, TypeError):
                members_read[reference] = None
        return members_read[reference]

    def anchor_for(candidate, key):
        member = read_member(*candidate) or {}
        matches = [a for a in member.get("observation_actions", ()) if a.get("condition_key") == key]
        if len(matches) == 1 and (anchor := observation_anchor(matches[0])):
            return anchor.get("id"), anchor.get("revision")
        return None

    for number, case in enumerate(cases):
        def verified_questions(source_id):
            if source_id not in questions:
                try:
                    questions[source_id] = _published_questions(
                        repo, source_id, user_id=user_id, header=history(source_id))
                except (ValueError, KeyError, TypeError):
                    questions[source_id] = None
            if questions[source_id] is None:
                case["unverified_history"] = True
                return {}
            return questions[source_id]

        # Resolve each compatible member only once, after ranking its tasks.
        selected = {}
        gap = gaps.get(number)
        for (owner, key), (kind, identity, index) in prior.items():
            if owner != number or (gap and _candidate_rank(index) <= gap):
                continue
            if peers := tied.get((number, key)):
                anchors = {anchor_for(peer, key) for peer in peers}
                if len(anchors) != 1 or None in anchors:
                    case["unverified_history"] = True
                    continue
            selected.setdefault((kind, identity), {})[key] = index
        if not selected:
            if gap:
                case["unverified_history"] = True
            continue
        current = {a["condition_key"]: a for a in case.get("observation_actions", ())}
        facts = {f["condition_key"]: f for f in case.get("descriptive_facts", ())}
        for (kind, identity), members in selected.items():
            previous = read_member(kind, identity, next(iter(members.values())))
            if previous is None:
                case["unverified_history"] = True
                continue
            old = {f["condition_key"]: f for f in previous.get("descriptive_facts", ())}
            known = {p["id"]: p for f in old.values() for p in f["points"]}
            occurrences = Counter(a["condition_key"] for a in previous["observation_actions"])
            for original in previous["observation_actions"]:
                key = original["condition_key"]
                if key not in members:
                    continue
                index = members[key]
                if occurrences[key] != 1:
                    case["unverified_history"] = True
                    continue
                anchor = observation_anchor(original)
                if not anchor or (original.get("restart") and not owns_observation_anchor(
                        original, anchor, known.get(anchor["id"]))):
                    continue
                issued = []
                for source_id, source in publications.get((number, key), {}).values():
                    if gap and _candidate_rank(source) <= gap:
                        continue
                    issued.append(({"source_id": source_id, "kind": source["kind"], "cutoff_time": source["cutoff_time"],
                                    "issued_at": source.get("report_created_at"), "observed_end": source.get("observed_end")},
                                   verified_questions(source_id)))
                action = deepcopy(current.get(key) or original)
                for field in ("followup", "baseline_revision_change", "followup_condition_changes",
                              "latest_actual", "new_actuals", "baseline_issue", "prior_observation", "restart", "interrupted",
                              "historical_additions", "receipt_revisions"):
                    action.pop(field, None)
                bind_action_plan(action, case.get("plan") or [])
                action["prior_observation"] = {"source_id": identity, "cutoff_time": index["cutoff_time"],
                    "kind": previous["scope"]["kind"], "id": original["id"], "baseline": anchor}
                if case["scope"]["kind"] == "pretraining":
                    action["prior_observation"]["issued_at"] = index.get("report_created_at") or index.get("available_at")
                if original.get("restart"):
                    # A new, signed starting point has a separate question. Never
                    # compare against the retired group or describe it as recovery.
                    action["prior_observation"]["retired_baseline"] = original["baseline"]
                observation = action["prior_observation"]
                sources = _question_sources(issued, case["target_id"], key, observation["baseline"], original, verified_questions)
                observation.update(sources=sources, was_focus=any(item["was_focus"] for item in sources))
                observation["signed_at"] = index.get("report_created_at") or index.get("available_at")
                observation["observed_end"] = index.get("observed_end")
                if observation["was_focus"] and not observation.get("retired_baseline"):
                    _bind_origin(observation, original, old.get(key))
                _update_action(action, old.get(key), facts.get(key), known, case, index)
                if action["status"] == "observed_under_changed_conditions":
                    # The active question is still about the original execution.
                    # Plan order must be checked against that original, too.
                    bind_action_plan(action, case.get("plan") or [])
                current[key] = action
        case["observation_actions"] = list(current.values())


def _bind_origin(prior, original, fact):
    """A compact signed origin. Never chain entire prior readings or reuse a retired task."""
    parent = (original.get("prior_observation") or {}).get("origin")
    if parent and original["status"] not in {
            "incompatible_conditions", "new_record_ineligible", "baseline_ineligible",
            "baseline_not_in_current_evidence", "descriptive_difference"}:
        prior["origin"] = parent
        return
    points = sorted((fact or {}).get("points", ()), key=lambda p: instant(p["occurred_at"]))
    anchor = next((p for p in points if _same_fields(p, prior["baseline"], ("id", "revision"))), None)
    if not anchor or _record_status(anchor, ambiguity(points)) != "eligible":
        return
    source = min((item for item in prior["sources"] if item["was_focus"]),
                 key=lambda item: instant(item.get("issued_at") or item["cutoff_time"]))
    origin = dict(source, baseline=_point_ref(anchor))
    if before := _previous_record(anchor, points, ambiguity(points), points):
        origin["preceding_record"] = before
    prior["origin"] = origin


def _receipt_changes(action, earlier, case, ambiguous, anchor):
    """A revision after an unresolved question is not a newly performed set."""
    current = {p["id"]: p for fact in case.get("descriptive_facts", ()) for p in fact["points"]}
    changes = []
    for old in earlier:
        point = current.get(old["id"])
        if (not point or point["revision"] == old["revision"]
                or instant(old["occurred_at"]) <= instant(anchor["occurred_at"])):
            continue
        same = (_record_status(point, ambiguous) == "eligible"
                and _record_status(old, {}) == "eligible"
                and _same_receipt(old, point, recheck=True)
                and _same_fields(anchor, point, _IDENTITY))
        changes.append(dict(previous=_point_ref(old), current=_point_ref(point), same_conditions=same))
    if changes:
        action["receipt_revisions"] = changes


def receipt_note(action):
    parts = []
    for change in action.get("receipt_revisions", ()):
        old, now = change["previous"], change["current"]
        date = old["date"][5:].replace("-", "/")
        if (old.get("value") is not None and now.get("value") is not None
                and old.get("unit") == now.get("unit") == "repetitions" and old["value"] != now["value"]):
            text = f"{date} 实绩由 {old['value']:g} 次订正为 {now['value']:g} 次"
        else:
            text = f"{date} 的实绩条件已订正"
        parts.append(text + ("，不算新训练" if change["same_conditions"] else "，不能沿用原比较"))
    return "。".join(parts)


def previous_result(action):
    """Only render validated receipts. This does not advance the question."""
    from .observation_execution import execution_note, record_delta

    prior = action["prior_observation"]
    revision = receipt_note(action)
    if prior.get("separate_actual") and (prior.get("was_focus") or revision):
        left, right = [prior["from_ref"], *prior["history"]][-2:]
        if diff := record_delta(left, right):
            detail = f"{left['date'][5:].replace('-', '/')} {left['value']:g} 次，{right['date'][5:].replace('-', '/')} {right['value']:g} 次，{diff}"
            proxy = dict(action, followup=prior, followup_condition_changes=prior["execution_differences"])
            note = execution_note(proxy, dated=True)
            return (revision + "。" if revision else "上次签发后暂无新实绩。") + detail + "。" + note
    return revision


def _update_action(action, previous, fact, known, case, index):
    """Compare original identities, separately retaining corrections and later work."""
    prior = action["prior_observation"]
    baseline = prior["baseline"]
    earlier = (previous or {}).get("points", ())
    points = sorted((fact or {}).get("points", ()), key=lambda p: instant(p["occurred_at"]))
    old = next((p for p in earlier if p["id"] == baseline["id"] and p["revision"] == baseline["revision"]), None)
    anchor = next((p for p in points if p["id"] == baseline["id"]), None)
    # A correction to load or position moves the same original to another
    # series. Preserve that revision as a receipt, never as a substitute anchor.
    revised = anchor
    if not anchor:
        matching = [p for other in case.get("descriptive_facts", ()) for p in other["points"]
                    if p["id"] == baseline["id"]]
        if len(matching) == 1:
            revised = matching[0]
    if revised and revised["revision"] != baseline["revision"]:
        action["baseline_revision_change"] = {"previous": _point_ref(old or baseline), "current": _point_ref(revised)}
    origin = (old or baseline).get("occurred_at")
    prior["timezone"] = case["scope"].get("timezone")
    # Check chronology before selecting a load, equipment or protocol. A
    # second side or a different set position is an independent task.
    side = (action.get("comparison_condition") or {}).get("side")
    # Older facts bind the set position in the signed condition key and
    # action only. A different key must supply its own explicit position.
    def same_position(other):
        position = other.get("set_position")
        if position is None and other["condition_key"] == action["condition_key"]:
            position = action["set_position"]
        return position is not None and position == action["set_position"]

    peers = sorted((p for other in case.get("descriptive_facts", ())
                    if other["exercise_id"] == action["exercise_id"] and same_position(other)
                    for p in other["points"] if (p.get("condition") or {}).get("side") == side),
                   key=lambda p: instant(p["occurred_at"]))
    later = [p for p in peers if origin and instant(p["occurred_at"]) > instant(origin)]
    new = [p for p in later if p["id"] not in known]
    # Keep the cutoff and the actual signature separate. A refreshed closed
    # month still folds late entries into that month's history, but a later
    # period must not count a workout before publication as a retest.
    scope = case["scope"]
    issued = instant(prior["issued_at"]) if prior.get("issued_at") else None
    if (scope["kind"] != "pretraining" and index.get("observed_end")
            and instant(index["observed_end"]) < instant(_observed_end(scope))):
        # Reprinting a still-open question preserves its first signature.
        # A changed anchor/revision starts a different question. A signature
        # after the current cutoff can supply context, never a prior retest.
        question = prior.get("origin") or {}
        if not _same_fields(question.get("baseline") or {}, baseline, ("id", "revision")):
            question = {}
        publication = question.get("issued_at") or index.get("report_created_at")
        issued = history_instant(publication)
        if issued is None:
            issued = instant(scope["cutoff_time"])
        else:
            prior["issued_at"] = publication
    if issued:
        # A newly visible old workout belongs in history, never among retests.
        # In a pretraining → next-session chain the first work set may begin
        # after its own session was opened, so use its actual occurrence.
        starts = case.get("_training_starts", {})
        additions = [p for p in new if instant(p["occurred_at"]) <= issued or
                     (index.get("report_created_at") and
                      (start := starts.get(str(p["session_id"])) or p.get("session_started_at"))
                      and instant(start) <= issued)]
        if not new and scope["kind"] == "week":
            # An older, newly visible set cannot replace the signed anchor.
            additions = [p for p in points if p["id"] not in known and p.get("available_at")
                         and instant(p["available_at"]) > instant(prior["cutoff_time"])
                         and instant(p["occurred_at"]) <= issued]
        if additions:
            action["historical_additions"] = [_point_ref(p) for p in additions]
            new = [p for p in new if p not in additions]
    ambiguous = ambiguity(peers)
    if new:
        action["new_actuals"] = [_point_ref(p) for p in new]
        if ambiguous.get(new[-1]["id"]) != "ambiguous_time":
            action["latest_actual"] = action["new_actuals"][-1]

    def restart_at(candidate):
        # Peers include other loads and equipment so that intervening records
        # can break a sequence. Only this fact can restart its own question.
        if (_record_status(candidate, ambiguous) == "eligible"
                and candidate in points and observation_condition_key(candidate) == action["condition_key"]):
            action["restart"] = _point_ref(candidate)

    # Only points already in the same target and condition can be anchors.
    # A moved/deleted group must not silently fall back to a nearby original.
    if not anchor or not old:
        unscheduled = case["scope"]["kind"] == "pretraining" and action["plan_status"] == "not_scheduled"
        action["status"] = "awaiting_observation" if unscheduled else "baseline_not_in_current_evidence"
        action["baseline"] = baseline
        if not unscheduled:
            if new:
                restart_at(new[-1])
            action["baseline_issue"] = "moved_out" if any(
                row["set_uuid"] == baseline["id"] and row["change_kind"] == "moved_out"
                for row in case.get("target_attribution_changes", ())
            ) else "not_visible_under_original_conditions"
        return
    eligibility = _record_status(anchor, ambiguous)
    if (eligibility == "ineligible" or not _matches_signed(old, anchor, recheck=True)
            or (baseline["revision"] == anchor["revision"] and baseline["value"] != anchor["value"])):
        action.update(status="baseline_ineligible", baseline=baseline)
        if new:
            restart_at(new[-1])
        return
    # Already published groups constrain a comparison even if only the final
    # actual is newly visible. Never join around an omitted or withdrawn group.
    path = [anchor, *later]
    missing = {p["id"] for p in earlier if instant(p["occurred_at"]) > instant(origin)} - {p["id"] for p in later}
    interrupted = bool(missing) or any(not _adjacent(a, b) for a, b in zip(path, later))
    # A correction can replace the measurement only after eligibility checks.
    action["baseline"] = action.get("baseline_revision_change", {}).get("current", baseline)
    if any(p["id"] in known and p["revision"] != known[p["id"]]["revision"] for p in later) or missing:
        _receipt_changes(action, earlier, case, ambiguous, anchor)
    if not new:
        action["status"] = "awaiting_observation"
        # The preceding report may already contain a newer set that did
        # not replace its baseline. Show it as a receipt, not a new retest.
        if (later and not action.get("historical_additions")
                and not action.get("baseline_revision_change") and eligibility == "eligible"):
            latest = later[-1]
            rechecked = {c["current"]["id"] for c in action.get("receipt_revisions", ()) if c["same_conditions"]}
            if not interrupted and all(
                    _same_fields(anchor, p, _IDENTITY) and _record_status(p, ambiguous) == "eligible"
                    and p["id"] in known and _record_status(known[p["id"]], {}) == "eligible"
                    and (_same_receipt(known[p["id"]], p) or p["id"] in rechecked) for p in later):
                fields = _execution_changes(anchor, later)
                if fields:
                    prior["separate_actual"] = _point_ref(latest)
                    prior["execution_differences"] = fields
                    prior["missing_start"] = prior_work_unknown(*path)
                    prior["from_ref"] = _point_ref(anchor)
                    prior["history"] = [_point_ref(p) for p in later]
                    prior["recent"] = _recent(path, ambiguous)
        if (scope["kind"] in {"week", "pretraining"} and eligibility == "eligible" and not later
                and not action.get("baseline_revision_change") and not prior.get("retired_baseline")):
            if before := _previous_record(anchor, peers, ambiguous, earlier):
                prior["preceding_record"] = before
        return
    # Never erase an interrupted sequence by filtering out a backfill.
    if action.get("historical_additions") or interrupted:
        action["status"] = "incompatible_conditions"
        action["interrupted"] = True
        restart_at(new[-1])
        return
    intervening = [p for p in later if not _same_fields(anchor, p, _IDENTITY)]
    if intervening:
        action["status"] = "incompatible_conditions"
        last = later[-1]
        if not _same_fields(anchor, last, _IDENTITY):
            return
        action["interrupted"] = True
        # An already signed separate condition can retain the references
        # for the original question. It never establishes an adjacent pair.
        trace = (*_IDENTITY, *_EXECUTION, "session_id", "session_exercise_id", "occurred_at", "revision", "value")
        if (last["id"] in known or any(p["id"] not in known or not _same_fields(known[p["id"]], p, trace)
                or _record_status(p, ambiguous) == "ineligible" or _record_status(known[p["id"]], ambiguous) == "ineligible"
                for p in intervening)):
            restart_at(last)
            return
    statuses = [_record_status(p, ambiguous) for p in later]
    if "ineligible" in statuses or any(not _same_fields(anchor, point, _IDENTITY) for point in new):
        action["status"] = "new_record_ineligible"
        restart_at(later[-1])
        return
    last = later[-1]
    changes = _execution_changes(anchor, later)
    result = {"record_ids": [p["id"] for p in new], "from_date": anchor["date"], "to_date": last["date"],
              "before": anchor["value"], "after": last["value"], "first_new_ref": new[0]["id"],
              "points": action.pop("new_actuals"), "from_ref": _point_ref(anchor),
              "history": [_point_ref(p) for p in later], "recent": _recent(path, ambiguous),
              "late_arrivals": [p["id"] for p in new if instant(p["occurred_at"]) < instant(index["observed_end"])]}
    result["missing_start"] = prior_work_unknown(*path)
    action["followup"] = result
    if intervening:
        result["intervening_actuals"] = [_point_ref(p) for p in intervening]
        action.update(status="descriptive_difference", baseline=_point_ref(last))
        return
    if changes:
        action.update(status="observed_under_changed_conditions", followup_condition_changes=changes)
        return
    action["baseline"] = _point_ref(last)
    if eligibility == "descriptive" or "descriptive" in statuses:
        action["status"] = "descriptive_difference"
        return
    delta = last["value"] - anchor["value"]
    action["status"] = "observed_rise" if delta > 0 else "observed_fall" if delta < 0 else "observed_level"
    if action["status"] == "observed_level":
        higher = _prior_higher_record(earlier, _recent(peers, ambiguous), last)
        if higher:
            result["prior_higher_record"] = higher
    if before := _previous_record(anchor, peers, ambiguous, earlier):
        result["preceding_record"] = before


def _previous_record(anchor, peers, ambiguous, earlier):
    """A reversal needs the unchanged, eligible group immediately before the anchor."""
    prior_points = [p for p in peers if instant(p["occurred_at"]) < instant(anchor["occurred_at"])]
    if prior_points:
        before = prior_points[-1]
        if (_record_status(before, ambiguous) == "eligible" and _adjacent(before, anchor)
                and not prior_work_unknown(anchor, before)
                and _same_fields(anchor, before, (*_IDENTITY, *_EXECUTION))
                and any(p["id"] == before["id"] and p.get("comparison_eligible")
                        and _matches_signed(p, before) for p in earlier)):
            return _point_ref(before)
    return None


def execution_change(action):
    """A missing measurement cannot establish a different execution."""
    changes = action["followup_condition_changes"]
    followup = action["followup"]
    labels = {"exercise_position": "动作顺序", "prior_completed_work_sets": "前序工作组数",
              "rest_seconds": "休息", "rest_recorded_method": "休息记录方式",
              "rir": "自报余力", "rir_interval": "自报余力", "rir_qualifier": "自报余力"}
    origin = followup.get("from_ref") or (action.get("prior_observation") or {}).get("baseline") or {}
    points = [origin, *(followup.get("history") or followup["points"])]
    fields = [field for field in labels if field in changes
              and not (field == "rest_recorded_method" and "rest_seconds" in changes)]
    missing = any(p.get(field) is None for field in fields for p in points)
    return "和".join(dict.fromkeys(labels[field] for field in fields)), "待确认" if missing else "已变"


def followup_reading(action):
    """One signed-evidence interpretation for the report and next-session views."""
    prior = action.get("prior_observation")
    if not prior:
        return ""
    old = prior["baseline"]
    unit = {"repetitions": "次", "s": "秒", "m": "米"}.get(old.get("unit"), old.get("unit") or "")
    exercise = action.get("display_exercise") or action["exercise"]
    if exercise == f"{action['exercise']}（第 {action['set_position']} 组）":
        exercise = action["exercise"]
    prefix = f"{exercise}第 {action['set_position']} 个工作组，"
    if prior.get("retired_baseline"):
        prefix += "旧记录不参与这次比较，另从新起点核对。"
    current = (action.get("baseline_revision_change") or {}).get("current")
    if current:
        previous = action["baseline_revision_change"]["previous"]
        if previous.get("load") is not None and current.get("load") is not None and not _same_fields(
                previous, current, ("load", "load_unit", "load_basis")):
            from healthzip.analytics.report_observations import load_label

            first_load, revised_load = (load_label(p["load"], p.get("load_unit"), p.get("load_basis"))
                                        for p in (previous, current))
            prefix += f"原组负荷从{first_load}订正为{revised_load}。"
        earlier = f" {old['value']:g} {unit}的" if old.get("value") is not None else ""
        prefix += f"上次{earlier}记录已订正"
        prefix += f"为 {current['value']:g} {unit}。" if current.get("value") != old["value"] and current.get("value") is not None else "。"
    status = action["status"]
    if status in {"baseline_ineligible", "baseline_not_in_current_evidence", "new_record_ineligible"}:
        if status == "baseline_not_in_current_evidence":
            reason = "上次原组已移出本部位" if action.get("baseline_issue") == "moved_out" else "本版找不到同条件下的上次原组"
        elif status == "baseline_ineligible":
            reason = ("上次有不适或动作质量限制" if "pain_or_quality_restriction" in (current or old).get("limitations", ())
                      else "上次原组的比较条件不再成立")
        else:
            reason = "原组之后有资格受限或顺序不明的组"
        text = prefix + reason + "，不能直接比较。"
        actual = action.get("latest_actual")
        if actual and actual.get("value") is not None:
            text += f"这次 {actual['date']} 记录为 {actual['value']:g} {unit}。"
        if action.get("restart"):
            return text + "这条实绩另作观察起点，旧问题仍不能判定。"
        return text + "下次先核对原组与执行条件。"
    followup = action.get("followup")
    if not followup:
        if receipt := previous_result(action):
            return prefix + receipt + "。"
        if action.get("historical_additions"):
            return prefix + "签发前的训练仅作历史。另核对实际先后和条件，不作跟进判断。"
        if action.get("interrupted"):
            return prefix + "中途更换过条件，不跨段判升降。回到原条件后另行观察。"
        if action.get("stopped_refs"):
            return prefix + "有中止尝试，没有新完成组，暂不更新原判断。"
        return prefix + ("新条件另记，原条件仍待观察。" if status == "incompatible_conditions" else
                         "还没有新记录，仍待观察。")
    if receipt := receipt_note(action):
        prefix += receipt + "。"
    points = followup.get("history") or followup["points"]
    values = [followup["before"], *(p["value"] for p in points)]
    if followup["late_arrivals"]:
        if set(followup["record_ids"]) == set(followup["late_arrivals"]):
            return prefix + "旧训练补录只更新历史，不是签发后的新训练。"
        prefix += "含事后补录，按实际训练时间核对。"
    if followup.get("intervening_actuals"):
        return (prefix + f"上次同条件 {followup['from_date']} 记录 {values[0]:g} {unit}，"
                f"这次 {followup['to_date']} 记录 {values[-1]:g} {unit}。中途更换过条件，不跨段判升降。")
    text = prefix + f"{followup['from_date']} 至 {followup['to_date']}，" + "→".join(f"{v:g}" for v in values) + f" {unit}。"
    if status == "observed_under_changed_conditions":
        if followup.get("history"):
            from .observation_execution import execution_note, next_check

            if {"exercise_position", "prior_completed_work_sets"}.intersection(action["followup_condition_changes"]):
                text = (prefix + f"原组 {followup['from_date']} 记录 {values[0]:g} {unit}，"
                        f"末次 {followup['to_date']} 记录 {values[-1]:g} {unit}。")
            from .observation_execution import record_delta
            if diff := record_delta(*[followup["from_ref"], *points][-2:]):
                text += diff + "。"
            return text + execution_note(action, detail=True) + "。" + next_check(action) + "。"
        cause, state = execution_change(action)
        return text + f"{cause}{state}，不直接更新原条件走势。下次记录{cause}，再看表现能否重现，单次变化不能确认原因。"
    if status == "descriptive_difference":
        return text + "可核对记录值。严格复测还需核对执行和休息约定。"
    delta = values[-1] - values[-2]
    if len(values) > 2:
        return text + ("末次减少" if delta < 0 else "末次增加" if delta > 0 else "最近两次相同") + "，继续分场观察。"
    if higher := followup.get("prior_higher_record"):
        return text + f"未再减少，仍低于 {higher['date']} 原组的实际 {higher['value']:g} {unit}，这个高点不是恢复门槛或计划目标。"
    if delta == 0:
        return text + "这次记录未变，继续看下一场能否保持。"
    prior_value = (followup.get("preceding_record") or {}).get("value")
    if not prior.get("retired_baseline") and prior_value is not None and prior_value > values[0]:
        return text + ("这次回升削弱了继续下降的判断，一次变化还不能确认恢复。" if delta > 0
                       else "又一次减少，先核对实际休息、动作执行和练前状态。")
    return text + ("这次增加" if delta > 0 else "这次减少") + "，下次在相同条件下看是否重现。"


def _matching_prefix(before, after, records):
    """Match saved positions, without inferring what had finished at group start."""
    position = before.get("set_position")
    if not position or position < 2 or before.get("unit") != "repetitions":
        return ""
    def prefix(endpoint):
        return sorted((point for point in records if
                       point["session_id"] == endpoint["session_id"]
                       and point["session_exercise_id"] == endpoint["session_exercise_id"]
                       and point.get("set_position") and point["set_position"] < position),
                      key=lambda point: point["set_position"])

    left, right = prefix(before), prefix(after)
    if len(left) != position - 1 or len(left) != len(right):
        return ""
    for i, (a, b) in enumerate(zip(left, right), 1):
        if (a["set_position"] != i or a["value"] is None or not _same_fields(a, b, (*_IDENTITY, "value"))
                or not all(p["comparison_eligible"] and p["unit"] == "repetitions" for p in (a, b))):
            return ""
    values = "、".join(f"{p['value']:g}" for p in left)
    return f"两次前 {len(left)} 组记录值相同，均为 {values} 次。"


def _first_only(before, records, prior):
    fresh = [p for p in records if p["phase"] == "in_period"
             and instant(p["occurred_at"]) > instant(prior.get("issued_at") or prior["cutoff_time"])]
    same = [p for p in fresh if p["exercise_id"] == before["exercise_id"]]
    if (len(same) != 1 or same[0].get("set_position") != 1 or same[0].get("value") is None
            or not same[0]["comparison_eligible"] or same[0].get("unit") != before.get("unit")):
        return None
    absent = list(dict.fromkeys(p["exercise"] for p in records
                  if p["session_id"] == before["session_id"] and
                  p["exercise_id"] not in {x["exercise_id"] for x in fresh}))
    return same[0], "、".join(absent) + "本次未记录。" if absent else ""


def focused_followup(actions, inventory):
    """One prior question, with its original publications and observed endpoints.

    A tied set of questions, a new condition, a disputed identity or an
    interruption stays with the existing per-task readings, never an arbitrary
    single headline. A partial session does not substitute a different set.
    """
    from .observation_execution import execution_note, next_check, record_delta
    from .report_reading import outcome_unit_label

    records = inventory if isinstance(inventory, dict) else {p["id"]: p for p in inventory}
    linked = []
    for action in actions:
        prior = action.get("prior_observation") or {}
        if not prior.get("was_focus") or prior.get("retired_baseline"):
            continue
        before = records.get(prior["baseline"]["id"])
        if before and before.get("phase") != "in_period" and before.get("value") is not None:
            linked.append((action, prior, before))
    # The selected report is already ranked by observation horizon and
    # visibility. A different focus in an earlier month or week is useful
    # history, but not a tie with this report's explicit next action.
    selected = [item for item in linked if any(s["was_focus"] and s["source_id"] == item[1]["source_id"]
                                               for s in item[1]["sources"])]
    linked = selected or linked
    if len(linked) != 1:
        return None
    action, prior, before = linked[0]
    # Keep simultaneous independent tasks and their own evidence links in
    # the multi-action reading. A single card cannot stand in for both.
    if any(p["exercise_id"] != action["exercise_id"] and p["phase"] == "in_period"
           for p in records.values()):
        return None
    pair = action.get("followup")
    if (not action.get("set_position") or action.get("interrupted") or action.get("historical_additions")
            or action.get("stopped_refs") or not before["comparison_eligible"]):
        return None
    unit = outcome_unit_label(before["unit"])
    name = f"{action['exercise']}第 {action['set_position']} 组"
    old = f"{before['date'][5:].replace('-', '/')} {before['value']:g} {unit}"
    if action.get("baseline_revision_change"):
        old = f"{before['date'][5:].replace('-', '/')} 原签发 {prior['baseline']['value']:g} {unit}，订正为 {before['value']:g} {unit}"
    refs = [before["id"]]
    after = None
    difference = ""
    resolution = ""
    receipt = previous_result(action) if not pair else ""
    if receipt and (latest := prior.get("separate_actual")) and latest["id"] in records:
        after = records[latest["id"]]
        if after.get("phase") != "in_period" or not _same_fields(after, latest, ("revision", "value")):
            return None
        refs.append(after["id"])
        title = f"上次关注的{name}，{receipt.split('。')[0]}。"
        reason = receipt.partition("。")[2].rstrip("。") + "。" + _matching_prefix(before, after, records.values())
        difference = record_delta(before, after) if len(prior["history"]) == 1 else ""
        resolution = "同条件走势仍待核对"
        suggestion = f"计划允许时，{name}继续记录组前执行情况、实际休息和完成次数。"
    elif pair and not pair.get("late_arrivals") and len(pair["history"]) == 1:
        after = records.get(pair["history"][0]["id"])
        if not after or after["phase"] != "in_period" or not after["comparison_eligible"]:
            return None
        refs.append(after["id"])
        day = after["date"][5:].replace("-", "/")
        title = f"上次关注的{name}，{old}，{day} 记录 {after['value']:g} {unit}。"
        reason = _matching_prefix(before, after, records.values())
        difference = record_delta(before, after)
        if difference:
            title = title[:-1] + "，" + difference + "。"
        if action["status"] == "observed_under_changed_conditions":
            resolution = "执行条件未核实，不能确认同条件走势"
            if not {"exercise_position", "prior_completed_work_sets"}.intersection(action["followup_condition_changes"]):
                delta = pair["after"] - pair["before"]
                if delta:
                    reason += f"实记比上次{'多' if delta > 0 else '少'} {abs(delta):g} {unit}。"
            reason += execution_note(action) + "。"
            check = next_check(action)
            if pair.get("missing_start"):
                # Reference the reported value, never treat it as a new goal.
                check = "留意组前已完成哪些工作组，记下实际休息和次数，" + (
                    "再看这次记录能否重现" if pair["after"] >= pair["before"] else "再看次数偏低是否重复")
        elif action["status"] in {"observed_rise", "observed_level", "observed_fall"}:
            note = execution_note(action)
            if note:
                reason += note + "。"
            check = "下次按相同条件再看能否保持" if pair["after"] >= pair["before"] else "下次核对实际休息，看回落是否重复"
            previous = (pair.get("preceding_record") or {}).get("value")
            if previous is not None and previous > pair["before"]:
                resolution = {"observed_rise": "这次回升削弱了继续下降的判断，单次变化不能确认恢复。",
                              "observed_fall": "本次继续减少，支持此前回落的观察。",
                              "observed_level": "这次未再减少，尚未看到回升。"}[action["status"]]
            reason += resolution or {"observed_rise": "这次记录增加，单次变化不能确认恢复。",
                       "observed_level": "这次记录未变，继续分场观察。",
                       "observed_fall": "这次记录减少，继续分场观察。"}[action["status"]]
        else:
            return None
        suggestion = f"计划允许时，{name}，{check}。"
    elif (not pair and action["status"] == "awaiting_observation" and action["set_position"] > 1
          and (partial := _first_only(before, records.values(), prior))):
        first, absent = partial
        if any(other["exercise_id"] == first["exercise_id"] and other["set_position"] == 1
               and other["status"] in {"observed_level", "observed_rise", "observed_fall"} for other in actions):
            # A separately qualified first-set comparison has its own
            # actionable reading. Keep its links and the pending set there.
            return None
        title = f"上次关注的{name}，{old}，本次尚无新记录。"
        reason = f"{first['date'][5:].replace('-', '/')} 首组已记 {first['value']:g} {unit}，不能替第 {action['set_position']} 组作答。" + absent
        suggestion = f"下次计划有{name}时再看，无需补练。"
    else:
        return None
    origin = prior.get("origin") or {}
    revisit = ""
    origin_refs = []
    preceding = origin.get("preceding_record")
    if (preceding and _same_fields(origin["baseline"], before, ("id", "revision", "value"))
            and not action.get("baseline_revision_change")
            and preceding["value"] > before["value"]
            and preceding.get("unit") == before.get("unit") == "repetitions"):
        # Phrase the old decline as a signed observation. The next check
        # only uses it if its originals are still the same revisions today.
        earlier = records.get(preceding["id"])
        if (earlier and _matches_signed(origin["baseline"], before)
                and before.get("previous_actual_ref") == earlier["id"]
                and earlier.get("session_id") != before.get("session_id")
                and _previous_record(before, [earlier], {}, [preceding])):
            # Link the signed decline separately from the latest two actuals.
            # Rechecking both revisions also rejects a moved/replaced predecessor.
            origin_refs = [earlier["id"], before["id"]]
            reason = (f"此前从 {preceding['date'][5:].replace('-', '/')} 的 {preceding['value']:g} 次"
                      f"降到 {before['value']:g} 次。" + reason)
            if action["status"] in {"observed_under_changed_conditions", "awaiting_observation"}:
                revisit = "同条件下回升会削弱此前回落的判断，再降则支持它。"
    return {"title": title, "reason": reason, "action": suggestion,
            "record_change": difference, "resolution": resolution, "revisit": revisit,
            "origin": prior.get("origin"), "origin_refs": origin_refs, "refs": refs, "sources": prior["sources"],
            "series_id": action["series_id"], "position": action["set_position"], "exercise_id": action["exercise_id"],
            "before": before["value"], "after": after["value"] if after else None, "status": action["status"]}
