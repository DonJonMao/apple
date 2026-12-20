"""One append operation for audit events, including the legacy quick recorder."""

from __future__ import annotations


def append_event(conn, *, event_id, user_id, device_id, kind, identity, action, base_revision,
                 digest, payload, occurred, recorded, status, before, after, result):
    # The caller owns the transaction that wrote the facts. A missing audit row
    # must roll back that transaction, including a trigger that ignored INSERT.
    if not conn.in_transaction or not event_id or status not in {"applied", "conflicted"}:
        raise ValueError("invalid_training_event_append")
    return conn.execute(
        "INSERT INTO training_event(event_id,user_id,device_id,entity_type,entity_id,action,"
        "base_revision,payload_hash,payload_json,occurred_at,recorded_at,status,before_json,"
        "after_json,result_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (event_id, user_id, device_id, kind, identity, action, base_revision, digest,
         payload, occurred, recorded, status, before, after, result),
    )
