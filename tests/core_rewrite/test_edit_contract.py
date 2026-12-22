"""Exercise the same independent correction through real desktop, phone and service entries."""
import json
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.training.offline import apply_event_batch
from healthzip.training.offline_basis import observe_deferred
from healthzip.ui.training_bridge import handle_command


@pytest.mark.parametrize("entry", ["desktop", "phone", "service"])
@pytest.mark.parametrize("stale", [False, True])
def test_edit_receipt_owns_only_the_original_change(tmp_path, entry, stale):
    path = tmp_path / "workspace"
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        svc.start_session("bench", session_id="A")
        svc.add_exercise("A", "psa.ex.barbell_bench_press", {}, session_exercise_id="press")
        svc.add_set("press", dict(reps=8, rir=0, completion_state="completed"), set_id="x")
        observed = dict(set_id="x", base_revision=1, changes={"reps": 11})
        basis = observe_deferred(svc, "edit_set", observed)
        if stale:
            svc.edit_set("x", {"reps": 12}, base_revision=1, event_id="peer")

    def submit():
        with closing(Repository(path)) as repo:
            if entry == "phone":
                event = dict(event_id="request", operation="edit_set",
                             arguments=dict(observed, expected_basis=basis))
                result = apply_event_batch(repo, [event], device_id="offline", protocol=2,
                                           workspace_uuid=repo.workspace_uuid,
                                           activation_id=repo.activation_id)["results"][0]
                return result["status"], result.get("result", {})
            if entry == "desktop":
                receipt = handle_command(repo, dict(id="request", action="save_set",
                    payload=dict(observed, instance_id="press", correction=True)), {"session_id": "A"})
                return receipt["status"], receipt["data"]
            result = TrainingService(repo).edit_set(event_id="request", **observed)
            return result["status"], result

    status, receipt = submit()
    if stale:
        assert status == "conflicted"
        assert submit()[0] == status
        with closing(Repository(path, read_only=True)) as reader:
            row = reader.one("SELECT reps,revision,rir FROM strength_set WHERE set_uuid='x'")
            assert tuple(row) == (12, 2, 0)
            assert reader.one("SELECT count(*) FROM training_conflict WHERE entity_id='x'")[0] == 1
            assert reader.one("SELECT count(*) FROM training_effect WHERE identity='x'")[0] == 2
        return
    assert status == ("applied" if entry == "phone" else "saved")
    target = receipt["undo_target"]
    assert target == receipt["event_id"] and receipt["reps"] == 11
    with closing(Repository(path)) as writer:
        TrainingService(writer).edit_set("x", {"notes": "独立备注", "pain_flag": False},
                                         base_revision=2, event_id="note")
    again, repeated = submit()
    assert again == status and repeated["revision"] == 2 and repeated["event_id"] == target
    with closing(Repository(path)) as writer:
        TrainingService(writer).undo_event(target, base_revision=None, event_id="reverse")
    with closing(Repository(path, read_only=True)) as reader:
        row = reader.one("SELECT reps,revision,rir,notes,pain_flag FROM strength_set WHERE set_uuid='x'")
        assert tuple(row) == (8, 4, 0, "独立备注", 0)
        effects = reader.rows("""SELECT revision,e.event_id,published_us,e.before_json,e.after_json
            FROM training_effect f JOIN training_event e USING(event_id)
            JOIN training_publication USING(event_id) JOIN fact_publication USING(sequence)
            WHERE f.kind='set' AND f.identity='x' ORDER BY revision""")
        assert [(r[0], r[1]) for r in effects[1:]] == [(2, target), (3, "note"), (4, "reverse")]
        assert all(r[2] is not None for r in effects)
        assert [(json.loads(r[3])["reps"], json.loads(r[4])["reps"]) for r in effects[1:]] == [
            (8, 11), (11, 11), (11, 8)]
