"""Sign and inspect synthetic dual-condition pretraining reviews in Chromium."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from phase3_session_review_browser import open_plan, open_review_details
from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import BrowserCheck, isolated_app

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.training.session_review import binding_as_of, load_review
from tests.equipment_review_fixture import CUTOFF, seed_equipment_review
from tests.f1f4_target_fixture import BENCH, CHEST

WIDTHS = (1440, 390)
ORDERS = ("AB", "BA")
SCENARIOS = {
    "a-only": {},
    "b-only": {"a": (), "b": (8, 10)},
    "both": {"b": (12, 9)},
    "protocol": {"b": (12, 9), "protocol_only": True},
}
SLEEP_TITLE = "前置主睡眠与历史训练"


def frozen_clock(root, folder):
    """Inject only the fixture wall clock into the real Streamlit entrypoint."""
    clock = folder / "clock.txt"
    clock.write_text(CUTOFF.isoformat())
    script = folder / "clock_app.py"
    script.write_text(
        "import runpy\nfrom datetime import datetime\nfrom pathlib import Path\n"
        "from healthzip.training import semantics\nfrom healthzip.ui import training_bridge\n"
        "class FixedClock(datetime):\n @classmethod\n def now(cls, tz=None):\n"
        f"  current = datetime.fromisoformat(Path({str(clock)!r}).read_text())\n"
        "  return current.astimezone(tz) if tz else current.replace(tzinfo=None)\n"
        "semantics.datetime = training_bridge.datetime = FixedClock\n"
        f"runpy.run_path({str(root / 'app.py')!r}, run_name='__main__')\n"
    )
    return script, clock


def signed_review(database, review_id):
    with closing(Repository(database)) as repo:
        event = repo.one("SELECT entity_id, result_json FROM training_event WHERE event_id=? "
                         "AND action='issue_session_pretraining_review' AND status='applied'", (review_id,))
        assert event and event["entity_id"]
        session = TrainingService(repo).get_session(event["entity_id"])
        review = load_review(repo, session["id"], review_id)
        assert review == json.loads(event["result_json"])["review"]
    return session, review


def visible_dates(item):
    at = datetime.fromisoformat(item["at"])
    return f"{at.year}/{at.month}/{at.day}", at.date().isoformat()


def verify_track(track_node, track, originals):
    assert track["points"]
    track_node.locator("summary").click()
    line = track_node.locator("summary").inner_text()
    expect(track_node.get_by_text(track["title"], exact=True)).to_be_visible()
    expect(track_node.get_by_text(track["training_protocol"]["tempo"], exact=False).first).to_be_visible()
    assert f"{track['comparable_session_count']} 场符合比较条件" in line, line
    if track.get("equipment_instance_id"):
        expect(track_node.get_by_text(f"原器械 · {track['equipment_instance_id']}", exact=True)).to_be_visible()
    readings = []
    for point in track["points"]:
        ref, = point["record_refs"]
        original = originals[ref]
        assert point["revision"] == original["revision"] and point["reps"] == original["value"]
        reading = f"{original['load']} kg × {original['value']} 次"
        marker = track_node.get_by_text(f"原组 {ref} · 原组修订 {original['revision']}", exact=False)
        expect(marker).to_be_visible()
        expect(track_node.get_by_text(reading, exact=False)).to_be_visible()
        readings.append({"reading": reading, "ref": ref, "revision": original["revision"],
                         "date": original["at"], "eligible": point["comparison_eligible"]})
    return {"title": track["title"], "text": line, "direction": track["direction"], "readings": readings,
            "equipment_id": track.get("equipment_instance_id"), "tempo": track["training_protocol"]["tempo"]}


def verify_target(check, review, order, data, *, baseline):
    target, = review["target_performance"]["targets"]
    assert target["target_id"] == CHEST and target["attribution_basis"] == "declared_training_target"
    expected_count = int(not baseline or order == "AB")
    counts = [target[key] for key in ("declared_exercise_count", "historical_exercise_count", "comparable_exercise_count")]
    assert counts == [1, 1, expected_count], target
    assert target["status"] == ("single_exercise_only" if expected_count else "insufficient")
    exercise, = target["exercises"]
    assert exercise["exercise_id"] == BENCH
    assert exercise["instance_ids"] == [action["instance_id"] for action in review["actions"]]
    target_node = check.testid("review-target-performance").filter(has_text="胸大肌")
    statement = target_node.locator("p").first.inner_text()
    phrase = "仅有一个可比动作，肌群层面的证据有限" if expected_count else "按目标比较的证据不足"
    assert statement == f"胸大肌 · {phrase} · 1 个计划动作 · 1 个有历史 · {expected_count} 个能比较方向"
    target_node.get_by_text("核对训练目标和动作轨迹", exact=True).click()
    tracks = exercise["tracks"]
    expected_directions = {"higher", "lower"} if data["originals"]["A"] and data["originals"]["B"] else {"higher"}
    assert {track["direction"] for track in tracks if track["direction"] != "insufficient"} == (
        expected_directions if expected_count else set())
    if len(expected_directions) == 2:
        expect(target_node.get_by_text("动作内的观察方向分化", exact=False)).to_be_visible()
        assert "不同动作的观察方向分化" not in statement
    nodes = target_node.get_by_test_id("review-comparison-track")
    expect(nodes).to_have_count(len(tracks))
    originals = {item["record_ref"]: item for side in order for item in data["originals"][side]}
    rows = [verify_track(nodes.nth(index), track, originals) for index, track in enumerate(tracks)]
    return {"counts": counts, "status": target["status"], "text": statement,
            "exercise_direction": exercise["direction"], "tracks": rows}


def verify_pair(pair_box, original, sleep, observations, *, baseline):
    ref = original["record_ref"]
    day, signed_date = visible_dates(original)
    observation, = [row for row in observations if row["record_refs"] == [ref]]
    assert observation["date"] == signed_date and observation["session_id"] == original["session_id"]
    assert observation["reps"] == original["value"] and observation["sleep_minutes"] == sleep["minutes"]
    assert observation["sleep_source_record_ids"] == [sleep["source_record_ref"]]
    frozen_source, = observation["sleep_source_revisions"]
    assert frozen_source["record_ref"] == sleep["source_record_ref"]
    assert frozen_source["source_record_id"].endswith(sleep["source_item_id"])
    assert frozen_source["available_at"] == sleep["available_at"] and frozen_source["revision_sha256"]
    if baseline:
        expect(pair_box.get_by_text(f"{day}训练 · {original['value']} 次", exact=False)).to_be_visible()
        expect(pair_box.get_by_text(f"原记录 · {ref}、{sleep['source_record_ref']}", exact=True)).to_be_visible()
        drilldown = None
    else:
        item = pair_box.locator(f"[data-testid='review-sleep-pair'][data-record-ref='{ref}']")
        expect(item).to_have_count(1)
        item.locator("summary").click()
        original_node = item.get_by_test_id("review-sleep-pair-original")
        sleep_node = item.get_by_test_id("review-sleep-pair-source")
        expect(original_node).to_contain_text(f"{original['load']} kg × {original['value']} 次")
        expect(original_node).to_contain_text(f"原组 {ref} · 原组修订 {original['revision']}")
        sleep_row = sleep_node.locator(f"[data-sleep-source-id='{sleep['source_record_ref']}']")
        expect(sleep_row).to_contain_text(frozen_source["revision_sha256"])
        expect(sleep_node).to_contain_text(f"{sleep['minutes']} 分钟")
        pair_text = item.inner_text()
        assert day in pair_text or signed_date in pair_text, pair_text
        drilldown = {"original": original_node.inner_text(), "source": sleep_node.inner_text(),
                     "summary": item.locator("summary").inner_text()}
    return {"training_date": signed_date, "load_kg": original["load"], "repetitions": original["value"],
            "original_group": ref, "training_storage_row": original["row_id"],
            "training_revision": original["revision"], "training_session": original["session_id"],
            "sleep_minutes": sleep["minutes"], "sleep_episode": observation["sleep_episode_id"],
            "sleep_source": frozen_source, "expanded_drilldown": drilldown}


def verify_card(check, action, key, data, *, baseline):
    instance = action["instance_id"]
    condition = data["condition"][key]
    assert action["condition"]["equipment_instance_id"] == data["equipment"][key]
    assert action["condition"]["reference_protocol"] == condition["reference_protocol"]
    card = check.testid(f"exercise-card-{instance}")
    equipment_id = data["equipment"][key]
    expect(card.locator(".exercise-caption")).to_contain_text("杠铃 · 外部总重")
    if not baseline:
        visible_action = card.get_by_test_id(f"review-action-{instance}")
        expect(visible_action).to_have_attribute("data-equipment-instance-id", equipment_id)
        expect(visible_action).to_contain_text(f"计划位置 {action['position'] + 1} · 器械 {equipment_id}")
    expected_side = "A" if baseline else key
    tracks = action["comparison_trajectories"]
    own = data["originals"][key]
    accepted = {point["record_refs"][0] for track in tracks for point in track["points"] if point["comparison_eligible"]}
    assert accepted == {item["record_ref"] for item in own}
    clues = [item for item in action["clues"] if item["kind"] == "prior_sleep_pairs"]
    source_header = card.get_by_text(SLEEP_TITLE, exact=True)
    originals = data["originals"][expected_side]
    if not originals:
        assert not clues
        # The UI can omit the section or explicitly state that the count is zero.
        assert source_header.count() <= 1
        if source_header.count():
            source_header.click()
            pair_box = source_header.locator("xpath=..")
            assert "可回查 2 场" not in pair_box.inner_text()
            expect(pair_box.get_by_test_id("review-sleep-pair")).to_have_count(0)
        visible_summary, pairs = None, []
    else:
        clue, = clues
        assert clue["distinct_sessions"] == len(originals)
        observations = [point for series in clue["series"] for point in series["observations"]]
        assert len(observations) == len(originals)
        source_header.click()
        pair_box = source_header.locator("xpath=..")
        visible_summary = f"可回查 {len(originals)} 场训练的前置主睡眠和实际完成记录。"
        expect(pair_box.get_by_text(visible_summary, exact=True)).to_be_visible()
        pairs = [verify_pair(pair_box, original, sleep, observations, baseline=baseline)
                 for original, sleep in zip(originals, data["sleep"][expected_side])]
    action_tracks = []
    if not baseline:
        box = card.get_by_test_id("review-action-tracks")
        box.get_by_text("核对这个动作的实际轨迹", exact=True).click()
        nodes = box.get_by_test_id("review-comparison-track")
        expect(nodes).to_have_count(len(tracks))
        original_by_ref = {row["record_ref"]: row for rows in data["originals"].values() for row in rows}
        action_tracks = [verify_track(nodes.nth(index), track, original_by_ref) for index, track in enumerate(tracks)]
        if not own:
            expect(box.get_by_text("器械或实际条件与本次不同", exact=False).first).to_be_visible()
    return {"instance_id": instance, "plan_position": action["position"], "equipment_id": equipment_id,
            "equipment_text": card.locator(".exercise-caption").inner_text(), "card_tracks": action_tracks,
            "tempo": condition["reference_protocol"]["tempo"], "comparable_sessions": len(accepted),
            "sleep_pair_count": len(pairs), "sleep_summary_text": visible_summary, "pairs": pairs,
            "comparison_limitations": sorted({reason for track in tracks for reason in track["comparison_limitations"]})}


def verify_unpaired_history(check, action, data, key):
    """The incompatible action can still open the actual original by the history route."""
    other = "A" if key == "B" else "B"
    item = data["originals"][other][-1]
    check.click("review-history", action["instance_id"])
    history = check.testid("review-history-reference")
    expect(history).to_have_attribute("data-history-session-id", str(item["session_id"]))
    row = history.locator(f"[data-history-set-id='{item['record_ref']}']")
    expect(row).to_contain_text(f"{item['load']} kg × {item['value']} 次")
    row.locator("summary").click()
    expect(row).to_contain_text("此组用于回查实际记录")
    expect(row).to_contain_text(data["equipment"][other])
    text = row.inner_text()
    check.click("history-back")
    return {"ref": item["record_ref"], "source_session": item["session_id"], "text": text}


def save_training(check, session, review, clock):
    advanced = CUTOFF + timedelta(minutes=2)
    clock.write_text(advanced.isoformat())
    first = session["exercises"][0]["sets"][0]["set_uuid"]
    check.fill_row(first, load="61", quantity="9", rir="2")
    check.click("complete-set", first)
    panel = check.testid("session-review")
    expect(panel).to_have_attribute("data-review-status", "locked")
    expect(panel).to_have_attribute("data-review-id", review["review_id"])
    check.click("open-finish")
    check.click("confirm-end")
    with closing(Repository(check.database)) as repo:
        service = TrainingService(repo)
        stored = service.get_set(first)
        assert (stored["completion_state"], stored["load_value"], stored["reps"]) == ("completed", "61", 9)
        assert service.get_session(session["id"])["session_status"] == "completed"
        assert load_review(repo, session["id"], review["review_id"]) == review
        binding = binding_as_of(repo, session["id"], cutoff_time=advanced.isoformat())
        assert binding["boundary"]["review_id"] == review["review_id"]
    return {"first_completed_work_set": first, "actual": "61 kg × 9 次", "bound_review": review["review_id"],
            "same_frozen_data_after_save": True, "training_status": "completed", "binding": binding}


def verify_plan(check, data, order, *, baseline, save_clock=None):
    template = data["templates"][order]
    open_plan(check, template)
    panel = check.testid("session-review")
    identity = panel.get_attribute("data-review-id")
    session, review = signed_review(check.database, identity)
    assert session["template_id"] == template
    assert datetime.fromisoformat(review["cutoff_time"]) == CUTOFF
    cutoff_text = panel.locator("small").filter(has_text="记录截止").inner_text()
    assert "2026/11/22 22:00" in cutoff_text, cutoff_text
    assert [action["position"] for action in review["actions"]] == [0, 1]
    cards = check.frame.locator("article.exercise-card")
    assert cards.evaluate_all("nodes => nodes.map(n => n.getAttribute('data-testid'))") == [
        f"exercise-card-{action['instance_id']}" for action in review["actions"]]
    open_review_details(check)
    target = verify_target(check, review, order, data, baseline=baseline)
    actions = {key: verify_card(check, action, key, data, baseline=baseline)
               for key, action in zip(order, review["actions"])}
    for key, action in zip(order, review["actions"]):
        if not data["originals"][key]:
            actions[key]["unpaired_original_history"] = verify_unpaired_history(check, action, data, key)
    with closing(Repository(check.database)) as repo:
        assert load_review(repo, session["id"], identity) == review
    after = save_training(check, session, review, save_clock) if save_clock else None
    return {"review_id": identity, "cutoff": review["cutoff_time"], "cutoff_text": cutoff_text,
            "schema_version": review["schema_version"], "plan_order": order, "target": target,
            "cards": actions, "subsequent_training_save": after}


def verify_scenario(browser, root, output, scenario, *, baseline):
    with TemporaryDirectory(prefix="synthetic-equipment-review-") as directory:
        folder = Path(directory)
        database = folder / ".local/healthzip.sqlite3"
        data = seed_equipment_review(database, **SCENARIOS[scenario])
        script, clock = frozen_clock(root, folder)
        with isolated_app(root, folder, script=script) as base:
            viewports = {}
            for width in WIDTHS:
                viewport = {"width": width, "height": 844}
                with browser.new_context(viewport=viewport) as context:
                    context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
                    page = context.new_page()
                    check = BrowserCheck(page, database, output)
                    page.goto(base)
                    page.get_by_role("button", name=re.compile("^(开始训练|继续本次训练)$")).click()
                    check.wait(lambda: check.testid("strength-home").is_visible()
                               or check.testid("training-workbench").is_visible(), "strength workbench")
                    if check.testid("training-workbench").is_visible():
                        check.click("home")
                    expect(check.testid("strength-home")).to_be_visible()
                    views = {}
                    for order in ORDERS:
                        save = not baseline and scenario == "a-only" and width == WIDTHS[-1] and order == ORDERS[-1]
                        try:
                            views[order] = verify_plan(check, data, order, baseline=baseline,
                                                       save_clock=clock if save else None)
                            print(f"PASS {scenario} {width} {order}", flush=True)
                            if order != ORDERS[-1]:
                                check.click("home")
                        except Exception:
                            failure = output / f"failure-{scenario}-{width}-{order}"
                            (failure.with_suffix(".txt")).write_text(check.frame.locator("body").inner_text() + "\n\n" +
                                (folder / "synthetic-streamlit.log").read_text())
                            page.screenshot(path=failure.with_suffix(".png"))
                            raise
                    viewports[str(width)] = views
            assert len({item["review_id"] for views in viewports.values() for item in views.values()}) == 4
    return viewports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--scenario", choices=SCENARIOS, action="append")
    parser.add_argument("--allow-dirty", action="store_true", help="Only for iterative browser diagnostics")
    args = parser.parse_args()
    root = args.app_root.resolve()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    status = subprocess.run(["git", "diff", "--quiet", "HEAD", "--", "app.py", "src", ".streamlit"], cwd=root).returncode
    assert status == 0 or (args.allow_dirty and status == 1)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    if args.baseline:
        assert revision == "6934b74dbb8637a43dd10ffcf1d9b65839cec47d"
    scenarios = args.scenario or (["a-only"] if args.baseline else list(SCENARIOS))
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        receipt = {"app_commit": revision, "working_source_dirty": bool(status), "baseline": args.baseline,
                   "entrypoint": "app.py", "synthetic_only": True, "chromium": browser.version,
                   "fixed_issuance_cutoff": CUTOFF.isoformat(), "viewports": list(WIDTHS),
                   "scenarios": {name: verify_scenario(browser, root, output, name, baseline=args.baseline) for name in scenarios}}
        browser.close()
    (output / "browser-results.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
