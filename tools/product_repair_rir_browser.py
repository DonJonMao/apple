"""Enter exact/bounded/missing RIR in the real training UI, then read reports."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import traceback
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests/training"), str(ROOT / "tools")]
from strength_workbench_browser_check import BrowserCheck, isolated_app  # noqa: E402

from healthzip.db.repository import Repository  # noqa: E402
from healthzip.training.semantics import timestamp  # noqa: E402
from healthzip.training.service import TrainingService  # noqa: E402
from healthzip.workflows.period_report import create_report, load_report  # noqa: E402
from healthzip.workflows.report_reading import rir_label  # noqa: E402
from tests.product_refresh_fixture import CONDITION, EXERCISE  # noqa: E402
from tests.synthetic_arrival import publication_at  # noqa: E402
from tools.product_repair_report_browser import hashes, point_click, settled  # noqa: E402

CUTOFF = "2026-11-29T23:00:00+08:00"


def fixture(database):
    sessions = []
    with closing(Repository(database)) as repo:
        svc = TrainingService(repo)
        initial = "2026-11-01T00:00:00+08:00"
        with publication_at(initial), patch("healthzip.training.service.timestamp", lambda value=None: timestamp(value or initial)):
            svc.create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
        for day in (21, 28):
            at = datetime.fromisoformat(f"2026-11-{day}T17:00:00+08:00")
            recorded = (at + timedelta(hours=1)).isoformat()
            with publication_at(recorded), patch("healthzip.training.service.timestamp", lambda value=None: timestamp(value or recorded)):
                session = svc.start_session("合成RIR正常输入", started_at=at.isoformat())
                instance = svc.add_exercise(session["id"], EXERCISE, CONDITION)
                rows = []
                for i in range(4):
                    start = at + timedelta(minutes=i * 3)
                    rows.append(svc.add_set(instance["id"], {"completion_state": "completed", "set_type": "work", "load_value": 30,
                        "load_unit": "kg", "reps": 10 if day == 21 else 9, "rir": 1 if i == 3 else None,
                        "rir_qualifier": "exact" if i == 3 else None,
                        "started_at": start.isoformat(), "ended_at": (start + timedelta(seconds=30)).isoformat()}))
                svc.end_session(session["id"], ended_at=(at + timedelta(minutes=30)).isoformat())
                sessions.append({"id": session["id"], "date": at.date().isoformat(), "rows": rows})
        old = create_report(repo, {"cutoff_time": CUTOFF, "timezone": "Asia/Shanghai"}, period="week", knowledge_root=database.parent / "missing")
    return sessions, old


def run(output, chromium):
    output.mkdir(parents=True, exist_ok=False)
    folder = Path(tempfile.mkdtemp(prefix="healthzip-real-rir-input-"))
    database = folder / ".local/healthzip.sqlite3"
    database.parent.mkdir()
    sessions, old = fixture(database)
    wrapper = folder / "wrapper"
    wrapper.mkdir()
    (wrapper / "src").symlink_to(ROOT / "src", target_is_directory=True)
    (wrapper / ".streamlit").symlink_to(ROOT / ".streamlit", target_is_directory=True)
    (wrapper / "app.py").write_text("import runpy,importlib\nfrom datetime import datetime\n"
        "class FixedClock(datetime):\n @classmethod\n def now(cls,tz=None):\n"
        f"  value=datetime.fromisoformat({CUTOFF!r})\n"
        "  return value.astimezone(tz) if tz else value.replace(tzinfo=None)\n"
        "for module in ('healthzip.analytics.workspaces','healthzip.analytics.workspace_summary'):\n"
        " importlib.import_module(module).datetime=FixedClock\n"
        "import healthzip.training.service as service\nfrom healthzip.training.semantics import timestamp as semantic_timestamp\n"
        "service.timestamp=lambda value=None: semantic_timestamp(value or '2026-11-29T22:30:00+08:00')\n"
        f"import sys\nsys.path.insert(0, {str(ROOT)!r})\n"
        "from tests.synthetic_arrival import publication_at\n"
        "with publication_at(service.timestamp()):\n"
        f" runpy.run_path({str(ROOT / 'app.py')!r},run_name='__main__')\n")
    receipt = {"synthetic_only": True, "workspace": str(folder), "source_before": hashes(), "checks": [], "saved": [], "errors": []}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=chromium, args=["--no-sandbox"])
        with isolated_app(wrapper, folder) as base:
            context = browser.new_context(viewport={"width": 390, "height": 844}, accept_downloads=True)
            context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
            page = context.new_page()
            page.on("pageerror", lambda error: receipt["errors"].append(str(error)))
            check = BrowserCheck(page, database, output)
            try:
                page.goto(base + "/?workspace=strength")
                check.wait(lambda: check.testid("strength-home").is_visible(), timeout=60000)
                for session in sessions:
                    if not check.testid("strength-home").is_visible():
                        check.click("home")
                    check.frame.locator('[data-date="' + session["date"] + '"]').click()
                    check.idle()
                    check.click("open-session", session["id"])
                    for i, (value, qualifier) in enumerate(((0, "估计为该值"), (2, "估计为该值"), (4, "至少该值"), (None, "未注明"))):
                        row = session["rows"][i]
                        check.click("set-menu", row["set_uuid"])
                        check.idle()
                        check.action("set-details", row["set_uuid"]).click()
                        field = page.get_by_role("textbox", name="实际 RIR（未知留空）", exact=True)
                        field.wait_for(timeout=30000)
                        field.fill("" if value is None else str(value))
                        field.press("Tab")
                        settled(page)
                        page.get_by_text("余力、量表、体重与助力", exact=True).click()
                        box = page.get_by_test_id("stSelectbox").filter(has=page.get_by_text("RIR 记录含义", exact=True)).get_by_role("combobox")
                        box.click()
                        page.get_by_role("option", name=qualifier, exact=True).click()
                        settled(page)
                        page.get_by_role("button", name="保存字段更正", exact=True).click()
                        expected_qualifier = "at_least" if i == 2 else None if i == 3 else "exact"
                        check.wait(lambda: check.service_read(lambda svc: svc.get_set(row["set_uuid"]))["rir_qualifier"] == expected_qualifier, timeout=30000)
                        saved = check.service_read(lambda svc: svc.get_set(row["set_uuid"]))
                        assert rir_label(saved) == ("0", "2", "≥4", "未填")[i]
                        receipt["saved"].append({key: saved.get(key) for key in ("set_uuid", "revision", "rir", "rir_qualifier")})
                        if i == 2:
                            page.screenshot(path=str(output / (session["date"] + "-bounded-rir-input.png")))
                        page.get_by_role("button", name="← 返回训练工作台", exact=True).click()
                        check.wait(lambda: check.testid("training-detail").is_visible() or check.testid("strength-home").is_visible(), timeout=30000)
                        if check.testid("strength-home").is_visible():
                            check.frame.locator('[data-date="' + session["date"] + '"]').click()
                            check.idle()
                            check.click("open-session", session["id"])
                receipt["checks"].append("eight_real_training_detail_saves_preserve_exact0_exact2_atleast4_and_explicit_missing")
                page.goto(base + "/?workspace=review")
                page.get_by_role("button", name="生成当前周期复盘", exact=True).wait_for(timeout=60000)
                page.get_by_role("button", name="生成当前周期复盘", exact=True).click()
                page.locator("[data-hz-report-id]").wait_for(state="attached", timeout=120000)
                settled(page)
                identity = page.locator("[data-hz-report-id]").get_attribute("data-hz-report-id")
                with closing(Repository(database)) as repo:
                    report = load_report(repo, identity, include_details=True)
                    assert load_report(repo, old["report_id"])["markdown"] == old["markdown"]
                labels = {s["position"]: [rir_label(p) for p in s["points"]] for s in report["multi_period"]["strength"]}
                assert labels == {1: ["0", "0"], 2: ["2", "2"], 3: ["≥4", "≥4"], 4: ["未填", "未填"]}
                point_click(page, 1)
                page.locator("[data-hz-selected-session-id]").wait_for(state="attached", timeout=30000)
                for label in ("0", "2", "≥4", "未填"):
                    assert "RIR " + label in page.get_by_test_id("stMain").inner_text()
                page.screenshot(path=str(output / "report-original-rir-cards.png"))
                with page.expect_download() as download:
                    page.get_by_role("button", name="下载身体与力量联合报告", exact=True).click()
                assert Path(download.value.path()).read_bytes() == report["markdown"].encode()
                (output / "week.md").write_text(report["markdown"])
                receipt["report_id"], receipt["labels"] = identity, labels
                receipt["checks"].append("new_report_frozen_cards_and_download_keep_all_four_states_and_old_report_exact")
                receipt["complete"] = not receipt["errors"]
            except Exception:
                receipt["failure"] = traceback.format_exc()
                page.screenshot(path=str(output / "failure.png"))
                receipt["complete"] = False
            context.close()
        browser.close()
    receipt["source_after"] = hashes()
    receipt["source_unchanged"] = receipt["source_before"] == receipt["source_after"]
    (output / "browser.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"complete": receipt["complete"], "source_unchanged": receipt["source_unchanged"]}))
    if not receipt["complete"]:
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--chromium", required=True)
    args = parser.parse_args()
    run(args.output, args.chromium)
