"""Bind the existing qualified pairs to their original groups and body sources."""

from collections import defaultdict
from datetime import timedelta
from itertools import pairwise

from healthzip.analytics.report_observations import (
    body_observations,
    exact_reserve,
    segment,
    shared_training_edges,
    sleep_direction_label,
    training_edge,
)
from healthzip.normalize import quantity_value
from healthzip.science.contracts import canonical_hash, instant

from .month_body_review import RHR, condition_reading, day_label, sleep_gaps, task_label
from .monthly_actions import _work_point

SLEEP = "main_sleep_minutes"


def _require(condition, code):
    if not condition:
        raise ValueError("body_observation_" + code)


def _sample(records, evidence):
    """Count shared nights and shared session edges once across positions and targets."""
    current = {r["id"]: r for r in records if r["phase"] == "in_period"}
    nights = {night["date"] for r in current.values() for night in r.get("sleep") or () if night.get("date")}
    slots = {tuple(e["refs"]) for e in evidence if e["role"] == "body" and e["metric"] == SLEEP}
    comparisons = {tuple(current[ref]["session_id"] for ref in edge) for edge in slots}
    return {"sessions": len({r["session_id"] for r in current.values()}), "nights": len(nights),
            "comparisons": len(comparisons), "position_pairs": len(slots)}


def _pair_groups(summary):
    """Index physical comparisons once even when two body areas credit the same sets."""
    evidence = summary["evidence"]
    by_metric = {SLEEP: {}, RHR: {}}
    for i, item in enumerate(evidence):
        if item["role"] == "body" and item["metric"] in by_metric:
            key = training_edge(item), tuple(map(tuple, item["body_refs"]))
            by_metric[item["metric"]].setdefault(key, i)
    indices = {id(evidence[i]): i for values in by_metric.values() for i in values.values()}
    sleep = list(by_metric[SLEEP].values())
    pulse = list(by_metric[RHR].values())
    shared = shared_training_edges((evidence[i] for i in sleep), (evidence[i] for i in pulse))
    joint = [dict(sleep=indices[id(night)], pulse=indices[id(heart)]) for night, heart in shared]
    selected = summary.get("brief_links", {}).get("body", ())
    focus = [i for i in selected if evidence[i]["metric"] == SLEEP]
    return {
        "joint_pairs": joint,
        "groups": {
            "sleep": sleep,
            "joint": [i for item in joint for i in (item["sleep"], item["pulse"])],
            "falls": [i for i in sleep if evidence[i]["outcome_values"][0] > evidence[i]["outcome_values"][1]],
            "latest": focus[:1],
            "counterexamples": [i for i in focus if evidence[i]["relation"] == "counterexample"],
        },
    }


def _payload(stream, pair):
    relation = ("counterexample" if pair in stream["counterexamples"] else
                "support" if pair in stream["support"] else "descriptive")
    return {"refs": [pair["from_ref"], pair["to_ref"]], "dates": [pair["from_date"], pair["to_date"]],
            "revisions": [pair["from_revision"], pair["to_revision"]],
            "body_refs": pair["body_refs"], "body_revisions": pair["body_revisions"],
            "source_protocol": pair["source_protocol"], "available_at": pair["available_at"],
            "body_values": [pair["body_before"], pair["body_after"]],
            "outcome_values": [pair["outcome_before"], pair["outcome_after"]],
            "outcome_unit": pair["outcome_unit"], "relation": relation,
            "sleep_outcome_direction": pair.get("sleep_outcome_direction")}


def _owners(evidence, records):
    """A physical series may be assigned to different targets on different days."""
    membership = defaultdict(set)
    for e in evidence:
        if (e["role"] == "finding" and not e.get("claim_only") and e["refs"]
                and all(ref in records for ref in e["refs"])):
            membership[e["series_id"], tuple(e["refs"])].add(e["target_id"])
    return membership


def bind_pairs(summary, facts, sources):
    """Use physical original IDs to join pairs, independent of translation and display order."""
    if "body_review" not in summary:
        _require(not facts, "missing_review")
        return
    review, evidence = summary["body_review"], summary["evidence"]
    for record in summary["records"]:
        for key in ("equipment_instance_id", "side"):
            record[key] = (record.get("condition") or {}).get(key)
    aliases = defaultdict(list)
    for i, entry in enumerate(evidence):
        if entry["role"] == "body":
            aliases[entry["series_id"], entry["metric"], tuple(entry["refs"])].append(i)
    membership = _owners(evidence, {p["id"] for p in summary["records"] if p["phase"] == "in_period"})
    assigned = set()
    for (sid, fact), track in zip(facts.items(), review["series"], strict=True):
        physical = sources.get(sid, sid)
        _require(track["series_id"] == physical, "series")
        points = sorted((p for p in fact["points"] if p["phase"] == "in_period"),
                        key=lambda p: instant(p["occurred_at"]))
        track["refs"] = [p["id"] for p in points]
        track["label"] = task_label(fact)
        track["pairs"] = []
        owners = membership.get((physical, tuple(track["refs"])), set())
        for stream in (fact["body"]["sleep"], *fact["body"]["physiology"]):
            metric = stream.get("metric", SLEEP)
            for pair in stream["pairs"]:
                data = _payload(stream, pair)
                matches = [i for i in aliases[physical, metric, tuple(data["refs"])]
                           if evidence[i]["target_id"] in owners and evidence[i]["body_refs"] == pair["body_refs"]]
                _require(matches, "endpoints")
                for i in matches:
                    entry = evidence[i]
                    _require(all(entry[k] == v for k, v in data.items() if k in entry), "pair")
                    entry.update(data)
                    assigned.add(i)
                track["pairs"].append(matches[0])
    _require(assigned == {i for ids in aliases.values() for i in ids}, "unexpected_pair")
    review["sample"] = _sample(summary["records"], evidence)
    review["version"] = "month-body-review-4"
    review.update(_pair_groups(summary))
    review["readings"] = _readings(review, summary)
    summary["body"].extend(item["text"] for item in review["readings"])


def _reading(label, entry):
    dates = "→".join(map(day_label, entry["dates"]))
    duration = "→".join(f"{v:g}" for v in entry["body_values"])
    outcome = "→".join(f"{v:g}" for v in entry["outcome_values"])
    unit = entry["outcome_unit"]
    sign = sleep_direction_label(entry["sleep_outcome_direction"], unit)
    suffix = {"repetitions": "次", "m": "米", "s": "秒"}.get(unit, unit or "")
    return f"{dates}，{label}。睡眠 {duration} 分钟，{outcome} {suffix}。{sign}。"


def _readings(review, summary):
    sample = review["sample"]
    if not sample["sessions"]:
        return []
    text = (f"本月有逐组记录的训练共 {sample['sessions']} 场，可用于这些组位的练前主睡眠 {sample['nights']} 晚。"
            f"去重后有 {sample['comparisons']} 次场间对照，按动作和组位共 {sample['position_pairs']} 对。")
    if sample["position_pairs"] > 1:
        text += "相邻对照或不同组位可能共用同一晚，不能当成独立验证。"
    if "groups" in review:
        indices = review["groups"]["sleep"]
        text += f"其中实绩回落 {len(review['groups']['falls'])} 对。"
        if any(e.get("metric") == RHR for e in summary["evidence"]):
            text += f"睡眠与静息心率在同一组位的共同对照共 {len(review['joint_pairs'])} 对。"
    else:
        indices = list(dict.fromkeys(i for t in review["series"] for i in t["pairs"]
                                     if summary["evidence"][i]["metric"] == SLEEP))
    lines = [{"text": text, "sample_evidence": indices}]
    brief = set(summary.get("brief_links", {}).get("body", ()))
    selected = next((t for t in review["series"] if brief.intersection(t["evidence"])), None)
    if not selected:
        return lines
    # When loads or equipment split a position, both eligible segments remain visible.
    siblings = [t for t in review["series"] if t["exercise_id"] == selected["exercise_id"]
                and t["position"] == selected["position"]]
    if len({t["series_id"] for t in siblings}) <= 1:
        return lines
    evidence = summary["evidence"]
    falls = [i for i in selected["evidence"] if i in brief
             and evidence[i]["outcome_values"][0] > evidence[i]["outcome_values"][1]]
    text = "不同负荷或条件分开核对。"
    if falls:
        text += "摘要先看出现回落的训练段，不把另一段算进同一对照。"
    lines.append({"text": text, "selection_evidence": falls})
    seen = set()
    records = {r["id"]: r for r in summary["records"]}
    for track in siblings:
        if track["missing"] and (gap := sleep_gaps([records[ref] for ref in track["refs"]])):
            lines.append({"text": track["label"] + "，" + gap, "gap_refs": track["refs"]})
        for i in track["pairs"]:
            entry = evidence[i]
            key = tuple(entry["refs"])
            if entry["metric"] == SLEEP and key not in seen:
                lines.append({"text": _reading(track["label"], entry), "evidence": [i]})
                seen.add(key)
    return lines


def validate_body(summary, multi=None):
    """Check the frozen review at both issue and cache-read boundaries."""
    review = summary.get("body_review")
    if review is None:
        _require(not any(e["role"] == "body" for e in summary.get("evidence", ())), "missing_review")
        return
    records = {p["id"]: p for p in summary["records"] if p["phase"] == "in_period"}
    evidence = summary["evidence"]
    archived = review["version"] == "month-body-review-3" and multi is None
    _require(archived or review["version"] == "month-body-review-4", "version")
    _require(review["sample"] == _sample(summary["records"], evidence), "sample")
    if multi is not None:
        _validate_sources(records, multi)
    _validate_timing(records, summary)
    verified = _validate_pairs(records, review["series"], evidence, (summary.get("graph") or {}).get("marks", {}))
    _validate_links(summary, evidence, records, verified)
    if not archived:
        _require(all(review.get(k) == v for k, v in _pair_groups(summary).items()), "pair_groups")
    _require(review["readings"] == _readings(review, summary)
             and all(r["text"] in summary["body"] for r in review["readings"]), "readings")


def _validate_sources(records, multi):
    """Compare the reading to STR-12, session context and original source revisions."""
    from healthzip.analytics.muscle_judgment import _physiology, _sleep_index

    sleep, retrospective = _sleep_index(multi.get("sleep_strength"))
    training = {p.get("set_uuid"): p for p in multi.get("raw_training_records", ())}
    raw = {p["id"]: p for p in multi.get("raw_body_records", ())}
    revisions = multi.get("body_source_revisions", {})
    sessions = (multi.get("context") or {}).get("sessions", {})
    hashes = {}
    for uid, record in records.items():
        key = uid, record["revision"]
        _require(record["session_started_at"] == training[uid].get("session_started_at"), "session_start")
        if record.get("comparison_eligible") or record.get("sleep") or record.get("retrospective_sleep"):
            _require(record.get("sleep") == sleep.get(key)
                     and record.get("retrospective_sleep") == retrospective.get(key), "sleep_assignment")
        for night in record.get("sleep") or ():
            for r in night["revisions"]:
                ref = r["record_ref"]
                _require(ref in raw, "sleep_original")
                if ref not in hashes:
                    hashes[ref] = canonical_hash(raw[ref])
                _require(r["revision_sha256"] == hashes[ref], "sleep_revision")
        session = sessions.get(str(record["session_id"]), {})
        expected = _physiology(session, revisions)
        actual = [{k: v for k, v in p.items() if k != "personal_reference"} for p in record["physiology"]]
        _require(actual == expected, "physiology")
        for observation in actual:
            if observation["metric"] not in {"hrv_sdnn_ms", "resting_heart_rate_bpm"}:
                continue
            source = raw.get(observation["record_ref"], {})
            # The import adapter reprocesses raw units, including historical bpm aliases.
            measurement = quantity_value(source)
            _require(observation["metric"] == source.get("canonical_type")
                     and observation["available_at"] == source.get("available_at")
                     and observation["value"] == measurement["value"]
                     and observation["unit"] == measurement["unit"], "physiology_original")


def _validate_timing(records, summary):
    graph = summary.get("graph") or {}
    cutoff = instant(summary["window"]["cutoff_time"])
    for uid, r in records.items():
        observations = r.get("physiology") or ()
        sleep = r.get("sleep") or ()
        late = r.get("retrospective_sleep")
        if not (sleep or late or observations or r.get("late_body")):
            continue
        _require(r.get("session_started_at"), "session_start")
        started = instant(r["session_started_at"])
        _require(started <= instant(r["occurred_at"]) <= cutoff, "session_time")
        for night in sleep:
            _require(started - timedelta(hours=24) < instant(night["ended_at"]) <= started
                     and instant(night["available_at"]) <= started, "sleep_time")
            refs = night["record_refs"]
            _require(refs and len(refs) == len(set(refs))
                     and sorted(refs) == sorted(v["record_ref"] for v in night["revisions"]), "sleep_sources")
            if len(sleep) == 1:
                shown = graph["sleep"].get(night["episode_id"], {})
                _require(graph["marks"][uid].get("night") == night["episode_id"]
                         and shown.get("refs") == refs
                         and all(shown.get(k) == night[k] for k in
                                 ("available_at", "ended_at", "minutes", "revisions", "protocol")), "graph_sleep")
        for observed in observations:
            _require(instant(observed["observed_at"]) <= started
                     and instant(observed["available_at"]) <= started, "physiology_time")
        for item in r.get("late_body") or ():
            _require(instant(item["observed_at"]) <= started < instant(item["available_at"]) <= cutoff, "late_time")
        if late:
            _require(not sleep and instant(late["ended_at"]) <= started
                     and (not late["available_at"] or instant(late["available_at"]) <= cutoff)
                     and (not late["confirmed_at"] or instant(late["confirmed_at"]) <= cutoff), "retrospective")


def _validate_pairs(records, tracks, evidence, marks):
    """Replay existing strict pairing on each frozen original sequence, never across a gap."""
    expected, verified = {}, {}
    seen = set()
    membership = _owners(evidence, records)
    for track in tracks:
        sid, refs = track["series_id"], track["refs"]
        owners = membership.get((sid, tuple(refs)))
        _require(owners and len(refs) == len(set(refs)), "membership")
        seen.add((sid, tuple(refs)))
        # Replay the performance denominator and keep shared exposures excluded
        # from the strict pairs, exactly as in the original observation series.
        points = [_work_point(records[ref]) for ref in refs]
        _require(points == sorted(points, key=lambda p: (instant(p["occurred_at"]), p["id"]))
                 and all(p["series_id"] == sid and p["exercise_id"] == track["exercise_id"]
                         and p["set_position"] == track["position"] for p in points), "sequence")
        changes = segment(points, recorded_values=True)
        signals = body_observations(points, transitions=changes["transitions"])
        sleep = signals["sleep"]
        # Reuse the verified segment and strict exposure edges for the paragraph.
        # A series may occur in multiple areas with distinct membership.
        verified[tuple(refs)] = (owners, dict(points[0], points=points, in_period=changes, body=signals,
                                              device_label=marks.get(refs[0], {}).get("device_label")))
        _require(track["sessions"] == changes["sessions"] and track["paired"] == len(sleep["pairs"])
                 and track["support"] == len(sleep["support"])
                 and track["counterexamples"] == len(sleep["counterexamples"])
                 and all(track[key] == sleep[key] for key in ("direction_counts", "coverage", "missing")), "counts")
        ordered = []
        for stream in (sleep, *signals["physiology"]):
            metric = stream.get("metric", SLEEP)
            for pair in stream["pairs"]:
                payload = _payload(stream, pair)
                key = sid, metric, *payload["refs"], tuple(map(tuple, payload["body_refs"]))
                for target in owners:
                    _require(expected.setdefault((target, key), payload) == payload, "source_conflict")
                ordered.append(key)
        for indices in (track["pairs"], track["evidence"]):
            _require(len(indices) == len(set(indices)) and all(type(i) is int and 0 <= i < len(evidence)
                     and evidence[i]["role"] == "body" and evidence[i]["target_id"] in owners
                     for i in indices), "pair_link")
        _require([_key(evidence[i]) for i in track["pairs"]] == ordered
                 and {_key(evidence[i]) for i in track["evidence"]} == {k for k in ordered if k[1] == SLEEP},
                 "pair_order")
    _require(seen == membership.keys(), "missing_track")
    actual = set()
    for entry in evidence:
        if entry["role"] != "body":
            continue
        key = entry["target_id"], _key(entry)
        _require(key not in actual, "duplicate_pair")
        _require(key in expected and all(entry[k] == v for k, v in expected[key].items()), "observation_values")
        actual.add(key)
    _require(actual == expected.keys(), "incomplete")
    return verified


def _key(entry):
    return entry["series_id"], entry["metric"], *entry["refs"], tuple(map(tuple, entry["body_refs"]))


def _validate_condition_links(claim, pairs, records, *, legacy):
    """Only actual, connected sleep edges from the selected instances can support execution details."""
    ordered = list(dict.fromkeys(tuple(entry["refs"]) for entry in pairs))
    _require(ordered and claim["sleep_pairs"] == [list(edge) for edge in ordered], "sleep_selection")
    edges = set(ordered)
    first = records[ordered[0][0]]
    visits = {tuple(records[ref]["session_exercise_id"] for ref in edge) for edge in edges
              if records[edge[0]]["series_id"] == first["series_id"]}
    for group in claim["conditions"]:
        field = group["field"]
        _require(field in ("rir", "rest_seconds") and group["members"]
                 and len(group["members"]) == len(group["positions"])
                 and len(set(group["positions"])) == len(group["positions"])
                 and len(set(group["values"])) > 1 and None not in group["values"], "condition_range")
        for pos, refs in zip(group["positions"], group["members"], strict=True):
            _require(len(refs) > 1 and all(edge in edges for edge in pairwise(refs)), "condition_pairs")
            rows = [records[ref] for ref in refs]
            _require(all(row["set_position"] == pos and all(row[key] == first[key] for key in
                         ("exercise_id", "load", "load_unit", "load_basis", "unit")) for row in rows)
                     and all(edge in visits for edge in pairwise(row["session_exercise_id"] for row in rows))
                     and group["dates"] == [row["date"] for row in rows], "condition_source")
            if field == "rir":
                values = [exact_reserve(row) for row in rows]
                _require(group["method"] == "self_reported", "condition_method")
            else:
                values = [row["rest_seconds"] for row in rows]
                _require(group["method"] and all(row["rest_recorded_method"] == group["method"] for row in rows),
                         "condition_method")
            _require(values == group["values"], "condition_values")
    _require(condition_reading(claim["conditions"], sole_pair=len(visits) == 1, legacy=legacy) in claim["text"], "condition_reading")


def _verify_sleep_statement(graph, verified, claim, scope):
    """Render from checked records; a matching copy of the paragraph proves nothing."""
    from .month_body_review import body_highlight
    from .report_synthesis import bind_month_context

    primary = verified[tuple(claim["primary_refs"])][1]
    candidates = [fact for owners, fact in verified.values()
                  if scope is None or scope["target_id"] in owners]
    moving = [primary, *(f for f in candidates if f is not primary and f["series_id"] in claim["series_ids"])]
    selection = {}
    text, _ = body_highlight(moving, candidates, "", "", selection=selection)
    brief = {"body": text}
    if scope is None:
        # A single-area report may append a sourced, unscaled fatigue observation.
        # Omit guide decorations from the replay to avoid touching frozen state.
        clean = [dict(s, guide={}) for s in graph.get("scopes", ())]
        bind_month_context({"scopes": clean, "marks": graph.get("marks", {})}, brief)
    _require(brief["body"] == claim["text"] and selection.get("sleep_pairs") == claim["sleep_pairs"]
             and selection.get("conditions") == claim["conditions"], "statement")


def _validate_claim(summary, evidence, records, claim, text, links, verified, scope=None):
    _require(len(set(links)) == len(links) and all(type(i) is int and 0 <= i < len(evidence)
             and evidence[i]["role"] == "body" for i in links), "link")
    _require(claim["evidence"] == links and all(evidence[i]["series_id"] in claim["series_ids"]
             for i in links), "claim_series")
    if "sleep_pairs" not in claim:
        return
    _require(claim["text"] == text, "claim_body")
    _validate_condition_links(claim, [evidence[i] for i in links if evidence[i]["metric"] == SLEEP], records,
                              legacy=summary["body_review"]["version"] == "month-body-review-3")
    if summary["body_review"]["version"] == "month-body-review-4":
        # Recover the complete ordered primary cohort from validated series,
        # independent of the links chosen for the signed paragraph.
        primary = next((t for t in summary["body_review"]["series"]
                        if t["refs"] == claim.get("primary_refs")), None)
        _require(primary, "primary")
        expected = [i for i in primary["pairs"] if evidence[i]["metric"] in (SLEEP, RHR)]
        _require({_key(evidence[i]) for i in expected} <= {_key(evidence[i]) for i in links}, "primary_coverage")
        sleep = [evidence[i]["refs"] for i in reversed(expected) if evidence[i]["metric"] == SLEEP]
        _require(claim["sleep_pairs"][:len(sleep)] == sleep, "primary_order")
        _verify_sleep_statement(summary.get("graph") or {}, verified, claim, scope)


def _validate_links(summary, evidence, records, verified):
    links = summary.get("brief_links", {}).get("body", ())
    _require(len(set(links)) == len(links) and all(type(i) is int and 0 <= i < len(evidence)
             and evidence[i]["role"] == "body" for i in links), "link")
    for claim in summary.get("brief_claims", ()):
        if claim["role"] == "body":
            _validate_claim(summary, evidence, records, claim, summary["brief"]["body"], links, verified)
    for scope in (summary.get("graph") or {}).get("scopes", ()):
        if local := scope.get("local_body"):
            _validate_claim(summary, evidence, records, local, scope["brief"]["body"], local["evidence"], verified, scope)
            _require(all(evidence[i]["target_id"] == scope["target_id"] for i in local["evidence"]),
                     "local_target")
        selected = [evidence[i] for i in links if evidence[i]["target_id"] == scope["target_id"]]
        fields = ("refs", "metric", "text")
        _require([[pair[k] for k in fields] for pair in scope["body_pairs"]]
                 == [[e[k] for k in fields] for e in selected], "graph_links")
        if selected:
            _require(scope["proofs"]["body"] == list(dict.fromkeys(ref for e in selected for ref in e["refs"])),
                     "graph_endpoints")
