"""Native pretraining fatigue is a locally frozen ordinal observation."""

from contextlib import closing

from healthzip.ai.muscle_body_selection import body_packet
from healthzip.analytics.muscle_judgment import prepare_report_judgments
from healthzip.db.repository import Repository
from healthzip.science.contracts import instant
from healthzip.state_log import SCALE_VERSION, save_state
from healthzip.workflows.multi_period import build_multi_period
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_muscle_judgment
from tests.muscle_judgment_fixture import BENCH, CHEST, ZONE, _session, seed_judgment_user

METRIC = "subjective_fatigue"
CUTOFF = "2026-12-12T23:50:00+08:00"


def _availability(repo, record_id, available):
    revision = repo.one("SELECT MAX(revision_id) FROM source_revision WHERE table_name='subjective_log' "
                        "AND record_id=?", (record_id,))[0]
    # Simulate when the exact native questionnaire revision reached the ledger.
    repo.conn.execute("UPDATE source_revision SET available_at=? WHERE revision_id=?", (available, revision))
    repo.conn.commit()
    return revision


def _fatigue(repo, day, value, *, observed_at="01:00:00", available_at="01:03:00"):
    # Store the same observation in UTC. Its training day uses the report zone.
    observed = instant(f"{day}T{observed_at}+08:00").isoformat()
    record = save_state(repo, observed_at=observed, fatigue=value)
    revision = _availability(repo, record, f"{day}T{available_at}+08:00")
    return f"subjective_log:{record}", revision


def _case(repo, tmp_path, cutoff=CUTOFF):
    multi = build_multi_period(repo, {"cutoff_time": cutoff, "timezone": ZONE, "selection_context": {}},
                               period="month", display_count=2, knowledge_root=tmp_path / "absent",
                               with_judgment_history=True)
    return next(case for case in prepare_report_judgments(multi) if case["target_id"] == CHEST)


def _bench(repo, day, reps):
    return _session(repo, day, {BENCH: reps}, order=(BENCH,), target=CHEST)[BENCH]


def test_native_fatigue_binds_exact_actuals_and_preserves_counterexample_in_saved_report(tmp_path):
    with closing(Repository(tmp_path / "fatigue.sqlite")) as repo:
        seed_judgment_user(repo)
        actuals, observations = [], []
        for day, reps, rating in (("2026-12-01", 11, 1), ("2026-12-04", 8, 3), ("2026-12-07", 8, 4)):
            actuals.append(_bench(repo, day, reps))
            observations.append(_fatigue(repo, day, rating))

        case = _case(repo, tmp_path)
        fact, = [fact for fact in case["body_relationships"] if fact["metric"] == METRIC]
        assert all(not any(row["metric"] == METRIC for row in body_packet(case, allowed)[0].values())
                   for allowed in (False, True))
        report = create_report(repo, {"cutoff_time": CUTOFF, "timezone": ZONE, "selection_context": {}},
                               period="month", display_count=2, knowledge_root=tmp_path / "absent")
        changed_id = observations[-1][0].split(":")[1]
        repo.conn.execute("UPDATE subjective_log SET fatigue=1 WHERE id=?", (changed_id,))
        _availability(repo, changed_id, "2026-12-10T23:00:00+08:00")
        before = read_muscle_judgment(repo, load_report(repo, report["report_id"]), CHEST)
        assert fact in before["body_observations"]

    assert fact["source_protocol"] == ["healthzip_pretraining_questionnaire", SCALE_VERSION]
    assert fact["status"] == "mixed" and fact["session_count"] == fact["observation_count"] == 3
    assert fact["personal_ranges"] == {} and fact["mechanism"] is None
    assert [pair["value"] for pair in fact["pairs"]] == [1, 3, 4]
    assert [pair["outcome"] for pair in fact["pairs"]] == [11, 8, 8]
    for pair, actual, (source, revision) in zip(fact["pairs"], actuals, observations, strict=True):
        assert (pair["record_ref"], pair["revision"]) == (actual["set_uuid"], actual["revision"])
        assert pair["source_record_refs"] == [source] and pair["source_revisions"] == [revision]
        assert pair["timing"] == "before_training"
        assert instant(pair["body_available_at"]) <= instant(pair["training_started_at"])
    first, middle, last = (pair["pair_id"] for pair in fact["pairs"])
    assert fact["supporting"] == [{"previous": first, "current": middle,
                                   "relation": "higher_fatigue_and_lower_repetitions"}]
    assert fact["counterexamples"] == [{"previous": middle, "current": last,
                                        "relation": "higher_fatigue_without_lower_repetitions"}]


def test_late_or_post_start_records_and_different_scale_do_not_count_as_pretraining_fatigue(tmp_path):
    with closing(Repository(tmp_path / "fatigue.sqlite")) as repo:
        seed_judgment_user(repo)
        for day, reps in (("2026-12-01", 11), ("2026-12-04", 8), ("2026-12-07", 6), ("2026-12-10", 5)):
            _bench(repo, day, reps)
        first, _ = _fatigue(repo, "2026-12-01", 1)
        second, _ = _fatigue(repo, "2026-12-04", 2)
        other, _ = _fatigue(repo, "2026-12-07", 4)
        post_start, post_start_revision = _fatigue(repo, "2026-12-10", 4,
                                                   observed_at="18:01:00", available_at="18:03:00")
        repo.conn.execute("UPDATE subjective_log SET fatigue=3 WHERE id=?", (second.split(":")[1],))
        corrected = _availability(repo, second.split(":")[1], "2026-12-05T07:00:00+08:00")
        repo.conn.execute("UPDATE subjective_log SET scale_version='different-declared-scale' WHERE id=?",
                          (other.split(":")[1],))
        _availability(repo, other.split(":")[1], "2026-12-07T02:00:00+08:00")

        earlier = _case(repo, tmp_path, "2026-12-04T23:50:00+08:00")
        later = _case(repo, tmp_path)

    before, = [fact for fact in earlier["body_relationships"] if fact["metric"] == METRIC]
    after, = [fact for fact in later["body_relationships"] if fact["metric"] == METRIC]
    assert before["status"] == "supports_cooccurrence"
    assert [pair["value"] for pair in before["pairs"]] == [1, 2]
    assert after["status"] == "paired_only" and after["session_count"] == after["observation_count"] == 1
    assert after["supporting"] == after["counterexamples"] == []
    assert [pair["source_record_refs"] for pair in after["pairs"]] == [[first], [second], [post_start]]
    assert after["pairs"][1]["source_revisions"] == [corrected]
    assert after["pairs"][1]["timing"] == "late_record" and after["pairs"][1]["value"] == 3
    assert after["pairs"][2]["source_revisions"] == [post_start_revision]
    assert after["pairs"][2]["timing"] == "same_period_only"
    assert "开练时或之后填写的疲劳自评仅作同期背景" in after["statement"]
    assert "开练后才可见的疲劳自评仅作回顾背景" in after["statement"]
