"""Loopback acceptance driver. All expected quantities come from the scheduled inputs.

Run with --output NEW_DIRECTORY --legacy-root PATH_TO_0c84cd5c and CHROME set.
The two browser runs drive touch controls and use the actual downloadable recorder.
HTTP runs exercise reordering and receiver restarts independently of the UI.
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from healthzip.db.backup import backup_database, restore_database
from healthzip.db.repository import Repository
from healthzip.sync_server import HealthZipHTTPServer
from healthzip.training import TrainingService
from healthzip.training.offline import recorder_html
from healthzip.training.offline_basis import decision_state

EXERCISE = "psa.ex.smith_incline_press"
TOKEN = "synthetic-matrix"


def emit(path, **result):
    with path.open("a") as out:
        print(json.dumps(result, ensure_ascii=False, default=str), file=out)


@contextmanager
def isolated_home(root):
    with tempfile.TemporaryDirectory(dir=root) as private, patch.dict(os.environ, HOME=str(Path(private).resolve())):
        yield


@contextmanager
def receiver(path):
    with HealthZipHTTPServer(("127.0.0.1", 0), path, TOKEN, 2**20) as http:
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            yield http.server_address[1]
        finally:
            http.shutdown()
            thread.join(15)


def call(port, path="bootstrap", payload=None, *, status=200):
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=60)) as client:
        body = None if payload is None else json.dumps(payload)
        client.request("GET" if body is None else "POST", "/v1/training/" + path, body,
                       headers={"X-HealthZip-Token": TOKEN, "Content-Type": "application/json"})
        reply = client.getresponse()
        data = json.loads(reply.read())
        assert reply.status == status, (reply.status, data)
        return data


def command(eid, operation, **args):
    return {"event_id": eid, "operation": operation, "arguments": args}


def target(data):
    return {k: data[k] for k in ("protocol", "workspace_uuid", "activation_id")}


def baseline(db):
    with closing(Repository(db)) as repo:
        svc = TrainingService(repo)
        svc.start_session("合成训练", session_id="s")
        svc.add_exercise("s", EXERCISE, {"load_basis": "external_total_kg", "load_basis_confirmed": True},
                         session_exercise_id="x")
        svc.add_set("x", {"load_value": 50, "load_unit": "kg", "reps": 7,
                          "completion_state": "completed"}, set_id="r")


def rows(db):
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        return conn.execute(
            "SELECT set_uuid,revision,reps,deleted_at IS NOT NULL,reference_set "
            "FROM strength_set ORDER BY id"
        ).fetchall()


def basis(session):
    return {"origin": session["offline_origin"], "exercise": session["exercises"][0]["offline_basis"],
            "record": session["sets"][0]["offline_basis"]}


def check(db, expected):
    actual = rows(db)
    assert [(r[1], r[2], bool(r[3])) for r in actual] == expected, actual
    assert len(actual) == len({r[0] for r in actual})
    return actual


class Feed:
    def __init__(self, database, out, port):
        self.db = database
        self.path = out
        self.port = port
        self.base = call(port)
        self.target = target(self.base)
        self.count = 0

    def send(self, device, events, expected, *, status=200):
        sent = {**self.target, "device_id": device, "events": events}
        received = call(self.port, "events", sent, status=status)
        emit(self.path, sent=sent, results=received, rows=rows(self.db), expected=expected)
        self.count += len(events)
        if status == 200:
            results = received["results"]
            assert [(r["event_id"], r["status"]) for r in results] == list(
                zip([e["event_id"] for e in events], expected, strict=True)
            )
            return results
        return received

    def summary(self):
        assert self.count >= 100
        return {"deliveries": self.count, "trace": self.path.name}


def split(db, root):
    baseline(db)
    with receiver(db) as port:
        f = Feed(db, root / "split.jsonl", port)
        seen = basis(f.base["sessions"][0])
        chain = []
        for i in range(102):
            prior = {"after": f"phone-{i-1}"} if i else seen["record"]
            event = command(f"phone-{i}", "edit_set", set_id="r", changes={"reps": 6 + i % 8},
                            base_revision=i+1, expected_basis={**seen, "record": prior})
            if i:
                event["previous_event_id"] = f"phone-{i-1}"
            chain.append(event)
        f.send("A", [chain[-1]], ["blocked"])
        f.send("A", chain[:100], ["applied"] * 100)
        check(db, [(101, 9, False)])
        f.send("B", chain[100:], ["blocked", "blocked"])
    with receiver(db) as f.port:
        f.send("A", chain[100:], ["applied"] * 2)
        check(db, [(103, 11, False)])
        replay = f.send("A", chain[:8], ["applied"] * 8)
        assert all(r["result"]["replayed"] and r["current"]["reps"] == 11 for r in replay)
        f.send("B", [chain[0]], ["failed"])
        check(db, [(103, 11, False)])
    return f.summary()


def race(db, root):
    baseline(db)
    with receiver(db) as port:
        f = Feed(db, root / "race.jsonl", port)
        value, revision = 7, 1
        for i in range(26):
            seen = basis(call(port)["sessions"][0])
            left = 8+i % 4
            right = left if i % 2 else 12+i % 3
            commands = [command(f"{i}-{device}", "edit_set", set_id="r", changes={"reps": reps},
                                base_revision=revision, expected_basis=seen)
                        for device, reps in (("A", left), ("B", right))]
            f.send("A", commands[:1], ["applied"])
            current = f.send("B", commands[1:], ["conflicted"])[0]
            assert current["authoritative"]["reps"] == left
            shared = call(port)
            assert shared["sessions"][0]["sets"][0]["conflicted"] and len(shared["conflicts"]) == 1
            revision += 1
            check(db, [(revision, left, False)])
            barrier = threading.Barrier(2)

            def choose(choice):
                request = command(f"{i}-{choice}", "resolve_conflict",
                                  conflict_id=current["conflict_id"], expected_revision=revision,
                                  expected_basis={"decision": current["decision_basis"]}, choice=choice)
                envelope = {**f.target, "device_id": choice, "events": [request]}
                barrier.wait(20)
                return envelope, call(port, "events", envelope)["results"][0]

            with ThreadPoolExecutor(max_workers=2) as pool:
                both = list(pool.map(choose, ["apply_proposed", "keep_current"]))
            f.count += 2
            emit(f.path, race=both, legal=[[revision, left], [revision + 1, right]], rows=rows(db))
            assert sorted(r["status"] for _, r in both) == ["applied", "failed"]
            applied = both[0][1]["status"] == "applied"
            revision += int(applied)
            value = right if applied else left
            check(db, [(revision, value, False)])
            assert not call(port)["conflicts"]
    return f.summary()


def old_session(db, root):
    baseline(db)
    with receiver(db) as port:
        f = Feed(db, root / "older.jsonl", port)
        seen = basis(f.base["sessions"][0])
        for device in ("A", "B", "C"):
            events = [command(f"{device}{n}", "start_session", session_id=f"{device}-{n}") for n in range(34)]
            f.send(device, events, ["applied"]*34)
        assert all(s["session_uuid"] != "s" for s in call(port)["sessions"])
        edit = command("old", "edit_set", set_id="r", changes={"reps": 9}, base_revision=1, expected_basis=seen)
        f.send("B", [edit], ["applied"])
        for q in ({"event_id": "old"}, {"set_uuid": "r"}, {"session_uuid": "s"}):
            reply = call(port, "inspect", q)
            emit(f.path, query=q, reply=reply)
            row = reply["session"]["sets"][0] if "session" in reply else reply["current"]
            assert row["reps"] == 9 and row["revision"] == 2
        check(db, [(2, 9, False)])
    return f.summary()


def takeover(db, root):
    from healthzip.db.workspace import activate

    first = activate(db, create=True)
    baseline(db)
    forwarded = db.with_name("candidate.db")
    with receiver(db) as port:
        f = Feed(db, root / "switch.jsonl", port)
        seen = basis(f.base["sessions"][0])
        commands = [command(f"a{n}", "start_session", session_id=f"training-{n}") for n in range(50)]
        f.send("A", commands, ["applied"]*50)
        restore_database(backup_database(db, db.with_name("source.db")), forwarded)
        later = command("late", "edit_set", set_id="r", changes={"reps": 8}, base_revision=1, expected_basis=seen)
        f.send("A", [later], ["applied"])
        second = activate(forwarded, expected=first["activation_id"])
        f.send("B", [later], [], status=409)
        check(db, [(2, 8, False)])
    with receiver(forwarded) as port:
        f.port, f.db = port, forwarded
        f.send("A", commands, [], status=400)
        refused = call(port, "events", {"events": [later], "device_id": "A"}, status=400)
        assert refused["processed"] == 0
        receipt = call(port, "inspect", {"event_id": "a1", "device_id": "A", "packet": commands[1]})
        missing = call(port, "inspect", {"event_id": "late", "device_id": "A", "packet": later})
        emit(f.path, receipt=receipt, gap=missing)
        assert receipt["verified"] and missing["status"] == "missing"
        check(forwarded, [(1, 7, False)])
        f.target = target(call(port))
        assert f.target["activation_id"] == second["activation_id"]
        renewed = {**later, "event_id": "reviewed", "replaces": later["event_id"]}
        f.send("B", [renewed], ["applied"])
        check(forwarded, [(2, 8, False)])
    return f.summary()


def button(page, text):
    return page.get_by_role("button", name=text, exact=True)


def connection(page):
    page.locator("#connection").evaluate("el=>el.open=true")


def sync(page):
    connection(page)
    page.locator("#sync").tap()
    page.wait_for_function("!syncing", timeout=90000)


def fill(page, reps):
    row = page.locator("section.set").last
    row.get_by_label("重量 / 刻度", exact=True).fill("50")
    row.get_by_label("实际次数", exact=True).fill(str(reps))
    button(row, "确认完成").tap()


def snapshot(page, db, root, label):
    assert page.evaluate("innerWidth>=document.documentElement.scrollWidth")
    page.screenshot(path=root / f"{label}.png")
    local = page.evaluate("({session:current(),queue:state.outbox,decisions:state.conflicts,notice:document.querySelector('#notice').innerText})")
    emit(root / "phone.jsonl", label=label, local=local, rows=rows(db))
    return local


def open_phone(browser, file, port, width, log):
    page = browser.new_page(viewport={"width": width, "height": 844}, has_touch=True, is_mobile=width < 500,
                            timezone_id="Asia/Shanghai")
    page.set_default_timeout(30000)
    page.on("dialog", lambda dialog: dialog.accept())
    page.on("pageerror", lambda error: emit(log, error=str(error)))
    page.on("request", lambda r: emit(log, sent=r.post_data_json)
            if r.method == "POST" and r.url.endswith("/v1/training/events") else None)
    page.goto(file.as_uri())
    connection(page)
    page.locator("#base").fill(f"http://127.0.0.1:{port}")
    page.locator("#token").fill(TOKEN)
    page.locator("#connect").tap()
    expect(page.locator("#notice")).to_contain_text("已缓存", timeout=30000)
    page.locator("#resume").select_option("s")
    page.locator("#openSession").tap()
    return page


def offline_session(page, db, root, case):
    page.context.set_offline(True)
    page.locator("#start").tap()
    page.get_by_text("添加动作或自定义动作", exact=True).tap()
    page.get_by_label("搜索动作 / 别名").fill(EXERCISE)
    page.get_by_label("我确认上述重量口径").check()
    button(page, "加入本次训练").tap()
    fill(page, 7)
    # Build the long backlog with the recorder's own draft/save handlers.
    page.evaluate("""()=>{
        const x=current().exercises[0];
        for(let i=1;i<49;i++){
          const r=addDraft(x);
          saveSet(x,r,{load_value:50,reps:7+i%6,completion_state:'completed'});
        }
        render();
    }""")
    button(page, "结束并保存反馈").tap()
    pending = snapshot(page, db, root, case+"-pending")
    assert len(pending["queue"]) == 101
    page.reload()
    expect(page.locator("#start")).to_be_enabled()
    assert page.evaluate("state.outbox.length") == 101
    page.context.set_offline(False)
    begin = time.monotonic()
    sync(page)
    elapsed = time.monotonic()-begin
    summary = snapshot(page, db, root, case+"-sent")
    assert not summary["queue"] and summary["session"]["status"] == "completed"
    with closing(Repository(db)) as repo:
        service = TrainingService(repo)
        session = service.get_session(summary["session"]["uuid"])
        assert session["session_status"] == "completed" and session["completed_sets"] == 49
        assert [s["reps"] for s in session["sets"]] == [7+i % 6 for i in range(49)]
        assert len({s["set_uuid"] for s in session["sets"]}) == 49
    return elapsed


def independent(browser, root, file):
    """The second set survives both desktop and phone resolution of the first."""
    result = {}
    for mode in ("phone", "desktop", "chain", "fields"):
        with isolated_home(root):
            db = root / f"independent-{mode}.db"
            log = root / f"independent-{mode}.jsonl"
            baseline(db)
            with receiver(db) as port:
                page = open_phone(browser, file, port, 390, log)
                page.context.set_offline(True)
                if mode == "fields":
                    page.evaluate("""()=>{
                        const x=current().exercises[0];
                        saveSet(x,x.sets[0],{set_type:'assessment',pain_flag:false,quality_status:'technique_limited'});
                        render();
                    }""")
                else:
                    fill(page, 8)
                    if mode == "chain":
                        fill(page, 9)
                        fill(page, 10)
                    button(page, "新增一组草稿").tap()
                    fill(page, 6)
                with closing(Repository(db)) as repo:
                    TrainingService(repo).edit_set("r", {"reps": 12}, base_revision=1)
                page.context.set_offline(False)
                sync(page)
                view = snapshot(page, db, root, mode+"-dispute")
                assert len(view["decisions"]) == 1
                if mode == "fields":
                    for label in ("动作质量 · 未填 → 技术限制", "组类型 · 工作组 → 测试", "疼痛 · 未填 → 否"):
                        expect(page.locator("#conflicts")).to_contain_text(label)
                else:
                    check(db, [(2, 12, False), (2, 6, False)])
                if mode == "desktop":
                    with closing(Repository(db)) as repo:
                        TrainingService(repo).resolve_conflict(view["decisions"][0]["conflict_id"], choice="keep_current")
                    connection(page)
                    page.locator("#connect").tap()
                    button(page, "按已确认的记录更新本机").tap()
                else:
                    page.locator("#conflicts button").first.tap()
                    page.wait_for_function("!syncing")
                page.reload()
                sync(page)
                end = snapshot(page, db, root, mode+"-settled")
                assert not end["decisions"]
                if mode == "chain":
                    assert [x["delivery"] for x in end["queue"]] == ["review", "review"]
                    assert [x["arguments"]["changes"]["reps"] for x in end["queue"]] == [9, 10]
                else:
                    assert not end["queue"]
                result[mode] = check(db, [(2, 12, False)] + ([] if mode == "fields" else [(2, 6, False)]))
                page.close()
    return result


def choices(browser, db, root, file):
    log = root / "choices.jsonl"
    baseline(db)
    with receiver(db) as port:
        a = open_phone(browser, file, port, 1440, log)
        b = open_phone(browser, file, port, 390, log)
        b.context.set_offline(True)
        button(b, "删除（可撤销）").tap()
        fill(a, 9)
        sync(a)
        b.context.set_offline(False)
        sync(b)
        preview = snapshot(b, db, root, "delete-preview")
        assert preview["decisions"][0]["action"] == "delete_set"
        expect(b.locator("#conflicts")).to_contain_text("确认删除电脑端")
        fill(a, 12)
        sync(a)
        b.locator("#conflicts button").last.tap()
        b.wait_for_function("!syncing")
        expect(b.locator("#conflicts")).to_contain_text("12 次")
        check(db, [(3, 12, False)])
        snapshot(b, db, root, "delete-stale")
        lost = []

        def lose(route):
            result = route.fetch()
            lost.append(result.json())
            route.abort()

        b.route("**/v1/training/events", lose, times=1)
        b.locator("#conflicts button").last.tap()
        b.wait_for_function("!syncing")
        check(db, [(4, 12, True)])
        assert lost[0]["results"][0]["undo_target"]
        emit(log, lost=lost)
        snapshot(b, db, root, "delete-unknown")
        b.reload()
    with receiver(db) as port:
        connection(b)
        b.locator("#base").fill(f"http://127.0.0.1:{port}")
        sync(b)
        button(b, "撤销删除").tap()
        sync(b)
        out = snapshot(b, db, root, "delete-recovered")
        assert not out["queue"] and not out["decisions"]
        assert out["session"]["exercises"][0]["sets"][0]["actual"]["reps"] == 12
        check(db, [(5, 12, False)])
        elapsed = offline_session(b, db, root, "replay")
    a.close()
    b.close()
    return phone_summary(log, elapsed)


def legacy(browser, db, root, file, old):
    log = root / "legacy.jsonl"
    baseline(db)
    with receiver(db) as port:
        previous = open_phone(browser, old, port, 390, log)
        previous.context.set_offline(True)
        button(previous, "新增一组草稿").tap()
        button(previous, "预先指定参考组").tap()
        fill(previous, 8)
        button(previous, "新增一组草稿").tap()
        fill(previous, 9)
        connection(previous)
        with previous.expect_download() as original:
            previous.locator("#export").tap()
        backup = original.value.path()
        assert not json.loads(backup.read_text())["token"]
        b = open_phone(browser, file, port, 320, log)
        connection(b)
        b.locator("#import").set_input_files(backup)
        expect(b.locator("#notice")).to_contain_text("已恢复本机记录")
        b.locator("#token").fill(TOKEN)
        sync(b)
        failed = snapshot(b, db, root, "reference-rejected")
        assert failed["queue"][0]["delivery"] == "failed"
        check(db, [(1, 7, False), (1, None, False)])
        button(b, "撤回参考指定，保留后续输入").tap()
        button(b, "按新基线确认后续修改").tap()
        b.wait_for_function("!syncing")
        fixed = snapshot(b, db, root, "reference-fixed")
        assert not fixed["queue"]
        check(db, [(1, 7, False), (2, 8, False), (2, 9, False)])
        # This client predates append anchors. Its two additions are distinct
        # but the receiver cannot infer their order from arrival time.
        expected = [r["uuid"] for r in json.loads(backup.read_text())["sessions"][0]["exercises"][0]["sets"]]
        assert expected == [r[0] for r in rows(db)]
        expect(b.locator("section.set").last.get_by_label("实际次数", exact=True)).to_be_disabled()
        with closing(Repository(db)) as repo:
            svc = TrainingService(repo)
            conflicts = {c["entity_id"]: c["id"] for c in svc.list_conflicts()}
            assert set(conflicts) == set(expected)
            for i, uid in enumerate(expected):
                key = conflicts[uid]
                svc.resolve_conflict(key, choice="place_last" if i else "keep_current",
                                     decision_basis=decision_state(svc, key)["decision_basis"])
        with closing(Repository(db, read_only=True)) as repo:
            svc = TrainingService(repo, initialize=False)
            assert not svc.list_conflicts()
            assert [(r["set_uuid"], r["set_number"], r["reps"]) for r in svc.get_session("s")["sets"]] == [
                (uid, i, 6+i) for i, uid in enumerate(expected, 1)]
        connection(b)
        b.locator("#connect").tap()
        expect(b.locator("section.set").last.get_by_label("实际次数", exact=True)).to_be_enabled()
        a = open_phone(browser, file, port, 390, log)
        for n in [8, 9, 10]:
            fill(b, n)
        fill(a, 12)
        sync(a)
        sync(b)
        b.locator("#conflicts button").first.tap()
        b.wait_for_function("!syncing")
        for n in [9, 10]:
            assert button(b, "按新基线确认后续修改").count() == 1
            snapshot(b, db, root, "review-"+str(n))
            button(b, "按新基线确认后续修改").tap()
            b.wait_for_function("!syncing")
            assert rows(db)[-1][2] == n
        assert not snapshot(b, db, root, "ordered")["queue"]
        button(b, "新增一组草稿").tap()
        assert not button(b, "预先指定参考组").count()
        elapsed = offline_session(a, db, root, "restart")
    for page in (a, b, previous):
        page.close()
    return phone_summary(log, elapsed)


def takeover_ui(browser, db, root, file):
    """Force an actual publisher lock timeout, then switch behind both phones."""
    from healthzip.db.workspace import activate

    log = root / "switch-ui.jsonl"
    active = activate(db, create=True)
    baseline(db)
    next_db = root / "next-ui.db"
    with receiver(db) as port:
        a = open_phone(browser, file, port, 390, log)
        b = open_phone(browser, file, port, 320, log)
        b.context.set_offline(True)
        fill(b, 5)
        fill(a, 9)
        restore_database(backup_database(db, root / "before-ui.db"), next_db)
        with closing(sqlite3.connect(db, check_same_thread=False)) as peer:
            sealed = []

            def compete(sql):
                if "UPDATE FACT_PUBLICATION SET SEALED=1 WHERE SEALED=0" in sql.upper():
                    sealed.append(sql)
                if sealed and sql.strip().upper() == "BEGIN IMMEDIATE" and not peer.in_transaction:
                    peer.execute("BEGIN IMMEDIATE")

            def contend(*args, **kwargs):
                repo = Repository(*args, **kwargs)
                repo.conn.execute("PRAGMA busy_timeout=30")
                repo.conn.set_trace_callback(compete)
                return repo

            with patch("healthzip.sync_server.Repository", contend):
                sync(a)
            assert peer.in_transaction
            check(db, [(2, 9, False)])
            expect(a.locator("#failures")).to_contain_text("记录已保存，正在确认")
            pending = snapshot(a, db, root, "publication-pending")
            assert pending["queue"][0]["delivery"] == "publication_pending"
            peer.rollback()
        switched = activate(next_db, expected=active["activation_id"])
        b.context.set_offline(False)
        sync(b)
        assert snapshot(b, next_db, root, "late-writer")["queue"][0]["delivery"] == "unknown"
        check(next_db, [(1, 7, False)])
    with receiver(next_db) as port:
        for page, label in [(b, "B"), (a, "A")]:
            previous = page.evaluate("state.outbox[0].event_id")
            connection(page)
            page.locator("#base").fill(f"http://127.0.0.1:{port}")
            page.locator("#connect").tap()
            button(page, "按原请求核对备份缺口").tap()
            expect(page.locator("#failures")).to_contain_text("无接收证据")
            snapshot(page, next_db, root, "gap-" + label)
            button(page, "确认核对结果并重新配对").tap()
            page.wait_for_function("!state.recovery")
            new = page.evaluate("state.outbox[0]")
            assert page.evaluate("state.target.activation_id") == switched["activation_id"]
            assert new["event_id"] != previous and new["replaces"] == previous
            assert page.evaluate("state.archive.at(-1).outbox[0].event_id") == previous
            sync(page)
            check(next_db, [(2, 5, False)])
        assert snapshot(a, next_db, root, "new-conflict")["decisions"]
        a.locator("#conflicts button").first.tap()
        a.wait_for_function("!syncing")
        for page in [a, b]:
            assert page.evaluate("state.outbox.length===0&&current().exercises[0].sets[0].actual.reps===5")
        check(db, [(2, 9, False)])
        check(next_db, [(2, 5, False)])
        elapsed = offline_session(b, next_db, root, "new-activation")
    a.close()
    b.close()
    return phone_summary(log, elapsed)


def phone_summary(log, elapsed):
    trace = [json.loads(line) for line in log.read_text().splitlines()]
    sent = sum(len(r["sent"]["events"]) for r in trace if "sent" in r)
    assert sent >= 100 and not any("error" in item for item in trace)
    return {"deliveries": sent, "trace": log.name, "backlog_seconds": elapsed}


def run(root, old, names):
    root.mkdir(parents=True)
    file = root / "synthetic.html"
    file.write_bytes(recorder_html())
    legacy_file = root / "legacy.html"
    legacy_file.write_bytes(subprocess.check_output(
        [sys.executable, "-c", "import sys; from healthzip.training.offline import recorder_html; "
         "sys.stdout.buffer.write(recorder_html())"], cwd=old,
        env={**os.environ, "PYTHONPATH": str(old.resolve() / "src")},
    ))
    results = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["CHROME"])
        try:
            for name in names or ("split", "race", "old_session", "choices", "independent", "legacy", "takeover", "takeover_ui"):
                with isolated_home(root):
                    db = root / f"{name}.db"
                    if name == "independent":
                        results[name] = independent(browser, root, file)
                    elif name == "choices":
                        results[name] = choices(browser, db, root, file)
                    elif name == "legacy":
                        results[name] = legacy(browser, db, root, file, legacy_file)
                    elif name in ("takeover", "takeover_ui"):
                        results[name] = (takeover(db, root) if name == "takeover" else
                                         takeover_ui(browser, db, root, file))
                    else:
                        results[name] = {"split": split, "race": race, "old_session": old_session}[name](db, root)
                print(name, results[name], flush=True)
                (root/"results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--legacy-root", type=Path, required=True)
    parser.add_argument("cases", nargs="*")
    args = parser.parse_args()
    run(args.output.resolve(), args.legacy_root.resolve(), args.cases)
