"""Independent offline editor regression. Real file/HTTP entry points, synthetic data only.

PYTHONPATH=src:. python tests/training/offline_integrity_browser_check.py --output /new/path
"""

import argparse
import hashlib
import http.client
import json
import os
import secrets
import tempfile
import threading
from contextlib import closing
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from healthzip.db.repository import Repository
from healthzip.sync_server import HealthZipHTTPServer
from healthzip.training import TrainingService
from healthzip.training.offline import recorder_html

KEY = "healthzip.training.offline.v1.3"
NOTE = "结束反馈 / 未完成原因"
LAN = "hz425-lan.test"
NO_LOCK = "Object.defineProperty(navigator,'locks',{value:undefined})"


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2))


def project(s):
    if not s:
        return {}
    return {
        "device": s.get("device_id"),
        "active": s.get("active"),
        "queue": [
            dict(
                id=e.get("event_id"),
                operation=e.get("operation"),
                delivery=e.get("delivery"),
                change=e.get("arguments", {}).get("changes"),
            )
            for e in s.get("outbox", [])
        ],
        "conflicts": [c.get("conflict_id") for c in s.get("conflicts", [])],
        "feedback": [t.get("feedback_draft") for t in s.get("sessions", [])],
        "rows": [
            dict(
                id=r["uuid"],
                revision=r["revision"],
                draft=r.get("local_draft"),
                status=r["actual"]["completion_state"],
                kg=r["actual"].get("load_value"),
                reps=r["actual"].get("reps"),
                rir=r["actual"].get("rir"),
            )
            for t in s.get("sessions", [])
            for x in t["exercises"]
            for r in x["sets"]
        ],
    }


def local(page):
    return project(json.loads(page.evaluate("k=>localStorage.getItem(k)", KEY) or "null"))


def field(page, label):
    return page.get_by_label(label, exact=True)


def button(page, label):
    return page.get_by_role("button", name=label, exact=True)


def connection(page, show=True):
    if page.locator("#sync").is_visible() != show:
        page.locator("#connection summary").click()


def start(page):
    page.locator("#sessionName").fill("离线训练 · 独立样本")
    page.locator("#start").click()
    page.get_by_text("添加动作或自定义动作", exact=True).click()
    field(page, "搜索动作 / 别名").fill("hz-local-p425")
    field(page, "自定义动作名称（选自定义时填写）").fill("高位下拉 · 合成器械")
    button(page, "加入本次训练").click()
    button(page, "新增一组草稿").click()


def enter(page, index=0, reps=11, submit=True):
    page.bring_to_front()
    for key, value in [("重量 / 刻度", 45), ("实际次数", reps), ("实际 RIR（未知留空）", 2)]:
        field(page, key).nth(index).fill(str(value))
    if submit:
        button(page, "确认完成").nth(index).click()


def active(page):
    return page.locator("#start").is_enabled()


def take(page):
    page.bring_to_front()
    page.locator("#takeover").click()
    expect(page.locator("#start")).to_be_enabled(timeout=5500)


def backup(page):
    connection(page)
    with page.expect_download() as file:
        page.locator("#export").click()
    data = json.loads(file.value.path().read_text())
    assert not data.get("token")
    return data


def reps(data):
    return [r["reps"] for r in data["rows"]]


class Case:
    def __init__(self, browser, folder, out, name):
        self.out = out / name
        self.out.mkdir()
        self.folder = folder
        self.file = folder / "recorder.html"
        self.file.write_bytes(recorder_html())
        self.db = folder / "local.sqlite3"
        with closing(Repository(self.db)):
            pass
        self.token = secrets.token_urlsafe(24)
        self.server = HealthZipHTTPServer(("127.0.0.1", 0), self.db, self.token, 1024 * 1024)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]
        self.ctx = browser.new_context(
            viewport={"width": 390, "height": 844},
            locale="zh-CN",
            timezone_id="Asia/Shanghai",
            accept_downloads=True,
        )
        self.results = {"browser": browser.version, "steps": [], "errors": [], "sent": []}
        self.ctx.on("request", self.requests)

    def bridge(self, route):
        # Keep an insecure origin without making a LAN/DNS request. Send actual
        # bytes, Host and Origin only to the ephemeral loopback receiver.
        req = route.request
        url = urlsplit(req.url)
        assert url.hostname == LAN and url.port == self.port
        with closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)) as client:
            headers = {k: v for k, v in req.headers.items() if k not in ("host", "connection")}
            headers["Host"] = url.netloc
            client.request(req.method, url.path, req.post_data_buffer, headers)
            resp = client.getresponse()
            route.fulfill(status=resp.status, headers=dict(resp.getheaders()), body=resp.read())

    def requests(self, r):
        if r.url.endswith("/v1/training/events") and r.method == "POST":
            data = r.post_data_json
            self.results["sent"].append(
                [data["device_id"], data["events"][0]["event_id"], data["events"][0]["operation"]]
            )

    def open(self, init="", lan=False):
        page = self.ctx.new_page()
        page.set_default_timeout(5000)
        page.on("dialog", lambda d: d.accept())
        page.on("pageerror", lambda e: self.results["errors"].append(e.name))
        page.clock.set_fixed_time(datetime.fromisoformat("2026-11-22T16:05:00+08:00"))
        if init:
            page.add_init_script(init)
        if lan:
            page.route(f"http://{LAN}:{self.port}/**", self.bridge)
            page.goto(f"http://{LAN}:{self.port}/training/offline")
        else:
            page.goto(self.file.as_uri())
        page.wait_for_timeout(220)
        if page.locator("#gate").count():
            expect(page.locator("#gate:visible, #start:enabled").first).to_be_visible()
        return page

    def close(self):
        self.ctx.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=4)

    def shot(self, page, tag):
        page.wait_for_timeout(130)
        text = page.locator("body").inner_text()
        assert self.token not in text
        step = dict(
            tag=tag,
            editing=active(page),
            secure=page.evaluate("isSecureContext"),
            locks=page.evaluate("!!navigator.locks?.request"),
            db=page.evaluate("!!window.indexedDB"),
            status=page.locator("#notice").inner_text(),
            width=page.evaluate("[innerWidth,document.documentElement.scrollWidth]"),
        )
        if page.locator("#gateText").count():
            step["gate"] = page.locator("#gateText").inner_text()
        try:
            step["saved"] = local(page)
        except (ValueError, TypeError, KeyError):
            step["saved"] = "invalid"
        step["inputs"] = field(page, "实际次数").evaluate_all("xs=>xs.map(e=>e.value)")
        self.results["steps"].append(step)
        (self.out / (tag + ".txt")).write_text(text)
        page.screenshot(path=self.out / (tag + ".png"))
        return step

    def verify_db(self):
        with closing(Repository(self.db)) as db:
            svc = TrainingService(db)
            rows = []
            for summary in svc.list_sessions():
                s = svc.get_session(summary["id"])
                rows.extend(
                    dict(
                        id=r["set_uuid"],
                        revision=r["revision"],
                        status=r["completion_state"],
                        kg=r.get("load_value"),
                        reps=r["reps"],
                        rir=r["rir"],
                    )
                    for r in s["sets"]
                )
            return dict(
                rows=rows,
                conflicts=len(svc.list_conflicts()),
                events=[[e["event_id"], e["action"]] for e in svc.audit_events()],
            )

    def config(self, p):
        self.ctx.set_offline(False)
        connection(p)
        if not p.url.startswith("http"):
            p.locator("#base").fill(f"http://127.0.0.1:{self.port}")
        p.locator("#token").fill(self.token)

    def sync(self, p):
        self.config(p)
        p.locator("#sync").click()
        expect(p.locator("#notice")).to_contain_text("全部待发送事件已收到回执", timeout=15000)
        connection(p, False)


def journey(c, second=False, lan=False):
    c.ctx.set_offline(not lan)
    a = c.open(lan=lan)
    start(a)
    b = c.open(lan=lan)
    c.ctx.set_offline(True)
    standby = c.shot(b, "01-other")
    enter(a)
    saved = c.shot(a, "02-confirmed")["saved"]
    assert reps(saved) == [11, None]
    if not active(b):
        take(b)
    c.shot(b, "03-transfer")
    if second:
        enter(b, 1, 7)
    else:
        field(b, NOTE).fill("仅补一条未提交备注")
    origin = project(backup(b))
    c.results["backup"] = origin
    c.shot(b, "04-note-or-second")
    c.sync(b)
    c.shot(b, "05-received")
    db = c.results["readback"] = c.verify_db()
    expected = [11, 7 if second else None]
    assert reps(origin) == reps(db) == expected, "confirmed result lost"
    assert len(c.results["sent"]) == len(origin["queue"]) == len({x[1] for x in c.results["sent"]})
    assert origin["device"] == saved["device"]
    assert all(packet[0] == saved["device"] for packet in c.results["sent"])
    assert [item["id"] for item in origin["queue"]] == [packet[1] for packet in c.results["sent"]]
    assert [r["id"] for r in saved["rows"]] == [r["id"] for r in db["rows"]]
    assert float(db["rows"][0]["kg"]) == 45 and db["rows"][0]["rir"] == 2 and not db["conflicts"]
    assert not active(a) and not standby["editing"]
    if lan:
        assert not standby["secure"] and not standby["locks"] and standby["db"]
    if not second:
        assert field(b, NOTE).input_value() == "仅补一条未提交备注"


def quota(c, after=1):
    p = c.open()
    start(p)
    enter(p, submit=False)
    before = c.shot(p, "01-draft")["saved"]
    p.evaluate(
        """([k,n])=>{
      const put=Storage.prototype.setItem;window.savedWrites=0;
      Storage.prototype.setItem=function(key,value){
        if(key===k && ++window.savedWrites>n)throw new DOMException('Synthetic storage limit','QuotaExceededError');
        return put.call(this,key,value)
      }
    }""",
        [KEY, after],
    )
    button(p, "确认完成").first.click()
    state = c.shot(p, "02-limit")["saved"]
    c.results["attempts"] = p.evaluate("window.savedWrites")
    if after == 0 and p.locator("#rescue").is_visible():
        with p.expect_download() as d:
            p.locator("#rescue").click()
        copy = json.loads(d.value.path().read_text())
        assert not copy.get("token") and reps(project(copy)) == [11, None]
        c.results["rescue"] = project(copy)
    p.reload()
    p.wait_for_timeout(180)
    restored = c.shot(p, "03-reload")["saved"]
    if after:
        assert reps(restored) == [11, None] and restored["queue"][-1]["operation"] == "edit_set", (
            "event committed without matching actual"
        )
    else:
        assert restored == before == state
        assert not c.results["steps"][1]["editing"] and "保存" in c.results["steps"][1]["gate"], (
            "editing still allowed after failed commit"
        )
        assert "rescue" in c.results


def restore_invalid(c):
    p = c.open()
    start(p)
    enter(p)
    c.sync(p)
    before = c.shot(p, "01-confirmed")["saved"]
    connection(p)
    f = {
        "version": "1.3.0",
        "sessions": [],
        "outbox": [],
        "catalog": [],
        "templates": [],
        "conflicts": [],
        "base": "",
    }
    p.locator("#import").set_input_files(
        {
            "name": "incomplete.json",
            "mimeType": "application/json",
            "buffer": json.dumps(f).encode(),
        }
    )
    p.wait_for_timeout(180)
    connection(p, False)
    c.shot(p, "02-import")
    p.reload()
    p.wait_for_timeout(180)
    assert c.shot(p, "03-restored")["saved"] == before, "incomplete backup replaced local history"


def corrupt(c):
    p = c.open()
    start(p)
    enter(p)
    p.evaluate(
        """key=>{let s=JSON.parse(localStorage.getItem(key));delete s.device_id;localStorage.setItem(key,JSON.stringify(s))}""",
        KEY,
    )
    before = p.evaluate("k=>localStorage.getItem(k)", KEY)
    p.reload()
    p.wait_for_timeout(200)
    s = c.shot(p, "01-damaged")
    assert not s["editing"] and before == p.evaluate("k=>localStorage.getItem(k)", KEY), (
        "invalid device accepted or original changed"
    )


def mixed(c):
    a = c.open()
    start(a)
    b = c.open(NO_LOCK)
    c.shot(a, "01-first")
    c.shot(b, "02-second")
    assert not active(b) and active(a), "two writers with different local capability"
    enter(a)
    take(b)
    assert not active(a) and field(b, "实际次数").first.input_value() == "11"
    c.shot(b, "03-passed")


def three(c):
    a = c.open(lan=True)
    start(a)
    b = c.open(lan=True)
    d = c.open(lan=True)
    c.ctx.set_offline(True)
    enter(a)
    take(d)
    assert not active(a) and not active(b)
    field(d, NOTE).fill("第三页草稿")
    c.shot(d, "01-third")
    take(b)
    c.shot(b, "02-second")
    assert not active(a) and not active(d)
    assert field(b, NOTE).input_value() == "第三页草稿"
    enter(b, 1, 7)
    b.close()
    take(a)
    c.shot(a, "03-first")
    assert not active(d) and reps(local(a)) == [11, 7]


def held_response(page, pending):
    # The request event precedes the route's server round trip. Wait for
    # that response, keeping it withheld from the recorder throughout.
    for _ in range(200):
        if pending:
            return pending[0]
        page.wait_for_timeout(25)
    raise AssertionError("Synthetic receiver supplied no held response")


def inflight(c, closed=False):
    a = c.open()
    start(a)
    enter(a)
    enter(a, 1, 7)
    b = c.open()
    d = c.open() if not closed else None
    pending = []
    saved = local(a)
    c.config(a)

    def hold(route):
        pending.append((route, route.fetch()))

    a.route("**/v1/training/events", hold, times=1)
    with a.expect_request("**/v1/training/events"):
        a.locator("#sync").click()
    route, reply = held_response(a, pending)
    assert reply.status == 200
    c.results["applied_before_transfer"] = c.verify_db()
    if closed:
        a.close()
        take(b)
        s = c.shot(b, "01-unknown")["saved"]
        assert s["queue"][0]["delivery"] == "unknown"
        c.sync(b)
        dest = b
    else:
        b.locator("#takeover").click()
        expect(a.locator("#gateText")).to_contain_text("待本页操作结束")
        d.locator("#takeover").click()
        for p in [a, b, d]:
            assert not active(p)
        c.shot(a, "01-outstanding")
        c.shot(d, "02-await")
        route.fulfill(response=reply)
        expect(d.locator("#start")).to_be_enabled(timeout=6000)
        expect(b.locator("#takeover")).to_be_visible()
        assert not active(a) and not active(b)
        dest = d
    after = c.shot(dest, "03-completed")["saved"]
    db = c.results["readback"] = c.verify_db()
    assert reps(after) == reps(db) == [11, 7] and not after["queue"] and not db["conflicts"]
    expected = [q["id"] for q in saved["queue"]]
    seen = [row[1] for row in c.results["sent"]]
    assert seen == ([expected[0]] if closed else []) + expected
    assert after["device"] == saved["device"]
    assert len(set(row[0] for row in db["events"])) == len(db["events"])
    db_ids = [row[0] for row in db["events"]]
    assert all(db_ids.count(uid) == 1 for uid in expected)


def conflict(c):
    a = c.open()
    start(a)
    enter(a)
    c.sync(a)
    b = c.open()
    c.ctx.set_offline(True)
    enter(a, 0, 9)
    uid = local(a)["rows"][0]["id"]
    with closing(Repository(c.db)) as repo:
        svc = TrainingService(repo)
        svc.edit_set(uid, {"reps": 13}, base_revision=svc.get_set(uid)["revision"])
    c.ctx.set_offline(False)
    connection(a)
    a.locator("#sync").click()
    expect(a.locator("#conflicts")).to_contain_text("保留电脑端 13 次")
    connection(a, False)
    initial = c.shot(a, "01-choice")["saved"]
    assert len(initial["conflicts"]) == 1
    take(b)
    s = c.shot(b, "02-shared")["saved"]
    assert s == initial and c.verify_db()["conflicts"] == 1

    def lose(route):
        reply = route.fetch()
        assert reply.status == 200
        c.results["decision_before_loss"] = reply.json()["results"][0]["status"]
        route.abort("failed")

    b.route("**/v1/training/events", lose, times=1)
    b.get_by_role("button", name="保留电脑端 13 次").click()
    expect(b.locator("#failures")).to_contain_text("写入结果未知")
    c.shot(b, "03-lost")
    db = c.results["after_loss"] = c.verify_db()
    assert not db["conflicts"]
    b.reload()
    expect(b.locator("#start")).to_be_enabled()
    take(a)
    c.sync(a)
    final = c.shot(a, "04-replayed")["saved"]
    assert reps(final) == [13, None] and not final["conflicts"] and not final["queue"]
    assert c.results["sent"][-1] == c.results["sent"][-2]
    assert c.verify_db() == db
    field(a, "实际 RIR（未知留空）").first.fill("0")
    button(a, "确认完成").first.click()
    change = local(a)["queue"][0]["change"]
    assert change == {"rir": 0}
    c.sync(a)
    db = c.results["readback"] = c.verify_db()
    assert db["rows"][0]["reps"] == 13 and db["rows"][0]["rir"] == 0
    c.shot(a, "05-rir")


def damaged_text(c):
    p = c.open()
    p.evaluate("key=>localStorage.setItem(key,'{broken')", KEY)
    p.reload()
    expect(p.locator("#start")).to_be_disabled()
    c.shot(p, "01-gated")
    assert p.evaluate("key=>localStorage.getItem(key)", KEY) == "{broken"
    assert p.locator("#takeover").is_hidden()


def unavailable(c, mode):
    init = {
        "both": NO_LOCK + ";Object.defineProperty(window,'indexedDB',{value:null})",
        "failure": NO_LOCK + ";indexedDB.open=()=>{throw Error('unavailable')}",
        "read": "Storage.prototype.getItem=function(){throw new DOMException('Synthetic','SecurityError')}",
        "web": "Object.defineProperty(window,'indexedDB',{value:null})",
        "sync_denial": "Object.defineProperty(navigator,'locks',{value:{request(){throw Error('unavailable')}}})",
        "web_without_db": "indexedDB.open=()=>{throw Error('unavailable')}",
        "denied": "Object.defineProperty(navigator,'locks',{value:{request(){return Promise.reject(Error('unavailable'))}}})",
    }[mode]
    a = c.open(init)
    if mode in {"web", "denied", "sync_denial", "web_without_db"}:
        expect(a.locator("#start")).to_be_enabled()
        start(a)
        b = c.open(init)
        expect(b.locator("#takeover")).to_be_visible()
        enter(a)
        take(b)
        assert reps(c.shot(b, "01-alternative")["saved"]) == [11, None]
        assert not active(a)
        return
    assert not active(a) and a.evaluate("localStorage.length") == 0
    expect(a.locator("#takeover")).to_be_hidden()
    if mode == "read":
        a.screenshot(path=c.out / "01-gated.png")
        c.results["gate"] = a.locator("#gateText").inner_text()
    else:
        c.shot(a, "01-gated")


def restore(c, interleaved=False):
    # File reading is controllably delayed, but actual JSON is from the export button.
    init = """const read=File.prototype.text;
    File.prototype.text=async function(){
        const text=await read.call(this);
        await new Promise(r=>window.releaseImport=r);return text
    }"""
    a = c.open(init)
    start(a)
    enter(a)
    c.sync(a)
    file = backup(a)
    b = c.open()
    a.locator("#import").set_input_files(
        {
            "name": "synthetic.json",
            "mimeType": "application/json",
            "buffer": json.dumps(file).encode(),
        }
    )
    a.wait_for_function("!!window.releaseImport")
    if interleaved:
        field(a, NOTE).fill("读取文件后新写的备注")
    b.locator("#takeover").click()
    expect(a.locator("#gateText")).to_contain_text("待本页操作结束")
    c.shot(a, "01-reading")
    assert not active(b)
    a.evaluate("releaseImport()")
    expect(b.locator("#start")).to_be_enabled()
    after = c.shot(b, "02-owner")["saved"]
    assert reps(after) == [11, None] and not active(a)
    if interleaved:
        assert field(b, NOTE).input_value() == "读取文件后新写的备注", (
            "a delayed import discarded a newer draft"
        )
    else:
        assert not b.locator("#token").input_value()
        assert after == project(file)


def legacy(c):
    # Open an actual 4.24 file in the same Chromium file storage scope.
    path = Path(os.environ["HZ_OLD_FILE"])
    assert path.is_file()
    a = c.open()
    start(a)
    enter(a)
    old = c.ctx.new_page()
    old.goto(path.resolve().as_uri())
    expect(field(old, "实际次数").first).to_have_value("11")
    field(old, NOTE).fill("旧文件的未同步备注")
    expect(a.locator("#start")).to_be_disabled()
    saved = c.shot(a, "01-outside")["saved"]
    old.close()
    take(a)
    restored = c.shot(a, "02-reacquired")["saved"]
    assert field(a, NOTE).input_value() == "旧文件的未同步备注" and restored == saved
    enter(a, 1, 7)
    c.sync(a)
    assert reps(c.verify_db()) == [11, 7]
    c.results["readback"] = c.verify_db()
    c.results["legacy_html_sha"] = hashlib.sha256(path.read_bytes()).hexdigest()


def navigation(c):
    a = c.open()
    start(a)
    enter(a)
    b = c.open()
    a.evaluate("""()=>{
       sessionStorage.setItem('history-check','[]');
       for (const name of ['pagehide','pageshow']) addEventListener(name,e=>{
         const list=JSON.parse(sessionStorage.getItem('history-check'));
         list.push([name,e.persisted]);sessionStorage.setItem('history-check',JSON.stringify(list))
       },true);
    }""")
    a.goto("about:blank")
    take(b)
    enter(b, 1, 7)
    field(b, NOTE).fill("返回前未提交的备注")
    old = local(b)
    a.go_back()
    expect(a.locator("#takeover")).to_be_visible()
    c.shot(a, "01-back")
    assert not active(a) and local(b) == old
    b.reload()
    expect(b.locator("#start")).to_be_enabled()
    assert field(b, NOTE).input_value() == "返回前未提交的备注"
    c.shot(b, "02-reloaded")
    # Exercise the pageshow.persisted branch even where Chromium bypasses BFCache.
    b.evaluate("dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}))")
    take(a)
    field(a, NOTE).fill("缓存恢复时以这条为准")
    with b.expect_navigation():
        b.evaluate("dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))")
    expect(b.locator("#takeover")).to_be_visible()
    take(b)
    assert field(b, NOTE).input_value() == "缓存恢复时以这条为准"
    c.shot(b, "03-restored")
    c.results["actual_history_events"] = a.evaluate(
        "JSON.parse(sessionStorage.getItem('history-check'))"
    )
    c.results["explicit_persisted_event"] = True
    assert reps(local(b)) == [11, 7] and not active(a)


def bootstrap(c):
    # Deliver an older response after a new confirmed edit has been acknowledged.
    a = c.open()
    start(a)
    enter(a)
    c.sync(a)
    pending = []

    def hold(route):
        pending.append((route, route.fetch()))

    a.route("**/v1/training/bootstrap", hold, times=1)
    connection(a)
    with a.expect_request("**/v1/training/bootstrap"):
        a.locator("#connect").click()
    route, reply = held_response(a, pending)
    assert reply.status == 200
    enter(a, 0, 8)
    c.sync(a)
    before = c.shot(a, "01-just-confirmed")["saved"]
    assert reps(before) == [8, None] and not before["queue"]
    route.fulfill(response=reply)
    expect(a.locator("#notice")).to_contain_text("目录")
    after = c.shot(a, "02-delayed")["saved"]
    db = c.results["readback"] = c.verify_db()
    assert reps(after) == reps(db) == [8, None] and not after["queue"], (
        "delayed bootstrap replaced an acknowledged row"
    )


def fault_read(c):
    a = c.open()
    start(a)
    enter(a)
    before = c.shot(a, "01-initial")["saved"]
    a.evaluate("""() => {
      window.get=Storage.prototype.getItem;
      Storage.prototype.getItem=()=>{throw new DOMException('unavailable','SecurityError')};
    }""")
    field(a, NOTE).fill("本机存储读取失败")
    a.evaluate("()=>{Storage.prototype.getItem=window.get}")
    s = c.shot(a, "02-error")
    assert not s["editing"] and s["saved"] == before, "read failure did not disable editing"


def owner_reloaded(c):
    a = c.open()
    start(a)
    b = c.open()
    enter(a)
    a.reload()
    expect(a.locator("#start")).to_be_enabled()
    c.shot(a, "01-reloaded")
    assert not active(b)
    take(b)
    assert reps(c.shot(b, "02-owner")["saved"]) == [11, None]
    b.close()
    take(a)
    c.shot(a, "03-return")
    assert reps(local(a)) == [11, None]


CASES = {
    "note": journey,
    "second": lambda c: journey(c, True),
    "lan": lambda c: journey(c, True, True),
    "atomic": quota,
    "quota": lambda c: quota(c, 0),
    "restore_damage": restore_invalid,
    "storage_damage": corrupt,
    "mixed": mixed,
    "lan_three": three,
    "inflight": inflight,
    "interrupted": lambda c: inflight(c, True),
    "conflict": conflict,
    "malformed_json": damaged_text,
    "no_storage": lambda c: unavailable(c, "read"),
    "no_gates": lambda c: unavailable(c, "both"),
    "denied_lock": lambda c: unavailable(c, "denied"),
    "broken_idb": lambda c: unavailable(c, "failure"),
    "web_only": lambda c: unavailable(c, "web"),
    "restore": restore,
    "restore_race": lambda c: restore(c, True),
    "history": navigation,
    "bootstrap": bootstrap,
    "read_error": fault_read,
    "owner_reloaded": owner_reloaded,
    "sync_denial": lambda c: unavailable(c, "sync_denial"),
    "web_without_db": lambda c: unavailable(c, "web_without_db"),
}
if os.environ.get("HZ_OLD_FILE"):
    CASES["older_file"] = legacy


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("cases", nargs="*")
    args = p.parse_args()
    args.output.mkdir(parents=True)
    summary = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.environ.get("CHROME"),
            ignore_default_args=["--disable-back-forward-cache"],
        )
        for name in args.cases or CASES:
            with tempfile.TemporaryDirectory() as folder:
                c = Case(browser, Path(folder), args.output, name)
                try:
                    CASES[name](c)
                    assert not c.results["errors"], "page errors"
                    summary[name] = True
                except Exception as exc:
                    summary[name] = False
                    c.results["error"] = (
                        str(exc)
                        if isinstance(exc, AssertionError) and len(str(exc)) < 120
                        else type(exc).__name__
                    )
                    import traceback

                    traceback.print_exc()
                finally:
                    c.close()
                    c.results["passed"] = summary[name]
                    c.results["source_hash"] = hashlib.sha256(
                        (Path.cwd() / "src/healthzip/ui/offline_recorder.html").read_bytes()
                    ).hexdigest()
                    assert c.token not in str(c.results)
                    dump(c.out / "receipt.json", c.results)
                    dump(args.output / "summary.json", summary)
                    print(name, summary[name], flush=True)
        browser.close()
    assert all(summary.values()), summary


if __name__ == "__main__":
    main()
