"""Supplementary R02 fault tests and a live 4.25 local storage upgrade."""

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.training.offline_finish_browser_check import (
    END,
    EVENTS,
    KEY,
    MINUTES,
    NO,
    NOTE,
    REPS,
    RPE,
    STOP,
    YES,
    Case,
    backup,
    button,
    check_final,
    closeup,
    connection,
    dump,
    enter,
    field,
    local,
    observed,
    quota,
    reconnect,
    reduced,
    reload,
    snap,
    start,
    view,
)


def history(c):
    from streamlit.testing.v1 import AppTest

    row = c.results["archived"]["sets"][0]
    key = "history_" + row["uuid"]
    app = AppTest.from_string(
        f"""
from contextlib import closing
from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.ui.training_page import _history
with closing(Repository({str(c.db)!r})) as repo:
    _history(TrainingService(repo))
""",
        default_timeout=20,
    ).run()
    assert not app.exception
    assert app.text_input(key=key + "_reps").value == "11"
    app.text_input(key=key + "_reps").set_value("8").run()
    partial = c.results["first_correction"] = observed(c)
    assert partial["sets"][0]["revision"] == 3 and partial["sets"][0]["stop_reason"] is None
    assert partial["sets"][0]["reps"] == 8
    app.selectbox(key=key + "_stop").select("pain").run()
    final = observed(c)
    assert final["sets"][0]["revision"] == 4 and final["sets"][0]["stop_reason"] == "pain"
    app.button(key=key + "_save_fields").click().run()
    assert not app.exception and app.text_input(key=key + "_reps").value == "8"
    assert final == observed(c)
    c.results["history"] = {
        "session": app.selectbox(key="training_history_session").label,
        "control": app.button(key=key + "_save_fields").label,
        "identity": row["uuid"],
        "stop": app.selectbox(key=key + "_stop").value,
        "reps": app.text_input(key=key + "_reps").value,
    }


def old_input(c, p):
    prior = reduced(local(p))
    p.evaluate(
        """k=>{
      const save=Storage.prototype.setItem;
      Storage.prototype.setItem=function(key,v){
        if (key===k)throw new DOMException('Synthetic','QuotaExceededError');
        return save.call(this,key,v);
      }
    }""",
        KEY,
    )
    field(p, REPS).first.fill("8")
    expect(p.locator("#rescue")).to_be_visible()
    assert prior == reduced(local(p))
    with p.expect_download() as d:
        p.locator("#rescue").click()
    file = d.value.path().read_bytes()
    copy = json.loads(file)
    assert not copy["token"]
    revived = c.results["rescue"] = reduced(copy)
    assert revived["sets"][0]["actual"]["reps"] == 11
    assert revived["sets"][0]["local_draft"] == {"reps": "8"}
    reload(p)
    assert prior == reduced(local(p))
    connection(p)
    p.locator("#import").set_input_files(
        {"name": "synthetic.json", "mimeType": "application/json", "buffer": file}
    )
    expect(p.locator("#notice")).to_contain_text("已恢复本机记录")
    connection(p, False)
    assert reduced(local(p)) == revived


def run(c, case, old):
    upgrading = case == "upgrade"
    current = c.file.read_bytes()
    if upgrading:
        c.file.write_bytes(old)
    p = c.open()
    start(p)
    c.ctx.set_offline(True)
    enter(p, 0, 11)
    enter(p, 1, 7)
    c.sync(p)
    c.results["before"] = observed(c)
    held = []
    if case == "bootstrap":

        def hold(route):
            held.append((route, route.fetch()))

        p.route("**/v1/training/bootstrap", hold, times=1)
        connection(p)
        with p.expect_request("**/v1/training/bootstrap"):
            p.locator("#connect").click()
        connection(p, False)
        assert held and held[0][1].status == 200
    c.ctx.set_offline(True)
    field(p, NOTE).fill("合成复核")
    field(p, MINUTES).fill("37")
    field(p, RPE).fill("5")
    if case == "quota_input":
        old_input(c, p)
    elif case == "control_pain":
        field(p, STOP).first.select_option("pain")
        button(p, "确认完成").first.click()
    else:
        field(p, REPS).first.fill("8")
    if upgrading:
        field(p, STOP).first.select_option("pain")
    button(p, END).click()
    if upgrading:
        assert view(p)[0]["reps"] == "8" and view(p)[0]["disabled"]
        closeup(c, p, "old")
        c.file.write_bytes(current)
        reload(p)
        assert view(p)[0]["reps"] == "11" and view(p)[0]["stop"] == "unknown"
        p.locator("#active").evaluate("e=>e.scrollIntoView()")
        snap(c, p, "upgraded")
    elif case != "control_pain":
        if case == "quota_discard":
            quota(c, p, NO)
            button(p, END).click()
        button(p, NO if case == "quota_discard" else YES).click()
        button(p, END).click()
    ended = c.results["ended"] = reduced(local(p))
    expected = (
        ["end_session"] if case in ("upgrade", "quota_discard") else ["edit_set", "end_session"]
    )
    assert [e["operation"] for e in ended["pending"]] == expected
    assert not observed(c)["session"]["ended_at"]
    receipts = c.results["http"] = []

    def forward(route):
        reply = route.fetch()
        assert reply.status == 200
        event = route.request.post_data_json["events"][0]
        result = reply.json()["results"][0]
        assert result["event_id"] == event["event_id"]
        assert result["status"] == "applied"
        values = result["result"]
        receipts.append(
            {
                "id": result["event_id"],
                "operation": event["operation"],
                "status": result["status"],
                "row": {
                    k: values.get(k)
                    for k in (
                        "set_uuid",
                        "session_uuid",
                        "revision",
                        "ended_at",
                        "reps",
                        "stop_reason",
                        "replayed",
                    )
                },
            }
        )
        if case == "lost_end" and len(receipts) == 2:
            route.abort("failed")
        else:
            route.fulfill(response=reply)

    p.route(EVENTS, forward)
    if case == "lost_end":
        c.config(p)
        p.locator("#sync").click()
        expect(p.locator("#sessionDelivery")).to_contain_text("等待电脑回执")
        connection(p, False)
        lost = c.results["unacknowledged"] = observed(c)
        assert lost["session"]["ended_at"] and len(local(p)["outbox"]) == 1
        p.locator("#active").evaluate("e=>e.scrollIntoView()")
        snap(c, p, "unknown")
        reload(p)
    c.sync(p)
    if case == "lost_end":
        assert receipts[-2]["id"] == receipts[-1]["id"] and receipts[-1]["row"]["replayed"]
        assert observed(c) == lost
    if case == "bootstrap":
        route, reply = held[0]
        route.fulfill(response=reply)
        expect(p.locator("#notice")).to_contain_text("保留最新记录")
        snap(c, p, "delayed")
    if upgrading:
        db = c.results["before_correction"] = observed(c)
        assert db["sets"] == c.results["before"]["sets"]
        reconnect(c, p)
        archived = c.results["archived"] = reduced(backup(p))
        connection(p, False)
        assert archived["sets"][0]["local_draft"] == {"reps": "8", "stop_reason": "pain"}
        assert not archived["pending"]
        p.locator("details.draft-note summary").first.click()
        closeup(c, p, "legacy-detail")
        assert view(p)[0]["reps"] == "11" and view(p)[0]["stop"] == "unknown"
        history(c)
        reconnect(c, p)
        fresh = c.results["db"] = observed(c)
        assert fresh["session"] == db["session"] and fresh["sets"][1] == db["sets"][1]
        row = fresh["sets"][0]
        assert row["reps"] == 8 and row["stop_reason"] == "pain"
        assert row["set_uuid"] == db["sets"][0]["set_uuid"] and row["revision"] == 4
        assert view(p)[0] == dict(reps="8", disabled=True, stop="pain", rir="2")
        assert not p.locator("details.draft-note").count()
        closeup(c, p, "corrected")
        reload(p)
        c.results["backup"] = reduced(backup(p))
        assert not c.results["backup"]["sets"][0].get("local_draft")
    else:
        check_final(c, p, case)
        assert observed(c)["sets"][0]["reps"] == (
            11 if case in ("control_pain", "quota_discard") else 8
        )


if __name__ == "__main__":
    old = Path(sys.argv[1]).read_bytes()
    out = Path(sys.argv[2])
    out.mkdir(parents=True)
    summary = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["CHROME"])
        for name in (
            "upgrade",
            "lost_end",
            "quota_input",
            "quota_discard",
            "control_pain",
            "bootstrap",
        ):
            with tempfile.TemporaryDirectory() as folder:
                c = Case(browser, Path(folder), out, name)
                try:
                    run(c, name, old)
                    assert not c.results["errors"]
                    summary[name] = True
                    print(name, flush=True)
                finally:
                    c.close()
                    c.results["passed"] = summary.get(name, False)
                    c.results["source_hash"] = hashlib.sha256(
                        Path("src/healthzip/ui/offline_recorder.html").read_bytes()
                    ).hexdigest()
                    assert c.token not in str(c.results)
                    dump(c.out / "receipt.json", c.results)
                    dump(out / "summary.json", summary)
        browser.close()
