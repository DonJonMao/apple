"""Record first synthetic model attempts and review their frozen evidence offline."""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from time import perf_counter

from tests.muscle_judgment_fixture import BENCH, INCLINE
from tests.muscle_judgment_model_fixture import expand_timeline_records


def _json(value, *, sorted_keys=False):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=sorted_keys, separators=(",", ":"))


def _hash(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _user_packet(payload):
    user, = (row for row in payload["messages"] if row["role"] == "user")
    return user, json.loads(user["content"])


def _semantic_hash(payload):
    user, packet = _user_packet(payload)
    normalized = {**payload, "messages": [{**row, "content": packet} if row is user else row
                                           for row in payload["messages"]]}
    return _hash(_json(normalized, sorted_keys=True))


def reordered_prompt(payload):
    """Change presentation order with the same aliases, source text and dated evidence."""
    user, packet = _user_packet(payload)
    sections = dict(reversed(list(packet.items())))
    sections["sources"] = dict(reversed(list(packet["sources"].items())))
    body = _json(sections)
    return {**payload, "messages": [{**row, "content": body} if row is user else row for row in payload["messages"]]}


def _freeze(path, content):
    with path.open("x", encoding="utf-8") as output:
        output.write(content)


class FirstAttempt:
    """One ordered request and its sole first message, including malformed output."""

    def __init__(self, folder, number, payload, *, timeout):
        self.request = folder / f"first-request-{number}.json"
        self.response = folder / f"first-response-{number}.json"
        self.result = folder / f"first-attempt-{number}.json"
        self.payload = payload
        self.timeout = timeout
        request = _json(payload)
        user, _ = _user_packet(payload)
        self.receipt = {"attempt": number, "request_sha256": _hash(user["content"]),
                        "wire_sha256": _hash(request), "semantic_sha256": _semantic_hash(payload),
                        "timeout_seconds": timeout}
        _freeze(self.request, request)

    def send(self, transport, endpoint, settings):
        if self.result.exists() or self.response.exists():
            raise FileExistsError("A frozen model attempt cannot be repeated")
        started = perf_counter()
        try:
            response = transport(endpoint, settings, self.payload, self.timeout)
            if not isinstance(response, str):
                raise ValueError("The provider response has no message text")
            _freeze(self.response, response)
            self.receipt.update(response_sha256=_hash(response), response_chars=len(response))
            return response
        except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
            self.receipt["error_type"] = type(exc).__name__
            raise
        finally:
            self.receipt["seconds"] = round(perf_counter() - started, 3)
            _freeze(self.result, _json(self.receipt))


def _as_object(value):
    return value if isinstance(value, dict) else {}


def _as_objects(value):
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _as_refs(value):
    return {ref for ref in value if isinstance(ref, str)} if isinstance(value, list) else set()


def _references(result):
    change = _as_object(_as_object(result.get("change")).get("statement"))
    assertions = {name: [_as_object(result.get(name))] for name in ("summary", "recent", "transition", "sensitivity")}
    assertions.update({name: _as_objects(result.get(name)) for name in ("support", "counterevidence")})
    assertions["change"] = [change]
    step = _as_object(result.get("next_step"))
    assertions["action_reason"] = [{"records": step.get("reason_records"), "sources": step.get("reason_sources")}]
    assertions["alternative"] = [{"records": step.get("alternative_records")}]
    return {name: {axis: set().union(*[_as_refs(row.get(axis)) for row in statements])
                   for axis in ("records", "sources")} for name, statements in assertions.items()}


def _methods(packet):
    locations = {}
    for source in packet.get("sources", {}).values():
        for alias, method in source["method_claims"].items():
            locations[alias] = {"topic": method["topic"], "text_sha256": _hash(source["text"]),
                                "study": source["study"], "companions": method.get("companion_methods", [alias])}
    return locations


def _dated_track_actions(records, cited):
    tracks = defaultdict(set)
    for ref in cited:
        item = records.get(ref, {})
        series = item.get("series_id") or item.get("track")
        action = item.get("exercise_id") or item.get("action")
        day = item.get("date", item.get("relative_day"))
        if series and action and day is not None and item.get("comparable", item.get("comparison_eligible")) is not False:
            tracks[(action, series)].add(day)
    return {action for (action, _), days in tracks.items() if len(days) >= 2}


_EXPECTED = {"J01": "improving", "J02": "improving", "J03": "declining", "J04-stable": "stable",
             "J04-conflict": "indeterminate", "J05-only-one-record": "indeterminate", "J12": "improving", "J14-first": "improving",
             "J14-reordered": "improving", "J14-holdout": "declining", "J15-reverse": "declining",
             "J15-stable": "stable"}
_TWO_ACTIONS = {"J01", "J02", "J03", "J04-stable", "J12", "J14-first", "J14-reordered", "J14-holdout",
                "J15-reverse", "J15-stable"}


def _fixture_checks(case, stage, released, packet):
    """Check observable acceptance criteria. Entailment and scientific judgment require review."""
    checks = {}
    facts = packet.get("case", {})
    if case == "J05-only-one-record" and facts:
        checks["wire_contains_only_one_original_group"] = len(facts.get("records", {})) == 1
    if case == "J05-hypertrophy-without-morphology" and facts:
        checks["hypertrophy_goal_is_separate_from_unmeasured_morphology"] = (
            "hypertrophy" in facts.get("outcomes", ()) and facts.get("local_morphology") == "not_measured")
    if released.get("status") != "completed":
        return checks
    entry = stage.get("entry")
    refs = _references(released)
    records = released.get("personal_refs", {})
    sources = released.get("source_refs", {})
    step = released.get("next_step", {})
    expected = "declining" if entry == "followup-month" else _EXPECTED.get(case)
    if case in {"J07-J13", "J07-reversal"} and entry in {"week", "month"}:
        expected = "improving"
    if expected:
        checks["direction_matches_preregistered_case"] = released.get("direction") == expected
    if case in _TWO_ACTIONS or entry == "followup-month":
        decisive = refs["summary"]["records"] | refs["support"]["records"]
        checks["decisive_citations_cover_two_cross_day_actions"] = len(_dated_track_actions(records, decisive)) >= 2
    if case == "J05-turn":
        by_track = defaultdict(list)
        for ref in refs["transition"]["records"]:
            row = records[ref]
            if row.get("phase") == "in_period" and row.get("date") and isinstance(row.get("value"), (float, int)):
                by_track[row.get("series_id")].append((row["date"], row["value"]))
        trajectories = [sorted(rows) for track, rows in by_track.items() if track and len({day for day, _ in rows}) >= 3]
        checks["transition_cites_middle_peak_in_same_track"] = any(
            max(value for _, value in series[1:-1]) > max(series[0][1], series[-1][1]) for series in trajectories)
    if case in {"J05-single", "J05-only-one-record"}:
        checks["single_action_scope"] = released.get("judgment_scope") in {"single_action", "insufficient"}
    if case in {"J02", "J07-J13", "J07-reversal"} and entry in {"week", "month"}:
        counter = refs["counterevidence"]["records"] | refs["recent"]["records"]
        checks["opposing_incline_is_cited"] = any(records[ref].get("exercise_id") == INCLINE for ref in counter)
        checks["bench_is_cited_for_overall_support"] = any(
            records[ref].get("exercise_id") == BENCH for ref in refs["support"]["records"] | refs["summary"]["records"])
        method_refs = refs["counterevidence"]["sources"] | refs["recent"]["sources"]
        checks["order_method_linked_to_exception"] = any(
            claim.get("topic") == "order" for ref in method_refs for claim in sources[ref].get("claims", ()))
    if entry == "pretraining":
        exercise = _as_object(step.get("exercise"))
        checks["action_comes_from_current_plan"] = exercise.get("applicability") == "included_in_current_plan"
        prior = _as_object(facts.get("prior_judgment"))
        if prior.get("new_records"):
            checks["change_cites_new_actual"] = bool(_as_refs(prior["new_records"]) & refs["change"]["records"])
        if step.get("reason") and (options := facts.get("action_options")):
            action_ref = step.get("action_ref")
            checks["selected_action_reason_has_known_references"] = (action_ref in options
                and refs["action_reason"]["records"] <= set(records) and refs["action_reason"]["sources"] <= set(sources))
            if alternative := step.get("alternative_action_ref"):
                checks["alternative_is_a_different_planned_action"] = (alternative != action_ref
                    and options.get(alternative, {}).get("applicability") == "included_in_current_plan"
                    and refs["alternative"]["records"] <= set(records))
        if case in {"J07-J13", "J07-reversal"}:
            checks["records_repetitions_and_an_effort_measure"] = {"reps", "rir"} <= _as_refs(step.get("record"))
            if incline_id := stage.get("new_incline_actual_id"):
                observed = set().union(*(refs[role]["records"] for role in (
                    "recent", "support", "counterevidence", "change", "action_reason", "alternative")))
                checks["cites_recent_restored_order_incline"] = any(records[ref].get("id") == incline_id for ref in observed)
    if entry == "followup-month":
        checks["later_change_is_reversal"] = _as_object(released.get("change")).get("status") == "reversed"
        if new_reversal_ids := stage.get("new_reversal_ids"):
            checks["reversal_cites_new_matched_actuals"] = bool(
                set(new_reversal_ids) & {records[ref].get("id") for ref in refs["change"]["records"]})
    return checks


def _raw_notes(raw, packet):
    """Review flags for first replies, including rejected output. No free prose is scored here."""
    if not raw:
        return None
    refs = _references(raw)
    records = _as_object(packet.get("case")).get("records", {})
    sources = _methods(packet)
    notes = {key: raw.get(key) for key in ("direction", "confidence", "judgment_scope")}
    if packet and (comparisons := packet["case"].get("comparisons")) and "evidence" in raw:
        expanded = expand_timeline_records(packet["case"])
        selected = []
        claimed = raw["evidence"]
        if isinstance(claimed, dict) and "primary" in claimed:
            options = [(row.get("comparison"), {**row, "role": role}) for role, rows in
                       (("primary", [claimed.get("primary")]), ("secondary", claimed.get("secondary")),
                        ("exception", [claimed.get("exception")])) for row in _as_objects(rows)]
        elif isinstance(claimed, dict):
            options = [(ref, row) for ref, row in claimed.items() if isinstance(row, dict)]
        else:
            options = [(row.get("comparison"), row) for row in _as_objects(claimed)]
        for comparison, row in options:
            choice = _as_object(comparisons.get(comparison)) if isinstance(comparison, str) else {}
            track = _as_object(packet["case"].get("tracks", {}).get(choice.get("track")))
            originals = list(choice.get("originals") or [point[0] for point in track.get("timeline", ())])
            observed_days = {expanded[ref]["relative_day"] for ref in originals
                             if ref in expanded and "relative_day" in expanded[ref]}
            selected.append({"comparison": comparison if choice else None, "comparison_scope": choice.get("scope"),
                             "originals": originals, "observed_relative_days": sorted(observed_days),
                             "role": row.get("role"), "pattern": row.get("pattern"), "weight": row.get("weight"),
                             "method_known": isinstance(row.get("method"), str) and row["method"] in sources})
        observed = _as_object(raw.get("observe"))
        offerings = packet["case"].get("observation_options", {})
        choice = observed.get("choice")
        option = offerings.get(choice, {}) if isinstance(choice, str) else observed
        alternative = observed.get("alternative")
        if isinstance(alternative, str):
            alternative = offerings.get(alternative)
        notes.update(selection_evidence=selected, selected_action=option.get("action_ref"), selected_action_choice=choice,
                     selected_action_focus=option.get("focus"), selected_action_baseline=option.get("baseline"),
                     selected_action_reason=option.get("reason"), selected_action_method=option.get("method"),
                     selected_action_alternative=alternative, selected_change=raw.get("change"),
                     selected_recent=sorted(_as_refs(raw.get("recent"))))
        return notes
    if packet:
        all_records = set().union(*(role["records"] for role in refs.values()))
        all_sources = set().union(*(role["sources"] for role in refs.values()))
        declared_methods = {row.get("source") for row in _as_objects(raw.get("methods")) if isinstance(row.get("source"), str)}
        action = _as_object(raw.get("next_step")).get("action_ref")
        known = set(records) | set(packet["case"].get("body", {}))
        notes.update(unknown_records=sorted(all_records - known),
                     unknown_methods=sorted((all_sources | declared_methods) - set(sources)),
                     cited_but_undefined_methods=sorted(all_sources - declared_methods),
                     defined_but_uncited_methods=sorted(declared_methods - all_sources),
                     action_missing_from_options=action not in packet["case"].get("action_options", {}),
                     support_counter_overlap=sorted(refs["support"]["records"] & refs["counterevidence"]["records"]),
                     change_without_prior=bool(raw.get("change") and not packet["case"].get("prior_judgment")))
    return notes


def _decision_details(decision):
    refs = _references(decision)
    selections = {role: {axis: sorted(tokens) for axis, tokens in row.items()} for role, row in refs.items()}
    text_signatures = {key: _hash(_json(decision[key], sorted_keys=True))
                       for key in ("summary", "support", "counterevidence", "recent", "transition", "change",
                                   "sensitivity", "methods", "next_step", "evidence", "observe") if key in decision}
    return {"citations": selections, "decision_field_sha256": text_signatures}


def _observations(packet):
    """Fingerprint observed values apart from condition, grouping, and scope metadata."""
    case = _as_object(packet.get("case"))
    rows = []
    for item in expand_timeline_records(case).values():
        rows.append([case.get("exercises", {}).get(item.get("action")), item.get("relative_day"), item.get("value"),
                     item.get("unit"), item.get("load"), item.get("load_unit"), item.get("rir")])
    return _hash(_json(sorted(rows, key=_json))) if rows else None


def _read_json(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _unique(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("duplicate response key")
    return value


def _check_attempt(folder, number, stage, saved):
    path = folder / f"first-request-{number}.json"
    wire_text = path.read_text(encoding="utf-8") if path.is_file() else None
    payload = json.loads(wire_text) if wire_text else {}
    packet = _user_packet(payload)[1] if payload else {}
    accepted = _as_object(stage.get("judgment"))
    raw_path = folder / f"first-response-{number}.json"
    raw_text = raw_path.read_text(encoding="utf-8") if raw_path.is_file() else None
    try:
        parsed = json.loads(raw_text, object_pairs_hook=_unique) if raw_text is not None else None
        raw_outcome = _as_object(parsed)
        parse_result = "object" if isinstance(parsed, dict) else ("missing" if raw_text is None else "not_object")
    except (TypeError, ValueError):
        raw_outcome, parse_result = {}, "malformed"
    source_keys = {(row["span_id"], row["supplied_hash"]) for row in accepted.get("audit", {}).get("supplied_sources", ())}
    attempt = _read_json(folder / f"first-attempt-{number}.json") or saved
    checks = _fixture_checks(folder.name, stage, accepted, packet)
    known_receipts = defaultdict(set)
    for source in accepted.get("audit", {}).get("supplied_sources", ()):
        known_receipts[source["text_hash"]].add(source["span_id"])
    evidence = {alias: {**method, "span_ids": sorted(known_receipts[method["text_sha256"]])}
                for alias, method in _methods(packet).items()}
    return {"entry": stage.get("entry"), "attempt": number, "issued_identity": stage.get("identity"),
            "publication_status": accepted.get("status", "issuance_not_recorded"), "reason_code": accepted.get("reason_code"),
            "latency_seconds": attempt.get("seconds"), "raw_format": parse_result,
            "raw_decision": _raw_notes(raw_outcome, packet), "published_decision": (
                {key: accepted.get(key) for key in ("direction", "confidence", "judgment_scope")}
                if accepted.get("status") == "completed" else None),
            "decision_details": _decision_details(accepted if accepted.get("status") == "completed" else raw_outcome),
            "integrity": {
                "wire_sha256": _hash(wire_text) if wire_text else None,
                "wire_matches_receipt": _hash(wire_text) == attempt.get("wire_sha256") if wire_text else None,
                "semantic_sha256": _semantic_hash(payload) if payload else None,
                "semantics_match_receipt": _semantic_hash(payload) == attempt.get("semantic_sha256") if payload else None,
                "response_sha256": _hash(raw_text) if raw_text is not None else None,
                "response_matches_receipt": _hash(raw_text) == attempt.get("response_sha256") if raw_text is not None else None,
                "legacy_input_not_frozen": not bool(payload)},
            "observation_values_sha256": _observations(packet),
            "sent_sources": sorted(source_keys), "source_aliases": evidence, "fixture_checks": checks,
            "review_required": ["source_entailment", "individual_protocol_applicability", "claim_to_record_support", "action_suitability"]}


def review_case(folder):
    """Read a run without making a new request. Older runs may lack full frozen input."""
    receipt = _read_json(folder / "receipt.json")
    stages = receipt.get("receipts", [])
    calls = receipt.get("calls", [])
    by_number = {number: stage for stage in stages for number in stage.get("attempts", ())}
    if not by_number and len(calls) == len(stages):
        by_number = dict(enumerate(stages, 1))
    present = {int(path.stem.rsplit("-", 1)[1]) for path in folder.glob("first-request-*.json")}
    numbers = sorted(present | set(range(1, len(calls) + 1)))
    return {"case": folder.name, "held_out": receipt.get("held_out", False),
            "model_weight_sha256": receipt.get("model_weight_sha256"), "model": receipt.get("real_loopback_model"),
            "attempts": [_check_attempt(folder, number, by_number.get(number, {}), calls[number-1] if number <= len(calls) else {})
                         for number in numbers],
            "without_transport": [{"entry": row["entry"], "publication_status": _as_object(row["judgment"]).get("status"),
                                   "reason_code": _as_object(row["judgment"]).get("reason_code")}
                                  for row in stages if row not in by_number.values()]}


def _comparison(left, right, *, same_packet):
    a, = left["attempts"]
    b, = right["attempts"]
    packet_a, packet_b = a["integrity"]["semantic_sha256"], b["integrity"]["semantic_sha256"]
    if packet_a is None or packet_b is None:
        return {"status": "unverifiable_without_frozen_requests"}
    decision_a = a["published_decision"] or a["raw_decision"] or {}
    decision_b = b["published_decision"] or b["raw_decision"] or {}
    fields_a = a["decision_details"]["decision_field_sha256"]
    fields_b = b["decision_details"]["decision_field_sha256"]
    return {"same_model_parameters": left["model"] == right["model"] and left["model_weight_sha256"] == right["model_weight_sha256"],
            "expected_input_equivalence": (packet_a == packet_b) == same_packet,
            "wire_order_changed": a["integrity"]["wire_sha256"] != b["integrity"]["wire_sha256"],
            "same_source_spans_and_text": a["sent_sources"] == b["sent_sources"]
                                          if a["sent_sources"] and b["sent_sources"] else None,
            "same_observation_values": a["observation_values_sha256"] == b["observation_values_sha256"]
                                       if a["observation_values_sha256"] and b["observation_values_sha256"] else None,
            "publication": [a["publication_status"], b["publication_status"]],
            "changed_decision_fields": {key: [decision_a.get(key), decision_b.get(key)]
                                        for key in ("direction", "confidence", "judgment_scope")
                                        if decision_a.get(key) != decision_b.get(key)},
            "changed_explanations_or_citations": [key for key in sorted(set(fields_a) | set(fields_b))
                                                if fields_a.get(key) != fields_b.get(key)],
            "direction_unchanged": (decision_a.get("direction") == decision_b.get("direction"))
                                   if decision_a.get("direction") and decision_b.get("direction") else None}


def review_run(folder):
    cases = {path.name: review_case(path) for path in sorted(folder.iterdir())
             if path.is_dir() and ((path / "receipt.json").is_file() or any(path.glob("first-request-*.json")))}
    comparisons = {}
    for name, first, second, same_packet in (
        ("J14_prompt_order", "J14-first", "J14-reordered", True),
        ("J14_condition_counterexample", "J14-first", "J14-condition-counterexample", False),
        ("J15_reversed_vs_stable", "J15-reverse", "J15-stable", False),
        ("J09_remove_order", "J02", "J09-without-order", False),
    ):
        if first in cases and second in cases and len(cases[first]["attempts"]) == len(cases[second]["attempts"]) == 1:
            comparisons[name] = _comparison(cases[first], cases[second], same_packet=same_packet)
    return {"scope": "offline synthetic evidence audit", "independent_scientific_reviewers": 0,
            "new_model_calls": 0, "cases": list(cases.values()), "comparisons": comparisons}


def blind_holdout(folder):
    """Prepare the data for an independent reviewer before exposing any model output."""
    holdout = folder / "J14-holdout"
    receipt = _read_json(holdout / "receipt.json")
    if not (receipt.get("synthetic_only") and receipt.get("held_out")):
        raise ValueError("A completed isolated held-out run is required")
    payload = _read_json(holdout / "first-request-1.json")
    if not payload:
        raise ValueError("The held-out request must contain the original prompt and evidence")
    _, packet = _user_packet(payload)
    return {"review_format": "muscle-judgment-held-out-1", "case_id": _semantic_hash(payload)[:16],
            "synthetic_only": True, "training_facts": packet["case"], "provided_excerpts": packet["sources"],
            "review_fields": {"reviewer_id": None, "direction": None, "evidence_sufficiency": None,
                              "action_suitability": None, "source_entailment": None, "protocol_applicability": None,
                              "decisive_record_aliases": [], "source_aliases": [], "reason": None}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="Directory written by the real-model synthetic runner")
    parser.add_argument("--blind-holdout", action="store_true", help="Export only the held-out evidence for review")
    args = parser.parse_args()
    result = blind_holdout(args.run) if args.blind_holdout else review_run(args.run)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
