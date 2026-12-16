"""Use a copy of a completed browser flow to open the next review. Never alter its source."""

import json
import sys
from contextlib import chdir, closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from healthzip.db.repository import Repository
from healthzip.training import session_review
from tests import pretraining_fixture_419 as pre

OPEN = "2026-12-08T17:00:00+08:00"
CHECK = "2026-12-08T17:10:00+08:00"


def previous(repo):
    return [
        row[0]
        for row in repo.rows(
            "select result_json from training_event "
            "where action='issue_session_pretraining_review' order by rowid"
        )
    ]


def resume(svc):
    row = svc.repo.rows(
        "select template_id,template_version from strength_session "
        "where template_id is not null order by id desc limit 1"
    )[0]
    with pre.training_clock(OPEN):
        session = svc.start_session(
            template_id=row["template_id"], template_version=row["template_version"]
        )
    pre._save_state(svc.repo, "2026-12-08T17:05:00+08:00", fatigue=0, pain="denied", muscle="chest")
    return session


def check(path):
    import shutil

    with TemporaryDirectory() as tmp, chdir(tmp):
        saved = Path(tmp) / ".local/healthzip.sqlite3"
        saved.parent.mkdir()
        shutil.copy(path, saved)
        with closing(Repository(saved)) as repo:
            initial = previous(repo)
            svc = pre.TrainingService(repo)
            session = resume(svc)
            review = pre.sign(repo, session, CHECK, "next-open")
            assert previous(repo)[:-1] == initial
            for text in initial:
                old = json.loads(text)["review"]
                assert old == session_review.load_review(repo, old["session_id"], old["review_id"])
            return {
                "old_digests": [sha256(t.encode()).hexdigest() for t in initial],
                "review_id": review["review_id"],
                "today": review["today_reading"],
                "prior": [
                    o
                    for m in review["muscle_judgments"]
                    for o in m["observation_actions"]
                    if o["set_position"] == 4
                ],
            }


if __name__ == "__main__":
    for scenario in ("eight", "five", "early"):
        base = Path(sys.argv[1]).resolve()
        result = check(base / scenario / "week-390-menu/signed.sqlite3")
        target = Path(sys.argv[2]) / scenario
        target.mkdir(parents=True, exist_ok=True)
        (target / "next.json").write_text(json.dumps(result, ensure_ascii=False, indent=1))
        t = result["today"]
        print(scenario, t["action"], t["followup"], flush=True)
