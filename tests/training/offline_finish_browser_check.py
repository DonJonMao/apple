"""Real recorder, local receiver, isolated browser and database per case.

PYTHONPATH=src:. python tests/training/offline_finish_browser_check.py --output /new/path
Optional --legacy takes the synthetic export produced by decision_426/offline/baseline.py.
"""

import argparse
import hashlib
import json
import os
import tempfile
import traceback
from contextlib import closing
from datetime import datetime
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from tests.training.offline_integrity_browser_check import (
    KEY,
    NOTE,
    Case,
    active,
    backup,
    button,
    connection,
    dump,
    enter,
    field,
    start,
    take,
)

END = "结束并保存反馈"
YES = "确认本组修改"
NO = "放弃本组修改"
REPS = "实际次数"
STOP = "停止原因"
RIR = "实际 RIR（未知留空）"
RPE = "整次训练 RPE 0–10（可留空）"
MINUTES = "整次训练时长分钟（可留空）"
EVENTS = "**/v1/training/events"
CASES = (
    "synced",
    "offline",
    "pain",
    "pain_offline",
    "multi",
    "transfer",
    "control",
    "clean",
    "equivalent",
    "discard",
    "discard_offline",
    "discard_pain",
    "mixed",
    "return",
    "invalid",
    "cleared",
    "quota",
    "quota_end",
    "lost",
    "late",
    "conflict",
    "feedback",
    "draft",
    "new",
    "partial",
    "desktop",
    "narrow",
    "dark",
)
SET_KEYS = (
    "set_uuid",
    "revision",
    "reps",
    "rir",
    "stop_reason",
    "completion_state",
    "load_value",
    "load_unit",
    "ended_at",
    "planned",
    "quality_status",
)
SESSION_KEYS = (
    "session_uuid",
    "session_status",
    "revision",
    "started_at",
    "ended_at",
    "duration_seconds",
    "duration_protocol",
    "session_rpe",
    "session_rpe_scale",
    "session_rpe_collected_at",
    "feedback",
)


def observed(c):
    with closing(Repository(c.db)) as repo:
        service = TrainingService(repo)
        sessions = service.list_sessions()
        if not sessions:
            return None
        assert len(sessions) == 1
        session = service.get_session(sessions[0]["id"])
        return dict(
            sets=[{key: row.get(key) for key in SET_KEYS} for row in session["sets"]],
            session={k: session[k] for k in SESSION_KEYS},
            events=[[r["event_id"], r["action"]] for r in service.audit_events()],
            conflicts=len(service.list_conflicts()),
        )


def local(p):
    return json.loads(p.evaluate("k=>localStorage.getItem(k)", KEY))


def reduced(data):
    s = data["sessions"][0]
    return {
        k: s.get(k)
        for k in (
            "uuid",
            "revision",
            "status",
            "feedback",
            "feedback_draft",
            "session_rpe",
            "duration_seconds",
            "ended_at",
            "received_revision",
        )
    } | {"sets": s["exercises"][0]["sets"], "pending": data["outbox"]}


def view(p):
    return [
        dict(
            reps=field(p, REPS).nth(i).input_value(),
            disabled=field(p, REPS).nth(i).is_disabled(),
            stop=field(p, STOP).nth(i).input_value(),
            rir=field(p, RIR).nth(i).input_value(),
        )
        for i in range(field(p, REPS).count())
    ]


def closeup(c, p, name):
    first = p.locator("section.set").first
    first.scroll_into_view_if_needed()
    first.screenshot(path=c.out / (name + ".png"))


def snap(c, p, tag):
    detail = c.shot(p, tag)
    assert detail["width"][0] == detail["width"][1], detail["width"]
    detail["view"] = view(p)
    detail["focus"] = p.evaluate("""()=>{
       const e=document.activeElement, r=e.getBoundingClientRect();
       return {tag:e.tagName,id:e.id,label:e.getAttribute('aria-label'),outline:getComputedStyle(e).outlineStyle,
         text:e.tagName=='BUTTON'?e.textContent:'', rect:[r.x,r.y,r.width,r.height],
         font:getComputedStyle(document.documentElement).fontSize,dark:matchMedia('(prefers-color-scheme:dark)').matches};
    }""")
    return detail


def reload(p):
    p.reload()
    expect(p.locator("#start")).to_be_enabled()


def quota(c, p, decision):
    before = reduced(local(p))
    p.evaluate(
        """k=>{
      const put=Storage.prototype.setItem;
      Storage.prototype.setItem=function(key,value){
        if(key===k)throw new DOMException('Synthetic storage limit','QuotaExceededError');
        return put.call(this,key,value)
      }
    }""",
        KEY,
    )
    button(p, decision).click()
    expect(p.locator("#rescue")).to_be_visible()
    assert not active(p)
    snap(c, p, "write-failed")
    with p.expect_download() as rescue:
        p.locator("#rescue").click()
    file = json.loads(rescue.value.path().read_text())
    assert not file["token"]
    c.results["rescue"] = reduced(file)
    assert reduced(local(p)) == before == reduced(file)
    assert not before["ended_at"] and before["feedback_draft"]["feedback"] == "合成复核"
    reload(p)
    assert before == reduced(local(p))


def reconnect(c, p):
    c.config(p)
    p.locator("#connect").click()
    expect(p.locator("#notice")).to_contain_text("已缓存", timeout=12000)
    connection(p, False)


def transport(c, p, case):
    if case == "conflict":
        row = reduced(local(p))["sets"][0]
        with closing(Repository(c.db)) as db:
            service = TrainingService(db)
            service.edit_set(row["uuid"], {"reps": 13}, base_revision=2)
        c.config(p)
        p.locator("#sync").click()
        expect(p.locator("#conflicts")).to_contain_text("保留电脑端 13 次")
        expect(p.locator("#sessionDelivery")).to_contain_text("需核对")
        connection(p, False)
        snap(c, p, "conflict-choice")
        blocked = c.results["blocked"] = observed(c)
        assert blocked["conflicts"] == 1 and not blocked["session"]["ended_at"]
        button(p, "保留电脑端 13 次 · 45 kg · 余力 2 · 已完成").or_(
            p.get_by_role("button", name="保留电脑端 13 次")
        ).first.click()
        expect(p.locator("#notice")).to_contain_text("全部待发送事件已收到回执")
        return p
    if case in ("lost", "late"):
        other = c.open()
        held = []

        def intercept(route):
            reply = route.fetch()
            assert reply.status == 200
            held.append((route, reply))
            if case == "lost":
                route.abort("failed")

        p.route(EVENTS, intercept, times=1)
        c.config(p)
        with p.expect_request(EVENTS):
            p.locator("#sync").click()
        if case == "lost":
            expect(p.locator("#failures")).to_contain_text("写入结果未知")
            expect(p.locator("#sessionDelivery")).to_contain_text("等待电脑回执")
            connection(p, False)
            snap(c, p, "lost")
            reload(p)
        else:
            other.locator("#takeover").click()
            expect(p.locator("#gateText")).to_contain_text("待本页操作结束")
            assert not active(p) and not active(other)
            snap(c, p, "late")
        first = c.results["partial_db"] = observed(c)
        assert first["sets"][0]["reps"] == 8 and not first["session"]["ended_at"]
        if case == "lost":
            take(other)
            c.sync(other)
            assert c.results["sent"][-3] == c.results["sent"][-2]
        else:
            route, reply = held[0]
            route.fulfill(response=reply)
            expect(other.locator("#start")).to_be_enabled(timeout=7000)
            assert not active(p)
        return other
    c.sync(p)
    return p


def legacy(c, src):
    # Real 4.25 export, including drafts that shadowed an already ended row.
    p = c.open()
    source = json.loads(src.read_text())
    assert not source["token"]
    connection(p)
    p.locator("#import").set_input_files(src)
    expect(p.locator("#notice")).to_contain_text("已恢复本机记录")
    connection(p, False)
    reload(p)
    expect(p.locator("#sessionDelivery")).to_contain_text("尚未核实")
    expect(p.locator("#active")).to_contain_text("历史逐组更正")
    assert view(p) == [dict(reps=str(v), disabled=True, stop="unknown", rir="2") for v in (11, 7)]
    p.locator("#sessionDelivery").scroll_into_view_if_needed()
    snap(c, p, "legacy")
    for i in range(2):
        p.locator("details.draft-note summary").nth(i).click()
    expect(p.locator("details.draft-note").first).to_contain_text("本机改为 疼痛")
    closeup(c, p, "legacy-detail")
    snap(c, p, "legacy-expanded")
    with p.expect_download() as d:
        button(p, "导出含草稿的备份").click()
    again = json.loads(d.value.path().read_text())
    c.results["backup"] = reduced(again)
    assert not again["token"] and reduced(again) == reduced(source)
    assert not again["outbox"] and not c.results["sent"] and observed(c) is None


def check_final(c, p, case):
    db = c.results["db"] = observed(c)
    assert not db["conflicts"]
    expect(p.locator("#sessionDelivery")).to_contain_text("本场已同步到电脑")
    c.results["synced"] = view(p)
    saved = backup(p)
    connection(p, False)
    file = c.results["backup"] = reduced(saved)
    assert not file["pending"] and not file["feedback_draft"]
    assert file["uuid"] == db["session"]["session_uuid"]
    assert (
        file["revision"]
        == file["received_revision"]
        == db["session"]["revision"]
        == (3 if case == "feedback" else 2)
    )
    assert file["status"] == db["session"]["session_status"] == "completed"
    assert file["session_rpe"] == db["session"]["session_rpe"] == 5
    assert file["duration_seconds"] == db["session"]["duration_seconds"] == 2220
    note = "合成复核" if case != "feedback" else "补记无时间改动"
    assert file["feedback"] == db["session"]["feedback"]["notes"] == note
    assert field(p, NOTE).input_value() == note
    assert field(p, RPE).input_value() == "5" and field(p, MINUTES).input_value() == "37"
    assert datetime.fromisoformat(file["ended_at"]) == datetime.fromisoformat(
        c.results["ended"]["ended_at"]
    )
    assert file["ended_at"] == db["session"]["ended_at"]
    assert len(file["sets"]) == len(db["sets"]) == 2
    screen = c.results["synced"]
    for i, (row, r) in enumerate(zip(db["sets"], file["sets"], strict=True)):
        assert r["uuid"] == row["set_uuid"] and r["revision"] == row["revision"]
        assert r["actual"]["ended_at"] == row["ended_at"]
        assert not r.get("local_draft")
        for k in ("reps", "rir", "stop_reason", "quality_status", "completion_state"):
            assert r["actual"].get(k) == row[k]
        if c.results["before"]:
            original = c.results["before"]["sets"][i]
            assert row["planned"] == original["planned"]
            if original["ended_at"]:
                assert row["ended_at"] == original["ended_at"]
        if case == "draft" and i == 1:
            assert len(screen) == 1 and row["completion_state"] == "draft"
            continue
        assert row["completion_state"] == "completed"
        assert int(screen[i]["reps"]) == row["reps"] and screen[i]["disabled"]
        assert screen[i]["stop"] == (row["stop_reason"] or "unknown")
        assert (float(screen[i]["rir"]) if screen[i]["rir"] else None) == row["rir"]
    assert db["sets"][0]["revision"] == c.results["ended"]["sets"][0]["revision"]
    ids = [ev[0] for ev in db["events"]]
    assert len(ids) == len(set(ids))
    for e in c.results["ended"]["pending"]:
        if case != "conflict" or e["operation"] == "end_session":
            assert ids.count(e["event_id"]) == 1
    reload(p)
    assert view(p) == screen
    reconnect(c, p)
    assert view(p) == screen and file == reduced(local(p)) and db == observed(c)
    p.locator("#sessionDelivery").scroll_into_view_if_needed()
    snap(c, p, "reconnect")
    closeup(c, p, "readonly")


def run(c, case):
    p = c.open()
    width, height, dark, zoom = {
        "desktop": (1440, 900, False, 100),
        "narrow": (320, 844, False, 150),
        "dark": (320, 844, True, 150),
        "pain": (390, 844, True, 100),
        "mixed": (1440, 900, True, 150),
    }.get(case, (390, 844, False, 100))
    p.set_viewport_size({"width": width, "height": height})
    p.emulate_media(color_scheme="dark" if dark else "light")
    p.add_init_script(
        f"document.addEventListener('DOMContentLoaded',()=>document.documentElement.style.fontSize='{zoom}%')"
    )
    p.evaluate("v=>document.documentElement.style.fontSize=v", str(zoom) + "%")
    start(p)
    c.ctx.set_offline(True)
    enter(p, 0, 11)
    if case != "new":
        enter(p, 1, 7, submit=case != "draft")
    if case == "draft":
        button(p, "保存草稿").nth(1).click()
    offline = case in ("offline", "discard_offline", "pain_offline")
    if not offline:
        c.sync(p)
    c.results["before"] = observed(c)
    original = local(p)
    seen = original["sessions"][0]
    move = seen["exercises"][0]
    if offline:
        predecessors = original["outbox"]
        def after(operation, key, value):
            return {"after": next(e["event_id"] for e in predecessors
                                  if e["operation"] == operation and e["arguments"][key] == value)}

        basis = {"record": after("edit_set", "set_id", move["sets"][0]["uuid"]),
                 "exercise": after("add_exercise", "session_exercise_id", move["id"]),
                 "origin": after("start_session", "session_id", seen["uuid"])}
    else:
        basis = {"record": move["sets"][0]["offline_basis"], "exercise": move["offline_basis"],
                 "origin": seen["offline_origin"]}
    assert offline == (c.results["before"] is None)
    c.ctx.set_offline(True)
    if case == "new":
        enter(p, 1, 7, submit=False)
    field(p, NOTE).fill("合成复核")
    field(p, RPE).fill("5")
    field(p, MINUTES).fill("37")
    changed = {}
    if case in ("pain", "pain_offline", "discard_pain", "multi", "mixed"):
        field(p, STOP).first.select_option("pain")
        changed["stop_reason"] = "pain"
    if case in ("multi", "mixed"):
        field(p, RIR).nth(1).fill("0")
    if case == "cleared":
        field(p, RIR).first.fill("")
        changed["rir"] = None
    if case == "equivalent":
        field(p, REPS).first.fill("11.0")
        field(p, RIR).nth(1).fill("2.00")
        field(p, "重量 / 刻度").nth(1).fill("45.0")
    elif case not in ("clean", "pain", "pain_offline", "discard_pain", "cleared", "new", "draft"):
        field(p, REPS).first.fill("0" if case == "invalid" else "8")
        changed["reps"] = 8
    if case == "transfer":
        other = c.open()
        take(other)
        assert not active(p)
        p = other
        reload(p)
        assert field(p, REPS).first.input_value() == "8"
    if case == "control":
        button(p, "确认完成").first.click()
    if case == "partial":
        field(p, RIR).first.fill("")
        field(p, RIR).first.press("-")
        button(p, END).click()
        expect(field(p, RIR).first).to_be_focused()
        assert not reduced(local(p))["ended_at"]
        field(p, RIR).first.fill("2")
    initial = c.results["draft"] = reduced(local(p))
    closeup(c, p, "draft")
    button(p, END).click()
    review = p.locator("#endReview")
    if case not in ("clean", "control", "equivalent", "draft"):
        expect(review).to_be_focused()
        expect(review).to_contain_text("第 2 组" if case == "new" else "第 1 组")
        assert initial == reduced(local(p))
        if case in ("multi", "mixed"):
            expect(review).to_contain_text("已确认 2，本机改为 0")
        if "stop_reason" in changed:
            expect(review).to_contain_text("本机改为 疼痛")
        if "reps" in changed and case != "invalid":
            expect(review).to_contain_text("已确认 11 次，本机改为 8 次")
        snap(c, p, "review")
        if case in ("invalid", "return"):
            if case == "invalid":
                button(p, YES).click()
                expect(review).to_contain_text("正数完成量")
                assert initial == reduced(local(p))
                snap(c, p, "rejected")
            button(p, "返回检查").click()
            expect(field(p, REPS).first).to_be_focused()
            snap(c, p, "back")
            assert initial == reduced(local(p))
            changed["reps"] = 9
            field(p, REPS).first.fill("9")
            button(p, END).click()
        if case == "quota":
            quota(c, p, YES)
            button(p, END).click()
        if case.startswith("discard"):
            changed = {}
        decision = NO if not changed else YES
        if case == "new":
            decision = "确认本组完成"
        p.keyboard.press("Tab")
        expect(button(p, YES if case != "new" else decision).first).to_be_focused()
        if decision == NO:
            p.keyboard.press("Tab")
        step = snap(c, p, "focus")
        assert step["focus"]["text"] == decision and step["focus"]["rect"][3] >= 44
        assert step["focus"]["outline"] != "none"
        p.keyboard.press("Enter")
        if case in ("multi", "mixed"):
            expect(review).to_contain_text("还有 1 组")
            button(p, YES if case == "multi" else NO).click()
        expect(button(p, END)).to_be_focused()
        assert not reduced(local(p))["ended_at"]
        if case == "quota_end":
            quota(c, p, END)
        button(p, END).click()
    expect(p.locator("#sessionDelivery")).to_contain_text("待同步")
    expect(p.locator("#sessionDelivery")).to_be_focused()
    snap(c, p, "pending")
    result = c.results["ended"] = reduced(local(p))
    events = result["pending"][7 if offline else 0 :]
    edits = [e["arguments"] for e in events[:-1]]
    assert all(e["operation"] == "edit_set" for e in events[:-1])
    assert events[-1]["operation"] == "end_session"
    assert len(edits) == int(bool(changed)) + int(case in ("multi", "new"))
    if changed:
        assert edits[0] == dict(changes=changed, base_revision=2, set_id=result["sets"][0]["uuid"],
                                expected_basis=basis)
    if case == "multi":
        assert edits[1]["changes"] == {"rir": 0}
    if case == "new":
        assert edits[0]["changes"]["completion_state"] == "completed"
    assert result["sets"][0]["revision"] == 2 + bool(changed)
    assert result["sets"][1]["revision"] == 2 + (case == "multi")
    assert result["sets"][0]["actual"]["reps"] == changed.get("reps", 11)
    assert result["sets"][0]["actual"].get("stop_reason") == changed.get("stop_reason")
    assert observed(c) == c.results["before"]
    assert reduced(backup(p)) == result
    connection(p, False)
    p = transport(c, p, case)
    if case == "feedback":
        field(p, NOTE).fill("补记无时间改动")
        button(p, "保存补记反馈").click()
        changes = reduced(local(p))["pending"][0]["arguments"]["changes"]
        assert changes == {"feedback": {"notes": "补记无时间改动"}}
        c.sync(p)
    check_final(c, p, case)
    if case == "conflict":
        assert c.results["db"]["sets"][0]["reps"] == 13


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--legacy", type=Path)
    parser.add_argument("cases", nargs="*")
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    summary = {}
    cases = args.cases or list(CASES) + (["legacy"] if args.legacy else [])
    source = Path("src/healthzip/ui/offline_recorder.html")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROME"), args=["--disable-gpu"])
        for name in cases:
            assert name in CASES or (name == "legacy" and args.legacy)
            with tempfile.TemporaryDirectory() as folder:
                c = Case(browser, Path(folder), args.output, name)
                try:
                    if name == "legacy":
                        legacy(c, args.legacy)
                    else:
                        run(c, name)
                    assert not c.results["errors"]
                    summary[name] = True
                except Exception:
                    summary[name] = False
                    traceback.print_exc()
                finally:
                    c.close()
                    c.results["passed"] = summary[name]
                    c.results["source_hash"] = hashlib.sha256(source.read_bytes()).hexdigest()
                    assert c.token not in str(c.results)
                    dump(c.out / "receipt.json", c.results)
                    dump(args.output / "summary.json", summary)
                    print(name, summary[name], flush=True)
        browser.close()
    assert all(summary.values()), summary


if __name__ == "__main__":
    main()
