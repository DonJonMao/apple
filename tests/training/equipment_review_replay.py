"""Reopen two 1.1 review events issued from an exact baseline checkout."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from contextlib import closing, contextmanager
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import BrowserCheck, isolated_app

from healthzip.db.repository import Repository
from healthzip.training import service as training_service
from healthzip.training import session_review
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from tests.equipment_review_fixture import CUTOFF, issue_equipment_review, seed_equipment_review

BASELINE = "6934b74dbb8637a43dd10ffcf1d9b65839cec47d"
BASELINE_VERSION = "session-pretraining-review-1.1.0"
ROOT = Path(__file__).resolve().parents[2]


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def review_source():
    return Path(session_review.__file__).resolve().parents[3]


def source_revision(source):
    subprocess.run(["git", "diff", "--quiet", "HEAD", "--", "src", "app.py", ".streamlit"],
                   cwd=source, check=True)
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, text=True).strip()


@contextmanager
def clock(at):
    def stamp(value=None):
        return timestamp(value) if value is not None else at.isoformat()

    with patch.object(training_service, "timestamp", stamp), patch.object(session_review, "timestamp", stamp):
        yield


def original_points(action):
    rows = {}
    for track in action["comparison_trajectories"]:
        for point in track["points"]:
            for ref in point["record_refs"]:
                rows[ref] = {key: point.get(key) for key in ("date", "recorded_load", "reps", "revision", "session_id")}
    return rows


def event_digest(repo):
    rows = [tuple(row) for row in repo.rows("SELECT event_id,result_json FROM training_event ORDER BY rowid")]
    return {"events": len(rows), "sha256": digest(json.dumps(rows, ensure_ascii=False))}


def issue_count(repo):
    return repo.one("SELECT COUNT(*) FROM training_event WHERE action='issue_session_pretraining_review' "
                    "AND json_type(result_json,'$.review')='object'")[0]


def packet(repo, session_id, review_id, knowledge):
    before = event_digest(repo)
    review = session_review.load_review(repo, session_id, review_id)
    row = repo.one("SELECT result_json FROM training_event WHERE event_id=? AND user_id='local'", (review_id,))
    assert json.loads(row[0])["review"] == review
    state = session_review.review_state(repo, session_id, knowledge_root=knowledge)
    assert state["status"] in {"ready", "locked"} and state["review"] == review
    assert before == event_digest(repo)
    target, = review["target_performance"]["targets"]
    cards = []
    for action in review["actions"]:
        clues = [clue for clue in action["clues"] if clue["kind"] == "prior_sleep_pairs"]
        rows = [point for clue in clues for series in clue["series"] for point in series["observations"]]
        cards.append({"equipment_id": action["condition"]["equipment_instance_id"], "position": action["position"],
                      "instance_id": action["instance_id"], "training_originals": original_points(action),
                      "sleep_pairs": [{key: point[key] for key in ("date", "session_id", "record_refs", "reps",
                          "sleep_minutes", "sleep_episode_id", "sleep_source_record_ids", "sleep_source_revisions")}
                          for point in rows]})
    return {"session_id": session_id, "review_id": review_id, "schema_version": review["schema_version"],
            "cutoff_time": review["cutoff_time"], "status": state["status"], "boundary": state["boundary"],
            "binding_id": (state.get("binding") or {}).get("receipt_event_id"),
            "frozen_event_sha256": digest(row[0]), "ledger_unchanged_when_read": before,
            "target": {key: target[key] for key in ("declared_exercise_count", "historical_exercise_count",
                                                     "comparable_exercise_count", "status")}, "actions": cards}


def first_start(svc, review):
    first = svc.get_session(review["session_id"])["exercises"][0]["sets"][0]
    start = CUTOFF + timedelta(minutes=1)
    with clock(start):
        return svc.edit_set(first["set_uuid"], {"started_at": start.isoformat(), "completion_state": "in_progress"},
                            base_revision=first["revision"], event_id="synthetic-first-work")


def sign(database, order):
    assert source_revision(review_source()) == BASELINE and session_review.VERSION == BASELINE_VERSION
    data = seed_equipment_review(database)
    knowledge = database.parent / "knowledge"
    review = issue_equipment_review(database, data["templates"][order])
    with closing(Repository(database)) as repo:
        service = TrainingService(repo)
        if order == "BA":
            first_start(service, review)
        at = CUTOFF + timedelta(minutes=1) if order == "BA" else CUTOFF
        with clock(at):
            frozen = packet(repo, review["session_id"], review["review_id"], knowledge)
        assert frozen["schema_version"] == BASELINE_VERSION and frozen["cutoff_time"] == CUTOFF.isoformat()
        assert frozen["status"] == ("locked" if order == "BA" else "ready")
        assert [card["equipment_id"] for card in frozen["actions"]] == [data["equipment"][key] for key in order]
        assert [len(card["sleep_pairs"]) for card in frozen["actions"]] == [2, 2]
        sets = {source["record_ref"]: source for source in data["originals"]["A"]}
        nights = {night["date"]: night for night in data["sleep"]["A"]}
        for card in frozen["actions"]:
            assert set(card["training_originals"]) == set(sets)
            for ref, read in card["training_originals"].items():
                expected = sets[ref]
                assert read["revision"] == expected["revision"] and read["reps"] == expected["value"]
                assert read["session_id"] == expected["session_id"] and int(read["recorded_load"]) == expected["load"]
            for observation in card["sleep_pairs"]:
                night = nights[observation["date"]]
                ref, = observation["record_refs"]
                assert observation["session_id"] == sets[ref]["session_id"]
                assert observation["sleep_source_record_ids"] == [night["source_record_ref"]]
                assert observation["sleep_minutes"] == night["minutes"]
        assert frozen["target"]["comparable_exercise_count"] == (1 if order == "AB" else 0)
        assert issue_count(repo) == 1
    return frozen


def locked_workbench(database, frozen):
    workspace = database.parent.parent
    views = {}
    with isolated_app(review_source(), workspace) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        for width in (1440, 390):
            with browser.new_context(viewport={"width": width, "height": 844}) as context:
                context.route("http**/*", lambda route: route.continue_()
                              if route.request.url.startswith(base + "/") else route.abort())
                page = context.new_page()
                check = BrowserCheck(page, database, workspace)
                page.goto(base)
                page.get_by_role("button", name="继续本次训练", exact=True).click()
                check.wait(lambda: check.testid("strength-home").is_visible(), "strength home")
                check.click("open-session", frozen["session_id"])
                review = check.testid("session-review")
                expect(review).to_have_attribute("data-review-status", "locked")
                expect(review).to_have_attribute("data-review-id", frozen["review_id"])
                cutoff = review.locator("small").filter(has_text="开练时版本")
                expect(cutoff).to_have_text("开练时版本 · 2026/11/22 22:00")
                coverage = review.get_by_test_id("review-target-performance")
                counts = (f'{frozen["target"]["declared_exercise_count"]} 个计划动作 · '
                          f'{frozen["target"]["historical_exercise_count"]} 个有历史 · '
                          f'{frozen["target"]["comparable_exercise_count"]} 个能比较方向')
                expect(coverage.locator("p").first).to_contain_text(counts)
                coverage.get_by_text("核对训练目标和动作轨迹", exact=True).click()
                track, = coverage.get_by_test_id("review-comparison-track").all()
                track.locator("summary").click()
                shown = []
                for ref, point in frozen["actions"][0]["training_originals"].items():
                    expected_ref = f'原组 {ref} · 原组修订 {point["revision"]}'
                    expect(track.get_by_text(expected_ref, exact=True)).to_be_visible()
                    expect(track.get_by_text(f'{point["recorded_load"]} kg × {int(point["reps"])} 次', exact=False)).to_be_visible()
                    shown.append(expected_ref)
                views[str(width)] = {"cutoff_text": cutoff.inner_text(), "coverage_text": coverage.locator("p").first.inner_text(),
                                     "review_id": frozen["review_id"], "originals": shown}
        version = browser.version
        browser.close()
    return {"chromium": version, "views": views}


def reopen(database, order, frozen):
    knowledge = database.parent / "knowledge"
    session_id, review_id = frozen["session_id"], frozen["review_id"]
    with closing(Repository(database)) as repo:
        at = CUTOFF + timedelta(minutes=1) if order == "BA" else CUTOFF
        with clock(at):
            before = packet(repo, session_id, review_id, knowledge)
        assert before == frozen
        browser = locked_workbench(database, frozen) if order == "BA" else None
        assert event_digest(repo) == before["ledger_unchanged_when_read"]
        raw = session_review.load_review(repo, session_id, review_id)
        svc = TrainingService(repo)
        if order == "AB":
            first = first_start(svc, raw)
        else:
            first = svc.get_session(session_id)["exercises"][0]["sets"][0]
            assert first["completion_state"] == "in_progress"
        with clock(CUTOFF + timedelta(minutes=1)):
            locked = packet(repo, session_id, review_id, knowledge)
            assert locked["status"] == "locked" and locked["frozen_event_sha256"] == frozen["frozen_event_sha256"]
            assert locked["boundary"]["kind"] == "recorded_work_set_start"
            assert locked["boundary"]["review_id"] == review_id and locked["boundary"]["set_uuid"] == first["set_uuid"]
            later = session_review.capture_request(repo, session_id, request_id=f"synthetic-after-work-start-{order}",
                                                   refresh=True, knowledge_root=knowledge)
            assert session_review.issue_review(repo, later)["status"] == "started"
        assert issue_count(repo) == 1
        with clock(CUTOFF + timedelta(minutes=2)):
            ended = (CUTOFF + timedelta(minutes=2)).isoformat()
            actual = svc.edit_set(first["set_uuid"], {"completion_state": "completed", "ended_at": ended,
                                  "reps": 9, "load_value": 60, "load_unit": "kg", "rir": 2,
                                  "quality_status": "acceptable"}, base_revision=first["revision"],
                                  event_id="synthetic-complete-first-work")
        with clock(CUTOFF + timedelta(minutes=5)):
            completed_at = (CUTOFF + timedelta(minutes=5)).isoformat()
            svc.end_session(session_id, ended_at=completed_at, event_id="synthetic-finish-session")
            after = packet(repo, session_id, review_id, knowledge)
        assert after["status"] == "locked" and after["binding_id"] == locked["binding_id"]
        assert after["boundary"] == locked["boundary"]
        assert after["frozen_event_sha256"] == frozen["frozen_event_sha256"] and after["actions"] == frozen["actions"]
        assert issue_count(repo) == 1
    with closing(Repository(database)) as repo:
        svc = TrainingService(repo)
        stored = svc.get_set(first["set_uuid"])
        assert stored["completion_state"] == "completed" and stored["reps"] == 9 and stored["load_value"] == "60"
        assert stored["started_at"] == first["started_at"] and stored["revision"] == actual["revision"]
        session = svc.get_session(session_id)
        assert session["ended_at"] == completed_at and session["session_status"] == "completed"
        assert session_review.load_review(repo, session_id, review_id) == raw
    return {"opened": before, "browser_reopen": browser, "frozen_work_boundary": locked["boundary"],
            "binding_id": after["binding_id"],
            "read_without_issuing": True, "new_issue_prevented_after_first_work": True, "frozen_after_finish": True,
            "stored_actual": {key: stored[key] for key in ("set_uuid", "revision", "completion_state", "reps",
                                "load_value", "load_unit", "started_at", "ended_at")},
            "session_status": session["session_status"], "session_ended_at": completed_at}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sign", type=Path)
    parser.add_argument("--order", choices=("AB", "BA"))
    parser.add_argument("--issuer", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.sign:
        print(json.dumps(sign(args.sign, args.order), ensure_ascii=False))
        return
    if not args.issuer or not args.output:
        parser.error("--issuer and --output are required for replay")
    issuer = args.issuer.resolve()
    assert source_revision(issuer) == BASELINE and session_review.VERSION != BASELINE_VERSION
    cases = {}
    with TemporaryDirectory(prefix="synthetic-equipment-replay-") as directory:
        for order in ("AB", "BA"):
            folder = Path(directory) / order
            folder.mkdir()
            database = folder / ".local" / "healthzip.sqlite3"
            result = subprocess.check_output([sys.executable, str(Path(__file__).resolve()), "--sign", str(database),
                                              "--order", order], cwd=folder, text=True,
                                             env={**os.environ, "PYTHONPATH": f"{issuer / 'src'}:{ROOT}"})
            cases[order] = reopen(database, order, json.loads(result))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"synthetic_only": True, "issuer_commit": BASELINE,
        "reader_commit": source_revision(review_source()), "reader_schema_version": session_review.VERSION,
        "cases": cases}, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
