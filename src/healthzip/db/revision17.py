"""Append-only addresses for complete months and their additional requests."""


def migrate(conn):
    from .revision16 import refresh_interval_ids

    # Earlier upgrades already index competing intervals. Revision 16 did
    # not nominate the other copy when only one export recorded its device.
    prior = conn.execute("SELECT value FROM schema_meta WHERE key='repository_migration_revision'").fetchone()
    if prior and prior[0] == "16":
        refresh_interval_ids(conn)
    # An old report does not attest that it was the official issue. In particular
    # there can already be several previews and explanations for a single month.
    # Never pick a winner by creation time or rewrite the original signed bytes.
    conn.execute("""CREATE TABLE IF NOT EXISTS month_archive(
        user_id TEXT NOT NULL, report_month TEXT NOT NULL,
        report_id TEXT NOT NULL UNIQUE REFERENCES joint_period_report(report_id),
        PRIMARY KEY(user_id,report_month))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS month_request(
        user_id TEXT NOT NULL, request_key TEXT NOT NULL,
        report_id TEXT NOT NULL REFERENCES joint_period_report(report_id),
        receipt_json TEXT NOT NULL, PRIMARY KEY(user_id,request_key))""")
    conn.execute("CREATE INDEX IF NOT EXISTS month_requests ON month_request(user_id,report_id)")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS month_archive_target
        BEFORE INSERT ON month_archive WHEN NOT EXISTS(
            SELECT 1 FROM joint_period_report r WHERE r.report_id=NEW.report_id AND r.user_id=NEW.user_id
              AND json_extract(r.payload_json,'$.period')='month'
              AND json_extract(r.payload_json,'$.report_month')=NEW.report_month
              AND json_extract(r.payload_json,'$.archive_kind')='official')
        BEGIN SELECT RAISE(ABORT,'invalid_month_archive_target'); END""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS month_request_target
        BEFORE INSERT ON month_request WHEN NOT EXISTS(
            SELECT 1 FROM joint_period_report r WHERE r.report_id=NEW.report_id AND r.user_id=NEW.user_id
              AND json_extract(r.payload_json,'$.receipt_digest')=json_extract(NEW.receipt_json,'$.receipt_digest')
              AND json_extract(NEW.receipt_json,'$.report_id')=r.report_id
              AND json_extract(NEW.receipt_json,'$.user_id')=r.user_id
              AND json_extract(NEW.receipt_json,'$.request_key')=NEW.request_key)
        BEGIN SELECT RAISE(ABORT,'invalid_month_request_target'); END""")
    for name in ("month_archive", "month_request"):
        for verb in ("UPDATE", "DELETE"):
            conn.execute(f"""CREATE TRIGGER IF NOT EXISTS immutable_{name}_{verb}
                BEFORE {verb} ON {name} BEGIN SELECT RAISE(ABORT,'immutable_month_reference'); END""")


def verify(conn):
    expected = {name for table in ("month_archive", "month_request")
                for name in (table, f"{table}_target", f"immutable_{table}_UPDATE", f"immutable_{table}_DELETE")}
    if expected - {row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE name IN (" + ",".join("?" for _ in expected) + ")",
            tuple(expected))}:
        raise ValueError("incomplete_revision_17")
