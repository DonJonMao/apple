"""Re-pair a real recorder across snapshots taken either side of a dispute.

Run with CHROME set and --output NEW_DIRECTORY --legacy-html MATRIX_OUTPUT/legacy.html
using mobile_matrix.py's 0c84cd5c export. All requests use loopback.
"""

import argparse
import json
import os
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from mobile_matrix import (
    TOKEN,
    baseline,
    button,
    call,
    check,
    connection,
    emit,
    fill,
    open_phone,
    receiver,
    snapshot,
    sync,
)
from playwright.sync_api import expect, sync_playwright

from healthzip.db.backup import backup_database, restore_database
from healthzip.db.repository import Repository
from healthzip.db.workspace import activate
from healthzip.training import TrainingService
from healthzip.training.offline import recorder_html


def pair(page, port, target):
    connection(page)
    page.locator("#base").fill(f"http://127.0.0.1:{port}")
    page.locator("#connect").tap()
    button(page, "按原请求核对备份缺口").tap()
    button(page, "确认核对结果并重新配对").tap()
    page.wait_for_function("!state.recovery")
    assert page.evaluate("state.target.activation_id") == target["activation_id"]


def confirmed_gap(page, port, target, db, out):
    receipts = page.evaluate("state.receipts")
    (identity,) = receipts
    pair(page, port, target)
    page.reload()
    expect(page.locator("#start")).to_be_enabled()
    sync(page)
    expect(page.locator("#failures")).to_contain_text("恢复缺口")
    expect(page.locator("#failures")).to_contain_text(identity)
    assert not snapshot(page, db, out, "gap")["queue"]
    with page.expect_download() as saved:
        button(page, "导出含原回执的备份").tap()
    backup = json.loads(saved.value.path().read_text())
    assert not backup["token"] and backup["archive"][-1]["receipts"] == receipts
    button(page, "已人工核对恢复缺口").tap()
    expect(page.locator("#failures")).not_to_contain_text("恢复缺口")
    assert call(port, "inspect", {"event_id": identity})["status"] == "missing"
    check(db, [(1, 7, False)])


def exercise(browser, file, out, point, delivery):
    db, restored = out / "original.db", out / "restored.db"
    log = out / "transport.jsonl"
    active = activate(db, create=True)
    baseline(db)

    def capture(when):
        if point == when:
            restore_database(backup_database(db, out / "backup.db"), restored)

    with receiver(db) as port:
        a = open_phone(browser, file, port, 390, log)
        b = open_phone(browser, file, port, 320, log)
        b.context.set_offline(True)
        fill(b, 5)
        capture("initial")
        fill(a, 9)
        sync(a)
        capture("edited")
        b.context.set_offline(False)
        sync(b)
        preview = snapshot(b, db, out, "disputed")
        (edit,) = preview["queue"]
        assert edit["delivery"] == "conflicted" and len(preview["decisions"]) == 1
        capture("disputed")
        choices = b.locator("#conflicts button")
        if delivery != "none":

            def interrupt(route):
                if delivery in ("lost", "keep-lost"):
                    emit(log, lost=route.fetch().json())
                route.abort()

            b.route("**/v1/training/events", interrupt, times=1)
            (choices.first if delivery == "keep-lost" else choices.last).tap()
            b.wait_for_function("!syncing")
            decision, pending = snapshot(b, db, out, "unknown")["queue"]
            assert pending == edit and decision["operation"] == "resolve_conflict"
            assert decision["delivery"] == "unknown"
            check(db, [(3, 5, False) if delivery == "lost" else (2, 9, False)])
        original = b.evaluate("JSON.parse(localStorage.getItem(KEY)).outbox")
        capture("resolved")
        activated = activate(restored, expected=active["activation_id"])

    with receiver(restored) as port:
        if point == "initial" and delivery == "none":
            confirmed_gap(a, port, activated, restored, out)
        a.close()
        pair(b, port, activated)
        archived = b.evaluate("state.archive.find(x=>x.reason==='activation')")
        emit(log, archived=archived)
        assert archived["target"]["activation_id"] == active["activation_id"]
        assert archived["outbox"] == original
        paired = snapshot(b, restored, out, "paired")
        assert not any(e["operation"] == "resolve_conflict" for e in paired["queue"])
        if delivery == "keep-lost":
            assert paired["queue"][0]["delivery"] == "held" and not paired["decisions"]
        elif point in ("initial", "edited"):
            (fresh,) = paired["queue"]
            assert fresh["replaces"] == edit["event_id"] != fresh["event_id"]
            assert fresh["arguments"] == edit["arguments"] and not paired["decisions"]
        sync(b)
        reviewed = snapshot(b, restored, out, "reviewed")
        if delivery == "keep-lost":
            check(restored, [(1, 7, False)])
            expect(b.locator("#failures")).to_contain_text("不会自动采用原提议")
            button(b, "核对整场并保留原单").tap()
            b.wait_for_function("!operations")
            assert b.evaluate("state.archive.at(-1).reason") == "withdrawn_session"
        elif point in ("edited", "disputed"):
            check(restored, [(2, 9, False)])
            (local,) = reviewed["decisions"]
            (remote,) = call(port)["conflicts"]
            assert local["conflict_id"] == remote["id"]
            expect(choices.first).to_contain_text("保留电脑端 9 次")
            expect(choices.last).to_contain_text("采用本机 5 次")
            choices.first.tap()
            b.wait_for_function("!syncing")
        b.reload()
        expect(b.locator("#start")).to_be_enabled()
        sync(b)
        final = snapshot(b, restored, out, "reopened")
        assert not final["queue"] and not final["decisions"] and not call(port)["conflicts"]
        revision, reps = {"initial": (2, 5), "resolved": (3, 5)}.get(point, (2, 9))
        if delivery == "keep-lost":
            revision, reps = 1, 7
        row = final["session"]["exercises"][0]["sets"][0]
        assert (row["revision"], row["actual"]["reps"]) == (revision, reps)
        check(restored, [(revision, reps, False)])
        b.close()
    assert not any("error" in json.loads(line) for line in log.read_text().splitlines())
    return {"revision": revision, "reps": reps}


def legacy(browser, file, old, out, missing):
    """An older backup lacks previews. The desktop resolved or never saw the dispute."""
    db, log = out / "old.db", out / "transport.jsonl"
    active = activate(db, create=True)
    baseline(db)
    with receiver(db) as port:
        b = open_phone(browser, old, port, 320, log)
        b.context.set_offline(True)
        fill(b, 5)
        with closing(Repository(db)) as repo:
            TrainingService(repo).edit_set("r", {"reps": 9}, base_revision=1)
        if missing:
            restore_database(backup_database(db, out / "backup.db"), out / "restored.db")
        b.context.set_offline(False)
        sync(b)
        (dispute,) = snapshot(b, db, out, "legacy")["decisions"]
        assert not dispute.get("candidate")
        if missing:
            b.context.set_offline(True)
            b.locator("#conflicts button").first.tap()
            b.wait_for_function("!syncing")
            pending = snapshot(b, db, out, "unsent")["queue"]
            assert [e["delivery"] for e in pending] == ["unknown", "conflicted"]
        connection(b)
        with b.expect_download() as backup:
            b.locator("#export").tap()
    if missing:
        db = out / "restored.db"
        activate(db, expected=active["activation_id"])
    else:
        with closing(Repository(db)) as repo:
            TrainingService(repo).resolve_conflict(
                dispute["conflict_id"], choice="keep_current", expected_revision=2
            )
    with receiver(db) as port:
        c = open_phone(browser, file, port, 390, log)
        connection(c)
        c.locator("#import").set_input_files(backup.value.path())
        expect(c.locator("#notice")).to_contain_text("已恢复本机记录")
        c.locator("#base").fill(f"http://127.0.0.1:{port}")
        c.locator("#token").fill(TOKEN)
        c.locator("#connect").tap()
        c.wait_for_function("!operations")
        if missing:
            sync(c)
            snapshot(c, db, out, "unverified")
            button(c, "核对整场并保留原单").tap()
            c.wait_for_function("!operations")
            checked = snapshot(c, db, out, "checked")
            assert not checked["queue"] and not checked["decisions"], checked["notice"]
            retained = c.evaluate("state.archive.at(-1)")
            emit(log, retained=retained)
            assert [e["event_id"] for e in retained["events"]] == [e["event_id"] for e in pending]
            assert retained["conflicts"][0]["conflict_id"] == dispute["conflict_id"]
        else:
            snapshot(c, db, out, "confirmed")
            expect(c.locator("#conflicts")).to_contain_text("电脑端已确认 9 次")
            button(c, "按已确认的记录更新本机").tap()
        c.reload()
        expect(c.locator("#start")).to_be_enabled()
        sync(c)
        final = snapshot(c, db, out, "imported")
        assert not final["queue"] and not final["decisions"] and not call(port)["conflicts"]
        assert final["session"]["exercises"][0]["sets"][0]["actual"]["reps"] == 9
        check(db, [(2, 9, False)])
        b.close()
        c.close()
    assert not any("error" in json.loads(line) for line in log.read_text().splitlines())


def rollback_cache(browser, file, out):
    db, restored = out / "original.db", out / "restored.db"
    active = activate(db, create=True)
    baseline(db)
    restore_database(backup_database(db, out / "backup.db"), restored)
    with closing(Repository(db)) as repo:
        svc = TrainingService(repo)
        svc.edit_set("r", {"reps": 10}, base_revision=1)
        svc.end_session("s")
    with receiver(db) as port:
        page = open_phone(browser, file, port, 390, out / "transport.jsonl")
        assert page.evaluate("closed(current()) && current().exercises[0].sets[0].actual.reps===10")
        assert page.evaluate("!state.outbox.length && !Object.keys(state.receipts).length")
    target = activate(restored, expected=active["activation_id"])
    with receiver(restored) as port:
        pair(page, port, target)
        for index in range(3):
            if index:
                page.reload()
                expect(page.locator("#start")).to_be_enabled()
                connection(page)
                page.locator("#connect").tap()
                page.wait_for_function("!operations && checked.has('s')")
            reps = page.get_by_label("实际次数", exact=True)
            expect(reps).to_have_value("7")
            expect(reps).to_be_enabled()
            assert page.evaluate("!closed(current()) && !state.outbox.length")
            assert page.evaluate("state.archive.at(-1).sessions[0].exercises[0].sets[0].actual.reps") == 10
        check(restored, [(1, 7, False)])
        page.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--legacy-html", required=True, type=Path)
    args = parser.parse_args()
    root = args.output.resolve()
    root.mkdir(parents=True)
    file = root / "recorder.html"
    file.write_bytes(recorder_html())
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["CHROME"])
        out = root / "cache"
        out.mkdir()
        with patch.dict(os.environ, HOME=str(out / "home")):
            rollback_cache(browser, file, out)
        emit(root / "results.jsonl", case="cache", revision=1, reps=7)
        for missing in (False, True):
            out = root / ("legacy-missing" if missing else "legacy")
            out.mkdir()
            with patch.dict(os.environ, HOME=str(out / "home")):
                legacy(browser, file, args.legacy_html.resolve(), out, missing)
            emit(root / "results.jsonl", case=out.name, revision=2, reps=9)
        for point in ("initial", "edited", "disputed", "resolved"):
            modes = ("none", "unsent", "lost")
            if point == "initial":
                modes += ("keep-lost",)
            for delivery in ("lost",) if point == "resolved" else modes:
                out = root / f"{point}-{delivery}"
                out.mkdir()
                with patch.dict(os.environ, HOME=str(out / "home")):
                    result = exercise(browser, file, out, point, delivery)
                emit(root / "results.jsonl", case=out.name, **result)
                print(out.name, result, flush=True)
        browser.close()


if __name__ == "__main__":
    main()
