"""Independent elapsed-week, within-week and nearest-actual comparisons."""
from collections import defaultdict
from itertools import groupby
from statistics import median

from healthzip.science.contracts import instant
from healthzip.science.semantics import flatten_record

from .report_observations import (
    ambiguity,
    bind_declines,
    body_observations,
    prior_work_unknown,
    segment,
)


def missing_slot_barriers(entries):
    """Return original refs whose prior instance of this movement omitted the slot.

    Work ordinals already exclude warmups. Look across loads before selecting a
    series, otherwise a lighter two-set visit vanishes from the third-set history.
    Tied visits are a block, never ordered by database id.
    """
    visits = defaultdict(lambda: defaultdict(list))
    for exercise, instance, when, slot, ref in entries:
        if exercise and instance and when and slot:
            visits[exercise][instance].append((instant(when), slot, ref))
    interrupted = set()
    for instances in visits.values():
        ordered = sorted(instances.values(), key=_min_time)
        seen, previous = set(), set()
        for _, group in groupby(ordered, key=_min_time):
            actual = [entry for visit in group for entry in visit]
            for _, slot, ref in actual:
                if slot in seen and slot not in previous:
                    interrupted.add(ref)
            previous = {slot for _, slot, _ in actual}
            seen.update(previous)
    return interrupted


def _min_time(visit):
    return min(at for at, _, _ in visit)


def bind_neighbors(rows, inventory, *, end=None):
    """Find *actual* predecessors before selecting a load, device or attribution.

    A missing or disputed instance is a barrier, including an aborted intermediate
    attempt absent from the comparable series. Never step over a removed target.
    """
    tracks = defaultdict(list)
    entries = []
    for row in rows.values():
        tracks[row["exercise_id"], row["set_position"]].append(row)
        entries.append((row["exercise_id"], row.get("session_exercise_id"), row["occurred_at"],
                        row["set_position"], row["id"]))
    for raw in inventory:
        if str(raw.get("set_uuid")) in rows or raw.get("set_type") != "work":
            continue
        if (raw.get("deleted_at") or raw.get("session_deleted_at")
                or (raw.get("completion_state") not in {"completed", "aborted"} and not raw.get("conflicted"))):
            continue
        when = raw.get("ended_at") or raw.get("started_at")
        if not when or (end and instant(when) >= instant(end)) or raw.get("completion_state") in {"skipped", "deleted"}:
            continue
        row = flatten_record(raw)
        task = (row.get("exercise_id"), row.get("set_position"))
        entries.append((task[0], row.get("session_exercise_id"), when, task[1], str(raw["set_uuid"])))
        if task in tracks:
            tracks[task].append({"id": str(raw["set_uuid"]), "session_id": raw["session_id"],
                                 "occurred_at": when, "absent": True})
    interrupted = missing_slot_barriers(entries)
    for track in tracks.values():
        track.sort(key=lambda p: instant(p["occurred_at"]))
        ambiguous = ambiguity(track)
        previous = []
        for _, members in groupby(track, key=lambda p: instant(p["occurred_at"])):
            group = list(members)
            # A time block has a predecessor, but its members do not precede one another.
            for point in group:
                if point.get("absent"):
                    continue
                if point["id"] in ambiguous:
                    point["comparison_eligible"] = False
                    point["limitations"] = sorted(set(point["limitations"]) | {ambiguous[point["id"]]})
                point["previous_actual_ref"] = previous[0]["id"] if len(previous) == 1 else None
                point["previous_actual_time"] = previous[0]["occurred_at"] if previous else None
                if previous and point["id"] in interrupted:
                    point["interrupted_by_missing_slot"] = True
                    point["previous_uncertain"] = True
                if len(previous) > 1 or (previous and previous[0]["id"] in ambiguous):
                    point["previous_uncertain"] = True
            previous = group


def _barrier(before, after):
    if after.get("previous_uncertain") or before is None or after["previous_actual_ref"] != before["id"]:
        return "interrupted"
    if before["series_id"] != after["series_id"] or any(
            before.get(k) != after.get(k) for k in ("condition", "load", "load_unit", "load_basis", "unit", "mode")):
        return "conditions"
    if not all(p.get("comparison_eligible") and p.get("revision") and p.get("session_exercise_id")
               and p.get("set_position") and p.get("value") is not None for p in (before, after)):
        return "eligibility"
    if before["exercise_position"] != after["exercise_position"]:
        return "order"
    if prior_work_unknown(before, after) or before["prior_completed_work_sets"] != after["prior_completed_work_sets"]:
        return "prior_work"
    return None


def _level(points, start, end):
    rows = [p for p in points if instant(start) <= instant(p["occurred_at"]) < instant(end)]
    eligible = [p for p in rows if p["comparison_eligible"] and p["value"] is not None and p.get("revision")]
    return {"start": start, "end": end, "sessions": len({p["session_id"] for p in eligible}),
            "observed_sessions": len({p["session_id"] for p in rows}),
            "median": median(p["value"] for p in eligible) if eligible else None,
            "refs": [p["id"] for p in eligible]}


def add_week_comparisons(facts, rows, scope):
    by_id = {p["id"]: p for p in rows}
    window = scope["previous_progress"]
    for fact in facts:
        current = [p for p in fact["points"] if p["phase"] == "in_period"]
        if not current:
            continue
        points = fact["points"]
        last = current[-1]
        # Only the latest observed variant can claim an action's last comparison.
        # The previous variant still has its own week segment and originals.
        end = instant(last["occurred_at"])
        latest = not any(p["exercise_id"] == last["exercise_id"] and p["set_position"] == last["set_position"]
                         and instant(p["occurred_at"]) > end for p in rows)
        past = _level(points, window["start"], window["end"])
        now = _level(points, scope["period_start"], scope["observed_end"])
        chain = [last]
        barrier, stopped = None, None
        while "ambiguous_time" not in last.get("limitations", ()) and chain[-1].get("previous_actual_ref"):
            p = by_id.get(chain[-1]["previous_actual_ref"])
            barrier = _barrier(p, chain[-1])
            if barrier:
                stopped = p
                break
            chain.append(p)
        chain.reverse()
        run = segment(chain)
        pair = run["transitions"][-1] if run["transitions"] else None
        recent = chain[-2:] if pair else []
        if recent:
            pair.update(from_revision=recent[0]["revision"], to_revision=recent[1]["revision"],
                        from_time=recent[0]["occurred_at"], to_time=recent[1]["occurred_at"],
                        within_week=recent[0]["phase"] == "in_period")
        # The display may explain a turn or a peak only within this verified
        # chain. A different load/order (even if followed by a return to the
        # old load), absent set or unresolved time cannot supply either end.
        preceding, high_ref = None, None
        if pair:
            if len(run["transitions"]) > 1:
                candidate = run["transitions"][-2]
                if candidate["to_ref"] == pair["from_ref"]:
                    preceding = candidate
            if run["max"] > last["value"]:
                high_ref = run["max_refs"][-1]
        prior_unknown = barrier == "prior_work" and prior_work_unknown(stopped, chain[0])
        order_unknown = barrier == "order" and None in (stopped["exercise_position"], chain[0]["exercise_position"])
        # An old change outside either comparison is not today's question.
        relevant = bool(barrier and (not pair or (stopped and instant(chain[0]["occurred_at"]) >= instant(window["start"]))))
        connected = {p["id"] for p in chain}
        usable_levels = all(x["median"] is not None and x["observed_sessions"] == x["sessions"]
                            for x in (past, now)) and all(ref in connected
                                                         for ref in past["refs"] + now["refs"])
        # The last two in-period observations already have a signed body
        # comparison. Reuse just that pair, never borrow an earlier exposure.
        if pair and pair["within_week"]:
            def endpoints(item):
                fields = ("pairs", "support", "counterexamples", "missing")
                return {**item, **{field: [p for p in item[field] if p["from_ref"] == pair["from_ref"]
                                          and p["to_ref"] == pair["to_ref"]] for field in fields}}

            body = {"sleep": endpoints(fact["body"]["sleep"]),
                    "physiology": [endpoints(p) for p in fact["body"]["physiology"]]}
            for item in (body["sleep"], *body["physiology"]):
                bind_declines(item, [pair])
                item["status"] = ("missing_or_unpaired" if not item["pairs"] else
                                  "cochange_observed" if item["support"] else
                                  "not_supported_by_pairs" if item["counterexamples"] else "observed_pairs")
        else:
            body = body_observations(recent)
        fact["week"] = {
            "latest_variant": latest, "pair": pair,
            "connected_refs": [p["id"] for p in chain],
            "preceding": preceding, "high_ref": high_ref,
            "direction": run["recent_direction"], "recent": run["recent"],
            "barrier": barrier if relevant else None,
            "prior_work_unknown": bool(prior_unknown and relevant),
            "stopped_ref": stopped["id"] if stopped and relevant else None,
            "current": now, "previous_progress": past,
            "delta": now["median"] - past["median"] if usable_levels else None,
            "body": body,
        }
        if not (prior_unknown or order_unknown) and relevant and barrier in {"order", "prior_work"}:
            fact["order_changed"] = True
