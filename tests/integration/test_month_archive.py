"""G32–35. Isolated local stores, independent expected identities, controlled transport."""
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import pytest

from healthzip.ai.consent import NetworkConsent
from healthzip.db import revision17, workspace
from healthzip.db.repository import REPOSITORY_MIGRATION_REVISION, Repository
from healthzip.training.service import TrainingService
from healthzip.workflows import period_report
from healthzip.workflows.period_report import create_report, explain_month, load_report, open_month
from healthzip.workflows.report_catalog import archived_month_id, month_explanations
from healthzip.workflows.report_objects import audit_bundle, reconstruct_report
from tests.integration.test_muscle_judgment_issuance import _checked, _runtime
from tests.integration.test_muscle_judgment_issuance import seeded as seeded
from tests.integration.test_report_month_identity import END, ZONE, _training

MONTH = "2026-11"


def _issue(repo, key="original", *, cutoff=END, zone=ZONE, **options):
    return create_report(repo, {"cutoff_time": cutoff, "timezone": zone}, period="month",
        report_month=MONTH, request_id=key, knowledge_root=repo.path.parent / "missing", **options)


def _counts(repo):
    return tuple(repo.one(f"SELECT count(*) FROM {table}")[0] for table in (
        "joint_period_report", "month_archive", "report_publication", "month_request",
        "analysis_run", "report_content_object"))


def test_eight_simultaneous_requests_and_lost_responses_have_one_durable_issue(tmp_path):
    path = tmp_path / "race.db"
    with closing(Repository(path)) as repo:
        TrainingService(repo)
    barrier = Barrier(8)

    def issue(index):
        with closing(Repository(path)) as repo:
            barrier.wait(timeout=30)
            return _issue(repo, str(index), cutoff=f"2026-12-0{index + 1}T00:00:00+08:00")

    with ThreadPoolExecutor(max_workers=8) as workers:
        issued = list(workers.map(issue, range(8)))
    first = issued[0]
    assert first["archive_kind"] == "official" and all(item == first for item in issued)
    with closing(Repository(path)) as repo:
        before = _counts(repo)
        assert before[:5] == (1, 1, 1, 7, 1)
        assert tuple(repo.one("SELECT * FROM month_archive")) == ("local", MONTH, first["report_id"])
        for index in range(8):
            assert _issue(repo, str(index), cutoff=f"2026-12-0{index + 1}T00:00:00+08:00") == first
            with pytest.raises(ValueError, match="different_inputs"):
                _issue(repo, str(index), cutoff="2026-12-20T00:00:00+08:00")
        assert _counts(repo) == before
        assert archived_month_id(repo, MONTH, user_id="other") is None


@pytest.mark.parametrize("trigger", [
    "BEFORE INSERT ON month_archive BEGIN SELECT RAISE(IGNORE); END",
    "AFTER INSERT ON month_archive BEGIN UPDATE joint_period_report SET markdown='foreign'; END",
    "AFTER INSERT ON month_archive BEGIN SELECT RAISE(ABORT,'interrupted'); END",
    "BEFORE INSERT ON joint_period_report BEGIN SELECT RAISE(IGNORE); END",
])
def test_report_and_address_roll_back_as_a_unit(tmp_path, trigger):
    with closing(Repository(tmp_path / "failed.db")) as repo:
        TrainingService(repo)
        before = _counts(repo)
        repo.conn.execute("CREATE TEMP TRIGGER stop " + trigger)
        with pytest.raises((sqlite3.IntegrityError, ValueError), match="interrupted|write_conflict"):
            _issue(repo)
        assert _counts(repo) == before and not repo.conn.in_transaction
        repo.conn.execute("DROP TRIGGER stop")
        report = _issue(repo)
        assert open_month(repo, MONTH) == report and _counts(repo)[:3] == (1, 1, 1)


def test_reopen_and_download_never_regenerate_or_send_after_correction(tmp_path, monkeypatch):
    with closing(Repository(tmp_path / "signed.db")) as repo:
        TrainingService(repo).create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
        _training(repo, "2026-11-12T18:00:00+08:00")
        first = _issue(repo)
        original = audit_bundle(repo, first["report_id"])
        _training(repo, "2026-11-15T18:00:00+08:00", available="2026-12-02T09:00:00+08:00")
        later = "2026-12-03T12:00:00+08:00"

        def forbidden(*args, **kwargs):
            pytest.fail("Unexpected calculation, issue or network request while reopening")

        with monkeypatch.context() as m:
            for name in ("_assemble", "_knowledge_identity", "render_report", "verify_staged_report"):
                m.setattr(period_report, name, forbidden)
            before = repo.conn.total_changes
            assert open_month(repo, MONTH) == first
            assert load_report(repo, first["report_id"]) == first
            assert audit_bundle(repo, first["report_id"]) == original
            assert repo.conn.total_changes == before
            assert _issue(repo, "reopen", cutoff=later, zone="UTC", judgment_request=_runtime(forbidden)) == first
        assert reconstruct_report(original) == load_report(repo, first["report_id"], include_details=True)
        assert first["record_coverage"]["training_dates"] == ["2026-11-12"]
        custom = _issue(repo, "review", cutoff=later, mode="retrospective")
        assert custom["record_coverage"]["training_dates"] == ["2026-11-12", "2026-11-15"]
        alternate = _issue(repo, "count", cutoff=later, display_count=3)
        assert len(alternate["multi_period"]["periods"]) == 3
        for item in (alternate, custom):
            assert item["archive_kind"] == "custom" and item["report_id"] != first["report_id"]
            assert load_report(repo, item["report_id"]) == item
        assert open_month(repo, MONTH) == first
        assert _counts(repo)[:3] == (3, 1, 3)


def test_ambiguous_legacy_issues_have_exact_reads_and_no_implicit_replacement(tmp_path):
    with closing(Repository(tmp_path / "old.db")) as repo:
        for identity in ("old-a", "old-b"):
            data = {"period": "month", "report_month": MONTH, "report_window": {"complete": True},
                    "report_id": identity, "fact_evidence": identity, "publication_snapshot": {"version": 1}}
            repo.conn.execute("INSERT INTO joint_period_report VALUES(?, 'local', ?, ?, ?)",
                              (identity, END, json.dumps(data), identity + " 旧稿\n"))
        repo.conn.commit()
        with pytest.raises(ValueError, match="legacy_month_ambiguous"):
            _issue(repo)
        for identity in ("old-a", "old-b"):
            assert load_report(repo, identity)["markdown"].encode() == (identity + " 旧稿\n").encode()
        assert _counts(repo)[:2] == (2, 0)


def test_existing_managed_revision16_upgrade_is_rollback_safe(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    path = tmp_path / "prior.db"
    state = workspace.activate(path, create=True)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("DROP TABLE month_request")
        conn.execute("DROP TABLE month_archive")
        conn.execute("UPDATE schema_meta SET value='16' WHERE key='repository_migration_revision'")
        conn.commit()
    migrate = revision17.migrate

    def interrupt(conn):
        migrate(conn)
        raise RuntimeError("simulated interruption")

    with monkeypatch.context() as m, pytest.raises(RuntimeError, match="simulated interruption"):
        m.setattr(revision17, "migrate", interrupt)
        Repository(path)
    with closing(sqlite3.connect(path)) as conn:
        assert not conn.execute("SELECT name FROM sqlite_master WHERE name='month_archive'").fetchone()
        assert workspace.inspect(path)["revision"] == 16
    with closing(Repository(path)) as repo:
        assert repo.activation_id == state["activation_id"]
        assert repo.workspace_uuid == state["workspace_uuid"]
        assert workspace.inspect(path)["revision"] == REPOSITORY_MIGRATION_REVISION
        assert _counts(repo)[:4] == (0, 0, 0, 0)
    backup = next((tmp_path / ".healthzip").glob("upgrade-*.sqlite3"))
    assert workspace.inspect(backup)["revision"] == 16
    monkeypatch.setenv("HOME", str(tmp_path / "not-the-owner"))
    with pytest.raises(workspace.WorkspaceError, match="受管副本尚未启用"):
        Repository(backup)
    assert workspace.inspect(backup)["revision"] == 16


def test_explanation_has_its_own_receipt_and_revocation_blocks_new_transport(seeded):
    path, knowledge, _ = seeded
    sent = []

    def transport(_endpoint, _config, request, _timeout):
        sent.append(request)
        return _checked(request)

    consent = NetworkConsent(True)
    request = _runtime(transport, consent=consent)
    with closing(Repository(path)) as repo:
        facts = create_report(repo, {"cutoff_time": END, "timezone": ZONE}, period="month",
                              report_month=MONTH, knowledge_root=knowledge, request_id="facts")
        bundle = audit_bundle(repo, facts["report_id"])
        assert not sent and not list(month_explanations(repo, facts))
        args = dict(judgment_request=request, request_owner="owner", request_scope="month", knowledge_root=knowledge)
        for _ in range(2):
            assert explain_month(repo, facts["report_id"], request_id="explain", **args) == facts
        assert len(sent) == 1
        attached, = month_explanations(repo, facts)
        assert attached["report_id"] == facts["report_id"]
        assert attached["muscle_judgments"][0]["status"] == "completed"
        assert not list(month_explanations(repo, facts, user_id="different"))
        consent.set_allowed(False)
        assert explain_month(repo, facts["report_id"], request_id="revoked", **args) == facts
        assert len(sent) == 1 and list(month_explanations(repo, facts)) == [attached]
        assert _counts(repo)[:3] == (1, 1, 1)
        assert audit_bundle(repo, facts["report_id"]) == bundle
        assert open_month(repo, MONTH) == facts


def test_implicit_month_and_partial_preview_never_claim_complete_archive(tmp_path):
    with closing(Repository(tmp_path / "partial.db")) as repo:
        view = {"cutoff_time": "2026-11-30T23:59:59+08:00", "timezone": ZONE}
        implicit = create_report(repo, view, period="month", knowledge_root=tmp_path / "empty")
        partial = _issue(repo, "partial", cutoff=view["cutoff_time"])
        custom = _issue(repo, "custom", display_count=2)
        assert implicit["report_month"] == MONTH and implicit["archive_kind"] == partial["archive_kind"] == "partial"
        assert custom["archive_kind"] == "custom" and open_month(repo, MONTH) is None
        for prior in (implicit, partial, custom):
            with pytest.raises(sqlite3.IntegrityError, match="invalid_month_archive_target"), repo.transaction():
                repo.conn.execute("INSERT INTO month_archive VALUES('local',?,?)", (MONTH, prior["report_id"]))
            assert load_report(repo, prior["report_id"]) == prior
        original = _issue(repo)
        assert open_month(repo, MONTH) == original
        for owner, month in (("local", "2026-10"), ("different", MONTH)):
            with pytest.raises(sqlite3.IntegrityError, match="invalid_month_archive_target"), repo.transaction():
                repo.conn.execute("INSERT INTO month_archive VALUES(?,?,?)", (owner, month, original["report_id"]))
        assert _counts(repo)[:4] == (4, 1, 4, 0)


def test_same_explanation_request_is_serialized_and_damaged_bytes_are_not_used(seeded):
    path, knowledge, _ = seeded
    calls = []

    def transport(_endpoint, _config, request, _timeout):
        calls.append(request)
        return _checked(request)

    with closing(Repository(path)) as repo:
        original = create_report(repo, {"cutoff_time": END, "timezone": ZONE}, period="month",
                                 report_month=MONTH, knowledge_root=knowledge, request_id="original")
    args = dict(judgment_request=_runtime(transport), request_id="shared", request_owner="author",
                request_scope="scope", knowledge_root=knowledge)
    barrier = Barrier(4)

    def run(_index):
        with closing(Repository(path)) as repo:
            barrier.wait(timeout=30)
            return explain_month(repo, original["report_id"], **args)

    with ThreadPoolExecutor(max_workers=4) as workers:
        assert list(workers.map(run, range(4))) == [original] * 4
    with closing(Repository(path)) as repo:
        assert len(calls) == len(list(month_explanations(repo, original))) == 1
        with pytest.raises(ValueError, match="different_inputs"):
            explain_month(repo, original["report_id"], **{**args, "request_owner": "other"})
        with repo.transaction():
            assert repo.conn.execute("UPDATE report_content_object SET payload_json='{}' "
                                     "WHERE kind='month-explanation'").rowcount == 1
        with pytest.raises(ValueError, match="object_digest_mismatch"):
            list(month_explanations(repo, original))
        assert open_month(repo, MONTH) == original
        assert _counts(repo)[:4] == (1, 1, 1, 1)


def test_retargeted_receipt_rolls_back_and_retries_without_reissuing(tmp_path):
    with closing(Repository(tmp_path / "receipt.db")) as repo:
        first = _issue(repo)
        before = _counts(repo)
        repo.conn.execute("""CREATE TEMP TRIGGER hide_before_save BEFORE INSERT ON month_request
            BEGIN SELECT RAISE(IGNORE); END""")
        with pytest.raises(ValueError, match="month_receipt_mismatch"):
            _issue(repo, "another")
        assert before == _counts(repo)
        repo.conn.execute("DROP TRIGGER hide_before_save")
        assert _issue(repo, "another") == first
        with repo.transaction():
            repo.conn.execute("DROP TRIGGER immutable_month_request_UPDATE")
            repo.conn.execute("UPDATE month_request SET receipt_json=json_set(receipt_json,'$.signature','changed')")
        with pytest.raises(ValueError, match="month_receipt_mismatch"):
            _issue(repo, "another")
        assert open_month(repo, MONTH) == first


def test_unsigned_legacy_link_stays_in_the_original_with_a_warning(tmp_path):
    from healthzip.ui.phase4_report import _report_notices
    from healthzip.workflows.report_catalog import report_finding_links

    # An old issue linked the wrong set at creation time. There is no signed
    # evidence from which we could derive a replacement or certify that link.
    with closing(Repository(tmp_path / "unverified.db")) as repo:
        data = {"period": "month", "report_month": MONTH, "report_id": "legacy",
                "report_window": {"complete": True}, "version": "historical",
                "finding_links": [{"refs": ["wrong-set"]}]}
        raw, text = json.dumps(data), "旧件\n"
        with repo.transaction():
            repo.conn.execute("INSERT INTO joint_period_report VALUES(?, 'local', ?, ?, ?)",
                              ("legacy", END, raw, text))
        original = load_report(repo, "legacy")
        assert original["markdown"].encode() == text.encode()
        assert report_finding_links(repo, original) == data["finding_links"]
        assert any("原组的对应关系无法核实" in message for message in _report_notices(repo, original))
        for operation in [lambda: open_month(repo, MONTH), lambda: _issue(repo)]:
            with pytest.raises(ValueError, match="legacy_month_unverified"):
                operation()
        assert _counts(repo)[:2] == (1, 0)
        assert tuple(repo.one("SELECT payload_json,markdown FROM joint_period_report")) == (raw, text)
