"""4.25 only. Capture real stored values and mismatches, including a multi-field counterexample."""

import json
import os
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from tests.training.offline_integrity_browser_check import (
    KEY,
    NOTE,
    Case,
    backup,
    button,
    connection,
    dump,
    enter,
    field,
    start,
    take,
)

out, private = map(lambda p: Path(p).resolve(), sys.argv[1:3])
out.mkdir(parents=True)
private.mkdir(parents=True)


def view(p):
    return [
        dict(
            reps=field(p, "实际次数").nth(i).input_value(),
            disabled=field(p, "实际次数").nth(i).is_disabled(),
            stop=field(p, "停止原因").nth(i).input_value(),
            rir=field(p, "实际 RIR（未知留空）").nth(i).input_value(),
        )
        for i in range(2)
    ]


def observed(c):
    with closing(Repository(c.db)) as repo:
        service = TrainingService(repo)
        session = service.get_session(service.list_sessions()[0]["id"])
        return dict(
            sets=[
                {
                    key: row.get(key)
                    for key in (
                        "set_uuid",
                        "revision",
                        "reps",
                        "rir",
                        "stop_reason",
                        "completion_state",
                    )
                }
                for row in session["sets"]
            ],
            session={
                k: session[k]
                for k in (
                    "session_uuid",
                    "session_status",
                    "revision",
                    "ended_at",
                    "duration_seconds",
                    "session_rpe",
                    "feedback",
                )
            },
            events=[[r["event_id"], r["action"]] for r in service.audit_events()],
        )


def snap(p, c, name):
    fields = view(p)
    p.locator("section.set").first.scroll_into_view_if_needed()
    p.locator("section.set").first.screenshot(path=c.out / (name + ".png"))
    c.results[name] = fields


def run(c, case):
    p = c.open()
    start(p)
    c.ctx.set_offline(True)
    enter(p, 0, 11)
    enter(p, 1, 7)
    if case != "offline":
        c.sync(p)
        c.results["before"] = observed(c)
    c.ctx.set_offline(True)
    field(p, NOTE).fill("合成复核")
    field(p, "整次训练 RPE 0–10（可留空）").fill("5")
    field(p, "整次训练时长分钟（可留空）").fill("37")
    if case not in ("clean", "pain"):
        field(p, "实际次数").first.fill("11.0" if case == "equivalent" else "8")
    if case in ("multi", "pain"):
        field(p, "停止原因").first.select_option("pain")
    if case == "multi":
        field(p, "实际 RIR（未知留空）").nth(1).fill("0")
    if case == "control":
        button(p, "确认完成").first.click()
    if case == "transfer":
        q = c.open()
        take(q)
        p = q
    snap(p, c, "draft")
    button(p, "结束并保存反馈").click()
    snap(p, c, "ended")
    c.results["pending"] = json.loads(p.evaluate("k=>localStorage.getItem(k)", KEY))["outbox"]
    c.sync(p)
    snap(p, c, "synced")
    owner = observed(c)
    saved = backup(p)
    assert not saved["token"]
    if case == "multi":
        (private / "legacy.json").write_text(json.dumps(saved))
    sess = saved["sessions"][0]
    c.results["backup"] = dict(
        sets=sess["exercises"][0]["sets"], pending=len(saved["outbox"]), sid=sess["uuid"]
    )
    connection(p, False)
    p.reload()
    expect(p.locator("#start")).to_be_enabled()
    c.config(p)
    p.locator("#connect").click()
    expect(p.locator("#notice")).to_contain_text("已缓存", timeout=10000)
    connection(p, False)
    snap(p, c, "reconnect")
    c.results["db"] = owner
    assert owner == observed(c)
    assert not c.results["errors"]
    for row, r in zip(owner["sets"], c.results["backup"]["sets"], strict=True):
        assert r["uuid"] == row["set_uuid"] and r["revision"] == row["revision"]
        assert r["actual"]["reps"] == row["reps"]
    mismatch = any(
        float(screen["reps"]) != r["reps"]
        or screen["stop"] != (r["stop_reason"] or "unknown")
        or float(screen["rir"]) != r["rir"]
        for screen, r in zip(view(p), owner["sets"], strict=True)
    )
    assert mismatch == (case in ("synced", "offline", "pain", "multi", "transfer"))
    c.results["mismatch"] = mismatch
    print(case, mismatch, flush=True)


with sync_playwright() as pw:
    b = pw.chromium.launch(
        executable_path=os.environ["CHROME"], args=["--no-sandbox", "--disable-gpu"]
    )
    for case in (
        "synced",
        "offline",
        "pain",
        "multi",
        "transfer",
        "control",
        "clean",
        "equivalent",
    ):
        with TemporaryDirectory() as td:
            c = Case(b, Path(td), out, case)
            try:
                run(c, case)
            finally:
                dump(c.out / "receipt.json", c.results)
                c.close()
    b.close()
