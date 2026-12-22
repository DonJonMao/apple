"""Durable visibility for SQLite facts.

A ledger insert and its sequence commit together. A second short transaction
acknowledges the durable prefix *after* COMMIT returns. Neither event time nor
the time spent waiting for COMMIT is evidence that another reader saw a fact.
An interrupted acknowledgement can only delay visibility. Repair never
backdates it. SQLite has one writer, so no earlier uncommitted transaction can
be skipped by another publisher.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from time import monotonic, sleep

from .transactions import connection_transaction


def _instant_microseconds(value):
    """Exact UTC key for accepted ISO timestamps; retain original text separately."""
    if value is None:
        return None
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timezone_required")
    difference = parsed.astimezone(timezone.utc) - datetime(1970, 1, 1, tzinfo=timezone.utc)
    return ((difference.days * 86400 + difference.seconds) * 1000000
            + difference.microseconds)


# One report row, its open publication and the report membership.
REPORT_WRITE_CHANGES = 3
# Seal the pending transaction, then durably acknowledge it.
REPORT_COMMIT_CHANGES = 2
CLOCK_TOLERANCE_US = 1_000_000

# Use stable primary keys, not mutable position or SQLite's reusable rowid.
_LEDGERS = {
    "report": ("joint_period_report", "report_id", "TEXT", "created_at"),
    "action": ("review_action", "action_id", "TEXT", "selected_at"),
    "feedback": ("review_action_event", "event_id", "TEXT", "recorded_at"),
    "source": ("source_revision", "revision_id", "INTEGER", "available_at"),
    "training": ("training_event", "event_id", "TEXT", "recorded_at"),
    "sleep": ("sleep_main_selection", "selection_seq", "INTEGER", "saved_at"),
    "context": ("workflow_context_revision", "context_id", "TEXT", "recorded_at"),
    "retirement": ("workflow_context_event", "event_id", "TEXT", "recorded_at"),
    "profile": ("advice_profile_revision", "revision", "INTEGER", "recorded_at"),
    "recommendation": ("training_recommendation", "candidate_id", "TEXT", "created_at"),
    "current_advice": ("current_training_advice", "advice_id", "TEXT", "created_at"),
    "equipment_setting": ("training_advice_equipment", "setting_id", "TEXT", "created_at"),
    "equipment": ("equipment_instance", "id", "TEXT", "created_at"),
}


class PublicationPending(RuntimeError):
    """Business writes are durable. Confirm before reporting or resubmitting."""


def migrate_publications(conn):
    # Old rows remain a legacy baseline. No commit timestamp can be inferred
    # for them. Existing report JSON, revision IDs and event IDs are untouched.
    conn.execute("""CREATE TABLE IF NOT EXISTS fact_publication(
        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
        input_change INTEGER NOT NULL DEFAULT 1 CHECK(input_change IN (0,1)),
        sealed INTEGER NOT NULL DEFAULT 0 CHECK(sealed IN (0,1)),
        published_at TEXT, published_us INTEGER,
        CHECK ((published_at IS NULL)=(published_us IS NULL)),
        CHECK (published_at IS NULL OR sealed=1))""")
    conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS publication_open
        ON fact_publication(sealed) WHERE sealed=0""")
    conn.execute("""CREATE INDEX IF NOT EXISTS publication_pending
        ON fact_publication(sequence) WHERE published_us IS NULL""")
    conn.execute("""CREATE INDEX IF NOT EXISTS publication_time
        ON fact_publication(published_us,sequence)""")
    conn.execute("""CREATE INDEX IF NOT EXISTS publication_input_time
        ON fact_publication(published_us, sequence) WHERE input_change=1""")
    for name, (table, key, kind, _) in _LEDGERS.items():
        initial = not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                                   (name + "_publication",)).fetchone()
        contributes = int(name != "report")
        conn.execute(f"""CREATE TABLE IF NOT EXISTS {name}_publication(
            {key} {kind} PRIMARY KEY REFERENCES {table}({key}) ON DELETE CASCADE,
            sequence INTEGER REFERENCES fact_publication(sequence))""")
        if initial:
            # The presence of a NULL sequence is explicit legacy provenance.
            # Losing a membership later must never turn a new fact into legacy.
            conn.execute(f"INSERT INTO {name}_publication({key}) SELECT {key} FROM {table}")
        conn.execute(f"CREATE INDEX IF NOT EXISTS {name}_by_publication ON {name}_publication(sequence)")
        conn.execute(f"""CREATE TRIGGER IF NOT EXISTS publish_{name} AFTER INSERT ON {table}
            BEGIN
              INSERT INTO fact_publication(sealed,input_change)
                SELECT 0,{contributes} WHERE NOT EXISTS(SELECT 1 FROM fact_publication WHERE sealed=0);
              UPDATE fact_publication SET input_change=1
                WHERE sealed=0 AND input_change=0 AND {contributes}=1;
              INSERT INTO {name}_publication({key}, sequence)
                SELECT NEW.{key}, sequence FROM fact_publication WHERE sealed=0;
              SELECT CASE WHEN NOT EXISTS(
                SELECT 1 FROM {name}_publication WHERE {key}=NEW.{key} AND sequence IS NOT NULL
              ) THEN RAISE(ABORT,'publication_membership_missing') END;
            END""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS publication_final BEFORE UPDATE ON fact_publication
                  WHEN OLD.published_us IS NOT NULL
                  BEGIN SELECT RAISE(ABORT,'published_receipt_is_final'); END""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_training_import_entity ON training_import_record(source_uuid)")


def _clock():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _publication_time(conn):
    now = _clock()
    conn.observed = now
    us = _instant_microseconds(now)
    last = conn.execute("SELECT published_at,published_us,observed_at FROM fact_publication "
                        "WHERE published_us IS NOT NULL ORDER BY published_us DESC LIMIT 1").fetchone()
    if last and us < last[1] and (last[2] != now or last[1] - us > CLOCK_TOLERANCE_US):
        # Retain the first observation. Recheck UTC under the same writer lock.
        # A sequence number cannot place a later commit inside an earlier cutoff.
        now = datetime.now(timezone.utc).isoformat()
        us = _instant_microseconds(now)
        if us < last[1]:
            return None, None
    if last and last[1] >= us:
        # Two close commits or a regressing device clock must not move the
        # visibility boundary of an already observed publication backwards.
        instant = datetime.fromisoformat(last[0].replace("Z", "+00:00"))
        now, us = (instant + timedelta(microseconds=1)).isoformat(), last[1] + 1
    return now, us


def _confirm(conn, *, writer_held=False):
    """Acquire the writer before sampling time, including during recovery."""
    try:
        if not writer_held:
            conn.execute("BEGIN IMMEDIATE")
        conn.observed = None
        now, us = _publication_time(conn)
        # A time and sequence can coincide on two restored branches.
        conn.execute("UPDATE fact_publication SET sealed=1,published_at=?,published_us=?,"
                     "observed_at=coalesce(observed_at,?),"
                     "publication_id=coalesce(publication_id,lower(hex(randomblob(16)))) "
                     "WHERE published_us IS NULL AND (? IS NOT NULL OR observed_at IS NULL)",
                     (now, us, conn.observed, us))
        if conn.execute("SELECT 1 FROM fact_publication WHERE published_us IS NULL "
                        "AND (? IS NOT NULL OR observed_at IS NULL OR publication_id IS NULL) LIMIT 1",
                        (us,)).fetchone():
            raise sqlite3.IntegrityError("publication_confirmation_incomplete")
        sqlite3.Connection.commit(conn)
        if conn.binding:
            conn.binding.confirmed(conn)
        return us is not None
    except BaseException as exc:
        conn.rollback()
        raise PublicationPending("记录已提交，可见时间尚未确认。请重新打开工作区核对，勿重复提交。") from exc


class PublicationConnection(sqlite3.Connection):
    """Own the physical commit, including connection context managers."""

    publication_ready = False
    binding = None
    _lock = None

    def _release(self):
        if self._lock:
            guard, self._lock = self._lock, None
            guard.__exit__(None, None, None)

    def execute(self, sql, parameters=()):
        # Includes explicit BEGINs and sqlite3's implicit DML transactions.
        if self.binding and not self.in_transaction and self._lock is None and (
                sql.lstrip().split(None, 1)[0].upper() in {"BEGIN", "INSERT", "REPLACE", "UPDATE", "DELETE"}):
            guard = self.binding.hold()
            guard.__enter__()
            self._lock = guard
            try:
                if not sql.lstrip().upper().startswith("BEGIN"):
                    super().execute("BEGIN IMMEDIATE")
                    self.binding.verify(self)
                else:
                    result = super().execute(sql)
                    self.binding.verify(self)
                    return result
            except BaseException:
                self.rollback()
                raise
        return super().execute(sql, parameters)

    def executemany(self, sql, parameters):
        if self.binding and not self.in_transaction:
            self.begin_write()
        return super().executemany(sql, parameters)

    def rollback(self):
        try:
            super().rollback()
        finally:
            self._release()

    def close(self):
        try:
            super().close()
        finally:
            self._release()

    def begin_write(self, *, recover=True):
        """Acquire a fresh writer without pinning a half-published predecessor.

        Another writer may win the lock between a business commit and its
        acknowledgement. Now only the new writer can confirm that prefix.
        Do so *before* starting its own work. Reacquire and recheck since
        a third writer may have won the lock during the handoff.
        """
        held = False
        while True:
            self.execute("BEGIN IMMEDIATE")
            try:
                if not self.publication_ready or not self.execute(
                    "SELECT 1 FROM fact_publication WHERE published_us IS NULL "
                    "AND (?=0 OR observed_at IS NULL) LIMIT 1", (held,)
                ).fetchone():
                    return
                if not recover:
                    # Issuing an already computed report cannot advance its
                    # own inputs, even when the predecessor can be recovered.
                    raise PublicationPending("签发期间有数据尚未确认，暂不能签发。请重新打开工作区。")
                held = not _confirm(self, writer_held=True)
                self._release()
            except BaseException:
                self.rollback()
                raise

    def recover_publications(self):
        if self.in_transaction:
            raise ValueError("publication_recovery_requires_committed_connection")
        if self.execute("SELECT 1 FROM fact_publication WHERE published_us IS NULL LIMIT 1").fetchone():
            try:
                _confirm(self)
            finally:
                self._release()

    def commit(self):
        try:
            if self.binding and self.in_transaction:
                self.binding.verify(self)
            self._commit()
        except BaseException:
            super().rollback()
            raise
        finally:
            self._release()

    def _commit(self):
        if not self.publication_ready or not self.in_transaction:
            return super().commit()
        staged = self.execute("SELECT 1 FROM fact_publication WHERE sealed=0").fetchone()
        if staged:
            sealed = self.execute("UPDATE fact_publication SET sealed=1 WHERE sealed=0")
            if sealed.rowcount != 1:
                raise sqlite3.IntegrityError("publication_seal_failed")
        super().commit()
        if staged and not _confirm(self):
            raise PublicationPending(_CLOCK_NOTICE)

    def __enter__(self):
        # sqlite3's default context manager defers BEGIN until the first DML.
        # That permits the first nested service to commit the caller's work.
        if not hasattr(self, "_scopes"):
            self._scopes = []
        scope = connection_transaction(self)
        conn = scope.__enter__()
        self._scopes.append(scope)
        return conn

    def __exit__(self, *exc):
        return self._scopes.pop().__exit__(*exc)


def check_publication_schema(conn):
    expected = {"fact_publication", "sync_event_receipt", "publication_final"}
    for domain in _LEDGERS:
        expected.update((domain + "_publication", "publish_" + domain))
    found = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table','trigger') AND name IN ("
        + ",".join("?" for _ in expected) + ")", tuple(expected))}
    if found != expected:
        raise ValueError("incomplete_publication_schema:" + ",".join(sorted(expected - found)))


_CLOCK_NOTICE = "已存入、发布时间待核。系统时钟回拨，请校时后重开工作区或查看原始记录。"


def check_training_receipt(conn, event_id):
    """A durable business result alone is insufficient to acknowledge a retry."""
    if _installed(conn, check_clock=False):
        pending = conn.execute(
            "SELECT p.* FROM training_publication JOIN fact_publication p USING(sequence) "
            "WHERE event_id=? AND sealed=1 AND published_us IS NULL", (event_id,),
        ).fetchone()
        if pending:
            observed = "observed_at" in pending.keys() and pending["observed_at"]
            raise PublicationPending(_CLOCK_NOTICE if observed else "已存入，正在确认发布时间。")


def _check_clock(conn):
    if conn.binding:
        conn.binding.verify(conn)
    # A long-lived revision-15 reader can observe a later schema upgrade.
    # Only cache the positive capability, never the absence of the field.
    if not getattr(conn, "_has_observed_clock", False):
        conn._has_observed_clock = any(r[1] == "observed_at" for r in conn.execute(
            "PRAGMA table_info(fact_publication)"))
    if conn._has_observed_clock:
        last = conn.execute("SELECT published_us FROM fact_publication WHERE observed_at IS NOT NULL "
                            "ORDER BY sequence DESC LIMIT 1").fetchone()
        if last and (last[0] is None or last[0] > (
                _instant_microseconds(datetime.now(timezone.utc)) + CLOCK_TOLERANCE_US)):
            raise PublicationPending(_CLOCK_NOTICE)


def _installed(conn, *, check_clock=True):
    if isinstance(conn, PublicationConnection):
        if not conn.publication_ready and conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='fact_publication'"
        ).fetchone():
            check_publication_schema(conn)
            conn.publication_ready = True
        if conn.publication_ready and check_clock:
            _check_clock(conn)
        return conn.publication_ready
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE name='fact_publication'").fetchone())


_CONFIRM_WAIT = 0.25
_CONFIRM_POLL = 0.005


def ensure_publications_ready(conn, *, include_unsealed=False):
    """Reject a pending prefix before using cached or uncached results."""
    if not _installed(conn):
        return False
    # An unsealed receipt outside our transaction means a raw connection
    # committed without going through PublicationConnection.commit().
    # Never turn that state into a cached empty result at the new revision.
    sql = ("SELECT 1 FROM fact_publication WHERE published_us IS NULL"
           + (" AND sealed=1" if conn.in_transaction and not include_unsealed else "") + " LIMIT 1")
    if conn.execute(sql).fetchone():
        # Give an active publisher the chance to finish without taking its
        # writer lock. Never wait inside a pinned snapshot or retry a write.
        deadline = monotonic() + _CONFIRM_WAIT
        while conn.in_transaction or conn.execute(sql).fetchone():
            if conn.in_transaction or monotonic() >= deadline:
                raise PublicationPending("记录已提交，正在确认可见时间。请重试或重新打开工作区。")
            sleep(_CONFIRM_POLL)
    return True


@contextmanager
def published_read(repo):
    """Acquire one confirmed read view. Never repeat caller code or end its transaction."""
    deadline = monotonic() + _CONFIRM_WAIT
    nested = repo.conn.in_transaction
    acquiring = True
    while True:
        try:
            with repo.transaction():
                ensure_publications_ready(repo.conn, include_unsealed=True)
                acquiring = False
                yield
            return
        except PublicationPending:
            if nested or not acquiring or monotonic() >= deadline:
                raise
            # A new WAL view can observe the peer's confirmation. The old one cannot.
            sleep(_CONFIRM_POLL)


def publication_snapshot(repo, cutoff_time):
    conn = repo.conn
    us = _instant_microseconds(cutoff_time)
    if not _installed(conn):
        return {"version": 1, "sequence": 0}
    # The two fields are evaluated on the same SQLite read snapshot. A
    # partially published prefix cannot be frozen, even by its own writer.
    seq, pending = conn.execute("""SELECT
        (SELECT max(sequence) FROM fact_publication WHERE input_change=1 AND published_us<=?),
        EXISTS(SELECT 1 FROM fact_publication WHERE published_us IS NULL)""", (us,)).fetchone()
    if pending:
        raise PublicationPending("有未完成发布的记录，暂不能签发。请完成写入或重新打开工作区。")
    return {"version": 1, "sequence": seq or 0}


def only_training_kind_since(conn, before, after, kind):
    """Prove a publication delta consists exclusively of one training kind.

    The only consumer is an intermediate per-target computation. It still
    checks each affected target separately. Unknown or mixed inputs are
    never reusable. A frozen issue always requires an exact sequence.
    """
    low, high = before["sequence"], after["sequence"]
    if low >= high or before["version"] != after["version"]:
        return False
    other = " OR ".join(
        f"EXISTS(SELECT 1 FROM {domain}_publication m WHERE m.sequence=p.sequence)"
        for domain in _LEDGERS if domain not in {"report", "training"})
    count, mixed = conn.execute(f"""
        SELECT count(*),max(
            NOT EXISTS (SELECT 1 FROM training_publication m WHERE m.sequence=p.sequence)
            OR EXISTS (SELECT 1 FROM training_publication m LEFT JOIN training_event e USING(event_id)
                       WHERE m.sequence=p.sequence AND (e.entity_type IS NOT ? OR e.status IS NOT 'applied'))
            OR {other})
        FROM fact_publication p WHERE p.sequence>? AND p.sequence<=? AND input_change=1
    """, (kind, low, high)).fetchone()
    return bool(count) and not mixed


def _visibility(conn, domain, cutoff_time, alias):
    if not alias.isidentifier():
        raise ValueError("invalid_publication_alias")
    if not ensure_publications_ready(conn):
        return "1", ()
    key = _LEDGERS[domain][1]
    # The ledger filter on event/availability time is independently required.
    return (f"EXISTS (SELECT 1 FROM {domain}_publication m LEFT JOIN fact_publication p USING(sequence) "
            f"WHERE m.{key}={alias}.{key} AND (m.sequence IS NULL OR p.published_us<=?))",
            (_instant_microseconds(cutoff_time),))


def _effective_time(conn, domain, alias):
    if not alias.isidentifier():
        raise ValueError("invalid_publication_alias")
    _, key, _, clock = _LEDGERS[domain]
    original = f"{alias}.{clock}"
    if not ensure_publications_ready(conn):
        return original
    # Preserve the original spelling for historical rows and later declarations.
    return (f"(SELECT CASE WHEN m.sequence IS NULL THEN {original} WHEN p.published_us IS NULL THEN NULL "
            f"WHEN p.published_us>healthzip_instant_us({original}) THEN p.published_at ELSE {original} END "
            f"FROM {domain}_publication m LEFT JOIN fact_publication p USING(sequence) WHERE m.{key}={alias}.{key})")


def training_visibility(conn, cutoff_time, alias="training_event"):
    return _visibility(conn, "training", cutoff_time, alias)


def source_visibility(conn, cutoff_time, alias="source_revision"):
    return _visibility(conn, "source", cutoff_time, alias)


def sleep_visibility(conn, cutoff_time, alias="sleep_main_selection"):
    return _visibility(conn, "sleep", cutoff_time, alias)


def recommendation_visibility(conn, cutoff_time, alias="training_recommendation"):
    return _visibility(conn, "recommendation", cutoff_time, alias)


def training_publication_time(conn, alias="training_event"):
    return _effective_time(conn, "training", alias)


def source_publication_time(conn, alias="source_revision"):
    return _effective_time(conn, "source", alias)


def sleep_publication_time(conn, alias="sleep_main_selection"):
    return _effective_time(conn, "sleep", alias)


def context_publication_time(conn):
    return _effective_time(conn, "context", "workflow_context_revision")


def retirement_publication_time(conn):
    return _effective_time(conn, "retirement", "workflow_context_event")


def profile_visibility(conn, cutoff_time):
    return _visibility(conn, "profile", cutoff_time, "advice_profile_revision")


def recommendation_publication_time(conn, alias="training_recommendation"):
    return _effective_time(conn, "recommendation", alias)


def current_advice_publication_time(conn):
    return _effective_time(conn, "current_advice", "current_training_advice")


def equipment_setting_publication_time(conn):
    return _effective_time(conn, "equipment_setting", "training_advice_equipment")


def equipment_publication_time(conn):
    return _effective_time(conn, "equipment", "equipment_instance")


def report_publication_time(conn, alias="joint_period_report"):
    return _effective_time(conn, "report", alias)


def action_visibility(conn, cutoff_time, alias="review_action"):
    return _visibility(conn, "action", cutoff_time, alias)


def feedback_visibility(conn, cutoff_time, alias="review_action_event"):
    return _visibility(conn, "feedback", cutoff_time, alias)
