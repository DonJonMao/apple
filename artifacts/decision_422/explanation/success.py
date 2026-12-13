"""V09. Drive the actual calendar task with an in-memory response at its transport boundary."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import sys
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import monthly_report_v3_browser as web
from monthly_reader_browser import check_chart
from playwright.sync_api import expect, sync_playwright
from pytest import MonkeyPatch

from healthzip.db.repository import Repository
from healthzip.knowledge import KnowledgeWorkbench
from healthzip.knowledge.revisions import knowledge_authority_clock, prepare_retrieval_revisions
from healthzip.workflows.report_objects import read_muscle_judgment
from tests.integration.test_muscle_judgment_issuance import seeded
from tests.muscle_judgment_fixture import CHEST, MONTH_CUTOFF, WEEK_CUTOFF

ROOT = web.ROOT
DEST = Path(__file__).resolve().parent


def wrapper(folder, cutoff, period):
    # The standard wrapper still denies all real model requests.
    script = web.wrapper(folder, cutoff=cutoff, period=period)
    fixture = f"""
import time,sys,json
from pathlib import Path
sys.path.insert(0,{str(ROOT)!r})
import healthzip.knowledge as knowledge
from healthzip.ui import health_explanation
from tests.integration.test_muscle_judgment_issuance import _runtime,_checked
if not hasattr(knowledge,"_original_reader"):
    knowledge._original_reader=knowledge.KnowledgeWorkbench
knowledge.KnowledgeWorkbench=lambda root,**kw: knowledge._original_reader(root,environment_kind="synthetic_test",**kw)
def controlled(_endpoint,_config,body,timeout):
    with Path("attempts.txt").open("a") as f: print("in-memory",file=f)
    start=time.monotonic()
    while not Path("release").exists():
        if time.monotonic()-start>timeout: raise TimeoutError("test response not released")
        time.sleep(.02)
    reply=_checked(body)
    Path("reply.json").write_text(json.dumps(reply,ensure_ascii=False,indent=2))
    return reply
if not hasattr(health_explanation,"_fixture_runtime"):
    health_explanation._fixture_runtime=_runtime(controlled)
health_explanation.muscle_judgment_request=lambda:health_explanation._fixture_runtime
"""
    script.write_text(script.read_text().replace("runpy.run_path(", fixture + "\nrunpy.run_path("))
    return script


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def calls(folder):
    p = folder / "attempts.txt"
    return len(p.read_text().splitlines()) if p.exists() else 0


def capture(page, out, stage, db, period):
    selector = ".hz-week-row" if period == "week" else ".hz-track"
    key = "data-hz-fact-preview" if stage == "pending" else "data-hz-report-id"
    article = page.locator(f"article.hz-decisions[{key}]")
    article.wait_for(timeout=18000)
    article.locator(selector).first.wait_for()
    identity = article.get_attribute(key)
    report, summary, actuals = web.saved_summary(db, identity)
    graph = json.loads(article.get_attribute("data-hz-view"))
    dump(out / (stage + ".json"), graph)
    check_chart(page, summary, report["markdown"])
    article.evaluate("e=>document.querySelector('[data-testid=stMain]').scrollTop=0")
    page.wait_for_timeout(80)
    title = article.locator("h2").inner_text()
    head = page.get_by_test_id("stMain").inner_text()
    (out / (stage + ".txt")).write_text(head)
    page.screenshot(path=out / (stage + ".png"))
    if stage == "pending":
        bounds = article.evaluate("""el=>{
          const header=el.querySelector('.hz-kicker').getBoundingClientRect()
          const status=[...document.querySelectorAll('[role="status"],[data-testid="stAlert"]')]
            .filter(e=>e.textContent.includes('事实版已保存'))
            .map(e=>({bottom:e.getBoundingClientRect().bottom,top:e.getBoundingClientRect().top,text:e.innerText}))
          return {top:header.top,heading:el.querySelector('h2').innerText,status,gap:header.top-Math.max(...status.map(e=>e.bottom))}
        }""")
        dump(out / "geometry.json", bounds)
        assert bounds["status"] and bounds["gap"] >= 0, bounds
    trigger = article.locator(selector).first
    trigger.click()
    dialog = article.locator("dialog[open]")
    dialog.wait_for(timeout=3000)
    refs = dialog.locator("[data-ref]").evaluate_all(
        "rows=>rows.map(e=>({id:e.dataset.ref,revision:Number(e.dataset.revision),text:e.innerText}))"
    )
    scope = graph["scopes"][0]
    want = (
        scope["rows"][0]["last"]["refs"]
        if period == "week"
        else list(dict.fromkeys(r for j in scope["tracks"][0] for r in scope["rows"][j]["refs"]))
    )
    assert len(refs) >= 2 and [v["id"] for v in refs] == want, (refs, want)
    records = {r["set_uuid"]: r for r in actuals}
    for v in refs:
        p = graph["marks"][v["id"]]
        record = records[v["id"]]
        assert v["revision"] == p["revision"] == record["revision"]
        assert p["value"] == record["reps"] and p["date"] in v["text"]
    dialog.locator("summary").first.click()
    assert refs[0]["id"] in dialog.inner_text()
    page.screenshot(path=out / (stage + "-proof.png"))
    page.keyboard.press("Escape")
    expect(trigger).to_be_focused(timeout=1800)
    path = out / (stage + ".md")
    if stage == "pending":
        with page.expect_download(timeout=5000) as event:
            page.get_by_role("button", name="下载已保存的事实版", exact=True).click()
        event.value.save_as(path)
        assert path.read_bytes() == report["markdown"].encode()
    else:
        web.download_report(page, report["markdown"], path)
    return dict(
        id=identity,
        title=title,
        refs=refs,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        snapshot=report["input_snapshot"],
        preceding=report.get("preceding_fact_report_id"),
        version=summary["version"],
        keyboard_return=True,
    ), graph


def test_period(browser, period, width, out):
    out.mkdir(exist_ok=False, parents=True)
    cutoff = WEEK_CUTOFF if period == "week" else MONTH_CUTOFF
    result = dict(
        period=period,
        cutoff=cutoff,
        synthetic=True,
        chromium=browser.version,
        width=width,
        height=844 if width == 390 else 900,
    )
    with TemporaryDirectory() as temp, chdir(temp):
        folder = Path(temp)
        private = folder / ".local"
        private.mkdir()
        with MonkeyPatch.context() as patch:
            database, _, _ = seeded.__wrapped__(private, patch)
        db = private / "healthzip.sqlite3"
        database.rename(db)
        if os.environ.get("READY") == "1":
            with closing(
                KnowledgeWorkbench(private / "knowledge", environment_kind="synthetic_test")
            ) as kb:
                prepare_retrieval_revisions(kb)
            result["prepared_knowledge"] = True
            before_clock = knowledge_authority_clock(private / "knowledge")
        with web.isolated_app(ROOT, folder, script=wrapper(folder, cutoff, period)) as base:
            ctx, page, errors = web.connect_page(browser, base, width=width)
            page.set_viewport_size({"width": width, "height": result["height"]})
            result["errors"] = errors
            try:
                url = (
                    base
                    + "/?workspace=review&report_mode="
                    + period
                    + ("&report_month=2026-11" if period == "month" else "")
                )
                page.goto(url)
                gen = page.get_by_role(
                    "button",
                    name="生成当前周期复盘" if period == "week" else "生成 2026-11 月报",
                    exact=True,
                )
                gen.wait_for(timeout=20000)
                web.settled(page)
                before = web.ledger(db)
                started = perf_counter()
                gen.click()
                page.get_by_text("事实版已保存，正在生成综合解释。", exact=True).wait_for(
                    timeout=15000
                )
                result["button_to_preview_s"] = perf_counter() - started
                result["pending"], local = capture(page, out, "pending", db, period)
                assert (
                    calls(folder) == 1
                    and web.ledger(db)["joint_period_report"] == before["joint_period_report"] + 1
                )
                (folder / "release").touch()
                page.locator("article.hz-decisions[data-hz-report-id]").wait_for(timeout=18000)
                web.settled(page)
                result["button_to_explanation_s"] = perf_counter() - started
                result["completed"], explained = capture(page, out, "completed", db, period)
                fact = result["pending"]["id"]
                final = result["completed"]["id"]
                assert fact != final and result["completed"]["preceding"] == fact
                assert (
                    local == explained
                    and result["completed"]["snapshot"] == result["pending"]["snapshot"]
                )
                assert result["pending"]["refs"] == result["completed"]["refs"]
                with closing(Repository(db)) as repo:
                    for key, rid in [("facts", fact), ("explanation", final)]:
                        report = web.load_report(repo, rid)
                        (out / (key + ".json.gz")).write_bytes(
                            gzip.compress(json.dumps(report, ensure_ascii=False).encode())
                        )
                        if key == "explanation":
                            entry = read_muscle_judgment(repo, report, CHEST)
                            dump(out / "judgment.json", entry)
                            assert entry["status"] == "completed", entry.get("reason_code")
                            result["judgment"] = entry["status"]
                if result.get("prepared_knowledge"):
                    result["unchanged_authority"] = before_clock == knowledge_authority_clock(
                        private / "knowledge"
                    )
                    result["displayed_authority_warning"] = (
                        "资料或用途审核已有更新" in (out / "completed.txt").read_text()
                    )
                    toggle = page.get_by_text("综合解释与依据", exact=True).first
                    toggle.click(timeout=4000)
                    toggle.evaluate("e=>e.scrollIntoView({block:'start'})")
                    page.wait_for_timeout(180)
                    (out / "expanded.txt").write_text(page.get_by_test_id("stMain").inner_text())
                    page.screenshot(path=out / "expanded.png")
                    if period == "week":
                        chart = page.locator("article.hz-decisions")
                        chart.get_by_text("比上周同期", exact=True).click(timeout=3000)
                        assert (
                            chart.locator("h2").inner_text()
                            == local["scopes"][0]["titles"]["aligned"]
                        )
                        page.screenshot(path=out / "aligned.png")
                        chart.get_by_text("比上次", exact=True).click(timeout=3000)
                        assert chart.locator("h2").inner_text() == result["completed"]["title"]
                frozen = web.ledger(db)
                assert frozen["joint_period_report"] == before["joint_period_report"] + 2
                for stage, rid, original in [
                    ("history", final, "completed"),
                    ("facts-again", fact, "pending"),
                ]:
                    page.goto(base + "/?workspace=review&report=" + rid)
                    page.locator(f'article.hz-decisions[data-hz-report-id="{rid}"]').wait_for(
                        timeout=15000
                    )
                    web.settled(page)
                    result[stage], reopened = capture(page, out, stage, db, period)
                    assert reopened == local and result[stage] == result[original]
                assert calls(folder) == 1 and web.ledger(db) == frozen and not errors
                result["read_ledger"] = frozen
                result["controlled_calls"] = calls(folder)
                result["real_transport_attempts"] = int(
                    page.locator("[data-hz-review-model-calls]").get_attribute(
                        "data-hz-review-model-calls"
                    )
                )
                assert result["real_transport_attempts"] == 0
                result["passed"] = True
            except Exception:
                page.screenshot(path=out / "failure.png")
                (out / "failure.txt").write_text(
                    page.get_by_test_id("stMain").inner_text()
                    + "\n"
                    + (folder / "synthetic-streamlit.log").read_text()
                )
                raise
            finally:
                (folder / "release").touch()
                result["controlled_calls"] = calls(folder)
                dump(out / "receipt.json", result)
                if (folder / "reply.json").exists():
                    (out / "reply.json").write_bytes((folder / "reply.json").read_bytes())
                ctx.close()
    print(period, width, "PASS", result["controlled_calls"], flush=True)


if __name__ == "__main__":
    for name in list(os.environ):
        if name.startswith("HEALTHZIP_"):
            del os.environ[name]
    with sync_playwright() as api:
        br = api.chromium.launch(
            executable_path=os.environ["CHROME"], headless=True, args=["--no-sandbox"]
        )
        for arg in sys.argv[1:] or ["week-390", "month-390", "week-1440", "month-1440"]:
            mode, w = arg.split("-")
            test_period(br, mode, int(w), Path(os.environ.get("OUT", DEST)) / arg)
        br.close()
