"""Rest inferred from uniquely consecutive execution intervals, separate from hand entries."""

from datetime import datetime


def _instant(value):
    return datetime.fromisoformat(value) if value else None


def _executed(row):
    return not row.get("deleted_at") and row.get("completion_state") in {
        "in_progress", "completed", "aborted"
    }


def infer_rest(rows):
    intervals = [
        (r, _instant(r.get("started_at")), _instant(r.get("ended_at")))
        for r in rows if _executed(r)
    ]
    for row in rows:
        if not _executed(row) and row.get("rest_actual_s") is None and not row.get("rest_derivation"):
            continue
        seconds = None
        provenance = {
            "algorithm_version": "adjacent_endpoints_v3",
            "previous_set_uuid": None,
            "previous_ended_at": None,
            "current_started_at": row.get("started_at"),
        }
        if not _executed(row):
            reason = "not_executed"
        elif not (start := _instant(row.get("started_at"))):
            reason = "missing_current_start"
        else:
            # An end-only one-tap completion exactly at this start must
            # participate. Never use row order to break a tie or overlap.
            prior = [(other, left, right) for other, left, right in intervals
                     if other["id"] != row["id"] and (left or right or start) <= start]
            if any(not (left or right) for _, left, right in prior):
                reason = "unlocated_other_execution"
            elif any(not right for _, _, right in prior):
                reason = "missing_previous_end"
            elif not prior:
                reason = "previous_endpoint_unknown"
            else:
                previous, left, right = max(prior, key=lambda item: item[2])
                if right > start or any(
                    item["id"] != previous["id"] and (
                        end >= right or end > (left or right) or begin == left and left is not None
                    ) for item, begin, end in prior
                ):
                    reason = "overlapping_endpoints"
                else:
                    seconds = (start - right).total_seconds()
                    provenance.update(previous_set_uuid=previous["set_uuid"],
                                      previous_ended_at=previous["ended_at"])
                    reason = "derived_from_adjacent_endpoints"
        yield row, seconds, {**provenance, "reason": reason}


def rest_changes(rows):
    for row, seconds, provenance in infer_rest(rows):
        if (row.get("rest_actual_s"), row.get("rest_derivation")) != (seconds, provenance):
            yield row, seconds, provenance
