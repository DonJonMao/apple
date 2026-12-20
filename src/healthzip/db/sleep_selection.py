"""Append-only, explicitly saved main-sleep identities in this workspace.

An analysis snapshot can be a browsing result or cover several nights while
selecting only one main episode. It therefore cannot serve as this register.
These rows refer to immutable analyses; they never edit Apple observations.
"""
import json

from healthzip.db.transactions import atomic_write
from healthzip.science.contracts import canonical_hash, instant

from .publication import sleep_publication_time, sleep_visibility

VERSION = "saved-main-sleep-selection-1"


def confirmations_as_of(repo, cutoff_time, timezone_name):
    latest = {}
    visible, args = sleep_visibility(repo.conn, cutoff_time)
    published = sleep_publication_time(repo.conn)
    rows = repo.rows(f"SELECT *, {published} AS published_at FROM sleep_main_selection WHERE timezone=? AND {visible} "
                    "AND julianday(saved_at)<=julianday(?)+0.001/86400", (timezone_name, *args, cutoff_time))
    # Two browser saves may finish in the opposite order. Resolve the actual
    # confirmation instants exactly, with sequence only breaking equal times.
    for row in sorted(rows, key=lambda item: (instant(item["saved_at"]), item["selection_seq"]), reverse=True):
        if instant(row["saved_at"]) > instant(cutoff_time) or row["attribution_date"] in latest:
            continue
        latest[row["attribution_date"]] = {"version": VERSION, "selection_id": row["selection_id"],
            "attribution_date": row["attribution_date"], "timezone": row["timezone"], "saved_at": row["saved_at"],
            "published_at": row["published_at"], "status": row["status"], "analysis_run_id": row["analysis_run_id"],
            "declaration": json.loads(row["declaration_json"])}
    return sorted(latest.values(), key=lambda row: row["attribution_date"])


def _append(repo, value):
    identity = canonical_hash([VERSION, value])
    cursor = repo.conn.execute("INSERT OR IGNORE INTO sleep_main_selection "
        "(selection_id,attribution_date,timezone,saved_at,status,analysis_run_id,declaration_json) VALUES(?,?,?,?,?,?,?)",
        (identity, value["attribution_date"], value["timezone"], value["saved_at"], value["status"],
         value.get("analysis_run_id"), json.dumps(value.get("declaration"), ensure_ascii=False, sort_keys=True)))
    if cursor.rowcount:
        repo.conn.execute("UPDATE schema_meta SET value=CAST(value AS INTEGER)+1 WHERE key='sleep_selection_version'")
    return identity


def save_confirmation(repo, result, run_id, *, saved_at):
    """Called only by the explicit save action, in the analysis transaction."""
    binding = result.get("sleep_selection") or {}
    main = next((row for row in binding.get("episodes", []) if row["id"] == binding.get("main_episode_id")), None)
    if not binding.get("accepted") or main is None:
        return None  # Saving timing-only declarations does not change any night.
    if not instant(main["declared_at"]) <= instant(saved_at) <= instant(result["cutoff_time"]):
        raise ValueError("sleep_confirmation_save_time_outside_analysis_cutoff")
    previous = next((row for row in confirmations_as_of(repo, saved_at, main["timezone"])
                     if row["attribution_date"] == main["attribution_date"]), None)
    if previous and previous["status"] == "confirmed" and previous["declaration"] == main:
        return previous["selection_id"]
    return _append(repo, {"attribution_date": main["attribution_date"], "timezone": main["timezone"],
        "saved_at": saved_at, "status": "confirmed", "analysis_run_id": run_id, "declaration": main})


@atomic_write
def withdraw_confirmation(repo, attribution_date, timezone_name, *, saved_at):
    """Explicit tombstone: no fallback to a previous source or saved version."""
    current = next((row for row in confirmations_as_of(repo, saved_at, timezone_name)
                    if row["attribution_date"] == attribution_date), None)
    if not current or current["status"] == "withdrawn":
        return None
    identity = _append(repo, {"attribution_date": attribution_date, "timezone": timezone_name,
        "saved_at": saved_at, "status": "withdrawn", "analysis_run_id": current["analysis_run_id"],
        "declaration": current["declaration"]})
    return identity
