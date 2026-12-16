"""Open a new session between different weekly and monthly issues, from a synthetic checkpoint."""

import json
import sys
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory

import monthly_report_v3_browser as web
from journey import issue

from healthzip.db.repository import Repository
from healthzip.training.session_review import load_review
from tests import pretraining_fixture_419 as pre
from tests.report_fixture_421 import BENCH, INCLINE


def check(source, folder):
    folder.mkdir(parents=True)
    with TemporaryDirectory() as tmp, chdir(tmp):
        db = Path(tmp) / ".local/healthzip.sqlite3"
        web.copy_database(source, db)
        report = issue(db, folder, "week", "2026-12-13T14:00:00+08:00")
        with closing(Repository(db)) as repo:
            template = repo.one(
                "select template_id from strength_session where template_id is not null order by id desc limit 1"
            )[0]
            with pre.training_clock("2026-12-14T17:00:00+08:00"):
                session = pre.TrainingService(repo).start_session(template_id=template)
            pre._save_state(
                repo, "2026-12-14T17:05:00+08:00", fatigue=0, pain="denied", muscle="chest"
            )
            signed = pre.sign(repo, session, "2026-12-14T17:10:00+08:00", "dual")
            assert load_review(repo, session["id"], signed["review_id"]) == signed
            tasks = [
                a
                for s in signed["muscle_judgments"]
                for a in s["observation_actions"]
                if a.get("prior_observation", {}).get("was_focus")
            ]
            result = dict(
                report=report,
                review=signed["review_id"],
                activity=signed["today_reading"].get("activity"),
                headline=signed["today_reading"]["headline"],
                action=signed["today_reading"]["action"],
                focus=tasks,
            )
            (folder / "distinct.json").write_text(json.dumps(result, ensure_ascii=False, indent=1))
            publications = {
                (a["exercise_id"], a["set_position"]): {
                    s["kind"] for s in a["prior_observation"]["sources"] if s["was_focus"]
                }
                for a in tasks
            }
            print(publications, result["action"])
            assert publications[BENCH, 4] == {"month"} and publications[INCLINE, 4] == {"week"}
            assert len({a["prior_observation"]["baseline"]["id"] for a in tasks}) == len(tasks)
            assert {
                a["exercise_id"]: a["prior_observation"]["separate_actual"]["date"] for a in tasks
            } == {BENCH: "2026-12-05", INCLINE: "2026-12-08"}


if __name__ == "__main__":
    check(*[Path(arg).resolve() for arg in sys.argv[1:]])
