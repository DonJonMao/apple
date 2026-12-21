"""Shared event-time/knowledge-time and sleep interval rules.

Retrospective exports remain useful for descriptions. They cannot establish what
was known before import; decision queries must check both clocks.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional


def instant(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return result if result.tzinfo else None


def session_day(row, zone):
    """Modern sessions follow their start instant. Legacy logs have an explicit day."""
    start = instant(row.get("started_at")) if row.get("session_uuid") else None
    return start.astimezone(zone).date().isoformat() if start else row.get("session_date")


def visible(row: dict, cutoff: Any, *, event_key: str = "end_utc") -> bool:
    end = instant(row.get(event_key) or row.get("event_end"))
    available = instant(row.get("available_at"))
    bound = instant(cutoff)
    invalidated = instant(row.get("invalidated_at"))
    return bool(
        bound and end and available and end <= bound and available <= bound
        and (invalidated is None or bound < invalidated)
        and not (row.get("record_status") in {"deleted", "superseded"} and invalidated is None)
    )


def nights_from_facts(daily, algorithm_version):
    """One compatibility projection for the analytical and workspace consumers."""
    return [{"date": fact["date"], "sleep_hours": fact["value"] / 60,
             "series_id": fact.get("series_id"), "series_label": fact.get("series_label"),
             "source": fact.get("source_id"), "source_ids": fact["source_record_ids"],
             "episode_complete": fact.get("episode_complete"), "episodes": fact.get("episodes", []),
             "observed_start": fact.get("event_start"), "observed_end": fact.get("event_end"),
             "n": fact.get("n"), "segments": fact.get("n"), "statistic_kind": fact.get("statistic_kind"),
             "coverage_kind": "observed_asleep_lower_bound", "algorithm_version": algorithm_version}
            for fact in daily if fact.get("series_id") == "observed_sleep_by_wake_date"
            and fact.get("value") is not None]


def sleep_nights(rows: list[dict], start: Optional[str] = None,
                 end: Optional[str] = None, cutoff: Optional[str] = None, *, zone=None, observed=None) -> list[dict]:
    """Adapt legacy rows to the canonical history, connected events and daily facts.

    Only pre-canonical, already single-stream inputs lack all source fields.
    A missing source in the canonical schema remains an unidentified stream.
    """
    from healthzip.science import reports
    from healthzip.science.contracts import Window
    from healthzip.science.state import SLEEP_VERSION

    records, offsets, times = [], {}, []
    for row in rows:
        if row.get("canonical_type", "sleep_stage") != "sleep_stage":
            continue
        a, b = instant(row.get("start_utc")), instant(row.get("end_utc"))
        if not a or not b or b <= a:
            continue
        if cutoff and (invalidated := instant(row.get("invalidated_at"))) and invalidated <= instant(cutoff):
            continue
        if not cutoff and row.get("record_status", "active") != "active":
            continue
        if cutoff and row.get("record_status") == "superseded" and not row.get("invalidated_at"):
            continue
        identity = str(row.get("id"))
        if not identity.startswith("health_sample:"):
            identity = "health_sample:" + identity
        record = {**row, "id": identity, "canonical_type": "sleep_stage"}
        if not {"canonical_type", "source_name", "source", "source_bundle_id", "device"}.intersection(row):
            record["source_name"] = "legacy_single_stream"
        records.append(record)
        offsets[identity] = (b, row.get("utc_offset_minutes"))
        times.extend((a, b, instant(row.get("available_at")) or b))
    if not records:
        return []
    upper = (max(times) + timedelta(microseconds=1)).isoformat()
    history = Window(min(times).isoformat(), upper, cutoff or upper, getattr(zone, "key", "UTC"))
    visible_rows = reports.visible_sleep_history(records, history, retrospective=cutoff is None)
    eligible = []
    for episode in reports.observed_sleep_episodes(visible_rows, history):
        wake = instant(episode["event_end"])
        if not getattr(zone, "key", None):
            # An old caller may know only the offset of the final sample.
            local = zone
            if local is None:
                choices = {offsets[key][1] for key in episode["source_record_ids"] if offsets[key][0] == wake}
                if len(choices) != 1 or None in choices:
                    continue
                local = timezone(timedelta(minutes=int(choices.pop())))
            episode["date"] = wake.astimezone(local).date().isoformat()
        day = episode["date"]
        if (start and day < start) or (end and day > end):
            continue
        if observed is not None:
            first = instant(observed.start)
            # Retain preceding local days for baselines, excluding the
            # unobserved prefix of the first rolling day.
            if wake >= instant(observed.end) or (wake < first and day >= first.astimezone(zone).date().isoformat()):
                continue
        eligible.append(episode)
    daily = reports.daily_sleep_facts(eligible, history)
    return sorted(nights_from_facts(daily, SLEEP_VERSION), key=lambda night: night["date"])
