"""Two tabs sharing an offline recorder. Requires Playwright, optional CHROME."""

import argparse
import json
import os
import secrets
import tempfile
import threading
from contextlib import closing
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from healthzip.db.repository import Repository
from healthzip.sync_server import HealthZipHTTPServer
from healthzip.training import TrainingService
from healthzip.training.offline import recorder_html

NOTE = "结束反馈 / 未完成原因"
REPS = "实际次数"


def standby(page):
    expect(page.locator("#takeover")).to_be_visible()
    for name in ("start", "sync", "import", "clear"):
        expect(page.locator("#" + name)).to_be_disabled()
    expect(page.locator("#recorder")).to_be_hidden()


def take(page):
    page.locator("#takeover").click()
    expect(page.locator("#start")).to_be_enabled()
    expect(page.get_by_label(REPS, exact=True).first).to_have_value("11")


def confirm(page, index, reps):
    page.bring_to_front()
    page.get_by_label("重量 / 刻度", exact=True).nth(index).fill("45")
    page.get_by_label(REPS, exact=True).nth(index).fill(str(reps))
    page.get_by_label("实际 RIR（未知留空）", exact=True).nth(index).fill("2")
    page.get_by_role("button", name="确认完成", exact=True).nth(index).click()


def run(context, path, output, case):
    errors = []
    context.set_offline(True)
    if case in {"indexed_db", "unavailable"}:
        context.add_init_script("Object.defineProperty(navigator,'locks',{value:null})")
    if case == "unavailable":
        context.add_init_script("Object.defineProperty(window,'indexedDB',{value:null})")

    def open_page():
        page = context.new_page()
        page.set_default_timeout(6500)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(path.as_uri())
        return page

    a = open_page()
    if case == "unavailable":
        expect(a.locator("#gateText")).to_contain_text("无法保护")
        expect(a.locator("#start")).to_be_disabled()
        assert a.evaluate("localStorage.length") == 0
        assert not errors, errors
        return {"editing": False}

    a.locator("#sessionName").fill("多页接续")
    a.locator("#start").click()
    a.get_by_text("添加动作或自定义动作", exact=True).click()
    a.get_by_label("搜索动作 / 别名", exact=True).fill("xx-local-synthetic")
    a.get_by_label("自定义动作名称（选自定义时填写）", exact=True).fill("双页自定义推举")
    a.get_by_role("button", name="加入本次训练", exact=True).click()
    a.get_by_role("button", name="新增一组草稿", exact=True).click()
    b = a if case == "single" else open_page()
    if b != a:
        standby(b)
    confirm(a, 0, 11)
    if case == "reload":
        b.reload()
        standby(b)
    if case == "second":
        b.screenshot(path=output / "standby.png")
    if b != a:
        take(b)
        standby(a)
    if case == "note":
        b.get_by_label(NOTE, exact=True).fill("仅补备注")
    else:
        confirm(b, 1, 7)
    if b != a:
        if case == "closed":
            b.close()
        take(a)
    if case == "legacy":
        # Another file written before the lock protocol updates localStorage.
        b.evaluate("""() => {
          const key = 'healthzip.training.offline.v1.3';
          const data = JSON.parse(localStorage.getItem(key));
          data.sessions[0].feedback_draft = {feedback:'旧页补记'};
          localStorage.setItem(key, JSON.stringify(data));
        }""")
        standby(a)
        expect(a.locator("#gateText")).to_contain_text("关闭旧版页面")
        b.close()
        take(a)
        expect(a.get_by_label(NOTE, exact=True)).to_have_value("旧页补记")
    if case == "indexed_db":
        b.close()
    if case == "second":
        a.screenshot(path=output / "transferred.png", full_page=True)
    a.reload()
    expect(a.locator("#start")).to_be_enabled()
    if case == "note":
        expect(a.get_by_label(NOTE, exact=True)).to_have_value("仅补备注")
    a.locator("#connection summary").click()
    with a.expect_download() as download:
        a.locator("#export").click()
    data = json.loads(download.value.path().read_text())
    rows = data["sessions"][0]["exercises"][0]["sets"]
    expected = [11, None if case == "note" else 7]
    assert [row["actual"].get("reps") for row in rows] == expected
    assert not data["token"]
    db = path.parent / (case + ".sqlite3")
    with closing(Repository(db)):
        pass
    token = secrets.token_urlsafe(24)
    server = HealthZipHTTPServer(("127.0.0.1", 0), db, token, 1024 * 1024)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        context.set_offline(False)
        a.locator("#base").fill(f"http://127.0.0.1:{server.server_address[1]}")
        a.locator("#token").fill(token)
        if case == "inflight":
            # Keep the first request in flight while asking to take over.
            pending = []
            a.route("**/v1/training/events", lambda route: pending.append(route), times=1)
            with a.expect_request("**/v1/training/events"):
                a.locator("#sync").click()
            b.locator("#takeover").click()
            expect(a.locator("#gateText")).to_contain_text("待本页操作结束")
            expect(b.locator("#start")).to_be_disabled()
            pending[0].continue_()
            standby(a)
            expect(b.locator("#start")).to_be_enabled()
            current = b
        else:
            a.locator("#sync").click()
            current = a
        expect(current.locator("#queueCount")).to_contain_text("0 个事件待同步", timeout=12000)
        with closing(Repository(db)) as repo:
            service = TrainingService(repo)
            (session,) = service.list_sessions()
            sets = service.get_session(session["id"])["sets"]
            assert [row["set_uuid"] for row in sets] == [row["uuid"] for row in rows]
            assert [row["reps"] for row in sets] == expected
            assert not service.list_conflicts()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    assert not errors, errors
    return {"backup_and_server_reps": expected, "conflicts": 0}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
        path = Path(folder) / "offline.html"
        path.write_bytes(recorder_html())
        browser = pw.chromium.launch(executable_path=os.environ.get("CHROME"))
        results = {}
        for case in (
            "single",
            "second",
            "note",
            "reload",
            "closed",
            "legacy",
            "indexed_db",
            "inflight",
            "unavailable",
        ):
            context = browser.new_context(viewport={"width": 390, "height": 844}, locale="zh-CN")
            try:
                results[case] = run(context, path, args.output, case)
                print(case, results[case], flush=True)
            finally:
                context.close()
        results["chromium"] = browser.version
        browser.close()
        (args.output / "handoff.json").write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
