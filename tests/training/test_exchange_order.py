"""The first independent edit stays visible until a person resolves other forks."""

from contextlib import closing
from itertools import permutations
from tempfile import TemporaryDirectory

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.training.exchange import export_training, import_training


@pytest.mark.parametrize("formats", [("csv", "json"), ("json", "csv")])
def test_all_delivery_orders_with_restart_and_repeat(tmp_path, formats):
    # O is an unedited ancestor. A, B and C each edit it independently.
    # Deliberately compute expected values using these inputs, not the importer.
    branches = {"O": [], "A": [(11, True)], "B": [(14, False), (7, False)],
                "C": [(15, False), (16, False), (13, True)]}
    with closing(Repository(tmp_path / "root.db")) as root:
        svc = TrainingService(root)
        sid = svc.start_session()["session_uuid"]
        move = svc.add_exercise(sid, "psa.ex.smith_incline_press", {})
        uid = svc.add_set(move["id"], {"completion_state": "completed", "reps": 8, "pain_flag": False})["set_uuid"]
        svc.end_session(sid)
        for name, sequence in branches.items():
            with closing(Repository(tmp_path / f"{name}.db")) as copy:
                root.conn.backup(copy.conn)
                writer = TrainingService(copy)
                for revision, (reps, pain) in enumerate(sequence, 1):
                    writer.edit_set(uid, {"reps": reps, "pain_flag": pain}, base_revision=revision)
                for ext in formats:
                    export_training(copy, tmp_path / f"{name}.{ext}")

    for order in permutations(branches):
        with TemporaryDirectory(dir=tmp_path) as folder:
            independently_edited = []
            for i, name in enumerate(order):
                if name != "O":
                    independently_edited.append(name)
                expected = branches[independently_edited[0]][-1] if independently_edited else (8, False)
                for retry in range(2):
                    with closing(Repository(f"{folder}/local.db")) as target:
                        receipt = import_training(target, tmp_path / f"{name}.{formats[i % 2]}")
                        row = target.one("SELECT reps,pain_flag FROM strength_set WHERE set_uuid=?", (uid,))
                        pending = target.one("SELECT COUNT(*) FROM training_conflict WHERE resolved_by_event_id IS NULL")
                        assert not receipt["invalid"], (order, i, retry, receipt)
                        assert tuple(row) == expected, (order, i, retry)
                        assert pending[0] == max(0, len(independently_edited) - 1), (order, i, retry)
