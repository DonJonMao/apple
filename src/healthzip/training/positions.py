"""Stable original work positions for training inputs and analysis projections."""

from bisect import bisect_left
from collections import Counter, defaultdict


def with_work_positions(rows):
    """Translate list numbers using only explicit earlier non-work slots.

    Keep original numbers and holes. A skipped work group retains its slot,
    and missing ordinals, tied slots or another instance cannot shift it.
    """
    slots = defaultdict(lambda: defaultdict(list))
    for row in rows:
        instance, number = row.get("session_exercise_id"), row.get("set_number")
        if instance and type(number) is int and number > 0 and not row.get("deleted_at"):
            slots[instance][number].append(row)
    excluded = {key: sorted(n for n, members in numbered.items()
                            if len(members) == 1 and not members[0].get("conflicted")
                            and members[0].get("set_type") in {"warmup", "assessment", "other"})
                for key, numbered in slots.items()}
    result = []
    for row in rows:
        number = row.get("set_number")
        if row.get("set_type") == "work" and "set_position" not in row and type(number) is int:
            offset = bisect_left(excluded.get(row.get("session_exercise_id"), ()), number)
            if offset:
                row = {**row, "set_position": number - offset}
        result.append(row)
    return result


def work_positions(rows):
    """Preserve holes and skipped work, discount only unambiguous non-work slots."""
    rows = [row for row in rows if not row.get("deleted_at")]
    slots = Counter((row.get("session_exercise_id"), row.get("set_number")) for row in rows)
    return {
        row["set_uuid"]: position
        for row in with_work_positions(rows)
        if row.get("set_type") == "work"
        and row.get("session_exercise_id")
        and row.get("set_uuid")
        and slots[row["session_exercise_id"], row.get("set_number")] == 1
        and type(position := row.get("set_position", row.get("set_number"))) is int
        and position > 0
    }
