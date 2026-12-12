"""Exercise desktop formal generation and the ordinary legacy progress surface."""
import argparse
import os
import tempfile
from contextlib import chdir, closing
from pathlib import Path

import monthly_report_v3_browser as web
from decision_replay_419 import ROOT, inject_failure, save_report, screen, seed, write
from playwright.sync_api import sync_playwright

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import load_report


def one(browser, out, name, width, before, folder):
    out.mkdir(parents=True)
    db = folder / ".local/healthzip.sqlite3"
    period = "month" if name == "M01" else "week"
    pending = name == "failure"
    with closing(Repository(db)) as repo:
        options, rows = seed(repo, name)
        write(out / "inputs.json", dict(options=options, rows=rows, events=[dict(r) for r in
              repo.rows("SELECT event_id,action,recorded_at,payload_json FROM training_event ORDER BY rowid")]))
    script = web.wrapper(folder, cutoff=options["cutoff_time"], period=period)
    script.write_text(script.read_text().replace(str(web.ROOT / "app.py"), str(ROOT / "app.py")))
    if pending:
        inject_failure(script)
        script.write_text(script.read_text().replace("time.sleep(3)", "time.sleep(6)"))
    with web.isolated_app(ROOT, folder, script=script) as base:
        ctx, page, errors = web.connect_page(browser, base, width=width)
        page.set_viewport_size({"width": width, "height": 844 if width == 390 else 900})
        info = dict(synthetic=True, controlled=pending, browser=browser.version)
        try:
            page.goto(base + "/?workspace=review&report_mode=" + period)
            button = page.get_by_role("button", name="生成当前周期复盘" if period == "week" else "生成 2026-11 月报", exact=True)
            button.wait_for()
            screen(page, out, "entry")
            button.click()
            for stage in (["pending", "failed"] if pending else ["generated"]):
                if pending:
                    page.get_by_text("事实版已保存，正在生成综合解释。" if stage == "pending" else
                                     "综合解释未完成，已保存的事实版仍可阅读和下载。", exact=True).wait_for()
                else:
                    page.locator("[data-hz-report-id]").first.wait_for(state="attached", timeout=90000)
                if stage == "pending":
                    from monthly_reader_browser import geometry
                    info[stage] = geometry(page)
                    page.screenshot(path=out / (stage + ".png"))
                    (out / (stage + ".txt")).write_text(page.get_by_test_id("stMain").inner_text())
                else:
                    info[stage] = screen(page, out, stage)
                with closing(Repository(db)) as repo:
                    identity, = [row[0] for row in repo.rows("SELECT report_id FROM joint_period_report")]
                    report = load_report(repo, identity)
                    save_report(repo, report, out)
                if not before:
                    for part, line in report["multi_period"]["observation_summary"]["brief"].items():
                        box = info[stage]["boxes"][part]
                        assert box["text"] == line and line in report["markdown"]
                        if part != "update" and line:
                            assert box["visible"], (part, box)
                label = "下载已保存的事实版" if pending else "下载身体与力量联合报告"
                with page.expect_download() as event:
                    page.get_by_role("button", name=label, exact=True).click()
                path = out / (stage + ".md")
                event.value.save_as(path)
                assert path.read_bytes() == report["markdown"].encode()
                info[stage]["frozen_exact"] = True
            assert not errors
            assert page.locator("[data-hz-review-model-calls]").get_attribute("data-hz-review-model-calls") == "0"
            info.update(model_calls=0, complete=True)
        except Exception:
            page.screenshot(path=out / "exception.png")
            raise
        finally:
            write(out / "result.json", info)
            ctx.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--before", action="store_true")
    parser.add_argument("--cases", nargs="+", default=["ordinary", "load", "M01", "failure"])
    args = parser.parse_args()
    out = args.output.resolve()
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
    with sync_playwright() as pw:
        browser = web.browser_launch(pw)
        for name in args.cases:
            for width in ([1440, 390] if name == "failure" and args.before else [1440]):
                with tempfile.TemporaryDirectory() as d, chdir(d):
                    one(browser, out / f"{name}-{width}", name, width, args.before, Path(d))
                print(name, width, "verified", flush=True)
        browser.close()


if __name__ == "__main__":
    main()
