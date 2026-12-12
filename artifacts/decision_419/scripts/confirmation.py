"""Real UI action on a private copy. Archive argument is decision_replay_419's synthetic-only output."""
import argparse
import os
import tempfile
from contextlib import chdir, closing
from datetime import datetime, timedelta
from pathlib import Path

import monthly_report_v3_browser as web
from decision_replay_419 import ROOT, open_summary, save_report, screen, write
from playwright.sync_api import sync_playwright

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from tests.muscle_judgment_fixture import CHEST
from tools.weekly_replay import issue


def main(folder, archive, out):
    db = folder / ".local/healthzip.sqlite3"
    web.copy_database(archive / "ordinary.db", db)
    out.mkdir(parents=True)
    script = web.wrapper(folder, cutoff="2026-12-12T19:00:00+08:00", period="week")
    before = web.ledger(db)
    with closing(Repository(db)) as repo:
        uid, = [r[0] for r in repo.rows("SELECT report_id FROM joint_period_report")]
        original = load_report(repo, uid)
        assert not original.get("muscle_judgments")
        sid, = [r[0] for r in repo.rows("SELECT set_uuid FROM strength_set WHERE ended_at LIKE '2026-11-25%'")]
        row = TrainingService(repo).get_set(sid)
    with sync_playwright() as pw, web.isolated_app(ROOT, folder, script=script) as base:
        browser = web.browser_launch(pw)
        ctx, page, errors = web.connect_page(browser, base, width=390)
        try:
            open_summary(page, base + "/?workspace=review&report=" + uid, uid)
            page.locator('[data-hz-brief="finding"] a.hz-observation-link').click()
            page.get_by_text("原组修订", exact=False).first.wait_for()
            assert sid in page.get_by_test_id("stMain").inner_text()
            page.get_by_text("确认部位（可选）", exact=True).first.click()
            option = page.get_by_role("combobox", name="本组训练目标")
            option.wait_for()
            web.settled(page)
            option.scroll_into_view_if_needed()
            option.click()
            page.get_by_role("option", name="胸大肌", exact=True).click()
            submit = page.get_by_role("button", name="确认本组部位", exact=True)
            submit.scroll_into_view_if_needed()
            screen(page, out, "selected", reset=False)
            assert web.ledger(db) == before
            submit.click()
            page.get_by_text("此组已有部位归属", exact=False).wait_for()
            screen(page, out, "confirmed", reset=False)
            assert not errors
            page.reload()
            page.get_by_text("原组修订", exact=False).first.wait_for()
            download = web.download_report(page, original["markdown"], out / "original.md")
        except Exception:
            page.screenshot(path=out / "exception.png")
            (out / "exception.txt").write_text(page.get_by_test_id("stMain").inner_text())
            raise
        finally:
            ctx.close()
            browser.close()
    after = web.ledger(db)
    assert after == dict(before, training_event=before["training_event"]+1)
    with closing(Repository(db)) as repo:
        assert TrainingService(repo).get_set(sid) == row
        old = load_report(repo, uid)
        assert old == original
        event, = [dict(r) for r in repo.rows("SELECT * FROM training_event WHERE action='confirm_set_target_attribution'")]
        assert event["entity_id"] == sid
        cutoff = max(datetime.fromisoformat("2027-01-01T00:00:00+08:00"),
                     datetime.fromisoformat(event["recorded_at"]) + timedelta(seconds=1))
        new = issue(repo, dict(cutoff_time=cutoff.isoformat(), timezone="Asia/Shanghai",
                    selection_context={}), week_start="2026-11-23")
        assert [j["target_id"] for j in new["muscle_judgments"]] == [CHEST]
        save_report(repo, new, out)
        assert load_report(repo, uid) == old
    write(out / "receipt.json", dict(synthetic=True, previous=uid, download=download, before=before, after=after,
          event=event, same_actual=True, frozen_equal=True, updated=new["report_id"]))
    print("selected without writing, confirmed one set, old bytes preserved, new target verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    archive, out = args.archive.resolve(), args.out.resolve()
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "localhost,127.0.0.1"
    with tempfile.TemporaryDirectory() as d, chdir(d):
        main(Path(d), archive, out)
