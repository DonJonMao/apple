"""Exercise the three judgment issuances in Chromium with a controlled HTTP model."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlencode, urljoin

from phase4_reaudit_browser import open_report, settled
from phase4_report_browser import choose, generate_report
from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import BrowserCheck, isolated_app

from healthzip.db.repository import Repository
from healthzip.training import session_review
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_catalog import trajectory_detail, trajectory_page
from tests.muscle_judgment_fixture import (
    BACK,
    BENCH,
    CHEST,
    INCLINE,
    MONTH_CUTOFF,
    SESSION_CUTOFF,
    WEEK_CUTOFF,
    ZONE,
    append_judgment_followup,
    seed_judgment_back_history,
    seed_judgment_user,
    training_clock,
)

ROOT = Path(__file__).resolve().parents[2]
BASELINE = "39df8ec5457702ee7d3c0a0176da5ac7682637c5"
WIDTHS = (1440, 390)
REPORT_CONTROL = "生成当前周期复盘"
FIXTURE_MODEL = "healthzip-controlled-browser-endpoint"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def _clock_script(root, folder, *, trace=None, paired=False, reorder_records=False, controlled_prior=False):
    """Inject issuance dates only, with production navigation, services and worker."""
    clock = folder / "clock.txt"
    clock.write_text(WEEK_CUTOFF)
    wrapper = folder / "clock_app.py"
    tracer = root / "tests" / "muscle_judgment_browser_trace.py"
    fixture_path = f"import sys\nsys.path.insert(0, {str(root)!r})\n" if controlled_prior else ""
    trace_setup = (f"runpy.run_path({str(tracer)!r})['install'](Path({str(trace)!r}), "
                   f"paired={paired!r}, reorder_records={reorder_records!r}, controlled_prior={controlled_prior!r})\n"
                   if trace is not None else "")
    report_clock = ("from healthzip.workflows import period_report\nperiod_report.datetime = FixedClock\n" if paired else "")
    wrapper.write_text(
        "import runpy\nfrom datetime import datetime\nfrom pathlib import Path\n"
        "from healthzip.analytics import workspaces, workspace_summary\n"
        "from healthzip.training import semantics\nfrom healthzip.ui import training_bridge\n"
        "class FixedClock(datetime):\n @classmethod\n def now(cls, tz=None):\n"
        f"  at = datetime.fromisoformat(Path({str(clock)!r}).read_text())\n"
        "  return at.astimezone(tz) if tz else at.replace(tzinfo=None)\n"
        "semantics.datetime = training_bridge.datetime = FixedClock\n"
        "workspaces.datetime = workspace_summary.datetime = FixedClock\n"
        f"{report_clock}{fixture_path}{trace_setup}runpy.run_path({str(root / 'app.py')!r}, run_name='__main__')\n"
        "import streamlit as st\n"
        "st.markdown('<span hidden data-hz-consent-committed=\"%s\"></span>' % "
        "('allow' if st.session_state.get('health_explanation_network_consent') else 'deny'), "
        "unsafe_allow_html=True)\n"
    )
    return clock, wrapper


def _model_reply(body, mode):
    from tests.muscle_judgment_model_fixture import controlled_response, expand_timeline_records

    case = json.loads(body["messages"][1]["content"])["case"]
    if mode == "json":
        return "[invalid JSON"
    if mode == "timeout":
        time.sleep(3)
    incline = next((key for key, name in case["exercises"].items() if "上斜" in name), None)
    preferred = incline if any(plan["exercise"] == incline for plan in case["action_options"].values()) else None
    if "comparisons" in case:
        from tests.muscle_judgment_selection_fixture import controlled_selection_response

        direction = "indeterminate" if mode == "turning_month" else "improving"
        return json.dumps(controlled_selection_response(body, direction=direction, action=preferred, mode=mode),
                          ensure_ascii=False)
    narrative = {}
    if preferred:
        narrative["condition"] = "按原来的顺序做上斜推，沿用原器械和设置并记录余力。"
        narrative["would_support"] = "恢复原先顺序时回到此前的表现，会加强顺序值得核对的解释。"
        narrative["would_weaken"] = "在相同器械和顺序下仍反复回落，会削弱这一解释。"
        narrative["counterevidence"] = "上斜推的表现和整体观察不同，动作排序改变后还需按原条件复测。"
        if case["entry"] == "month":
            narrative["transition"] = "月初至月中表现改善，末段上斜推的回落值得单独核对。"
        if case["entry"] == "pretraining" and case.get("prior_judgment"):
            narrative["change"] = "恢复原先顺序后的上斜推记录更新了比较依据，仍需复做核对。"
    if mode == "turning_month":
        preferred = next(key for key, name in case["exercises"].items() if "平板卧推" in name)
        narrative["summary"] = "平板卧推月初上升，月中见顶，随后持续回落；胸部方向仍需复核。"
        narrative["transition"] = "平板卧推在月内先升后降，末段在同条件下连续回落。"
    answer = controlled_response(body, action=preferred, narrative=narrative,
                                 direction="indeterminate" if mode == "turning_month" else "improving")
    if mode == "turning_month":
        records = expand_timeline_records(case)
        answer["transition"]["records"] = sorted(
            (key for key, point in records.items() if point["action"] == preferred and point["phase"] == "in_period"),
            key=lambda key: records[key]["relative_day"])
    if mode == "foreign":
        answer["summary"]["records"] = ["P999"]
    assert case["entry"] in {"week", "month", "pretraining"}
    return json.dumps(answer, ensure_ascii=False)


@contextmanager
def _endpoint(reply=_model_reply):
    lock = threading.Lock()
    records = []
    state = {"mode": "valid"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            assert self.path == "/v1/chat/completions"
            assert self.headers["Authorization"] == "Bearer controlled-synthetic"
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            body = json.loads(raw)
            msg = body["messages"][1]["content"]
            assert body["model"] == FIXTURE_MODEL
            assert "2026-12-" not in msg and "2026-11-" not in msg and "/dev/shm/" not in msg
            assert "synthetic-judgment-" not in msg and "J13" not in msg
            envelope = json.loads(msg)
            case = envelope["case"]
            with lock:
                mode = state["mode"]
                records.append({
                    "mode": mode, "request_sha256": sha(raw), "entry": case["entry"], "target": case["target"],
                    "relative_days_to_cutoff": case["relative_days_to_cutoff"], "records": case["records"],
                    "tracks": case.get("tracks", {}), "sessions": case.get("sessions", {}),
                    "exercises": case["exercises"], "prior_judgment": case.get("prior_judgment"),
                    "source_passages": [
                        {"aliases": sorted(source["method_claims"]), "study_alias": source["study"],
                         "original_sha256": sha(source["text"].encode()), "context_count": len(source.get("context", ()))}
                        for source in envelope["sources"].values()
                    ],
                })
            if mode == "disconnect":
                self.close_connection = True
                return
            content = reply(body, mode)
            encoded = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            try:
                self.wfile.write(encoded)
            except (BrokenPipeError, ConnectionResetError):
                pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", records, state
        finally:
            server.shutdown()
            worker.join(timeout=10)


def _nav(page, width, title):
    if width < 600:
        page.get_by_role("button", name="菜单 · ", exact=False).click()
        page.get_by_role("button", name=title, exact=True).click()
    else:
        page.get_by_test_id("stRadio").get_by_text(title, exact=True).first.click()
    settled(page)


def _consent(page, base):
    page.goto(base + "/?workspace=settings")
    choose(page, "模型与资料库", name="设置内容")
    checkbox = page.locator(".st-key-_setting_network_consent input")
    expect(checkbox).not_to_be_checked()
    checkbox.check(force=True)
    expect(checkbox).to_be_checked()
    marker = page.locator("[data-hz-consent-committed]")
    if marker.count():
        expect(marker).to_have_attribute("data-hz-consent-committed", "allow")
    settled(page)


def _download(page, report, *, current=False):
    original = "下载身体与力量联合报告" if current else "下载这份复盘"
    labels = [original, "下载完整证据 Markdown"]
    button = page.get_by_role("button", name=labels[0], exact=True).or_(page.get_by_role("button", name=labels[1], exact=True))
    with page.expect_download() as item:
        button.click()
    raw = item.value.path().read_bytes()
    assert raw == report["markdown"].encode()
    return {"sha256": sha(raw), "bytes": len(raw)}


def _ledger(database):
    with closing(Repository(database)) as repo:
        return {name: repo.one(f"SELECT count(*) FROM {name}")[0]
                for name in ("joint_period_report", "analysis_run", "workflow_run", "report_content_object",
                             "training_event", "strength_set")}


def _report_case(page, width, base, database, period, case_record, *, source_count, output=None):
    from healthzip.workflows.report_objects import read_muscle_judgment

    choose(page, "本周" if period == "week" else "本月", name="复盘范围")
    started = time.perf_counter()
    identity = generate_report(page, REPORT_CONTROL, period)
    elapsed = time.perf_counter() - started
    with closing(Repository(database)) as repo:
        report = load_report(repo, identity)
        assert len(report["muscle_judgments"]) == 1, report["muscle_judgments"]
        judgment = read_muscle_judgment(repo, report, CHEST)
    assert judgment["target_id"] == CHEST and judgment["status"] == "completed", judgment
    assert judgment["scope"]["kind"] == period and judgment["scope"]["observed_end"].startswith(
        "2026-11-29" if period == "week" else "2026-11-30")
    assert len(judgment["audit"]["supplied_sources"]) >= source_count
    assert case_record in {point["id"] for point in judgment["personal_refs"].values()}
    expected_summary = judgment["summary"]["text"]
    expect(page.get_by_text(expected_summary, exact=False).first).to_be_visible(timeout=30000)
    before = _ledger(database)
    receipt = _download(page, report, current=True)
    assert expected_summary in report["markdown"]
    if output is not None:
        (output / f"{period}-{width}.md").write_text(report["markdown"])
    after = _ledger(database)
    assert after == before
    reading = _report_evidence(page, base, case_record, judgment)
    return report, {"identity": identity, "elapsed_seconds": round(elapsed, 3), "download": receipt,
                    "reading": reading, "direction": judgment["direction"], "coverage": judgment["coverage"],
                    "model_elapsed_ms": judgment["audit"]["model_elapsed_ms"],
                    "supplied_sources": judgment["audit"]["supplied_sources"],
                    "model_calls": judgment["audit"]["model_calls"],
                    "original_refs": [point["id"] for point in judgment["personal_refs"].values()],
                    "read_record_aliases": {key:{field:point.get(field) for field in
                        ("id", "revision", "date", "exercise", "phase", "value", "unit", "rir", "exercise_position")}
                        for key, point in judgment["personal_refs"].items()},
                    "statements": {key:judgment[key] for key in ("summary", "support", "counterevidence", "recent",
                        "transition", "change", "next_step")}}


def _report_evidence(page, base, original, judgment):
    """Check the actual source interaction and ensure original resolves under frozen owner."""
    coach = page.get_by_role("button", name="查看动作趋势与原组", exact=True)
    if coach.count():
        coach.click()
    page.get_by_role("button", name="读取研判依据", exact=False).first.click()
    raw = page.locator(f'[data-hz-judgment-record="{original}"]')
    expect(raw).to_have_count(1, timeout=30000)
    detail = raw.locator("xpath=ancestor::details[1]")
    detail.locator("summary").click()
    link = detail.get_by_role("link", name="在报告轨迹打开这组", exact=False)
    expect(link).to_be_visible(timeout=30000)
    assert original in link.get_attribute("href")
    # The live reader must identify source version/locator, not merely quote model prose.
    source = judgment["source_refs"][judgment["methods"][0]["source"]]
    source_box = page.get_by_test_id("stExpander").filter(has_text=source["title"]).first
    source_box.locator("summary").click()
    span = source_box.get_by_text(source["span_id"], exact=False)
    if source_box.get_by_role("button", name="打开原文", exact=True).count() == 1:
        source_box.get_by_role("button", name="打开原文", exact=True).click()
    else:
        from_span = span.first.locator("xpath=ancestor::*[@data-testid='stElementContainer'][1]"
                                       "/following-sibling::*[.//button[contains(.,'打开原文')]][1]")
        from_span.get_by_role("button", name="打开原文", exact=True).click()
    expect(span.first).to_be_visible(timeout=30000)
    with page.context.new_page() as child:
        child.goto(urljoin(base, link.get_attribute("href")))
        tag = child.locator(f'[data-hz-report-record-ref="{original}"]')
        expect(tag).to_have_count(1, timeout=30000)
        observed = tag.get_attribute("data-hz-report-record-revision")
    return {"record_ref": original, "record_revision": observed, "source_span": source["span_id"],
            "source_version": source["source_version_id"], "source_locator": source["locator"],
            "example": judgment["summary"]}


def _start_and_time(check, template, *, ready_timeout=40000):
    start = time.perf_counter()
    check.click("open-plan")
    selected = check.frame.get_by_label("已有计划", exact=True)
    closed = check.frame.locator("details:not([open]) > summary").filter(has_text="使用已有计划")
    if closed.count():
        closed.click()
    selected.select_option(template)
    check.click("start-session")
    check.wait(lambda: check.frame.get_by_role("heading", name="本次原计划", exact=True).first.is_visible(),
               "first planned exercise facts")
    first_visible = time.perf_counter() - start
    check.wait(lambda: check.testid("session-review").get_attribute("data-review-status") == "ready",
               "whole-session review", timeout=ready_timeout)
    ready = time.perf_counter() - start
    session = check.active()
    with closing(Repository(check.database)) as repo:
        review_id = check.testid("session-review").get_attribute("data-review-id")
        review = session_review.load_review(repo, session["id"], review_id)
    return session, review, {"facts_visible_seconds": round(first_visible, 3), "judgment_visible_seconds": round(ready, 3)}


def _session_case(check, template, target, calls, expected_original=None):
    session, review, timings = _start_and_time(check, template)
    judgment, = review["muscle_judgments"]
    assert judgment["target_id"] == target
    assert judgment["scope"]["kind"] == "pretraining"
    assert judgment["status"] == "completed", judgment
    if expected_original is not None:
        assert expected_original in {point["id"] for point in judgment["personal_refs"].values()}
    box = check.testid("muscle-judgment")
    priority = check.testid("muscle-judgment-priority")
    expect(box).to_be_visible()
    expect(priority).to_contain_text(judgment["next_step"]["condition"].rstrip("。"))
    box.get_by_text("依据哪些训练", exact=True).click()
    originals = box.get_by_test_id("muscle-judgment-original")
    examined = (box.locator(f'[data-record-ref="{expected_original}"]') if expected_original else originals.first)
    expect(examined).to_have_count(1)
    examined.locator("summary").click()
    expect(examined.get_by_text("原记录", exact=False)).to_be_visible()
    box.get_by_text("知识库如何帮助判断", exact=True).click()
    sources = box.get_by_test_id("muscle-judgment-source")
    sources.first.locator("summary").click()
    expect(sources.first.locator("p.helper")).to_be_visible()
    assert "当前许可限制" not in sources.first.inner_text()
    exercise_instance = session["exercises"][0]["id"]
    check.click("toggle-card", exercise_instance)
    expect(examined.get_by_text("原记录", exact=False)).to_be_visible()
    expect(sources.first.locator("p.helper")).to_be_visible()
    check.click("toggle-card", exercise_instance)
    assert judgment["next_step"].get("candidate") is None
    chosen = judgment["next_step"]["exercise"]["exercise_id"]
    assert chosen in {row["catalog_id"] for row in session["exercises"]}
    snapshot = {"review_id": review["review_id"], "scope": judgment["scope"], "target": target,
                "text": box.inner_text(), "priority": priority.inner_text(), "method": sources.first.inner_text(),
                "original": examined.inner_text(), "chosen_exercise": chosen, "disclosures_survive_render": True,
                "referenced_originals": judgment["personal_refs"],
                "supplied_sources": judgment["audit"]["supplied_sources"], "model_calls": judgment["audit"]["model_calls"],
                "model_elapsed_ms": judgment["audit"]["model_elapsed_ms"], **timings}

    # Completing a real work set through the workbench closes review and never submits to the endpoint.
    before = len(calls)
    row = session["exercises"][0]["sets"][0]
    check.fill_row(row["set_uuid"], load="60" if target == CHEST else "5", quantity="10", rir="2",
                   unit="kg" if target == CHEST else "level")
    started = time.perf_counter()
    check.complete_row(row["set_uuid"])
    check.wait(lambda: check.testid("session-review").get_attribute("data-review-status") == "locked")
    assert check.testid("session-review").get_attribute("data-review-id") == review["review_id"]
    with closing(Repository(check.database)) as repo:
        saved = TrainingService(repo).get_set(row["set_uuid"])
        assert saved["completion_state"] == "completed" and saved["reps"] == 10
    assert len(calls) == before
    snapshot["save"] = {"seconds": round(time.perf_counter() - started, 3), "model_calls": len(calls) - before,
                        "stored_record_ref": saved["set_uuid"], "stored_revision": saved["revision"]}
    return snapshot


def _legacy_seed(folder):
    from healthzip.training.semantics import timestamp

    assert session_review.VERSION == "session-pretraining-review-1.2.0"
    database = folder / ".local" / "healthzip.sqlite3"
    knowledge = database.parent / "knowledge"
    with closing(Repository(database)) as repo:
        fixture = seed_judgment_user(repo)
        periods = {}
        for period, cutoff in (("week", WEEK_CUTOFF), ("month", MONTH_CUTOFF)):
            report = create_report(repo, {"cutoff_time": cutoff, "timezone": ZONE}, period=period, knowledge_root=knowledge)
            assert report["version"] == "joint-period-report-4.12.0"
            periods[period] = {"id": report["report_id"], "sha256": sha(report["markdown"].encode())}
        at = datetime.fromisoformat(SESSION_CUTOFF)
        svc = TrainingService(repo)
        with training_clock(at) as clock, patch.object(session_review, "timestamp",
                lambda value=None: timestamp(value) if value is not None else clock[0].isoformat()):
            session = svc.start_session(template_id=fixture["templates"][CHEST])
            request = session_review.capture_request(repo, session["id"], request_id="synthetic-legacy-browser-judgment",
                                                     knowledge_root=knowledge)
            result = session_review.issue_review(repo, request)
            review = result["review"]
            assert result["status"] == "ready" and review["schema_version"] == "session-pretraining-review-1.2.0"
            first = session["exercises"][0]["sets"][0]
            clock[0] += timedelta(minutes=1)
            svc.edit_set(first["set_uuid"], {"started_at": clock[0].isoformat(), "completion_state": "in_progress"},
                         base_revision=first["revision"], event_id="synthetic-old-first")
        ref = fixture["records"]["2026-11-23"][BENCH]["set_uuid"]
    return {"periods": periods, "legacy_id": review["review_id"], "legacy_session": session["id"],
            "original_ref": ref, "legacy_cutoff": review["cutoff_time"]}


def _replay_old(browser, source, baseline, folder, output):
    run = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--legacy-seed", str(folder)], text=True,
                         stdout=subprocess.PIPE, check=True, cwd=folder,
                         env={**os.environ, "PYTHONPATH":f"{baseline / 'src'}:{ROOT}"})
    old = json.loads(run.stdout.splitlines()[-1])
    database = folder / ".local" / "healthzip.sqlite3"
    before = _ledger(database)
    clock, wrapper = _clock_script(source, folder)
    clock.write_text("2026-12-02T17:03:00+08:00")
    proofs = {}
    with isolated_app(source, folder, script=wrapper) as base:
        for width in WIDTHS:
            with browser.new_context(viewport={"width":width,"height":844}, accept_downloads=True) as context:
                context.route("http**/*", lambda route: route.continue_()
                              if route.request.url.startswith(base + "/") else route.abort())
                page = context.new_page()
                periods = {}
                for period, old_report in old["periods"].items():
                    open_report(page, base, old_report)
                    with closing(Repository(database)) as repo:
                        signed = load_report(repo, old_report["id"])
                    assert signed["version"] == "joint-period-report-4.12.0"
                    assert "muscle_judgments" not in signed
                    actual = _download(page, signed)
                    assert actual["sha256"] == old_report["sha256"]
                    with closing(Repository(database)) as repo:
                        point = None
                        for series in trajectory_page(repo, old_report["id"], query="卧推")["items"]:
                            details = trajectory_detail(repo, old_report["id"], series["series_id"])
                            point = next((row for row in details["items"] if row["record_ref"] == old["original_ref"]), None)
                            if point is not None:
                                break
                    assert point is not None
                    route = urlencode({"workspace":"review", "report":old_report["id"], "series":series["series_id"],
                                       "series_day":point["date"], "session":point["session_id"], "record":point["record_ref"]})
                    page.goto(f"{base}/?{route}")
                    resolved = page.locator(f'[data-hz-report-record-ref="{old["original_ref"]}"]')
                    expect(resolved).to_have_count(1, timeout=30000)
                    actual["original_record_ref"] = old["original_ref"]
                    actual["original_revision"] = resolved.get_attribute("data-hz-report-record-revision")
                    periods[period] = actual
                check = BrowserCheck(page, database, output)
                page.goto(base)
                page.get_by_role("button", name="继续本次训练", exact=True).click()
                check.wait(lambda: check.testid("strength-home").is_visible(), "strength home")
                check.click("open-session", old["legacy_session"])
                expect(check.testid("session-review")).to_have_attribute("data-review-status", "locked")
                expect(check.testid("session-review")).to_have_attribute("data-review-id", old["legacy_id"])
                expect(check.testid("muscle-judgment")).to_have_count(0)
                original = check.testid("review-target-performance").get_by_test_id("review-comparison-track")
                detail = original.filter(has_text="60 kg").first
                if not detail.is_visible():
                    check.testid("review-target-performance").get_by_text("核对训练目标和动作轨迹", exact=True).click()
                detail.locator("summary").click()
                expect(detail.get_by_text(old["original_ref"], exact=False)).to_be_visible()
                proofs[str(width)] = {"downloads":periods,"legacy_review_id":old["legacy_id"],
                                      "legacy_original_ref":old["original_ref"],"legacy_cutoff":old["legacy_cutoff"]}
    assert _ledger(database) == before
    return {"views":proofs,"ledger_unchanged":True,"model_calls":0,"issuer":BASELINE}


def _main_case(browser, source, folder, width, output, calls, endpoint, public_sources, *, back_only=False):
    from tests.muscle_judgment_public_fixture import seed_public_judgment_knowledge

    database = folder / ".local" / "healthzip.sqlite3"
    with closing(Repository(database)) as repo:
        fixture = seed_judgment_user(repo)
        if back_only:
            seed_judgment_back_history(repo, days=("2026-10-20", "2026-10-27", "2026-11-03",
                                                  "2026-11-10", "2026-11-17", "2026-11-24"))
            chest_followup = append_judgment_followup(repo)
    knowledge = folder / ".local" / "knowledge"
    seed_public_judgment_knowledge(knowledge, endpoint=endpoint, sources=public_sources)
    clock, wrapper = _clock_script(source, folder)
    with isolated_app(source, folder, script=wrapper) as base, browser.new_context(
            viewport={"width":width, "height":844}, accept_downloads=True) as context:
        # Only the app server can send to the endpoint; Chromium talks only to Streamlit.
        context.route("http**/*", lambda route: route.continue_()
                      if route.request.url.startswith(base + "/") else route.abort())
        page = context.new_page()
        try:
            _consent(page, base)
            if back_only:
                _nav(page, width, "训练")
                check = BrowserCheck(page,database,output)
                clock.write_text(SESSION_CUTOFF)
                proof = _session_case(check, fixture["templates"][BACK], BACK, calls)
                chest_ref = chest_followup[INCLINE]["set_uuid"]
                assert chest_ref not in {record["id"] for record in proof["referenced_originals"].values()}
                assert "上斜" not in proof["priority"]
                return {**proof, "existing_chest_followup_excluded":chest_ref}
            _nav(page, width, "复盘")
            match = fixture["records"]["2026-11-23"][BENCH]["set_uuid"]
            week, week_proof = _report_case(page, width, base, database, "week", match, source_count=2, output=output)
            clock.write_text(MONTH_CUTOFF)
            month, month_proof = _report_case(page, width, base, database, "month", match, source_count=2, output=output)
            assert len(calls) >= 2
            before_append = len(calls)
            with closing(Repository(database)) as repo:
                followup = append_judgment_followup(repo)
            assert len(calls) == before_append
            assert all(followup[INCLINE]["set_uuid"] not in proof["original_refs"]
                       for proof in (week_proof, month_proof))
            clock.write_text(SESSION_CUTOFF)
            _nav(page, width, "训练")
            check = BrowserCheck(page,database,output)
            training = _session_case(check, fixture["templates"][CHEST], CHEST, calls,
                                     expected_original=followup[INCLINE]["set_uuid"])
            (output / f"pretraining-{width}.txt").write_text(training["text"])
            before = len(calls)
            with context.new_page() as reader:
                history_started = time.perf_counter()
                open_report(reader, base, {"id":week["report_id"]})
                history_seconds = time.perf_counter() - history_started
                repeat = _download(reader, week)
                assert repeat == week_proof["download"]
            assert len(calls) == before
            return {"week":week_proof,"month":month_proof,"pretraining":training,
                    "followup_original":followup[INCLINE]["set_uuid"], "followup_save_model_calls":0,
                    "old_week_reopen_model_calls":0,"old_week_reopen_seconds":round(history_seconds,3)}
        except BaseException:
            page.screenshot(path=output / f"failure-{width}-{'back' if back_only else 'chest'}.png")
            (output/f"failure-{width}-{'back' if back_only else 'chest'}.log").write_text(
                page.locator("body").inner_text() + "\n\n" + (folder/"synthetic-streamlit.log").read_text())
            raise


def _failure_cases(browser, source, folder, calls, endpoint, public_sources, state):
    from tests.muscle_judgment_public_fixture import seed_public_judgment_knowledge

    database = folder / ".local" / "healthzip.sqlite3"
    with closing(Repository(database)) as repo:
        seed_judgment_user(repo)
    seed_public_judgment_knowledge(database.parent / "knowledge", endpoint=endpoint, sources=public_sources)
    _, wrapper = _clock_script(source, folder)
    results = {}
    with isolated_app(source, folder, script=wrapper) as base:
        for mode, reasons in (
            ("consent_revoked", {"network_consent_unavailable", "network_disabled"}),
            ("json", {"model_response_invalid"}), ("foreign", {"model_response_invalid"}),
            ("timeout", {"model_timeout"}), ("disconnect", {"model_unreachable"}),
        ):
            before = len(calls)
            state["mode"] = mode
            with browser.new_context(viewport={"width":390,"height":844}, accept_downloads=True) as context:
                context.route("http**/*", lambda route: route.continue_()
                              if route.request.url.startswith(base + "/") else route.abort())
                page = context.new_page()
                _consent(page, base)
                if mode == "consent_revoked":
                    checkbox = page.locator(".st-key-_setting_network_consent input")
                    checkbox.uncheck(force=True)
                    expect(checkbox).not_to_be_checked()
                    settled(page)
                _nav(page, 390, "复盘")
                choose(page, "本周", name="复盘范围")
                identity = generate_report(page, REPORT_CONTROL, "week")
                with closing(Repository(database)) as repo:
                    report = load_report(repo, identity)
                    record, = report["muscle_judgments"]
                    assert record["status"] == "unavailable" and record["reason_code"] in reasons, record
                    assert "direction" not in record
                failed = page.get_by_text("本次研判未完成", exact=False).first
                expect(failed).to_be_visible()
                receipt = _download(page, report, current=True)
                with context.new_page() as reader:
                    open_report(reader, base, {"id":identity})
                    assert _download(reader, report) == receipt
                expected_calls = 0 if mode == "consent_revoked" else 1
                assert len(calls)-before == expected_calls
                results[mode] = {"reason":record["reason_code"],"ui":failed.inner_text(),"download":receipt,
                                 "model_calls":expected_calls,"history_download_identical":True}
    state["mode"] = "valid"
    return results


def _turning_month(browser, source, folder, calls, endpoint, public_sources, output):
    from healthzip.workflows.report_objects import read_muscle_judgment
    from tests.muscle_judgment_public_fixture import seed_public_judgment_knowledge

    days = ("2026-10-19", "2026-10-26", "2026-11-02", "2026-11-13", "2026-11-19", "2026-11-25")
    database = folder / ".local" / "healthzip.sqlite3"
    with closing(Repository(database)) as repo:
        fixture = seed_judgment_user(repo, bench=(8, 8, 9, 12, 10, 9), incline=(10,) * len(days),
                                    incline_last_after=len(days), publication_dates=days)
    seed_public_judgment_knowledge(database.parent / "knowledge", endpoint=endpoint, sources=public_sources)
    clock, wrapper = _clock_script(source, folder)
    clock.write_text(MONTH_CUTOFF)
    with isolated_app(source, folder, script=wrapper) as base, browser.new_context(
            viewport={"width":390,"height":844}, accept_downloads=True) as context:
        context.route("http**/*", lambda route: route.continue_()
                      if route.request.url.startswith(base + "/") else route.abort())
        page = context.new_page()
        _consent(page, base)
        _nav(page, 390, "复盘")
        report, proof = _report_case(page, 390, base, database, "month", fixture["records"][days[-1]][BENCH]["set_uuid"],
                                     source_count=2)
        with closing(Repository(database)) as repo:
            judgment = read_muscle_judgment(repo, report, CHEST)
        transition = judgment["transition"]
        turn_records = [judgment["personal_refs"][ref] for ref in transition["records"]]
        reference_days = (days[2], days[3], days[-1])
        assert [record["id"] for record in turn_records] == [fixture["records"][day][BENCH]["set_uuid"] for day in reference_days]
        assert "先升后降" in report["markdown"]
        assert len(calls) == 1
        (output / "turning-month.md").write_text(report["markdown"])
    return {"fixture_days":days, "input_bench_reps":[8, 8, 9, 12, 10, 9], "transition":transition,
            "transition_record_refs":[record["id"] for record in turn_records], "report":proof}


def _source_revision(path):
    return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=path).strip()


def _source_dirty(path):
    return bool(subprocess.check_output(["git", "status", "--porcelain", "--", "src", "app.py"], cwd=path))


def _real_endpoint_browser(source, output, endpoint, model, sources, width, timeout):
    """Capture exactly the first real-model response from each official entry."""
    from healthzip.ai.client import _endpoint as chat_completions
    from healthzip.workflows.report_objects import read_muscle_judgment
    from tests.muscle_judgment_public_fixture import seed_public_judgment_knowledge

    result = {"model_kind":"real isolated local inference", "source_commit":_source_revision(source),
              "source_dirty":_source_dirty(source),
              "configured_model":model, "width_px":width, "attempts":{}}
    receipt = output/"real-browser.json"
    trace = output / "synthetic-first-response.jsonl"
    trace.touch(mode=0o600, exist_ok=False)

    def preserve(name, judgment, **evidence):
        audit = judgment.get("audit", {})
        trace_rows = [row for line in trace.read_text().splitlines()
                      if (row := json.loads(line)).get("entry") == name]
        assert len(trace_rows) == audit.get("model_calls", 0)
        result["attempts"][name] = {
            "status":judgment["status"], "reason":judgment.get("reason_code"), "direction":judgment.get("direction"),
            "scope":judgment.get("scope"), "summary":judgment.get("summary"), "action":judgment.get("next_step"),
            "change":judgment.get("change"), "counterevidence":judgment.get("counterevidence"),
            "transition":judgment.get("transition"), "used_originals":judgment.get("personal_refs"),
            "used_sources":judgment.get("source_refs"), "audit":audit,
            "transport_trace": [{key: value for key, value in row.items() if key != "response_text"} for row in trace_rows],
            **evidence,
        }
        receipt.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")

    env = {"HEALTHZIP_AI_API_KEY":os.getenv("HEALTHZIP_AI_API_KEY") or "isolated-local-model",
           "HEALTHZIP_AI_BASE_URL":endpoint,"HEALTHZIP_AI_MODEL":model,"HEALTHZIP_AI_TIMEOUT_SECONDS":str(timeout)}
    with TemporaryDirectory(prefix="synthetic-real-judgment-browser-") as workdir, patch.dict(os.environ,env), \
            sync_playwright() as playwright:
        folder = Path(workdir)
        database = folder/".local"/"healthzip.sqlite3"
        with closing(Repository(database)) as repo:
            fixture=seed_judgment_user(repo)
        seed_public_judgment_knowledge(database.parent / "knowledge", endpoint=chat_completions(endpoint), sources=sources)
        clock, wrapper = _clock_script(source, folder, trace=trace)
        browser=playwright.chromium.launch(headless=True,args=["--no-sandbox"])
        result["chromium"] = browser.version
        with isolated_app(source,folder,script=wrapper) as base, browser.new_context(
                viewport={"width":width,"height":844},accept_downloads=True) as context:
            context.route("http**/*",lambda route: route.continue_() if route.request.url.startswith(base+"/") else route.abort())
            page = context.new_page()
            _consent(page,base)
            _nav(page,width,"复盘")
            for period, label, cutoff in (("week","本周",WEEK_CUTOFF),("month","本月",MONTH_CUTOFF)):
                clock.write_text(cutoff)
                choose(page,label,name="复盘范围")
                started=time.perf_counter()
                identity=generate_report(page,REPORT_CONTROL,period,ready_timeout=int((timeout + 45) * 1000))
                elapsed=time.perf_counter()-started
                with closing(Repository(database)) as repo:
                    frozen=load_report(repo,identity)
                    judgment=read_muscle_judgment(repo,frozen,CHEST)
                download=_download(page,frozen,current=True)
                (output/f"real-{period}.md").write_text(frozen["markdown"])
                reading = None
                if judgment["status"] == "completed":
                    expect(page.get_by_text(judgment["summary"]["text"],exact=False).first).to_be_visible()
                    original = max((point for point in judgment["personal_refs"].values()
                                    if point.get("id") and point.get("record_kind") != "body"),
                                   key=lambda point: point.get("date") or "")
                    reading = _report_evidence(page, base, original["id"], judgment)
                else:
                    expect(page.get_by_text("本次研判未完成",exact=False).first).to_be_visible()
                preserve(period,judgment,identity=identity,elapsed_seconds=round(elapsed,3),download=download,reading=reading)
            with closing(Repository(database)) as repo:
                followup=append_judgment_followup(repo)
            clock.write_text(SESSION_CUTOFF)
            _nav(page,width,"训练")
            check=BrowserCheck(page,database,output)
            session, review, timings = _start_and_time(check,fixture["templates"][CHEST],
                                                        ready_timeout=int((timeout + 40) * 1000))
            judgment,=review["muscle_judgments"]
            panel=check.testid("muscle-judgment")
            expect(panel).to_be_visible()
            (output/"real-pretraining.txt").write_text(panel.inner_text())
            reading = None
            if judgment["status"] == "completed":
                panel.get_by_text("依据哪些训练", exact=True).click()
                original = panel.get_by_test_id("muscle-judgment-original").first
                original.locator("summary").click()
                expect(original.get_by_text("原记录", exact=False)).to_be_visible()
                panel.get_by_text("知识库如何帮助判断", exact=True).click()
                method = panel.get_by_test_id("muscle-judgment-source").first
                method.locator("summary").click()
                expect(method.locator("p.helper")).to_be_visible()
                assert "当前许可限制" not in method.inner_text()
                reading = {"record_ref": original.get_attribute("data-record-ref"),
                           "source_span": judgment["source_refs"][judgment["methods"][0]["source"]]["span_id"]}
            preserve("pretraining",judgment,identity=review["review_id"],session=session["id"],
                     followup_record=followup[INCLINE]["set_uuid"],reading=reading,**timings)
            issued_trace = trace.read_bytes()
            other_width = 390 if width == 1440 else 1440
            page.set_viewport_size({"width":other_width, "height":844})
            expect(panel).to_be_visible()
            replay = {"width_px":other_width, "pretraining_review_id":review["review_id"], "reports":{}}
            with context.new_page() as reader:
                reader.set_viewport_size({"width":other_width, "height":844})
                for period in ("week", "month"):
                    issued = result["attempts"][period]
                    with closing(Repository(database)) as repo:
                        frozen = load_report(repo,issued["identity"])
                        current = read_muscle_judgment(repo,frozen,CHEST)
                    open_report(reader,base,{"id":issued["identity"]})
                    downloaded = _download(reader,frozen)
                    assert downloaded == issued["download"]
                    reread = None
                    if issued["reading"]:
                        reread = _report_evidence(reader,base,issued["reading"]["record_ref"],current)
                    replay["reports"][period] = {"download":downloaded, "reading":reread}
            assert trace.read_bytes() == issued_trace
            result["alternate_viewport_replay"] = {**replay, "model_calls":0}
            receipt.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
        browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-root",type=Path,default=ROOT)
    parser.add_argument("--baseline-root",type=Path)
    parser.add_argument("--public-sources",type=Path)
    parser.add_argument("--output",type=Path)
    parser.add_argument("--legacy-seed",type=Path)
    parser.add_argument("--no-legacy",action="store_true")
    parser.add_argument("--legacy-only",action="store_true")
    parser.add_argument("--failure-only",action="store_true")
    parser.add_argument("--turning-month",action="store_true")
    parser.add_argument("--real-endpoint",help="Already authorized local OpenAI-compatible base URL")
    parser.add_argument("--real-model",help="Configured name of the real local model")
    parser.add_argument("--real-timeout",type=float,default=60)
    parser.add_argument("--width",type=int,choices=WIDTHS)
    args = parser.parse_args()
    if args.legacy_seed:
        print(json.dumps(_legacy_seed(args.legacy_seed), ensure_ascii=False))
        return
    if not args.output:
        parser.error("--output is required")
    if not args.real_endpoint and not args.no_legacy and (not args.baseline_root or _source_revision(args.baseline_root) != BASELINE):
        parser.error("--baseline-root must be the exact baseline checkout")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    source = args.app_root.resolve()
    if args.real_endpoint:
        if not args.real_model:
            parser.error("--real-model is required with --real-endpoint")
        _real_endpoint_browser(source,output,args.real_endpoint,args.real_model,args.public_sources,args.width or 1440,
                               args.real_timeout)
        return
    views = {}
    with TemporaryDirectory(prefix="synthetic-muscle-judgment-chromium-") as temp, _endpoint() as (
            endpoint, calls, state), sync_playwright() as playwright:
        folder = Path(temp)
        browser = playwright.chromium.launch(headless=True,args=["--no-sandbox"])
        legacy = None
        if not args.no_legacy:
            out = folder / "legacy"
            out.mkdir()
            legacy = _replay_old(browser,source,args.baseline_root.resolve(),out,output)
            (output/"legacy.json").write_text(json.dumps(legacy,ensure_ascii=False,indent=2)+"\n")
            assert not calls
        if args.legacy_only:
            browser.close()
            return
        with patch.dict(os.environ, {"HEALTHZIP_AI_API_KEY":"controlled-synthetic","HEALTHZIP_AI_BASE_URL":endpoint,
                                    "HEALTHZIP_AI_MODEL":FIXTURE_MODEL,"HEALTHZIP_AI_TIMEOUT_SECONDS":"2"}):
            if args.turning_month:
                state["mode"] = "turning_month"
                proof = _turning_month(browser,source,folder,calls,endpoint+"/v1/chat/completions",args.public_sources,output)
                (output/"turning-month.json").write_text(json.dumps(proof,ensure_ascii=False,indent=2)+"\n")
                browser.close()
                return
            if args.failure_only:
                out = folder / "failures"
                out.mkdir()
                failures = _failure_cases(browser,source,out,calls,endpoint+"/v1/chat/completions",args.public_sources,state)
                (output/"failures.json").write_text(json.dumps(failures,ensure_ascii=False,indent=2)+"\n")
                browser.close()
                return
            for width in ((args.width,) if args.width else WIDTHS):
                out = folder / str(width)
                out.mkdir()
                views[str(width)] = _main_case(browser,source,out,width,output,calls,
                    endpoint+"/v1/chat/completions",args.public_sources)
            out = folder / "back"
            out.mkdir()
            back = _main_case(browser,source,out,390,output,calls,endpoint+"/v1/chat/completions",
                              args.public_sources,back_only=True)
        result = {"chromium":browser.version,"source_commit":_source_revision(source),
                  "source_dirty":_source_dirty(source),
                  "model_kind":"controlled local HTTP endpoint, software acceptance only", "j13_viewports":views,
                  "blind_back_workbench":back,"legacy":legacy,"endpoint_requests":calls}
        assert state["mode"] == "valid"
        (output/"browser.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
        browser.close()


if __name__ == "__main__":
    main()
