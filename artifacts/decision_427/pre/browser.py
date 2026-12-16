"""Run from each isolated checkout. Use the supplied synthetic cases or the saved subset."""

import json
import os
import shutil
import sqlite3
import sys
from contextlib import closing
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from healthzip.db.repository import Repository
from healthzip.training import session_review
from tests import decision_fixture_421 as journey
from tests import pretraining_fixture_419 as pre

sys.path.insert(0, str(Path.cwd() / "artifacts/decision_424/train/scripts"))
from browser import app, read_issues  # noqa: E402
from next import CHECK, previous, resume  # noqa: E402
from record_navigation_browser import expected, landing, snapshot  # noqa: E402

HOME = Path(__file__).resolve().parent
SCENARIOS = json.loads((HOME / "samples.json").read_text())


def seed(svc, case):
    if case in ("eight", "five", "early"):
        file = Path(os.environ["SIGNED_B"]) / case / "week-390-menu/signed.sqlite3"
        with closing(sqlite3.connect(f"file:{file}?mode=ro", uri=True)) as source:
            source.backup(svc.repo.conn)
        return resume(svc)
    spec = deepcopy(SCENARIOS[case])
    if case == "baseline":
        with patch.object(journey, "inputs", return_value=spec):
            return journey.build(svc.repo, "A", issue=False)["session"]
    with patch.object(pre, "inputs", return_value=spec):
        return pre.scenario(svc.repo, case, issue=False)["session"]


def digest(data):
    return sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def boxes(c):
    card = c.testid("today-reading")
    result = {}
    for name, selector in {
        "headline": "h3",
        "pair": "[data-testid=review-pair]",
        "body": "[data-testid=review-body]",
        "state": "[data-testid=review-safety]",
        "later": "[data-testid=review-later]",
        "button": "[data-action=record-next]",
    }.items():
        area = card.locator(selector).first
        if area.count() and area.is_visible():
            rect = area.bounding_box()
            assert rect
            result[name] = {**rect, "bottom": rect["y"] + rect["height"], "text": area.inner_text()}
    return result


def check(browser, case, width, out, before):
    next_day = case in ("eight", "five", "early")
    at = CHECK if next_day else pre.CHECK
    with (
        TemporaryDirectory() as td,
        app(browser, Path(td) / "work", width, lambda s: seed(s, case), at) as c,
    ):
        p = c.page
        p.emulate_media(color_scheme="light" if width == 390 else "dark", reduced_motion="reduce")
        if width == 320:
            p.set_viewport_size({"width": 320, "height": 640})
            p.add_init_script("""document.addEventListener("DOMContentLoaded",()=>{
            document.documentElement.style.setProperty("font-size","150%","important")})""")
        session = json.loads((c.output / "seed.json").read_text())
        exp = expected(session, 1, 1)
        with closing(Repository(c.database)) as db:
            historical = previous(db)
        p.goto(c.base + "/?workspace=strength")
        c.wait(lambda: c.testid("continue-training").is_visible(), "continue", timeout=60000)
        c.click("open-session")
        c.status("ready")
        review = read_issues(c.database)[-1]
        initial = snapshot(c)
        if width == 320:
            c.frame.evaluate(
                "document.documentElement.style.setProperty('font-size','150%','important')"
            )
        c.top()
        c.mark("first")
        card = c.testid("today-reading")
        result = {
            "case": case,
            "before": before,
            "viewport": p.viewport_size,
            "browser": browser.version,
            "font": c.frame.evaluate("getComputedStyle(document.documentElement).fontSize"),
            "visible": card.inner_text(),
            "boxes": boxes(c),
            "version": review["schema_version"],
            "review_id": review["review_id"],
        }
        result["before_check"] = digest(initial)
        result["sources"] = review["body"]["review_baselines"]["main_sleep"]
        result["primary"] = card.locator('[data-action="record-next"]').first.get_attribute("class")
        result["route"] = card.locator('[data-action="record-next"]').first.get_attribute(
            "data-set-id"
        )
        result["accessible"] = (
            card.locator("[data-testid=review-pair]").first.get_attribute("aria-label")
            if card.locator("[data-testid=review-pair]").count()
            else None
        )
        result["theme"] = c.frame.evaluate("document.documentElement.dataset.theme")
        result["groups"] = [
            {
                k: r[k]
                for k in (
                    "set_uuid",
                    "revision",
                    "instance_id",
                    "set_position",
                    "plan",
                    "comparison",
                    "course",
                    "change",
                )
            }
            for r in review["today_reading"]["groups"]
        ]
        source = card.get_by_test_id("review-signed")
        source.locator("summary").click()
        result["original"] = source.inner_text()
        source.locator("summary").click()
        for tid in ["review-body", "review-later", "review-pair"]:
            area = card.get_by_test_id(tid).first
            if not area.count() or not area.is_visible():
                continue
            anchor = area.locator("summary").first if tid == "review-body" else area
            if not anchor.count():
                continue
            anchor.focus()
            anchor.press("Enter")
            article = anchor.locator("..")
            c.wait(lambda: article.evaluate("n=>n.open"))
            result[tid] = article.inner_text()
            result[tid + "-refs"] = article.locator("tr[data-source-id]").evaluate_all(
                "rows=>rows.map(r=>({...r.dataset,text:r.innerText}))"
            )
            article.evaluate("n=>n.scrollIntoView({block:'center'})")
            c.mark(tid)
            p.keyboard.press("Escape")
            result[tid + "-closed"] = anchor.evaluate(
                "n=>!n.parentElement.open&&document.activeElement===n"
            )
        summaries = []
        for disclosure in card.get_by_test_id("review-other").all():
            anchor = disclosure.locator(":scope>summary")
            assert not disclosure.evaluate("n=>n.open")
            anchor.focus()
            anchor.press("Enter")
            c.wait(lambda: disclosure.evaluate("n=>n.open"))
            p.wait_for_timeout(230)
            details = disclosure.inner_text()
            opened = []
            for g in disclosure.get_by_test_id("review-later").all():
                g.focus()
                g.press("Enter")
                p.wait_for_timeout(230)
                assert g.evaluate("n=>n.parentElement.open"), g.evaluate(
                    "n=>({active:document.activeElement.outerHTML.slice(0,240),node:n.outerHTML.slice(0,220),parent:n.parentElement.outerHTML.slice(0,100),visibility:getComputedStyle(n).display,open:n.closest('[data-testid=review-other]').open})"
                )
                refs = (
                    g.locator("..")
                    .locator("tr[data-source-id]")
                    .evaluate_all("rs=>rs.map(r=>({...r.dataset}))")
                )
                opened.append(
                    {"set": g.get_attribute("data-set-id"), "text": g.inner_text(), "refs": refs}
                )
                g.press("Escape")
                assert g.evaluate("n=>!n.parentElement.open&&document.activeElement===n")
            anchor.press("Escape")
            assert anchor.evaluate("n=>!n.parentElement.open&&document.activeElement===n")
            summaries.append({"details": details, "opened": opened})
        result["other"] = summaries
        assert (
            card.locator('[data-action="record-next"]').first.get_attribute("data-set-id")
            == result["route"]
        )
        c.top()
        clicks = {}
        result["landing"] = landing(c, "record-next", "land", exp, clicks)
        result["clicks"] = clicks
        result["after_check"] = digest(snapshot(c))
        assert result["before_check"] == result["after_check"]
        assert result["landing"]["set"] == exp["set"]
        with closing(Repository(c.database)) as reader:
            frozen = session_review.load_review(reader, session["id"], review["review_id"])
            assert frozen == review
            current = previous(reader)
            assert current[:-1] == historical
            for text in historical:
                old = json.loads(text)["review"]
                assert (
                    session_review.load_review(reader, old["session_id"], old["review_id"]) == old
                )
            result["historical_digest"] = [sha256(t.encode()).hexdigest() for t in historical]
            svc = pre.TrainingService(reader, initialize=False)
            verified = {}
            for row in review["today_reading"]["groups"]:
                for point in row["points"]:
                    raw = svc.get_set(point["id"])
                    assert (
                        int(raw["revision"]) == point["revision"] and raw["reps"] == point["value"]
                    )
                    verified[point["id"]] = [
                        point["revision"],
                        raw["reps"],
                        raw["session_exercise_id"],
                    ]
            result["verified"] = verified
        today = review["today_reading"]
        result["signed"] = {
            field: today.get(field)
            for field in (
                "version",
                "headline",
                "action",
                "reassess",
                "reason",
                "body",
                "state",
                "current_plan",
                "later_observation",
                "plan_check",
                "body_summary",
                "checks",
                "followup",
                "brief",
            )
        }
        result["steps"] = c.proof["steps"]
        result["console"] = c.proof["console"]
        result["errors"] = c.proof["errors"]
        result["remote"] = c.proof["remote"]
        dest = out / f"{case}-{width}"
        dest.mkdir(parents=True)
        for image in ["first", "land", "review-body", "review-later", "review-pair"]:
            if (c.output / f"{image}.png").is_file():
                shutil.copyfile(c.output / f"{image}.png", dest / f"{image}.png")
        (dest / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
        (dest / "signed.txt").write_text(result["original"] + "\n")
        print(case, width, clicks, flush=True)


if __name__ == "__main__":
    folder = Path(sys.argv[1]).resolve()
    with sync_playwright() as pw:
        br = pw.chromium.launch(executable_path=os.environ["CHROME"], args=["--disable-gpu"])
        for sample in sys.argv[3:]:
            case, width = sample.split(":")
            check(br, case, int(width), folder, sys.argv[2] == "before")
        br.close()
