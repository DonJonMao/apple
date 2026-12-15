"""Synthetic-only QA, pass CHROME env, PYTHONPATH points to checkout src. No external connections."""

import json
import os
import sys
import tempfile
import threading
from contextlib import redirect_stdout
from pathlib import Path

from healthzip.db.repository import Repository
from healthzip.sync_server import HealthZipHTTPServer
from healthzip.training import TrainingService
from healthzip.training.offline import recorder_html
from playwright.sync_api import sync_playwright

out = Path(__file__).resolve().parent


def test(folder, branch):
    out = Path(__file__).resolve().parent / branch
    out.mkdir(exist_ok=True)
    db = folder / "test.sqlite3"
    repo = Repository(db)
    svc = TrainingService(repo)
    template = svc.create_template(
        "卧推记录",
        [
            {
                "exercise_id": "psa.ex.smith_incline_press",
                "condition": {
                    "load_basis": "plates_per_side_kg",
                    "load_basis_confirmed": True,
                },
                "targets": {
                    "sets": [{"set_type": "work", "reps_min": 8, "reps_max": 10}]
                },
            }
        ],
    )
    html = folder / "offline.html"
    html.write_bytes(recorder_html(repo))
    repo.close()
    token = "test-only-qa423"
    http = HealthZipHTTPServer(("127.0.0.1", 0), db, token, 1024 * 1024)
    t = threading.Thread(target=http.serve_forever, daemon=True)
    t.start()
    result = {
        "source": "candidate; driver adapted from the 4.23 reviewer",
        "synthetic": True,
        "viewport": "1440x900",
        "errors": [],
    }
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                executable_path=os.environ["CHROME"],
                headless=True,
                args=["--no-sandbox", "--disable-background-networking"],
            )
            result["browser"] = browser.version

            wire=[]
            def record(route):
                reply = route.fetch()
                wire.append({"request":route.request.post_data_json,"status":reply.status,"response":reply.json()})
                (out / "http.json").write_text(json.dumps(wire,ensure_ascii=False,indent=2))
                route.fulfill(response=reply)

            def newpage():
                ctx = browser.new_context(
                    viewport={"width": 1440, "height": 900},
                    timezone_id="Asia/Shanghai",
                    locale="zh-CN",
                )
                ctx.route("**/v1/training/events", record)
                p = ctx.new_page()
                p.on("pageerror", lambda e: result["errors"].append(str(e)))
                p.on("dialog", lambda d: d.accept())
                p.set_default_timeout(5500)
                p.goto(html.as_uri())
                p.locator("#connection summary").click()
                return p

            p = newpage()

            def buttons(name):
                return p.get_by_role("button", name=name, exact=True)

            def labels(name):
                return p.get_by_label(name, exact=True)

            def connect():
                p.locator("#connect").click()
                p.wait_for_function(
                    "document.querySelector('#notice').textContent.includes('已缓存在这台设备')"
                )

            def sync():
                p.locator("#sync").click()
                p.wait_for_function("!syncing")

            def snap(name):
                p.screenshot(path=out / (name + ".png"), full_page=True,mask=[p.locator("#token")])
                p.screenshot(path=out / (name + "-viewport.png"),mask=[p.locator("#token")])

            def server():
                r = Repository(db)
                try:
                    svc = TrainingService(r)
                    ss = svc.list_sessions()
                    if not ss:
                        return {}
                    sess = svc.get_session(ss[0]["id"])
                    return {
                        **{
                            k: sess.get(k)
                            for k in (
                                "revision",
                                "session_status",
                                "session_rpe",
                                "duration_seconds",
                                "ended_at",
                                "feedback",
                                "completed_sets",
                            )
                        },
                        "sets": [
                            {
                                k: row[k]
                                for k in ("revision", "reps", "rir", "completion_state")
                            }
                            for row in sess["sets"]
                        ],
                        "unresolved": len(svc.list_conflicts()),
                        "session_count": len(ss),
                    }
                finally:
                    r.close()

            def capture(name):
                result[name] = {
                    "server": server(),
                    "http_through": len(wire),
                    "ui": {
                        "notice": p.locator("#notice").inner_text(),
                        "queue": p.locator("#queueCount").inner_text(),
                        "conflicts": p.locator("#conflicts").inner_text(),
                        "reps": p.get_by_label("实际次数", exact=True).evaluate_all(
                            "ls=>ls.map(e=>e.value)"
                        ),
                        "local_session_count": p.evaluate("state.sessions.length"),
                        "current_set_revision": p.evaluate(
                            "current()?.exercises?.[0]?.sets?.[0]?.revision"
                        ),
                        "pending": p.evaluate("state.outbox.map(x=>x.operation)"),
                        "local_status": p.evaluate("current()?.status"),
                    },
                }
                snap(name)
                print(name, result[name], file=sys.stderr, flush=True)

            p.locator("#base").fill("http://127.0.0.1:" + str(http.server_address[1]))
            p.locator("#token").fill(token)
            connect()
            p.context.set_offline(True)
            p.locator("#template").select_option(template["id"])
            p.locator("#start").click()
            labels("重量 / 刻度").fill("30")
            labels("实际次数").fill("10")
            labels("实际 RIR（未知留空）").fill("2")
            buttons("确认完成").click()
            capture("01_offline")
            if branch == "conflict":
                with p.expect_download() as d:
                    p.locator("#export").click()
                backup = folder / "backup.json"
                d.value.save_as(backup)
                result["backup_token_blank"] = (
                    json.loads(backup.read_text())["token"] == ""
                )
                p.context.close()
                p = newpage()
                p.locator("#import").set_input_files(backup)
                labels("实际次数").wait_for()
                capture("02_restored")
                p.locator("#token").fill(token)
            else:
                p.context.set_offline(False)
            sync()
            capture("03_synced")
            if branch == "conflict":
                uid = p.evaluate("current().exercises[0].sets[0].uuid")
                p.context.set_offline(True)
                labels("实际次数").fill("8")
                buttons("确认完成").click()
                r = Repository(db)
                ts = TrainingService(r)
                ts.edit_set(uid, {"reps": 9}, base_revision=ts.get_set(uid)["revision"])
                r.close()
                p.context.set_offline(False)
                sync()
                capture("04_conflict")
                p.get_by_role("button", name="保留电脑端 9 次").click()
                p.wait_for_function("!syncing")
                capture("05_keep_current")
                p.reload()
                if not p.locator("#connect").is_visible():
                    p.locator("#connection summary").click()
                connect()
                capture("06_reconnect")
                labels("实际 RIR（未知留空）").fill("1")
                buttons("确认完成").click()
                sync()
                capture("07_after_edit_only_rir")
            else:
                labels("整次训练 RPE 0–10（可留空）").fill("7")
                labels("整次训练时长分钟（可留空）").fill("45")
                labels("结束反馈 / 未完成原因").fill("按计划完成")
                buttons("结束并保存反馈").click()
                sync()
                capture("08_end")
            if branch == "notes":
                labels("结束反馈 / 未完成原因").fill("按计划完成，备注已更新")
                buttons("保存补记反馈").click()
                sync()
                capture("09_note_only")
            if branch in ("copy", "normal"):
                if branch == "copy":
                    assert not buttons("复制为新组草稿").count()
                    assert buttons("复制到新训练").is_visible()
                    # Only remap the instance ID of the real 4.23 residual queue.
                    legacy = json.loads((out.parent / "legacy.json").read_text())
                    p.evaluate("""old=>{
                     const key='healthzip.training.offline.v1.3',s=JSON.parse(localStorage.getItem(key));
                     const instance=s.sessions.find(x=>x.uuid===s.active).exercises[0];
                     old.event.arguments.session_exercise_id=instance.id;
                     s.outbox.push(old.event);instance.sets.push(old.row);
                     localStorage.setItem(key,JSON.stringify(s));
                    }""", legacy)
                    p.reload()
                    if not p.locator("#sync").is_visible():
                        p.locator("#connection summary").click()
                    sync()
                    capture("10_copy_after_end")
                p.locator("#sessionName").fill("第二场")
                p.locator("#template").select_option(template["id"])
                p.locator("#start").click()
                labels("重量 / 刻度").fill("30")
                labels("实际次数").fill("12")
                labels("实际 RIR（未知留空）").fill("1")
                buttons("确认完成").click()
                buttons("结束并保存反馈").click()
                sync()
                capture("11_next_session")
                if branch == "copy":
                    assert result["11_next_session"]["ui"]["pending"] == ["add_set"]
                    assert result["11_next_session"]["server"]["session_count"] == 2
                    buttons("撤销被拒绝的添加组").click()
                    capture("11b_cancel_rejected")
                p.reload()
                if not p.locator("#sync").is_visible():
                    p.locator("#connection summary").click()
                sync()
                capture("12_retry")
            browser.close()
    finally:
        (out / "results.json").write_text(
            json.dumps(result, indent=2, ensure_ascii=False)
        )
        http.shutdown()
        http.server_close()
        t.join()


if __name__ == "__main__":
    for branch in ("copy", "normal", "notes", "conflict"):
        with tempfile.TemporaryDirectory(dir=out) as d, redirect_stdout(sys.stderr):
            test(Path(d), branch)
