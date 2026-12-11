"""Update pending observations using new actuals, preserving old signed facts."""
from __future__ import annotations

import json
from copy import deepcopy

from healthzip.science.contracts import canonical_hash, instant

INDEX_VERSION = "report-observation-index-1"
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


def observation_entry_index(entry, reference=None, *, fallback_context=None, action_count=None):
    """Small immutable eligibility metadata, never a second observation store."""
    scope = entry.get("scope") or {}
    context = scope.get("observation_context", fallback_context)
    return {"target_id": entry.get("target_id"), "cutoff_time": scope.get("cutoff_time"),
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
    return bool(index.get("action_count") and index.get("target_id") == case["target_id"] and when
                and instant(when) < instant(case["scope"]["cutoff_time"])
                and (not index.get("available_at") or instant(index["available_at"]) <= instant(case["scope"]["cutoff_time"]))
                and index.get("timezone") == case["scope"].get("timezone")
                and index.get("outcomes") == sorted(case.get("outcomes") or ())
                and index.get("goal_domains") == [list(item) for item in _goal_domains(case.get("attribution"))]
                and index.get("context_fingerprint") == canonical_hash(case["scope"]["observation_context"]))


def _legacy_report_indexes(repo, identity):
    """Project only header eligibility fields, resolving old references in SQL.

    JSON1 visits legacy bytes without sending their full trajectories, Markdown
    or source text to Python. An old report is never rewritten to add an index.
    """
    rows = repo.rows("""WITH header AS (
        SELECT COALESCE(reading.payload_json, content.payload_json, report.payload_json) AS payload
        FROM joint_period_report AS report
        LEFT JOIN report_content_object AS reading ON reading.user_id=report.user_id
          AND reading.object_id=json_extract(report.payload_json,'$.reading_ref')
        LEFT JOIN report_content_object AS content ON content.user_id=report.user_id
          AND content.object_id=json_extract(report.payload_json,'$.content_ref')
        WHERE report.user_id='local' AND report.report_id=?
    ), members AS (
        SELECT header.payload AS header_payload,
          CASE WHEN json_type(member.value,'$.target_id') IS NOT NULL
               THEN member.value ELSE original.payload_json END AS entry,
          COALESCE(json_extract(member.value,'$.details_ref'),
            CASE WHEN json_extract(member.value,'$."$frozen_object"') IS NOT NULL THEN member.value END) AS reference
        FROM header, json_each(header.payload,'$.muscle_judgments') AS member
        LEFT JOIN report_content_object AS original ON original.user_id='local'
          AND original.object_id=json_extract(member.value,'$."$frozen_object"')
    ) SELECT json_extract(entry,'$.target_id') AS target_id,
        json_extract(entry,'$.scope') AS scope, json_extract(entry,'$.outcomes') AS outcomes,
        json_extract(entry,'$.attribution') AS attribution,
        json_array_length(entry,'$.observation_actions') AS action_count, reference,
        COALESCE(json_extract(header_payload,'$.multi_period.window.source_filter'),
                 json_extract(header_payload,'$.reading_view.window.source_filter')) AS source_filter,
        json_extract(header_payload,'$.declaration.context_id') AS context_id
      FROM members WHERE json_array_length(entry,'$.observation_actions')>0""", (identity,))
    for row in rows:
        entry = {"target_id": row["target_id"], "scope": json.loads(row["scope"] or "{}"),
                 "outcomes": json.loads(row["outcomes"] or "[]"),
                 "attribution": json.loads(row["attribution"] or "{}")}
        fallback = (_context({"source_filter": json.loads(row["source_filter"])}, row["context_id"])
                    if row["source_filter"] is not None else None)
        yield observation_entry_index(entry, json.loads(row["reference"]) if row["reference"] else None,
                                      fallback_context=fallback, action_count=row["action_count"])


def _report_candidates(repo):
    cursor = repo.conn.execute("SELECT report_id,json_extract(payload_json,'$.observation_index') AS observation_index "
        "FROM joint_period_report WHERE user_id='local' AND json_valid(payload_json) "
        "AND json_extract(payload_json,'$.period') IN ('week','month') ORDER BY rowid DESC")
    while batch := cursor.fetchmany(_PAGE_SIZE):
        for row in batch:
            index = json.loads(row["observation_index"]) if row["observation_index"] else None
            entries = (index["entries"] if index and index.get("version") == INDEX_VERSION else
                       _legacy_report_indexes(repo, row["report_id"]))
            for entry in entries:
                yield row["report_id"], entry


def _session_candidates(repo, cases):
    """Read eligible pretraining headers without the historical global top 12."""
    from healthzip.training.session_review import _ISSUE, _KIND

    cutoff = max((case["scope"]["cutoff_time"] for case in cases), key=instant)
    cursor = repo.conn.execute("""SELECT event.event_id,event.recorded_at,member.key AS member_index,
        json_extract(member.value,'$.target_id') AS target_id,
        json_extract(member.value,'$.scope') AS scope,json_extract(member.value,'$.outcomes') AS outcomes,
        json_extract(member.value,'$.attribution') AS attribution,
        json_array_length(member.value,'$.observation_actions') AS action_count
        FROM training_event AS event,json_each(event.result_json,'$.review.muscle_judgments') AS member
        WHERE event.user_id='local' AND event.entity_type=? AND event.action=? AND event.status='applied'
          AND julianday(event.recorded_at)<=julianday(?)+0.001/86400
          AND json_array_length(member.value,'$.observation_actions')>0
        ORDER BY event.rowid DESC""", (_KIND, _ISSUE, cutoff))
    while batch := cursor.fetchmany(_PAGE_SIZE):
        for row in batch:
            if instant(row["recorded_at"]) > instant(cutoff):
                continue
            entry = {"target_id": row["target_id"], "scope": json.loads(row["scope"] or "{}"),
                     "outcomes": json.loads(row["outcomes"] or "[]"),
                     "attribution": json.loads(row["attribution"] or "{}")}
            yield row["event_id"], {**observation_entry_index(entry, action_count=row["action_count"]),
                                     "available_at": row["recorded_at"], "member_index": row["member_index"]}


def _read_selected(repo, kind, identity, index):
    from .report_objects import read_muscle_judgment

    if kind == "pretraining":
        row = repo.one("SELECT json_extract(result_json,?) FROM training_event WHERE user_id='local' AND event_id=?",
                       (f"$.review.muscle_judgments[{int(index['member_index'])}]", identity))
        return json.loads(row[0]) if row and row[0] else None
    if index.get("details_ref"):
        header = {"muscle_judgments": [{"target_id": index["target_id"], "details_ref": index["details_ref"]}]}
    else:
        from .report_catalog import _report_header

        header = _report_header(repo, identity, "local")
    return read_muscle_judgment(repo, header, index["target_id"])


def bind_observation_followups(repo, cases, *, selection=None, context_id=None):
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
                if _compatible(index, case) and (number not in prior or
                        instant(index["cutoff_time"]) > instant(prior[number][2]["cutoff_time"])):
                    prior[number] = kind, identity, index

    consider("report", _report_candidates(repo))
    if any(case["scope"]["kind"] == "pretraining" for case in cases):
        consider("pretraining", _session_candidates(repo, cases))
    for number, case in enumerate(cases):
        if number not in prior:
            continue
        kind, identity, index = prior[number]
        previous = _read_selected(repo, kind, identity, index)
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
            bind_action_plan(action, case.get("plan") or [])
            action["prior_observation"] = {"source_id": identity, "cutoff_time": when,
                                           "id": original["id"], "baseline": original["baseline"]}
            earlier = [p for f in previous.get("descriptive_facts", ()) if f["condition_key"] == key for p in f["points"]]
            known = {(p["id"], p["revision"]) for p in earlier}
            anchor = next((p for p in earlier if p["id"] == original["baseline"]["id"]), None)
            baseline_time = anchor["occurred_at"] if anchor else original["baseline"]["date"] + "T23:59:59+00:00"
            new = [p for p in (fact or {}).get("points", ()) if (p["id"], p["revision"]) not in known
                   and instant(p["occurred_at"]) > instant(baseline_time)
                   and p.get("comparison_eligible") and p["id"] != original["baseline"]["id"]]
            if new:
                first, last = new[0], new[-1]
                delta = last["value"] - original["baseline"]["value"]
                action["status"] = "observed_rise" if delta > 0 else "observed_fall" if delta < 0 else "observed_level"
                action["followup"] = {"record_ids": [p["id"] for p in new], "from_date": original["baseline"]["date"],
                                       "to_date": last["date"], "before": original["baseline"]["value"],
                                       "after": last["value"], "first_new_ref": first["id"]}
            else:
                same_exercise = any(f["exercise_id"] == original["exercise_id"] for f in case.get("descriptive_facts", ()))
                action["status"] = "awaiting_observation" if fact or not same_exercise else "incompatible_conditions"
                action["baseline"] = original["baseline"]
            current[key] = action
        case["observation_actions"] = list(current.values())

