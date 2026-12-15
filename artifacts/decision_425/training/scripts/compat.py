"""Cold reopen of old synthetic training issues in untouched SQLite backup copies."""

import json, sys, sqlite3, os
from contextlib import closing, chdir
from pathlib import Path
from tempfile import TemporaryDirectory
from subprocess import run
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.training.session_review import load_review, review_state
from healthzip.science.contracts import canonical_hash
from tests.integration.test_option_scope_422 import command, issue, send
from tests.integration.test_training_guard_424 import choices
from sample import seed, extract, read


def create(case):
    if any(Path.cwd().iterdir()):
        raise RuntimeError("Use an empty temporary directory for synthetic data")
    with closing(Repository(Path("archive.sqlite3").resolve())) as repo:
        service = TrainingService(repo)
        data = seed(service, case)
        session = service.start_session("本次安排", template_id=data["template"]["id"])
        row = service.get_session(session["id"])["sets"][0]
        signed = issue(service, row)
        if case == "closed":
            service.edit_set(
                row["set_uuid"],
                dict(completion_state="completed", load_value=60, load_unit="kg", reps=10),
                base_revision=row["revision"],
            )
            service.end_session(session["id"])
        state = review_state(repo, session["id"])
        baseline = dict(
            case=case,
            source_version=signed["schema_version"],
            session=session["id"],
            review=signed["review_id"],
            digest=canonical_hash(signed),
            choices=len(choices(signed)),
            state=state["status"],
            row=extract(service.get_set(row["set_uuid"])),
        )
        Path("version.json").write_text(json.dumps(baseline))
        with closing(sqlite3.connect("reopen.sqlite3")) as copy:
            repo.conn.backup(copy)


def reopen():
    saved = json.loads(Path("version.json").read_text())
    with closing(Repository(Path("reopen.sqlite3").resolve())) as repo:
        service = TrainingService(repo)
        session, review = saved["session"], saved["review"]
        before = load_review(repo, session, review)
        current = review_state(repo, session)
        reopened = dict(state=current["status"], digest=canonical_hash(before))
        assert reopened["digest"] == saved["digest"]
        if saved["case"] == "closed":
            assert current["status"] == saved["state"] == "locked" and current["review"] == before
        else:
            assert current["status"] == "stale"
            old = send(service, command(before))
            assert old["status"] == "error"
            row = service.get_set(saved["row"]["set_uuid"])
            assert extract(row) == saved["row"]
            fresh = issue(service, row)
            assert bool(choices(fresh)) == (saved["case"] == "plain")
            reopened.update(
                old_write=old["status"],
                refreshed_choices=len(choices(fresh)),
                updated=fresh["review_id"],
            )
        reopened["row"] = extract(read(repo.path, saved["row"]["set_uuid"]))
        assert reopened["row"] == saved["row"]
        assert load_review(repo, session, review) == before
        return dict(original=saved, reopened=reopened)


if __name__ == "__main__":
    if sys.argv[1] == "--seed":
        create(sys.argv[2])
    else:
        old = Path(sys.argv[1]).resolve()
        dest = Path(sys.argv[2]).resolve()
        data = []
        for case in ("plain", "warm", "closed"):
            with TemporaryDirectory() as tmp, chdir(tmp):
                paths = [old / "src", old, old / "tools", old / "tests/training"]
                run(
                    [sys.executable, "-B", __file__, "--seed", case],
                    env={
                        **os.environ,
                        "ROOT": str(old),
                        "PYTHONPATH": os.pathsep.join(map(str, paths)),
                    },
                    check=True,
                )
                data.append(reopen())
        dest.write_text(json.dumps(data, indent=2, ensure_ascii=False))
