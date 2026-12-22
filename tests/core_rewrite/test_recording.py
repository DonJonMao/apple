"""A command keeps the template or exercise version that its first receipt describes."""
import json
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingError, TrainingService


def test_one_set_survives_catalog_change(tmp_path):
    path = tmp_path / "bench.db"
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        exercise = svc.create_exercise("合成卧推", "repetitions", "dumbbell", "per_dumbbell_kg")
        uid = exercise["exercise_id"]
        svc.start_session(session_id="A", event_id="start")
    with closing(Repository(path)) as repo:
        move = TrainingService(repo).add_exercise("A", uid, {}, event_id="move")
    data = dict(load_value=60, load_unit="kg", reps=8, rir=0, completion_state="completed")
    with closing(Repository(path)) as repo:
        item = TrainingService(repo).add_set(move["id"], data, event_id="E")
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        assert svc.update_exercise(uid, {"recording_mode": "duration"}, base_revision=1)["definition_version"] == 2
        assert svc.add_exercise("A", uid, {}, event_id="move") == {**move, "replayed": True}
        assert svc.add_set(move["id"], data, event_id="E") == {**item, "replayed": True}
        with pytest.raises(TrainingError):
            svc.add_exercise("A", uid, {"side": "left"}, event_id="move")
        with pytest.raises(TrainingError):
            svc.add_set(move["id"], dict(data, reps=9), event_id="E")
    with closing(Repository(path, read_only=True)) as read:
        row, = read.rows("""SELECT s.*,e.session_id AS parent,t.result_json,p.published_us
            FROM strength_set s JOIN training_session_exercise e ON s.session_exercise_id=e.id
            JOIN training_effect f ON f.identity=s.set_uuid AND f.kind='set' AND f.revision=s.revision
            JOIN training_event t USING(event_id) JOIN training_publication USING(event_id)
            JOIN fact_publication p USING(sequence) WHERE t.event_id='E'""")
        assert row["parent"] == row["session_id"] and row["published_us"]
        assert (row["definition_version"], row["revision"], row["reps"], row["rir"]) == (1, 1, 8, 0)
        assert json.loads(row["result_json"]) == item


def test_template_retry_does_not_revalidate_newer_slots(tmp_path):
    path = tmp_path / "template.db"
    exercise = "psa.ex.barbell_bench_press"
    target = {"reps_min": 8, "reps_max": 10}
    slot = {"exercise_id": exercise, "set_uuid": "x", "session_exercise_id": "bench", "targets": target}
    args = dict(template_id="plan", populate_template=False, client_plan_slots=[slot], event_id="start")
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        plan = svc.create_template("T", [{"exercise_id": exercise, "condition": {},
                                          "targets": {"sets": [target]}}], template_id="plan")
        assert plan["version"] == 1
        saved = svc.start_session(**args)
        svc.update_template("plan", "T2", [{"exercise_id": exercise, "condition": {}}], base_revision=1)
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        assert svc.start_session(**args) == {**saved, "replayed": True}
        assert saved["template_version"] == 1 and repo.count("strength_session") == 1
        with pytest.raises(TrainingError):
            svc.start_session(**dict(args, event_id="other"))
        assert not repo.one("SELECT 1 FROM training_event WHERE event_id='other'")
