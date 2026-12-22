"""Cold restart the downloadable phone page against a real loopback receiver.

Run from the repository with PYTHONPATH=src:. CHROME=/path/to/chromium
python tests/training/phone_restart_browser.py --output NEW_DIRECTORY
"""

from __future__ import annotations

import argparse
import json
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from mobile_acceptance import browser_profile
from mobile_matrix import (
    EXERCISE,
    TOKEN,
    button,
    call,
    connection,
    emit,
    isolated_home,
    receiver,
    sync,
)
from playwright.sync_api import expect, sync_playwright

from healthzip.db.repository import Repository
from healthzip.db.workspace import activate
from healthzip.training import TrainingService
from healthzip.training.offline import recorder_html

# Observe the exact persisted request *before* the browser sends anything. At
# the last boundary the real Response has been decoded, but the recorder has
# not had a chance to process the parsed receipt. Closing Chromium destroys
# the suspended promise. Neither hook changes recorder state or any response.
PROBE = """({stop, id}) => {
  const send = window.fetch.bind(window);
  window.attempts = [];
  window.fetch = async (url, init) => {
    if (!url.endsWith('/v1/training/events')) return send(url, init);
    const body = JSON.parse(init.body), stored = JSON.parse(localStorage.getItem(KEY));
    const event = body.events[0];
    attempts.push({body, local:stored.outbox.find(x=>x.event_id===event.event_id)});
    if (event.event_id !== id) return send(url, init);
    if (stop === 'before_send') {
      window.interrupted = {before_send:true};
      return new Promise(()=>{});
    }
    const response = await send(url, init);
    if (stop === 'before_cleanup') {
      const parse = response.json.bind(response);
      response.json = async () => {
        window.interrupted = await parse();
        return new Promise(()=>{});
      };
    }
    return response;
  };
}"""


def persisted(page):
    return page.evaluate("""() => {
        const {device_id,target,active,outbox,receipts,sessions,conflicts}=JSON.parse(localStorage.getItem(KEY));
        return {device_id,target,active,outbox,receipts,sessions,conflicts};
    }""")


def pair(page, port):
    connection(page)
    page.locator("#base").fill(f"http://127.0.0.1:{port}")
    page.locator("#token").fill(TOKEN)
    page.locator("#connect").tap()
    expect(page.locator("#notice")).to_contain_text("已缓存")
    page.locator("#resume").select_option("s")
    page.locator("#openSession").tap()
    page.context.set_offline(True)


def record(page, *, existing):
    for index, (weight, reps, rir) in enumerate([(47.5, 9, 0), (52.25, 11, 2)]):
        if not existing:
            button(page, "新增一组草稿").tap()
        row = page.locator("section.set").nth(index)
        row.get_by_label("重量 / 刻度", exact=True).fill(str(weight))
        row.get_by_label("实际次数", exact=True).fill(str(reps))
        row.get_by_label("实际 RIR（未知留空）", exact=True).fill(str(rir))
        button(row, "确认完成").tap()
    if existing:
        button(page, "结束并保存反馈").tap()
    initial = persisted(page)
    names = ["edit_set", "edit_set", "end_session"] if existing else ["add_set", "edit_set"] * 2
    assert [e["operation"] for e in initial["outbox"]] == names
    edits = [e["arguments"] for e in initial["outbox"] if e["operation"] == "edit_set"]
    assert len({e["set_id"] for e in edits}) == 2 and [e["changes"]["reps"] for e in edits] == [9, 11]
    assert len({e["event_id"] for e in initial["outbox"]}) == len(names)
    assert all(e["arguments"]["expected_basis"] for e in initial["outbox"])
    assert not initial["receipts"] and not initial["conflicts"]
    return initial


def interrupt(page, mode, event_id):
    lost = []

    def lose_reply(route):
        if route.request.post_data_json["events"][0]["event_id"] != event_id:
            route.continue_()
            return
        lost.append(route.fetch().json())
        route.abort()

    if mode == "lost_response":
        page.route("**/v1/training/events", lose_reply)
    page.context.set_offline(False)
    connection(page)
    page.locator("#sync").tap()
    if mode == "lost_response":
        page.wait_for_function("!syncing")
        expect(page.locator("#failures")).to_contain_text("写入结果未知")
        reply, = lost
    else:
        page.wait_for_function("window.interrupted")
        assert page.evaluate("syncing")
        reply = page.evaluate("window.interrupted")
    if mode != "before_send":
        receipt, = reply["results"]
        assert receipt["event_id"] == event_id and receipt["status"] == "applied"
        assert receipt["publication"] == "confirmed"
    assert event_id not in persisted(page)["receipts"]
    return reply


def operations(db, device):
    with closing(Repository(db, read_only=True)) as repo:
        return [tuple(r) for r in repo.rows(
            "SELECT event_id,status FROM training_event WHERE device_id=? "
            "AND action<>'close_session_pretraining_review' ORDER BY rowid", (device,)
        )]


def verify(db, port, initial, local, packets, conflict):
    events = initial["outbox"]
    ids = [e["event_id"] for e in events]
    device = initial["device_id"]
    expected = ["conflicted", "applied"] if conflict else ["applied"] * 4
    accepted = list(zip(ids[:len(expected)], expected, strict=True))
    assert operations(db, device) == accepted
    assert local["active"] == "s" and local["target"] == initial["target"] and local["device_id"] == device
    assert set(local["receipts"]) == {identity for identity, status in accepted if status == "applied"}
    for identity, status in accepted:
        proof = call(port, "inspect", {"event_id": identity, "device_id": device, "packet": packets[identity]})
        assert proof["verified"] and proof["status"] == status and proof["result"]["event_id"] == identity
        assert all(proof[k] == v for k, v in initial["target"].items())
        emit(db.parent / "trace.jsonl", verified=identity, status=status, digest=proof["digest"])
        if status == "applied":
            assert proof["digest"] == local["receipts"][identity]["digest"]
            assert local["receipts"][identity]["status"] == "applied"
    edits = [e["arguments"]["set_id"] for e in events if e["operation"] == "edit_set"]
    with closing(Repository(db, read_only=True)) as repo:
        rows = [tuple(r) for r in repo.rows(
            "SELECT set_uuid,revision,load_value,load_unit,reps,rir,completion_state,deleted_at "
            "FROM strength_set ORDER BY id")]
        first = ("40", 12, None) if conflict else ("47.5", 9, 0)
        assert rows == [(edits[0], 2, first[0], "kg", first[1], first[2], "completed", None),
                        (edits[1], 2, "52.25", "kg", 11, 2, "completed", None)], rows
        assert [r[0] for r in repo.rows("SELECT session_status FROM strength_session")] == ["in_progress"]
        assert {r[0] for r in repo.rows("SELECT event_id FROM training_outbox WHERE status='mobile_received'")} == set(packets)
        # The first real work in either fixture also closes one pretraining review.
        assert [tuple(r) for r in repo.rows(
            "SELECT entity_id,status FROM training_event WHERE action='close_session_pretraining_review'"
        )] == [("s", "applied")]
        assert repo.one("PRAGMA integrity_check")[0] == "ok" and not repo.rows("PRAGMA foreign_key_check")
        assert repo.one("SELECT COUNT(*) FROM training_conflict")[0] == int(conflict)
    if conflict:
        assert [e["event_id"] for e in local["outbox"]] == [ids[0], ids[2]]
        assert call(port, "inspect", {"event_id": ids[2]})["status"] == "missing"
        dispute, = local["conflicts"]
        assert dispute["current"]["reps"] == 12 and dispute["candidate"]["reps"] == 9 and dispute["decision_basis"]
    else:
        assert not local["outbox"] and not local["conflicts"]
        session, = local["sessions"]
        assert [(r["uuid"], r["actual"]["reps"], r["revision"]) for r in session["exercises"][0]["sets"]] == [
            (edits[0], 9, 2), (edits[1], 11, 2)]
    return rows


def run(pw, root, mode):
    root.mkdir()
    db, file = root / "receiver.db", root / "phone.html"
    active = activate(db, create=True)
    conflict = mode == "conflict"
    with closing(Repository(db)) as repo:
        svc = TrainingService(repo)
        svc.start_session("合成训练", session_id="s")
        svc.add_exercise("s", EXERCISE, {"load_basis": "external_total_kg", "load_basis_confirmed": True},
                         session_exercise_id="x")
        if conflict:
            for key in ("first", "second"):
                svc.add_set("x", {"load_value": 40, "load_unit": "kg", "reps": 7,
                                  "completion_state": "completed"}, set_id=key)
        file.write_bytes(recorder_html(repo))
    errors, attempts = [], []

    @contextmanager
    def opened(stage, victim=None):
        context = browser_profile(pw, profile)
        try:
            context.set_offline(stage != "record")
            page = context.pages[0]
            page.set_default_timeout(20000)
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(file.as_uri())
            expect(page.locator("#start")).to_be_enabled()
            page.evaluate(PROBE, {"stop": mode, "id": victim})
            yield page
            local, calls = persisted(page), page.evaluate("attempts")
            attempts.extend(calls)
            emit(root / "trace.jsonl", stage=stage, persisted=local, attempts=calls, errors=errors)
            assert not errors, errors
        finally:
            context.close()

    with receiver(db) as port, TemporaryDirectory(dir=root) as profile:
        with opened("record") as page:
            pair(page, port)
            initial = record(page, existing=conflict)
            assert initial["target"] == {k: active[k] for k in ("activation_id", "workspace_uuid")}
            assert not page.evaluate("attempts") and not operations(db, initial["device_id"])
        ids = [e["event_id"] for e in initial["outbox"]]
        victim_index = {"before_send": 0, "lost_response": 1, "before_cleanup": 2}.get(mode)
        queued = initial
        if victim_index is not None:
            victim = ids[victim_index]
            with opened("interrupted", victim) as page:
                assert persisted(page) == initial
                reply = interrupt(page, mode, victim)
                emit(root / "trace.jsonl", checkpoint=mode, response=reply)
                queued = persisted(page)
                assert [e["event_id"] for e in queued["outbox"]] == ids[victim_index:]
                assert queued["outbox"][0]["delivery"] == "unknown"
                committed = victim_index + int(mode != "before_send")
                assert operations(db, initial["device_id"]) == [(i, "applied") for i in ids[:committed]]
        if conflict:
            with closing(Repository(db)) as repo:
                TrainingService(repo).edit_set("first", {"reps": 12}, base_revision=1)
        with opened("resume") as page:
            assert persisted(page) == queued
            page.context.set_offline(False)
            sync(page)
            final = persisted(page)
            if conflict:
                expect(page.locator("#conflicts")).to_contain_text("保留电脑端 12 次")
                expect(page.locator("#conflicts")).to_contain_text("采用本机 9 次")
            count = len(page.evaluate("attempts"))
            sync(page)
            assert len(page.evaluate("attempts")) == count and persisted(page) == final
        with opened("cold-final") as page:
            assert persisted(page) == final and not page.evaluate("attempts")
        projected = ids[:2] if conflict else ids.copy()
        if victim_index is not None:
            projected.insert(victim_index, ids[victim_index])
        assert [a["body"]["events"][0]["event_id"] for a in attempts] == projected
        packets = {}
        for item in attempts:
            body, local = item["body"], item["local"]
            assert body["protocol"] == 2 and body["device_id"] == initial["device_id"]
            assert all(body[k] == v for k, v in initial["target"].items())
            event, = body["events"]
            assert local["delivery"] == "unknown" and event == {k: local[k] for k in event}
            assert packets.setdefault(event["event_id"], event) == event
        if mode in {"lost_response", "before_cleanup"}:
            # Original immutable result, even if a later edit has advanced this row.
            recovered = call(port, "inspect", {"event_id": victim})
            assert recovered["result"] == reply["results"][0]["result"]
        rows = verify(db, port, initial, final, packets, conflict)
    return {"mode": mode, "cold_restarts": 2 + int(victim_index is not None), "attempts": projected, "rows": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True)
    with sync_playwright() as playwright:
        for name in ("offline", "before_send", "lost_response", "before_cleanup", "conflict"):
            with isolated_home(out):
                summary = run(playwright, out / name, name)
                print(json.dumps(summary, ensure_ascii=False), flush=True)
                emit(out / "results.jsonl", **summary)
