"""Legacy files are deliveries of occurrences. Old local rows lack a file identity."""

import json
import sqlite3
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.importers.csv_importers import import_strength_csv
from healthzip.training import TrainingService
from healthzip.training.exchange import import_training, preview_import

HEADER = "date,exercise_name,weight_kg,reps"
ROW = "2026-11-01,Bench,60,8"


@pytest.fixture
def csv_pair(tmp_path):
    path = tmp_path / "input.csv"
    with closing(Repository(tmp_path / "data.sqlite")) as repo:
        yield repo, path


@pytest.mark.parametrize("reverse", [False, True])
def test_occurrences_and_source_survive_rename_and_delete(csv_pair, reverse):
    repo, path = csv_pair
    rows = [ROW + ",a,1,0,first"] * 2 + [ROW + ",b,1,,other", ROW + ",c,1,1,last"]
    if reverse:
        rows.reverse()
    path.write_text("\n".join([HEADER + ",session_id,set_number,rir,notes", *rows]))
    before = repo.conn.total_changes
    preview = preview_import(path, repo=repo)
    assert repo.conn.total_changes == before
    assert import_training(repo, path, preview=preview)["inserted"] == len(rows)
    got = repo.rows("SELECT * FROM strength_set ORDER BY id")
    assert all(x["session_id"] is None and x["set_uuid"] is None
               and x["load_basis"] == "unknown" and not x["started_at"] for x in got)
    assert [x["notes"] for x in got] == [r.split(",")[-1] for r in rows]
    assert sorted(x["rir"] for x in got if x["rir"] is not None) == [0, 0, 1]
    assert len({x["source_record_id"] for x in got}) == 4
    receipts = repo.rows("SELECT raw_json FROM training_import_record")
    assert sorted(json.loads(x[0])["raw"]["session_id"] for x in receipts) == ["a", "a", "b", "c"]
    TrainingService(repo).delete_set(got[0]["id"], base_revision=1)
    path = path.rename(path.with_name("copy.csv"))
    assert import_strength_csv(path, repo)["duplicate"] == 4
    assert repo.count("strength_set") == 3


@pytest.mark.parametrize("header,rows", [
    (HEADER + ",reps", [ROW + ",80"]),
    (HEADER + ", RePs ", [ROW + ",80"]),
    (HEADER + ",ｒｅｐｓ", [ROW + ",80"]),
    (HEADER + ",notes", [ROW + ",ok", ROW]),
    (HEADER, [ROW, ROW + ",extra"]),
    (HEADER, [ROW + ".8"]),
    (HEADER, [ROW + ".00000000000000001"]),
    (HEADER + ",set_number", [ROW + ",1.5"]),
    (HEADER + ",rir", [ROW + ",NaN"]),
    (HEADER + ",rpe", [ROW + ",Infinity"]),
    (HEADER + ",weight", [ROW + ",80"]),
    (HEADER + ",weight_unit", [ROW + ",lb"]),
    (HEADER + ",exercise", [ROW + ",Row"]),
    (HEADER + ",warmup,is_warmup", [ROW + ",1,0"]),
    (HEADER + ",datetime", [ROW + ",2026-11-02T09:00:00+08:00"]),
])
@pytest.mark.parametrize("entry", ["direct", "exchange"])
def test_invalid_shape_and_fields_rejected_before_writing(csv_pair, header, rows, entry):
    repo, path = csv_pair
    path.write_text("\n".join([header, *rows]))
    try:
        result = import_strength_csv(path, repo) if entry == "direct" else import_training(repo, path)
    except ValueError as exc:
        assert "行" in str(exc) and "列" in str(exc)
    else:
        assert result["inserted"] == 0 and result["invalid"] == 1
        assert result["errors"][0]["line"] == 2 and result["errors"][0]["error"]
    assert repo.count("strength_set") == 0
    assert not repo.one("SELECT * FROM training_import_record")


def test_ambiguity_requires_a_bound_choice_and_one_to_one_matching(csv_pair):
    repo, path = csv_pair
    path.write_text(f"{HEADER},notes\n{ROW},a\n{ROW},b\n")
    assert import_strength_csv(path, repo)["inserted"] == 2
    path.write_text(f"{HEADER},notes\n{ROW},b\n{ROW},a\n")
    proposed = preview_import(path, repo=repo)
    assert proposed["pending"] == 2
    assert import_training(repo, path, preview=proposed)["inserted"] == 0
    a, b = [r[0] for r in repo.rows("SELECT fingerprint FROM strength_set ORDER BY notes")]
    with pytest.raises(ValueError):
        import_training(repo, path, legacy_choices={"2": a})
    with pytest.raises(ValueError):
        import_training(repo, path, preview=proposed, legacy_choices={"2": a, "3": a})
    result = import_training(repo, path, preview=proposed, legacy_choices={"2": b, "3": "new"})
    assert result["inserted"] == result["duplicate"] == 1 and not result["pending"]
    assert import_strength_csv(path, repo)["duplicate"] == 2
    path.write_text(f"{HEADER},source\n{ROW[:-1]}9,independent\n")
    proposed = preview_import(path, repo=repo)
    assert proposed["pending"] == 1 and proposed["plan"][0]["raw"]["reps"] == "9"
    with closing(Repository(repo.path)) as other:
        TrainingService(other).edit_legacy_set(1, {"reps": 10}, base_revision=1)
    with pytest.raises(ValueError, match="预览"):
        import_training(repo, path, preview=proposed, legacy_choices={"2": "new"})
    assert repo.count("strength_set") == 3


def test_failed_second_insert_rolls_back_rows_and_receipts(csv_pair):
    repo, path = csv_pair
    path.write_text(f"{HEADER}\n{ROW}\n{ROW}\n")
    repo.conn.execute("""CREATE TEMP TRIGGER fail_second BEFORE INSERT ON strength_set
        WHEN EXISTS(SELECT 1 FROM strength_set) BEGIN SELECT RAISE(ABORT,'fault'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="fault"):
        import_strength_csv(path, repo)
    assert not repo.count("strength_set")
    assert not repo.one("SELECT * FROM training_import_record")
    repo.conn.execute("DROP TRIGGER fail_second")
    assert import_strength_csv(path, repo)["inserted"] == 2


def test_ignore_trigger_cannot_acknowledge_missing_provenance(csv_pair):
    repo, path = csv_pair
    path.write_text(f"{HEADER}\n{ROW}\n")
    repo.conn.execute("""CREATE TEMP TRIGGER skip_receipt BEFORE INSERT ON training_import_record
        BEGIN SELECT RAISE(IGNORE); END""")
    with pytest.raises(ValueError):
        import_strength_csv(path, repo)
    assert repo.count("strength_set") == 0
    assert not repo.one("SELECT * FROM training_import_record")
    repo.conn.execute("DROP TRIGGER skip_receipt")
    assert import_strength_csv(path, repo)["inserted"] == 1


def test_csv_provenance_does_not_depend_on_exchange_transport_label(csv_pair):
    repo, path = csv_pair
    from healthzip.training.exchange import export_training

    path.write_text(f"{HEADER}\n{ROW}\n")
    assert import_strength_csv(path, repo)["inserted"] == 1
    with closing(Repository(path.with_suffix(".db"))) as other:
        bundle = export_training(repo, path.with_suffix(".json"))
        assert import_training(other, bundle, source_name="legacy_csv")["new"] == 1
        assert import_strength_csv(path, other)["duplicate"] == 1
        assert other.count("strength_set") == 1
