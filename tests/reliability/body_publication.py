"""R12 controls. Run with python -m tests.reliability.body_publication OLD_SOURCE_ROOT."""
import argparse
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService

from .body_book import DEVICE, Book, at, check_prior, night
from .body_trial import Clock, check_inputs, controlled, log, receive, reopen_reports, sign, train


def october(reopen, book):
    for i, day in enumerate((2, 9, 16, 23)):
        train(reopen, book, at(10, day), 7 + i)
    Clock.advance(at(10, 24, 12))
    with reopen() as repo:
        return sign(repo, "stage", at(10, 24, 10), "2026-10")


def november(reopen, book):
    train(reopen, book, at(10, 29), 11)
    for i, day in enumerate((2, 9, 16, 23)):
        train(reopen, book, at(11, day), 12 + i)


def early(reopen):
    book = Book()
    stage = october(reopen, book)
    Clock.advance(at(10, 24, 13))
    with reopen() as repo:
        copy = sign(repo, "copy", at(10, 24, 10), "2026-10")
        assert stage["report_id"] != copy["report_id"]
        assert stage["markdown"] == copy["markdown"]
    november(reopen, book)
    created, cutoff, published = at(11, 30, 23), at(12, 1, 1), at(12, 1, 2)
    Clock.advance(created)

    # Only the post-commit timestamp changes. No pre-existing confirmation is modified.
    def after_commit():
        return Clock.advance(published).astimezone(UTC).isoformat()

    with reopen() as repo, patch("healthzip.db.publication._clock", after_commit):
        late = sign(repo, "late-commit", at(11, 1, 1), "2026-10")
    with reopen() as repo:
        header = repo.one("""SELECT r.created_at,p.published_at FROM joint_period_report r
                             JOIN report_publication m USING(report_id)
                             JOIN fact_publication p USING(sequence) WHERE r.report_id=?""", (late["report_id"],))
        log(created_at=header[0], published_at=header[1], strict_cutoff=cutoff)
        assert datetime.fromisoformat(header[0]) == created < cutoff < datetime.fromisoformat(header[1]) == published
        expected = book.freeze("december", cutoff)
        Clock.advance()
        doc = sign(repo, "december", cutoff, mode="strict")
        check_inputs(repo, doc, expected)
        issues = doc["history_basis"]["issues"]
        assert set(issues) == {stage["report_id"], copy["report_id"]}
        actions = doc["multi_period"]["observation_summary"]["actions"]
        follow = {}
        for action in actions:
            prior = action["prior_observation"]
            points = action.get("followup", {}).get("points", [])
            origin = prior["source_id"]
            follow[prior["baseline"]["id"]] = (
                "october-stage" if origin == stage["report_id"] else origin, action["status"],
                [(p["id"], p["revision"], p["value"]) for p in points if p["date"].startswith("2026-11")])
        log(issues=issues, earliest=stage["report_id"], duplicate=copy["report_id"], follow=follow)
        check_prior(follow)
        Clock.advance()
        review = sign(repo, "late-context", cutoff, mode="retrospective")
        item = review["history_basis"]["issues"][late["report_id"]]
        assert item["eligibility"] == "late"
        assert late["report_id"] in review["markdown"] and item["published_at"] in review["markdown"]
        assert all(a["prior_observation"]["source_id"] == stage["report_id"] and a["status"] == "observed_rise"
                   for a in review["multi_period"]["observation_summary"]["actions"])
    reopen_reports(reopen, [stage, copy, late, doc, review], {"late-context": dict(mode="retrospective")})
    log(trial="early", passed=True)


def concurrent(reopen):
    book = Book()
    train(reopen, book, at(11, 2), 8)
    train(reopen, book, at(11, 5), 9)
    stamp = Clock.advance(at(12, 2, 8))
    sample = night(at(11, 2, 7), 390)
    barrier = Event()

    def writer():
        assert barrier.wait(20), "did not reach publication barrier"
        receive(reopen, book, [sample], stamp)

    def progress(step):
        if step == "保存冻结版本":
            assert not barrier.is_set()
            barrier.set()
            worker.result(timeout=15)

    with ThreadPoolExecutor(max_workers=1) as executor, reopen() as repo:
        worker = executor.submit(writer)
        try:
            sign(repo, "racing", stamp, progress=progress)
        except ValueError as exc:
            assert "concurrent_joint_report_inputs_changed" in str(exc)
            log(rejected=str(exc))
        else:
            raise AssertionError("mixed input generations were signed")
        assert barrier.is_set() and repo.one("SELECT count(*) FROM joint_period_report")[0] == 0
    with reopen() as repo:
        expected = book.freeze("retry", stamp)
        Clock.advance()
        fresh = sign(repo, "retry", stamp)
        check_inputs(repo, fresh, expected)
        assert repo.one("SELECT count(*) FROM joint_period_report")[0] == 1
    reopen_reports(reopen, [fresh])
    log(trial="concurrent", passed=True)


def seed_old(folder):
    """Invoked in a subprocess with only the pre-publication product on PYTHONPATH."""
    def reopen():
        return closing(Repository(folder / "body.db"))

    log(seed_source=sys.modules[Repository.__module__].__file__)
    with patch("healthzip.training.semantics.datetime", Clock), patch("healthzip.workflows.period_report.datetime", Clock):
        with reopen() as repo:
            assert not repo.one("SELECT 1 FROM sqlite_master WHERE name='report_publication'")
            TrainingService(repo).create_equipment("合成器械", "smith", equipment_id=DEVICE)
        doc = october(reopen, Book())
        assert doc["multi_period"]["observation_summary"]["actions"]
        (folder / "old.json").write_text(json.dumps(doc, ensure_ascii=False, sort_keys=True), encoding="utf-8")


def legacy(folder, root):
    # Expose only the candidate's standalone test package. Never its src/.
    paths = [root / "src", root, Path(__file__).resolve().parents[1]]
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(map(str, paths)))
    subprocess.run([sys.executable, "-m", "reliability.body_publication", str(folder), "--seed-old"],
                   cwd=folder, env=env, check=True)
    old = json.loads((folder / "old.json").read_text(encoding="utf-8"))
    with controlled(folder, existing=True) as reopen:
        with reopen() as repo:
            sequence = repo.one("SELECT sequence FROM report_publication WHERE report_id=?", (old["report_id"],))
            assert sequence is not None and sequence[0] is None
        reopen_reports(reopen, [old])
        november(reopen, Book())
        Clock.advance(at(12, 2))
        with reopen() as repo:
            fresh = sign(repo, "post-upgrade", at(12, 1, 1))
            item = fresh["history_basis"]["issues"][old["report_id"]]
            assert item["eligibility"] == "unverified" and item["published_at"] is None
            summary = fresh["multi_period"]["observation_summary"]
            assert len(summary["actions"]) == 3
            assert all(not action.get("prior_observation") and not action.get("followup") for action in summary["actions"])
            log(old=old["report_id"], basis=item, notice=summary.get("history_notice"))
            assert summary.get("history_notice")
        reopen_reports(reopen, [old, fresh])
        log(trial="legacy", passed=True)


def run(name, old_root):
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        if name == "legacy":
            legacy(folder, old_root)
        else:
            with controlled(folder) as reopen:
                {"early": early, "concurrent": concurrent}[name](reopen)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--seed-old", action="store_true")
    parser.add_argument("--trial", choices=("early", "concurrent", "legacy"))
    args = parser.parse_args()
    if args.seed_old:
        seed_old(args.root.resolve())
    else:
        for scenario in ([args.trial] if args.trial else ["early", "concurrent", "legacy"]):
            run(scenario, args.root.resolve())
