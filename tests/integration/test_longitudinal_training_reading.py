"""Ordinary training reads signed facts and distinguishes in-session updates."""
import json

from healthzip.training.current import current_advice
from healthzip.ui.training_bridge import advice_body_reading, build_snapshot, handle_command
from tests.integration.test_current_training_acceptance import body
from tests.integration.test_current_training_flow import finish, fixture


def test_issued_phases_are_frozen_and_later_groups_keep_their_own_issue(tmp_path, monkeypatch):
    repo, svc, instance, first, _ = fixture(tmp_path, monkeypatch)
    try:
        second = svc.add_set(instance["id"], planned={"reps_min": 7, "reps_max": 12, "rir": 2})
        original = current_advice(repo, instance["id"])
        frozen = repo.one("SELECT payload_json FROM current_training_advice WHERE advice_id=?",
                          (original["advice_id"],))[0]
        assert original["issued_at"] == original["created_at"]
        assert original["issuance_phase"] == "before_first_recorded_set"
        assert original["issuance_started_record_ids"] == []
        finish(svc, first)
        updated = current_advice(repo, instance["id"])
        assert updated["issuance_phase"] == "in_training_update"
        assert updated["issuance_started_record_ids"] == [first["set_uuid"]]
        assert [group["set_uuid"] for group in updated["groups"]] == [second["set_uuid"]]
        assert updated["issued_at"] > original["issued_at"]
        assert repo.one("SELECT payload_json FROM current_training_advice WHERE advice_id=?",
                        (original["advice_id"],))[0] == frozen
    finally:
        repo.close()


def test_normal_snapshot_exposes_signed_body_values_without_changing_original_advice(tmp_path, monkeypatch):
    repo, _, instance, _, _ = fixture(tmp_path, monkeypatch)
    try:
        body(repo)
        advice = current_advice(repo, instance["id"])
        frozen = json.dumps(advice, sort_keys=True)
        state = {"session_id": instance["session_id"], "advice": {**advice, "instance_id": instance["id"]}}
        snapshot = build_snapshot(repo, state)
        cards = {card["metric_id"]: card for card in snapshot["advice"]["body_reading"]}
        assert cards["STATE-SLEEP-24H"]["observations"][0]["value"] == 420
        assert cards["STATE-RHR"]["observations"][0]["value"] == 61
        assert cards["STATE-SDNN"]["observations"][0]["value"] == 41
        assert cards["BODY-MASS-DAILY"]["observations"][0]["value"] == 81
        assert cards["STATE-SLEEP-24H"]["cutoff_time"] == advice["created_at"]
        assert cards["STATE-SLEEP-24H"]["source_record_ids"]
        # Rendering uses only the immutable payload, including after raw deletion.
        repo.conn.execute("DELETE FROM source_revision WHERE table_name='health_sample'")
        repo.conn.commit()
        assert advice_body_reading(advice) == snapshot["advice"]["body_reading"]
        assert json.dumps(advice, sort_keys=True) == frozen
    finally:
        repo.close()


def test_ordinary_advice_audits_do_not_expire_their_own_result_but_authority_changes_do(tmp_path, monkeypatch):
    from healthzip.knowledge import KnowledgeWorkbench
    from healthzip.knowledge.metric_retrieval import freeze_index
    from healthzip.ui.training_bridge import _knowledge_clock

    repo, _, instance, _, _ = fixture(tmp_path, monkeypatch)
    try:
        kb = KnowledgeWorkbench(tmp_path / ".local/knowledge")
        try:
            freeze_index(kb, "synthetic-current-authority")
            current_advice(repo, instance["id"])
            body(repo)
            before = kb.lib.sources.execute("SELECT count(*) FROM metric_retrieval_audit").fetchone()[0]
            authority = _knowledge_clock()
            state = {"session_id": instance["session_id"]}
            receipt = handle_command(repo, {"id": "synthetic-issued-body", "action": "advice",
                "payload": {"instance_id": instance["id"]}}, state)
            assert receipt["status"] == "saved", receipt
            assert kb.lib.sources.execute("SELECT count(*) FROM metric_retrieval_audit").fetchone()[0] > before
            assert _knowledge_clock() == authority
            assert state["advice_stale"] is False
            assert build_snapshot(repo, state)["advice"]["stale"] is False
            frozen = json.dumps(state["advice"], sort_keys=True)
            with kb.lib.sources:
                kb.lib.sources.execute("UPDATE source SET scientific_state='withdrawn'")
            assert _knowledge_clock() != authority
            assert build_snapshot(repo, state)["advice"]["stale"] is True
            assert json.dumps(state["advice"], sort_keys=True) == frozen
        finally:
            kb.close()
    finally:
        repo.close()
