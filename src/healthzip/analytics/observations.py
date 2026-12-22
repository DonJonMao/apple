"""Canonical observation adapters use the existing source revision ledger, never P1 cards."""
from healthzip.db.temporal_schema import current_source_rows, samples_as_of
from healthzip.science.contracts import canonical_hash, source_evidence
from healthzip.science.observations import REGISTRY_VERSION, definitions, evaluate_all


def source_records(rows, table, source_filter=(), *, include_raw_id=True):
    """Give selected ledger rows the same table-qualified identities in every view."""
    records = []
    for original in rows:
        source = original.get("source_name") or original.get("source_bundle_id") or original.get("source")
        if source_filter and table != "subjective_log" and source not in source_filter:
            continue
        end = original.get("end_utc") or original.get("measured_at") or original.get("observed_at")
        row = dict(original, record_kind=table, id=f"{table}:{original['id']}",
                   source_name=source, event_start=original.get("start_utc") or end, event_end=end)
        if include_raw_id:
            row["raw_id"] = original["id"]
        if row.get("retrospective") and not row.get("temporal_provenance"):
            row["temporal_provenance"] = "retrospective_snapshot"
        records.append(row)
    return records


def pending_records(rows, source_filter=()):
    """Only carry the references needed to explain a quarantined measurement."""
    return [
        {"id": row["id"], "record_kind": "health_sample", "canonical_type": row["canonical_type"],
         "event_start": row["event_start"], "event_end": row["event_end"],
         "count_exclusion_reason": row["reason"], **source_evidence(row)}
        for row in source_records(rows, "health_sample", source_filter)
    ]


def for_repository(repo, *, cutoff_time, window_start, window_end, timezone_name='UTC', retrospective=False, source_filter=()):
    types = sorted(d['canonical_type'] for d in definitions().values())
    excluded = []
    options = {'window_start': window_start, 'window_end': window_end, 'canonical_types': types, 'excluded': excluded}
    rows = (current_source_rows(repo, 'health_sample', **options) if retrospective else
            samples_as_of(repo, cutoff_time, 'health_sample', **options))
    records = source_records(rows, "health_sample", source_filter)
    inputs = records + pending_records(excluded, source_filter)
    metrics = evaluate_all(inputs, cutoff_time=cutoff_time, window_start=window_start, window_end=window_end,
        context={'timezone': timezone_name, 'retrospective': retrospective})
    return {'metrics': metrics, 'registry_version': REGISTRY_VERSION,
        'input_hash': canonical_hash({'records': inputs, 'cutoff_time': cutoff_time,
            'window_start': window_start, 'window_end': window_end, 'retrospective': retrospective}),
        'query_plan': {'table': 'health_sample', 'canonical_types': types, 'returned_records': len(records),
            'revision_policy': 'existing_latest_visible_revision_before_window_filter'}}
