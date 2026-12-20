"""Explicit historical fixture SQL, never imported by the application.

These fixtures create a past timeline out of order. A fixture's SQL arrival
is the simulated *completed* publication, not today's database clock. Only
the specified rows are retimed. Real import and concurrency tests keep the
actual commit clock. A single import may model many independent arrivals.
"""
from __future__ import annotations

import re


def fixture_sql(conn, sql, parameters=()):
    from healthzip.db.publication import _LEDGERS

    matched = re.match(r"\s*(?:INSERT INTO|UPDATE) (\w+)", sql, re.I)
    domain, (_, key, _, stamp) = next((name, spec) for name, spec in _LEDGERS.items()
                                    if spec[0] == matched[1])
    affected = conn.execute(sql.strip().rstrip(";") + f" RETURNING {key},{stamp}", parameters).fetchall()
    for identity, at in affected:
        if not at:
            raise ValueError("fixture_requires_explicit_arrival")
        # Directly seeded past history is an explicit historical publication.
        # Preserve all original ledger fields and event/revision identities.
        current = conn.execute(f"SELECT sequence FROM {domain}_publication WHERE {key}=?", (identity,)).fetchone()
        if current is None:
            continue  # Pre-migration row with no commit receipt.
        seq = conn.execute("INSERT INTO fact_publication(sealed,published_at,published_us) "
                           "VALUES(1,?,healthzip_instant_us(?))", (at, at)).lastrowid
        conn.execute(f"UPDATE {domain}_publication SET sequence=? WHERE {key}=?", (seq, identity))


def fixture_many(conn, sql, parameters):
    for args in parameters:
        fixture_sql(conn, sql, args)


def training_time(_conn=None):
    from healthzip.training import service
    at = service.timestamp()
    from healthzip.training.history_candidates import _instant_microseconds
    return at, _instant_microseconds(at)


def publication_at(at):
    """Place one test transaction on its explicit synthetic commit timeline."""
    from unittest.mock import patch

    from healthzip.training.history_candidates import _instant_microseconds

    return patch("healthzip.db.publication._publication_time", return_value=(at, _instant_microseconds(at)))


def remove_fixture_effects(conn, event=None):
    """Build a pre-revision-16 fixture before simulating event loss."""
    guard = conn.execute("SELECT sql FROM sqlite_master WHERE name='immutable_training_effect_DELETE'").fetchone()[0]
    conn.execute("DROP TRIGGER immutable_training_effect_DELETE")
    try:
        conn.execute("DELETE FROM training_effect WHERE ? IS NULL OR event_id=?", (event, event))
    finally:
        conn.execute(guard)
