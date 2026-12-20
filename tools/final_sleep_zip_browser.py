"""F4 actual upload, explicit sleep save, queued reports and frozen downloads."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
from product_repair_report_browser import choose, settled  # noqa: E402

from healthzip.db.repository import Repository  # noqa: E402
from healthzip.training.current import current_advice  # noqa: E402
from healthzip.training.semantics import timestamp  # noqa: E402
from healthzip.training.service import TrainingService  # noqa: E402
from healthzip.workflows.period_report import load_report  # noqa: E402
from tests.final_sleep_zip_fixture import AFTER, BEFORE, SAVED, complete_training, standard_zip  # noqa: E402
from tests.product_refresh_fixture import CONDITION, EXERCISE  # noqa: E402
from tests.synthetic_arrival import publication_at  # noqa: E402


def source_hashes():
    files = [ROOT / "app.py", ROOT / "tools/final_sleep_zip_browser.py",
             *sorted((ROOT / "src/healthzip").rglob("*.py"))]
    return {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in files}


def issued_advice(repo):
    class IssueClock(datetime):
        @classmethod
        def now(cls, tz=None):
            value = datetime.fromisoformat("2026-11-17T17:55:00+08:00")
            return value.astimezone(tz) if tz else value.replace(tzinfo=None)

    service = TrainingService(repo)
    issued = "2026-11-17T17:54:00+08:00"
    with publication_at(issued), patch("healthzip.training.service.timestamp", lambda value=None: timestamp(value or issued)):
        session = service.start_session("冻结建议对照", started_at="2026-11-17T17:54:00+08:00")
        instance = service.add_exercise(session["id"], EXERCISE, CONDITION)
    with publication_at("2026-11-17T17:55:00+08:00"), patch("healthzip.training.current.datetime", IssueClock):
        advice = current_advice(repo, instance["id"], knowledge_root=repo.path.parent / "no-knowledge")
    return advice["advice_id"], repo.one("SELECT payload_json FROM current_training_advice WHERE advice_id=?", (advice["advice_id"],))[0].encode()


def wrapper(folder, database, clock):
    path = folder / "app.py"
    source = "import runpy,importlib,sqlite3\nimport pandas\nfrom pathlib import Path\nfrom datetime import datetime,timezone\nimport streamlit as st\n"
    source += ("class FixedClock(datetime):\n @classmethod\n def now(cls,tz=None):\n"
        f"  value=datetime.fromisoformat(Path({str(clock)!r}).read_text())\n"
        "  return value.astimezone(tz) if tz else value.replace(tzinfo=None)\n")
    modules = ["healthzip.analytics.workspaces", "healthzip.analytics.workspace_summary", "healthzip.analytics.v13",
               "healthzip.training.current", "healthzip.ui.training_bridge"]
    source += f"for name in {modules!r}:\n importlib.import_module(name).datetime=FixedClock\n"
    source += "import healthzip.ui.sleep_selection as sleep_page\nsleep_page._now=lambda:FixedClock.now(timezone.utc)\n"
    # Only the external wall clock is controlled. Import/parser/save/report logic
    # and the standard XML run unchanged, including ledger-trigger availability.
    source += ("from healthzip.db.repository import Repository\n"
        "if not hasattr(Repository,'_f4_original_init'):\n Repository._f4_original_init=Repository.__init__\n"
        "def sqlite_clock(fmt,*values):\n"
        " if values==('now',):\n"
        "  value=FixedClock.now(timezone.utc)\n"
        "  if fmt=='%Y-%m-%dT%H:%M:%fZ': return value.isoformat(timespec='milliseconds').replace('+00:00','Z')\n"
        "  return value.strftime(fmt)\n"
        " with sqlite3.connect(':memory:') as clock_connection:\n"
        "  return clock_connection.execute('SELECT strftime('+','.join('?' for _ in (fmt,*values))+')',(fmt,*values)).fetchone()[0]\n"
        "def timed_init(self,*args,**kwargs):\n Repository._f4_original_init(self,*args,**kwargs)\n"
        " self.conn.create_function('strftime',-1,sqlite_clock)\n"
        "Repository.__init__=timed_init\n")
    source += f"st.session_state['database_path']={str(database)!r}\n"
    source += f"import sys\nsys.path.insert(0, {str(ROOT)!r})\nfrom tests.synthetic_arrival import publication_at\n"
    source += f"with publication_at(Path({str(clock)!r}).read_text()):\n runpy.run_path({str(ROOT / 'app.py')!r},run_name='__main__')\n"
    path.write_text(source)
    return path


@contextmanager
def application(script, runtime):
    with socket.socket() as connection:
        connection.bind(("127.0.0.1", 0))
        port = connection.getsockname()[1]
    # Keep even the product process in the authorized isolated cwd. The wrapper
    # points its private synthetic DB to runtime, never the real workspace DB.
    environment = {key: value for key, value in os.environ.items() if not key.startswith("HEALTHZIP_AI_")}
    environment["PYTHONPATH"] = str(ROOT / "src") + ":" + str(ROOT)
    command = [sys.executable, "-m", "streamlit", "run", str(script), "--server.address", "127.0.0.1",
               "--server.port", str(port), "--server.headless", "true", "--browser.gatherUsageStats", "false",
               "--server.fileWatcherType", "none"]
    with (runtime / "streamlit.log").open("w") as log:
        process = subprocess.Popen(command, cwd=Path.cwd(), env=environment, stdout=log, stderr=log)
        base = f"http://127.0.0.1:{port}"
        try:
            for _ in range(200):
                if process.poll() is not None:
                    raise RuntimeError("Synthetic application exited before ready")
                try:
                    with urllib.request.urlopen(base + "/_stcore/health", timeout=0.5) as response:
                        if response.status == 200:
                            break
                except OSError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("Synthetic application did not become ready")
            yield base
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def generate(page, base, database, period, *, previous=None):
    page.goto(base + "/?workspace=review")
    page.get_by_role("button", name="生成当前周期复盘", exact=True).wait_for(timeout=90000)
    if period == "month":
        page.get_by_text("本月", exact=True).click()
        settled(page)
    page.get_by_role("button", name="生成当前周期复盘", exact=True).click()
    page.locator("[data-hz-report-id]").wait_for(state="attached", timeout=180000)
    if previous:
        page.wait_for_function("old=>document.querySelector('[data-hz-report-id]')?.dataset.hzReportId!==old", arg=previous, timeout=180000)
    settled(page)
    report_id = page.locator("[data-hz-report-id]").get_attribute("data-hz-report-id")
    with closing(Repository(database)) as repo:
        return load_report(repo, report_id, include_details=True)


def download(page):
    with page.expect_download() as received:
        page.get_by_role("button", name="下载身体与力量联合报告", exact=True).click()
    return Path(received.value.path()).read_bytes()


def run(browser, output, temp_root):
    before_hashes = source_hashes()
    runtime = Path(tempfile.mkdtemp(prefix="standard-sleep-zip-", dir=temp_root))
    database = runtime / "healthzip.sqlite3"
    archive = standard_zip(runtime / "standard.zip")
    with closing(Repository(database)) as repo:
        initial = "2026-11-17T17:40:00+08:00"
        with publication_at(initial), patch("healthzip.training.service.timestamp", lambda value=None: timestamp(value or initial)):
            TrainingService(repo).create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
        with publication_at("2026-11-17T18:04:00+08:00"):
            session, actual = complete_training(repo)
    clock = runtime / "clock.txt"
    clock.write_text("2026-11-17T17:50:00+08:00")
    receipts = []
    with application(wrapper(runtime, database, clock), runtime) as base:
        context = browser.new_context(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
        context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
        page = context.new_page()
        try:
            page.goto(base + "/?workspace=settings")
            page.get_by_text("导入与同步", exact=True).click()
            settled(page)
            page.locator('input[type="file"]').set_input_files(str(archive))
            page.get_by_role("button", name="流式导入", exact=True).click()
            page.get_by_text("本次导入完成：", exact=False).wait_for(timeout=90000)
            settled(page)
            with closing(Repository(database)) as repo:
                payloads = [json.loads(row[0]) for row in repo.rows("SELECT payload_json FROM source_revision WHERE table_name='health_sample'")]
                assert len(payloads) == 2 and all("sleep_episode" not in row["metadata_json"] for row in payloads)
                assert not repo.rows("SELECT * FROM sleep_main_selection")
                assert all(row[0].startswith("2026-11-17T09:50:") for row in repo.rows("SELECT available_at FROM source_revision"))
                old_advice_id, old_advice_bytes = issued_advice(repo)
            clock.write_text(BEFORE)
            old = generate(page, base, database, "week")
            old_download = download(page)
            assert old_download == old["markdown"].encode()
            assert not any(group["sleep_definition"] == "main" for group in old["multi_period"]["sleep_strength"]["value"]["groups"])
            (output / "week-before.md").write_bytes(old_download)
            clock.write_text(SAVED)
            page.goto(base + "/?workspace=body")
            page.get_by_role("button", name="切换主题或指标", exact=True).click()
            choose(page, "身体主题", "睡眠")
            page.keyboard.press("Escape")
            page.get_by_text("选择并确认主睡眠", exact=True).click()
            settled(page)
            page.get_by_text("声明睡眠片段与主睡眠", exact=True).click()
            choose(page, "睡眠记录来源", "Synthetic Watch A")
            page.get_by_label("睡眠片段起点（含时区）", exact=True).fill("2026-11-16T23:00:00+08:00")
            page.get_by_label("睡眠片段终点（含时区）", exact=True).fill("2026-11-17T06:00:00+08:00")
            page.get_by_label("该片段归属日期（Asia/Shanghai，YYYY-MM-DD）", exact=True).fill("2026-11-17")
            page.get_by_role("button", name="添加本晚声明", exact=True).click()
            settled(page)
            choose(page, "本次查看的主睡眠（可留空，只看逐晚中点）", "2026-11-17")
            page.get_by_role("button", name="保存声明并生成当前分析", exact=True).click()
            settled(page)
            page.get_by_role("button", name="下载睡眠声明及完整结果", exact=True).wait_for(timeout=30000)
            (output / "sleep-save-visible.txt").write_text(page.get_by_test_id("stMain").inner_text())
            page.screenshot(path=str(output / "sleep-save.png"))
            with closing(Repository(database)) as repo:
                confirmation, = repo.rows("SELECT * FROM sleep_main_selection")
                assert confirmation["saved_at"] == "2026-11-17T10:10:00+00:00"
            clock.write_text(AFTER)
            page.reload()
            for period in ("week", "month"):
                if period == "month":
                    context.close()
                    context = browser.new_context(viewport={"width": 390, "height": 844}, accept_downloads=True)
                    context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
                    page = context.new_page()
                report = generate(page, base, database, period, previous=old["report_id"] if period == "week" else None)
                group, = [group for group in report["multi_period"]["sleep_strength"]["value"]["groups"] if group["sleep_definition"] == "main"]
                row, = group["rows"]
                assert row["sleep_minutes"] == 420 and row["sleep_24h_observed_minutes"] == 450
                assert row["sleep_source_record_ids"] == ["health_sample:1"]
                assert row["sleep_24h_source_record_ids"] == ["health_sample:1", "health_sample:2"]
                assert row["record_refs"] == [actual["set_uuid"]] and row["reps"] == 10 and row["rir"] == 2
                assert group["complete_main_sleep_count"] == 0 and not group["counterexamples"] and not group["support"]
                page.get_by_role("button", name=group["summary"], exact=True).click()
                settled(page)
                page.wait_for_function("expected=>document.querySelector('[data-hz-selected-session-id]')?.dataset.hzSelectedSessionId===expected", arg=str(session["id"]))
                page.get_by_text("这条睡眠的修订、前置参考与训练条件", exact=True).click()
                visible = page.get_by_test_id("stMain").inner_text()
                assert "事后确认的主睡眠片段" in visible and "420" in visible and "Synthetic Watch A" in visible
                assert "30 kg × 10 次" in visible and "RIR 2" in visible
                assert "前24小时已记录总量 450 分钟（同来源）" in visible
                assert "事后确认；保存于 2026-11-17 18:10" in visible
                downloaded = download(page)
                assert downloaded == report["markdown"].encode()
                assert "事后确认的主睡眠片段".encode() in downloaded and b"420" in downloaded
                assert "450 分钟（同来源".encode() in downloaded
                assert "事后确认；保存于 2026-11-17 18:10".encode() in downloaded
                (output / (period + "-after.md")).write_bytes(downloaded)
                (output / (period + "-visible.txt")).write_text(visible)
                page.get_by_text("对应睡眠：420 min；", exact=False).scroll_into_view_if_needed()
                page.screenshot(path=str(output / (period + "-selected.png")))
                receipts.append({"period": period, "width": 1440 if period == "week" else 390,
                    "report_id": report["report_id"], "training_session": str(session["id"]), "actual_set": actual["set_uuid"],
                    "sleep_minutes": row["sleep_minutes"], "pretraining_24h_minutes": row["sleep_24h_observed_minutes"],
                    "source_record_ids": row["sleep_source_record_ids"], "sleep_declaration": row["sleep_declaration"],
                    "complete_nights": group["complete_main_sleep_count"], "reps": row["reps"], "rir": row["rir"],
                    "known_before_training": row["known_before_training"], "confirmation_known_before_training": row["sleep_confirmation_known_before_training"],
                    "download_sha256": hashlib.sha256(downloaded).hexdigest(), "download_equals_frozen": True})
            with closing(Repository(database)) as repo:
                assert load_report(repo, old["report_id"])["markdown"].encode() == old_download
                assert repo.one("SELECT payload_json FROM current_training_advice WHERE advice_id=?", (old_advice_id,))[0].encode() == old_advice_bytes
            after_hashes = source_hashes()
            assert before_hashes == after_hashes, "Product source changed during browser acceptance; rerun after freeze"
            return {"synthetic_only": True, "cwd": str(Path.cwd()), "runtime": str(runtime),
                "source_hashes": after_hashes, "source_unchanged_during_acceptance": True,
                "standard_zip_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(), "standard_sleep_record_count": 2,
                "private_sleep_episode_metadata": False, "old_report_id": old["report_id"],
                "old_download_sha256": hashlib.sha256(old_download).hexdigest(), "old_download_unchanged": True,
                "old_advice_id": old_advice_id, "old_advice_sha256": hashlib.sha256(old_advice_bytes).hexdigest(), "old_advice_unchanged": True,
                "import_clock": "2026-11-17T17:50:00+08:00", "confirmation_clock": SAVED, "reports": receipts}
        except BaseException:
            page.screenshot(path=str(output / "failure.png"), full_page=True)
            (output / "failure-visible.txt").write_text(page.get_by_test_id("stMain").inner_text())
            raise
        finally:
            context.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--temp-root", type=Path, required=True)
    parser.add_argument("--browser-executable", type=Path)
    args = parser.parse_args()
    if Path.cwd().resolve() == ROOT:
        raise ValueError("Run this product acceptance from the isolated workspace")
    args.output.mkdir(parents=True, exist_ok=False)
    args.temp_root.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"],
            **({"executable_path": str(args.browser_executable)} if args.browser_executable else {}))
        try:
            result = run(browser, args.output.resolve(), args.temp_root.resolve())
            (args.output / "receipt.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
