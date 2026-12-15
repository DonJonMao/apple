"""Real BackForwardCache with a full Chromium build. Uses only the loopback receiver."""

import os
import sys
import tempfile
from datetime import datetime
from hashlib import sha256
from pathlib import Path

from offline_integrity_browser_check import (
    NOTE,
    Case,
    active,
    dump,
    enter,
    field,
    local,
    reps,
    start,
    take,
)
from playwright.sync_api import expect, sync_playwright

out = Path(sys.argv[1]).resolve()
out.mkdir(parents=True, exist_ok=True)
assert not (out / "bfcache").exists()
with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
    browser = pw.chromium.launch(
        executable_path=os.environ["FULL_CHROME"],
        ignore_default_args=["--disable-back-forward-cache"],
        args=["--enable-features=BackForwardCache"],
    )
    c = Case(browser, Path(folder), out, "bfcache")
    try:
        a = c.ctx.new_page()
        b = c.ctx.new_page()
        for page in (a, b):
            page.clock.set_fixed_time(datetime.fromisoformat("2026-11-22T16:05:00+08:00"))
            page.on(
                "pageerror",
                lambda e: (print("error", str(e)[:230]), c.results["errors"].append(e.name)),
            )
        base = f"http://127.0.0.1:{c.port}/training/offline"
        a.add_init_script("""if(location.pathname==="/training/offline")for(const name of ['pageshow','pagehide']){
         addEventListener(name,event=>{
          const history=JSON.parse(sessionStorage.getItem('history-check')||'[]');
          history.push([name,event.persisted]);
          sessionStorage.setItem('history-check',JSON.stringify(history));
         },true);
        }""")
        cdp = c.ctx.new_cdp_session(a)
        cdp.send("Page.enable")
        cdp.on(
            "Page.backForwardCacheNotUsed",
            lambda e: print(
                "not used", [r.get("reason") for r in e.get("notRestoredExplanations", [])]
            ),
        )
        a.goto(base)
        expect(a.locator("#start")).to_be_enabled()
        a.goto(f"http://127.0.0.1:{c.port}/health")
        a.go_back()
        expect(a.locator("#start")).to_be_enabled()
        start(a)
        b.goto(base)
        expect(b.locator("#takeover")).to_be_visible()
        enter(a)
        c.shot(a, "01-first")
        c.results["preflight"] = a.evaluate("JSON.parse(sessionStorage.getItem('history-check'))")
        a.evaluate("sessionStorage.setItem('history-check','[]')")
        a.goto("about:blank")
        take(b)
        enter(b, 1, 7)
        field(b, NOTE).fill("在另一个页面补写")
        saved = c.shot(b, "02-second")["saved"]
        a.go_back()
        expect(a.locator("#takeover")).to_be_visible()
        marks = c.results["history_events"] = a.evaluate(
            "JSON.parse(sessionStorage.getItem('history-check'))"
        )
        print(marks)
        assert ["pagehide", True] in marks and ["pageshow", True] in marks
        assert not active(a) and saved == local(b)
        c.shot(a, "03-back")
        take(a)
        assert not active(b) and field(a, NOTE).input_value() == "在另一个页面补写"
        assert saved == c.shot(a, "04-owner")["saved"]
        c.sync(a)
        db = c.results["readback"] = c.verify_db()
        assert reps(db) == [11, 7] and not db["conflicts"]
        assert [row["id"] for row in db["rows"]] == [r["id"] for r in saved["rows"]]
        c.shot(a, "05-finished")
        c.results["source_hash"] = sha256(
            Path("src/healthzip/ui/offline_recorder.html").read_bytes()
        ).hexdigest()
        assert not c.results["errors"]
        c.results["passed"] = True
        print("real persisted page lifecycle and takeover passed")
    finally:
        c.close()
        browser.close()
        assert c.token not in str(c.results)
        dump(c.out / "receipt.json", c.results)
