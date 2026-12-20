"""A historical issue owns the committed data clock it actually observed."""

import json
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from healthzip.analytics.cache import clear
from healthzip.db.publication import PublicationPending, publication_snapshot
from healthzip.db.repository import Repository
from healthzip.importers.incremental import import_json_payload
from healthzip.workflows import period_report
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import audit_bundle, reconstruct_report


def _now():
    return datetime.now(timezone.utc).isoformat()


def _insert(repo, day, name):
    item = {"id": name, "type": "weight_body_mass", "date": day + "T12:00:00Z", "value": 80, "unit": "kg"}
    assert import_json_payload({"samples": [item]}, repo, source_name="synthetic").new == 1


def _issue(repo, period, day, cutoff, request, **kwargs):
    options = {
        "day": {"report_date": day},
        "week": {"week_start": (datetime.fromisoformat(day).date()
                                - timedelta(days=datetime.fromisoformat(day).weekday())).isoformat()},
        "month": {"report_month": day[:7]},
    }
    return create_report(repo, {"cutoff_time": cutoff, "timezone": "UTC"}, period=period,
                         request_id=request, knowledge_root=repo.path.parent / "missing", **options[period], **kwargs)


@pytest.mark.parametrize("period", ["day", "week", "month"])
def test_report_boundary_is_after_commit_and_historical_replay_does_not_retimestamp(tmp_path, monkeypatch, period):
    day = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    path = tmp_path / "synthetic.db"
    with closing(Repository(path)) as writer, closing(Repository(path)) as reader:
        finish = writer.finish_batch
        clocks = []

        def before_commit(*args, **kwargs):
            cutoff = _now()
            clocks.append((cutoff, publication_snapshot(reader, cutoff)))
            return finish(*args, **kwargs)

        monkeypatch.setattr(writer, "finish_batch", before_commit)
        _insert(writer, day, "weight")
        (during, seen), = clocks
        after = _now()
        published = publication_snapshot(reader, after)
        assert published["sequence"] > seen["sequence"]
        assert publication_snapshot(reader, during) == seen

        early = _issue(reader, period, day, during, "early", include_details=True)
        late = _issue(reader, period, day, after, "late", include_details=True)
        assert early["calendar_facts"]["days"][day]["body"]["record_count"] == 0
        assert late["calendar_facts"]["days"][day]["body"]["record_count"] == 1
        assert early["publication_snapshot"] == early["validation"]["publication_snapshot"] == seen
        assert late["publication_snapshot"] == late["validation"]["publication_snapshot"] == published
        assert publication_snapshot(reader, _now()) == published

        stages = []
        copy = _issue(reader, period, day, after, "hot", progress=stages.append)
        assert "复用已核对的报告内容" in stages
        assert copy["publication_snapshot"] == published
        assert copy["content_signature"] == late["content_signature"]
        _insert(writer, day, "additional")
        assert publication_snapshot(reader, _now())["sequence"] > published["sequence"]

    with closing(Repository(path)) as reopened:
        clear()

        def no_live_clock(*args, **kwargs):
            pytest.fail("Reopening a frozen issue must never consult the live publication clock")

        monkeypatch.setattr(period_report, "publication_snapshot", no_live_clock)
        assert _issue(reopened, period, day, after, "late", include_details=True) == late
        assert load_report(reopened, early["report_id"])["publication_snapshot"] == seen
        assert reconstruct_report(audit_bundle(reopened, early["report_id"])) == early
        assert reopened.one("SELECT COUNT(*) FROM joint_period_report")[0] == 3


@pytest.mark.parametrize("hot", [False, True])
def test_publication_alone_blocks_a_stale_issue_even_when_legacy_counters_match(tmp_path, monkeypatch, hot):
    day = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    cutoff = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    path = tmp_path / "race.db"
    with closing(Repository(path)) as reader, closing(Repository(path)) as writer:
        # Simulate two calls seeing the same legacy invalidation counter. The
        # committed publication boundary must independently reject the race.
        monkeypatch.setattr(period_report, "input_version", lambda *args, **kwargs: {})
        first = _issue(reader, "day", day, cutoff, "before")
        if not hot:
            clear()
        stages = []

        def commit_during_issue(stage):
            stages.append(stage)
            if stage == "保存冻结版本":
                _insert(writer, day, "late")

        with pytest.raises(ValueError, match="concurrent_joint_report_inputs_changed_retry_required"):
            _issue(reader, "day", day, cutoff, "race", progress=commit_during_issue)
        assert ("复用已核对的报告内容" in stages) is hot
        assert not reader.conn.in_transaction
        assert reader.one("SELECT COUNT(*) FROM joint_period_report")[0] == 1
        assert load_report(reader, first["report_id"]) == first
        retry = _issue(reader, "day", day, cutoff, "race")
        assert retry["publication_snapshot"]["sequence"] > first["publication_snapshot"]["sequence"]
        assert retry["input_snapshot"] != first["input_snapshot"]


def test_reconstructed_content_cannot_claim_a_different_publication(tmp_path):
    day = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    with closing(Repository(tmp_path / "synthetic.db")) as repo:
        doc = _issue(repo, "day", day, _now(), "issue")
        bundle = audit_bundle(repo, doc["report_id"])
        content = bundle["content_objects"][bundle["report_manifest"]["content_ref"]]
        for wrong in (False, -1, 0.0, 1 + doc["publication_snapshot"]["sequence"]):
            content["publication_snapshot"]["sequence"] = wrong
            with pytest.raises(ValueError, match="frozen_report_publication_"):
                reconstruct_report(bundle)
        manifest = json.loads(repo.one("SELECT payload_json FROM joint_period_report")[0])
        manifest["validation"]["publication_snapshot"]["sequence"] += 1
        repo.conn.execute("UPDATE joint_period_report SET payload_json=?", (json.dumps(manifest, ensure_ascii=False),))
        repo.conn.commit()
        with pytest.raises(ValueError, match="frozen_report_signature_mismatch"):
            load_report(repo, doc["report_id"])


def test_offline_replay_requires_both_signed_projections_and_an_unchanged_receipt(tmp_path):
    day = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    with closing(Repository(tmp_path / "synthetic.db")) as repo:
        doc = _issue(repo, "day", day, _now(), "issue", include_details=True)
        original = json.loads(json.dumps(audit_bundle(repo, doc["report_id"]), sort_keys=True))
    assert reconstruct_report(original) == doc
    for mutation in ("reading", "both_and_receipt", "missing_reading", "inline"):
        bundle = deepcopy(original)
        manifest = bundle["report_manifest"]
        objects = bundle["content_objects"]
        if mutation == "inline":
            del manifest["storage_format"]
        elif mutation == "missing_reading":
            del objects[manifest["reading_ref"]]
        else:
            objects[manifest["reading_ref"]]["publication_snapshot"]["sequence"] += 1
            if mutation == "both_and_receipt":
                objects[manifest["content_ref"]]["publication_snapshot"]["sequence"] += 1
                manifest["validation"]["publication_snapshot"]["sequence"] += 1
        with pytest.raises(ValueError, match="frozen_report_(publication|receipt)_"):
            reconstruct_report(bundle)


@pytest.mark.parametrize("hot", [False, True])
def test_unconfirmed_commit_rejects_only_new_issues_and_retries_after_reopen(tmp_path, hot):
    path = tmp_path / "interrupted.db"
    day = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    cutoff = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    with closing(Repository(path)) as reader, closing(Repository(path)) as writer:
        old = _issue(reader, "day", day, cutoff, "previous")
        if not hot:
            clear()
        writer.conn.execute("""CREATE TEMP TRIGGER interrupt_confirmation
            BEFORE UPDATE OF published_us ON fact_publication WHEN NEW.published_us IS NOT NULL
            BEGIN SELECT RAISE(ABORT, 'synthetic interruption'); END""")
        stages = []

        def interrupt(stage):
            stages.append(stage)
            if stage == "保存冻结版本":
                with pytest.raises(PublicationPending):
                    _insert(writer, day, "durable-before-ack")

        with pytest.raises(PublicationPending):
            _issue(reader, "day", day, cutoff, "interrupted", progress=interrupt)
        assert ("复用已核对的报告内容" in stages) is hot
        assert not reader.conn.in_transaction
        assert reader.one("SELECT COUNT(*) FROM joint_period_report")[0] == 1
        assert reader.one("SELECT COUNT(*) FROM health_sample")[0] == 1
        assert _issue(reader, "day", day, cutoff, "previous") == old
        with pytest.raises(PublicationPending):
            _issue(reader, "day", day, cutoff, "interrupted")

    with closing(Repository(path)) as recovered:
        report = _issue(recovered, "day", day, cutoff, "interrupted", include_details=True)
        assert report["publication_snapshot"]["sequence"] > old["publication_snapshot"]["sequence"]
        assert report["calendar_facts"]["days"][day]["body"]["record_count"] == 1
        assert _issue(recovered, "day", day, cutoff, "interrupted", include_details=True) == report
        assert recovered.one("SELECT COUNT(*) FROM joint_period_report")[0] == 2
        assert recovered.one("SELECT COUNT(*) FROM health_sample")[0] == 1


@pytest.mark.parametrize("kind", ["report-reading-view", "frozen-report-references-2"])
def test_mixed_serialized_projection_is_rejected_before_commit(tmp_path, monkeypatch, kind):
    from healthzip.workflows import report_objects

    original = report_objects.save_object

    def mix(repo, item_kind, payload, **kwargs):
        if item_kind == kind:
            value = payload["publication_snapshot"]
            payload = {**payload, "publication_snapshot": {**value, "sequence": value["sequence"] + 1}}
        return original(repo, item_kind, payload, **kwargs)

    day = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    cutoff = _now()
    with closing(Repository(tmp_path / "synthetic.db")) as repo:
        with monkeypatch.context() as patch:
            patch.setattr(report_objects, "save_object", mix)
            with pytest.raises(ValueError, match="frozen_report_publication_mismatch"):
                _issue(repo, "day", day, cutoff, "retry")
        for table in ("analysis_run", "report_content_object", "joint_period_report"):
            assert repo.one(f"SELECT COUNT(*) FROM {table}")[0] == 0
        assert _issue(repo, "day", day, cutoff, "retry") == _issue(repo, "day", day, cutoff, "retry")


def test_report_acknowledgement_failure_recovers_the_committed_request_without_resigning(tmp_path):
    path = tmp_path / "report-ack.db"
    day = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    cutoff = _now()
    with closing(Repository(path)) as repo:
        before = publication_snapshot(repo, cutoff)
        repo.conn.execute("""CREATE TEMP TRIGGER stop_report_ack BEFORE UPDATE OF published_us
            ON fact_publication WHEN NEW.input_change=0 AND NEW.published_us IS NOT NULL
            BEGIN SELECT RAISE(ABORT, 'synthetic confirmation failure'); END""")
        with pytest.raises(PublicationPending):
            _issue(repo, "day", day, cutoff, "durable")
        (row,) = [tuple(item) for item in repo.rows("SELECT * FROM joint_period_report")]
        assert not repo.conn.in_transaction
        with pytest.raises(PublicationPending):
            _issue(repo, "day", day, cutoff, "other")
    with closing(Repository(path)) as recovered:
        doc = _issue(recovered, "day", day, cutoff, "durable")
        assert doc["report_id"] == row[0]
        assert [tuple(item) for item in recovered.rows("SELECT * FROM joint_period_report")] == [row]
        assert publication_snapshot(recovered, _now()) == doc["publication_snapshot"] == before
        assert recovered.one("""SELECT published_at FROM report_publication JOIN fact_publication USING(sequence)
                                 WHERE report_id=?""", (row[0],))[0]


def test_report_cannot_commit_a_missing_membership_even_with_the_expected_write_count(tmp_path):
    day = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    with closing(Repository(tmp_path / "wrong-mapping.db")) as repo:
        repo.conn.execute("DROP TRIGGER publish_report")
        repo.conn.execute("""CREATE TRIGGER publish_report AFTER INSERT ON joint_period_report BEGIN
            INSERT INTO fact_publication(sealed,input_change) VALUES (0,0);
            INSERT INTO report_publication(report_id,sequence) VALUES (NEW.report_id,NULL);
            END""")
        with pytest.raises(ValueError, match="frozen_report_publication_write_conflict"):
            _issue(repo, "day", day, _now(), "missing")
        assert not repo.conn.in_transaction
        for table in ("joint_period_report", "report_publication", "report_content_object", "analysis_run"):
            assert repo.one(f"SELECT count(*) FROM {table}")[0] == 0
