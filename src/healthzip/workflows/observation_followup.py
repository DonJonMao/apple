"""Update pending observations using new actuals, preserving old signed facts."""
from __future__ import annotations

import json
from collections import Counter
from copy import deepcopy

from healthzip.science.contracts import canonical_hash, instant

INDEX_VERSION = "report-observation-index-2"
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
            **({"details_ref": reference} if reference else {})}


def report_observation_index(entries, references):
    return {"version": INDEX_VERSION, "entries": [observation_entry_index(
            entry, reference if isinstance(reference, dict) and "$frozen_object" in reference else None)
            for entry, reference in zip(entries, references, strict=True) if entry.get("observation_actions")]}


def _compatible(index, case):
    when = index.get("cutoff_time")
    observed_end, current_end = index.get("observed_end") or when, _observed_end(case["scope"])
    return bool(index.get("action_count") and index.get("target_id") == case["target_id"] and when
                and instant(when) < instant(case["scope"]["cutoff_time"])
                and observed_end and current_end and instant(observed_end) <= instant(current_end)
                and (not index.get("available_at") or instant(index["available_at"]) <= instant(case["scope"]["cutoff_time"]))
                and (case["scope"]["kind"] != "pretraining" or not index.get("report_created_at")
                     or instant(index["report_created_at"]) <= instant(case["scope"]["cutoff_time"]))
                and index.get("timezone") == case["scope"].get("timezone")
                and index.get("outcomes") == sorted(case.get("outcomes") or ())
                and index.get("goal_domains") == [list(item) for item in _goal_domains(case.get("attribution"))]
                and index.get("context_fingerprint") == canonical_hash(case["scope"]["observation_context"]))


def _candidate_rank(index):
    # Equal business/cutoff identities keep the existing newest-row tie order.
    # Publication time remains a separate pretraining visibility gate.
    return instant(index.get("observed_end") or index["cutoff_time"]), instant(index["cutoff_time"])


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
        COALESCE(json_extract(header_payload,'$.multi_period.window.source_filter'),
                 json_extract(header_payload,'$.reading_view.window.source_filter')) AS source_filter,
        json_extract(header_payload,'$.declaration.context_id') AS context_id
      FROM members WHERE json_array_length(entry,'$.observation_actions')>0""", (user_id, identity))
    for row in rows:
        entry = {"target_id": row["target_id"], "scope": json.loads(row["scope"] or "{}"),
                 "outcomes": json.loads(row["outcomes"] or "[]"),
                 "attribution": json.loads(row["attribution"] or "{}")}
        fallback = (_context({"source_filter": json.loads(row["source_filter"])}, row["context_id"])
                    if row["source_filter"] is not None else None)
        yield observation_entry_index(entry, json.loads(row["reference"]) if row["reference"] else None,
                                      fallback_context=fallback, action_count=row["action_count"])


def _report_candidates(repo, *, user_id="local"):
    cursor = repo.conn.execute("SELECT report_id,created_at,json_extract(payload_json,'$.observation_index') AS observation_index "
        "FROM joint_period_report WHERE user_id=? AND json_valid(payload_json) "
        "AND json_extract(payload_json,'$.period') IN ('week','month') ORDER BY rowid DESC", (user_id,))
    while batch := cursor.fetchmany(_PAGE_SIZE):
        for row in batch:
            index = json.loads(row["observation_index"]) if row["observation_index"] else None
            entries = (index["entries"] if index and index.get("version") == INDEX_VERSION else
                       _legacy_report_indexes(repo, row["report_id"], user_id=user_id))
            for entry in entries:
                # Evidence can predate publication. Only a retrospective report
                # may use an observation that had not yet been signed at cutoff.
                yield row["report_id"], {**entry, "report_created_at": row["created_at"]}


def _session_candidates(repo, cases, *, user_id="local"):
    """Read eligible pretraining headers without the historical global top 12."""
    from healthzip.training.session_review import _ISSUE, _KIND

    cutoff = max((case["scope"]["cutoff_time"] for case in cases), key=instant)
    cursor = repo.conn.execute("""SELECT event.event_id,event.recorded_at,member.key AS member_index,
        json_extract(member.value,'$.target_id') AS target_id,
        json_extract(member.value,'$.scope') AS scope,json_extract(member.value,'$.outcomes') AS outcomes,
        json_extract(member.value,'$.attribution') AS attribution,
        json_array_length(member.value,'$.observation_actions') AS action_count
        FROM training_event AS event,json_each(event.result_json,'$.review.muscle_judgments') AS member
        WHERE event.user_id=? AND event.entity_type=? AND event.action=? AND event.status='applied'
          AND json_extract(event.result_json,'$.status')='ready'
          AND julianday(event.recorded_at)<=julianday(?)+0.001/86400
          AND json_extract(member.value,'$.target_id') IN (SELECT value FROM json_each(?))
          AND json_array_length(member.value,'$.observation_actions')>0
        ORDER BY event.rowid DESC""", (user_id, _KIND, _ISSUE, cutoff, json.dumps(sorted({c["target_id"] for c in cases}))))
    while batch := cursor.fetchmany(_PAGE_SIZE):
        for row in batch:
            if instant(row["recorded_at"]) > instant(cutoff):
                continue
            entry = {"target_id": row["target_id"], "scope": json.loads(row["scope"] or "{}"),
                     "outcomes": json.loads(row["outcomes"] or "[]"),
                     "attribution": json.loads(row["attribution"] or "{}")}
            yield row["event_id"], {**observation_entry_index(entry, action_count=row["action_count"]),
                                     "available_at": row["recorded_at"], "member_index": row["member_index"]}


def _read_selected(repo, kind, identity, index, *, user_id="local"):
    from .report_objects import read_muscle_judgment

    if kind == "pretraining":
        from healthzip.training.session_review import read_judgment_member

        return read_judgment_member(repo, identity, index["target_id"], user_id=user_id)
    if index.get("details_ref"):
        header = {"muscle_judgments": [{"target_id": index["target_id"], "details_ref": index["details_ref"]}]}
    else:
        from .report_catalog import _report_header

        header = _report_header(repo, identity, user_id)
    if user_id != "local":
        from .report_objects import read_object

        member = next((entry for entry in header.get("muscle_judgments", ())
                       if entry.get("target_id") == index["target_id"]), None)
        return read_object(repo, member["details_ref"], user_id=user_id) if member and member.get("details_ref") else member
    return read_muscle_judgment(repo, header, index["target_id"])


def _prior_higher_record(earlier, current, latest):
    """Retain a still-valid original as context, never a recovery threshold."""
    live = {(point["id"], point["revision"]): point for point in current}
    sessions = Counter(point["session_id"] for point in current)
    fields = ("exercise_id", "set_position", "condition", "load", "load_unit", "load_basis", "mode", "unit",
              "exercise_position", "prior_completed_work_sets", "rir", "rir_interval", "rest_seconds")
    candidates = [point for point in earlier if (point["id"], point["revision"]) in live
                  and point.get("comparison_eligible") and point.get("value") is not None
                  and live[point["id"], point["revision"]].get("comparison_eligible")
                  and point["value"] > latest["value"] and point["session_id"] != latest["session_id"]
                  and sessions[point["session_id"]] == sessions[latest["session_id"]] == 1
                  and instant(point["occurred_at"]) < instant(latest["occurred_at"])
                  and all(point.get(field) == latest.get(field) for field in fields)]
    if not candidates:
        return None
    point = max(candidates, key=lambda item: (item["value"], instant(item["occurred_at"]), item["id"]))
    return {key: point.get(key) for key in ("id", "revision", "date", "occurred_at", "value", "unit", "session_id",
                                          *fields)}


def bind_observation_followups(repo, cases, *, selection=None, context_id=None, user_id="local"):
    from healthzip.analytics.report_observations import bind_action_plan

    if not cases:
        return
    for case in cases:
        case["scope"]["observation_context"] = _context(selection, context_id)
    prior = {}
    by_target = {}
    for number, case in enumerate(cases):
        by_target.setdefault(case["target_id"], []).append((number, case))

    def consider(kind, candidates):
        for identity, index in candidates:
            for number, case in by_target.get(index.get("target_id"), ()):
                # Selecting an older report month later must not displace an
                # observation with a more recent business/evidence horizon.
                # For the same horizon, later-visible revisions remain useful.
                if _compatible(index, case) and (number not in prior or _candidate_rank(index) > _candidate_rank(prior[number][2])):
                    prior[number] = kind, identity, index

    consider("report", _report_candidates(repo, user_id=user_id))
    if any(case["scope"]["kind"] == "pretraining" for case in cases):
        consider("pretraining", _session_candidates(repo, cases, user_id=user_id))
    for number, case in enumerate(cases):
        if number not in prior:
            continue
        kind, identity, index = prior[number]
        previous = _read_selected(repo, kind, identity, index, user_id=user_id)
        if previous is None:
            continue
        when = index["cutoff_time"]
        current = {a["condition_key"]: a for a in case.get("observation_actions", ())}
        facts = {f["condition_key"]: f for f in case.get("descriptive_facts", ())}
        for original in previous["observation_actions"]:
            key = original["condition_key"]
            fact = facts.get(key)
            action = deepcopy(current.get(key) or original)
            action.pop("followup", None)
            action.pop("baseline_revision_change", None)
            action.pop("followup_condition_changes", None)
            bind_action_plan(action, case.get("plan") or [])
            action["prior_observation"] = {"source_id": identity, "cutoff_time": when,
                                           "id": original["id"], "baseline": original["baseline"]}
            earlier = [p for f in previous.get("descriptive_facts", ()) if f["condition_key"] == key for p in f["points"]]
            known = {(p["id"], p["revision"]) for p in earlier}
            anchor = next((p for p in earlier if p["id"] == original["baseline"]["id"]), None)
            baseline_time = anchor["occurred_at"] if anchor else original["baseline"]["date"] + "T23:59:59+00:00"
            revised = next((p for p in (fact or {}).get("points", ())
                            if p["id"] == original["baseline"]["id"]
                            and p["revision"] != original["baseline"]["revision"]), None)
            comparison_base = original["baseline"]
            baseline_present = any(p["id"] == original["baseline"]["id"] for p in (fact or {}).get("points", ()))
            if revised:
                comparison_base = {k: revised.get(k) for k in ("id", "revision", "date", "value", "unit", "session_id",
                                                            "exercise_position", "prior_completed_work_sets", "rir", "rir_interval", "rest_seconds")}
                action["baseline_revision_change"] = {"previous": original["baseline"], "current": comparison_base}
            new = [p for p in (fact or {}).get("points", ()) if (p["id"], p["revision"]) not in known
                   and instant(p["occurred_at"]) > instant(baseline_time)
                   and p.get("comparison_eligible") and p["id"] != original["baseline"]["id"]]
            if new and baseline_present:
                first, last = new[0], new[-1]
                delta = last["value"] - comparison_base["value"]
                action["status"] = "observed_rise" if delta > 0 else "observed_fall" if delta < 0 else "observed_level"
                changed_conditions = [field for field in ("exercise_position", "prior_completed_work_sets", "rir", "rir_interval", "rest_seconds")
                                      if comparison_base.get(field) is not None and any(p.get(field) is not None
                                          and comparison_base[field] != p[field] for p in new)]
                if changed_conditions:
                    action["status"] = "observed_under_changed_conditions"
                    action["followup_condition_changes"] = changed_conditions
                action["followup"] = {"record_ids": [p["id"] for p in new], "from_date": original["baseline"]["date"],
                                       "to_date": last["date"], "before": comparison_base["value"],
                                       "after": last["value"], "first_new_ref": first["id"]}
                if action["status"] == "observed_level":
                    higher = _prior_higher_record(earlier, fact["points"], last)
                    if higher:
                        action["followup"]["prior_higher_record"] = higher
            else:
                same_exercise = any(f["exercise_id"] == original["exercise_id"] for f in case.get("descriptive_facts", ()))
                action["status"] = "awaiting_observation" if fact or not same_exercise else "incompatible_conditions"
                if not baseline_present and (fact or (not same_exercise and case["scope"]["kind"] != "pretraining")):
                    action["status"] = "baseline_not_in_current_evidence"
                else:
                    action["baseline"] = comparison_base
            current[key] = action
        case["observation_actions"] = list(current.values())

