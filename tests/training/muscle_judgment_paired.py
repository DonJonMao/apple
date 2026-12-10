"""Preregistered same-plan exercise-choice experiment through Chromium and the training ledger."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
from contextlib import closing, nullcontext
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from muscle_judgment_browser import (
    FIXTURE_MODEL,
    REPORT_CONTROL,
    ROOT,
    BrowserCheck,
    _clock_script,
    _consent,
    _download,
    _endpoint,
    _nav,
    _report_evidence,
    _source_dirty,
    _source_revision,
    _start_and_time,
    isolated_app,
)
from phase4_reaudit_browser import open_report
from phase4_report_browser import choose, generate_report
from playwright.sync_api import expect, sync_playwright

from healthzip.ai.client import AIConfig
from healthzip.ai.client import _endpoint as chat_completions
from healthzip.db.repository import Repository
from healthzip.science.contracts import canonical_hash, instant
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_objects import read_muscle_judgment
from tests.muscle_judgment_fixture import (
    BENCH,
    CHEST,
    EQUIPMENT,
    FLY,
    INCLINE,
    ZONE,
    _items,
    training_clock,
)
from tests.muscle_judgment_public_fixture import seed_public_judgment_knowledge
from tests.muscle_judgment_selection_fixture import controlled_selection_response
from tests.sleep_strength_fixture import import_sleep

TEMPLATE = "synthetic-judgment-chest"
COMMON_CUTOFF = "2026-11-23T23:59:59+08:00"
NEXT_CUTOFF = "2026-12-04T17:00:00+08:00"
ORIGINAL_ORDER = (BENCH, INCLINE, FLY)
SHIFTED_ORDER = (BENCH, FLY, INCLINE)
COMMON = (("2026-11-02", ORIGINAL_ORDER, 10, 10), ("2026-11-09", ORIGINAL_ORDER, 10, 10),
          ("2026-11-16", SHIFTED_ORDER, 10, 8), ("2026-11-23", SHIFTED_ORDER, 10, 8))
A = (("2026-11-26", SHIFTED_ORDER, 10, 8), ("2026-11-30", ORIGINAL_ORDER, 10, 8),
     ("2026-12-03", ORIGINAL_ORDER, 10, 7))
B = (("2026-11-26", SHIFTED_ORDER, 9, 8), ("2026-11-30", ORIGINAL_ORDER, 8, 10),
     ("2026-12-03", ORIGINAL_ORDER, 7, 10))
EQUIVOCAL = (("2026-11-26", SHIFTED_ORDER, 10, 8), ("2026-11-30", ORIGINAL_ORDER, 9, 9),
             ("2026-12-03", ORIGINAL_ORDER, 9, 9))
LANES = {"A": (A, INCLINE), "B": (B, BENCH), "order-only": (B, BENCH), "equivocal": (EQUIVOCAL, None),
         "body-only": (A, None)}


def _write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, sort_keys=False, indent=2) + "\n", encoding="utf-8")


def _read_trace(trace):
    return [json.loads(line) for line in trace.read_text().splitlines()]


def _save_sessions(repo, sessions, *, timings=None):
    """Record identical planned slots and actual sequence via the normal session/set APIs."""
    service = TrainingService(repo)
    saved = {}
    for day, order, bench, incline in sessions:
        start = datetime.fromisoformat(day + "T18:00:00+08:00")
        values = {BENCH: bench, INCLINE: incline, FLY: 12}
        import_sleep(repo, start, 450)
        with training_clock(start) as clock:
            session = service.start_session(template_id=TEMPLATE, started_at=start.isoformat(),
                                            event_id=f"paired-session-{day}")
            instances = {row["catalog_id"]: row for row in session["exercises"]}
            if order != ORIGINAL_ORDER:
                clock[0] = start + timedelta(seconds=30)
                session = service.reorder_exercises(session["id"], [instances[key]["id"] for key in order],
                                                    base_revision=session["revision"], event_id=f"paired-order-{day}")
                instances = {row["catalog_id"]: row for row in session["exercises"]}
            for position, exercise in enumerate(order):
                draft, = instances[exercise]["sets"]
                began = start + timedelta(seconds=180 + 220 * position)
                clock[0] = began + timedelta(seconds=40)
                _, _, _, unit, load = EQUIPMENT[exercise]
                save_started = perf_counter()
                row = service.edit_set(
                    draft["set_uuid"],
                    {"set_type": "work", "completion_state": "completed", "started_at": began.isoformat(),
                     "ended_at": clock[0].isoformat(), "load_value": load, "load_unit": unit, "reps": values[exercise],
                     "rir": 2, "rest_recorded_s": 180, "rest_recorded_method": "stopwatch",
                     "quality_status": "acceptable", "pain_flag": False},
                    base_revision=draft["revision"], event_id=f"paired-actual-{day}-{exercise}",
                )
                if timings is not None:
                    timings.append(round(perf_counter() - save_started, 4))
                saved[day, exercise] = {field: row.get(field) for field in (
                    "set_uuid", "revision", "session_id", "session_exercise_id", "completion_state", "planned",
                    "set_type", "set_number", "condition", "started_at", "ended_at", "available_at", "reps", "rir",
                    "load_value", "load_unit", "rest_recorded_s", "rest_recorded_method", "quality_status", "pain_flag",
                )} | {"exercise": exercise, "date": day, "actual_position": position + 1,
                      "previous_completed_work_sets": position, "template_position": ORIGINAL_ORDER.index(exercise) + 1}
            clock[0] = start + timedelta(minutes=25)
            service.end_session(session["id"], ended_at=clock[0].isoformat(), event_id=f"paired-end-{day}")
    return list(saved.values())


def _seed(repo):
    with training_clock("2026-10-01T00:00:00+08:00"):
        service = TrainingService(repo)
        for exercise in ORIGINAL_ORDER:
            name, kind, *_ = EQUIPMENT[exercise]
            service.create_equipment(name, kind, equipment_id=name, event_id=f"paired-equipment-{name}")
        template = service.create_template("胸部计划", _items(ORIGINAL_ORDER, CHEST, representative=None),
                                           template_id=TEMPLATE, template_goals={"muscle_target_ids": [CHEST]})
    actuals = _save_sessions(repo, COMMON)
    return {"template_sha256": canonical_hash(template["items"]), "originals": actuals}


def _backup(database, copies):
    with closing(sqlite3.connect(database)) as sealed:
        for target in copies:
            target.parent.mkdir(parents=True)
            with closing(sqlite3.connect(target)) as copy:
                sealed.backup(copy)


def _bind_knowledge(database, knowledge):
    database.parent.mkdir(parents=True, exist_ok=True)
    (database.parent / "knowledge").symlink_to(knowledge, target_is_directory=True)


def _sandbox_request(browser, base, width):
    context = browser.new_context(viewport={"width": width, "height": 844}, accept_downloads=True)
    context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
    return context


def _source_identity(judgment, attempt):
    local = (judgment.get("audit") or {}).get("supplied_sources", ())
    wire = (attempt or {}).get("paired_manifest", {}).get("ordered_sources", ())
    assert len(local) == len(wire), (len(local), len(wire))
    assert [row["text_hash"] for row in local] == [row["span_text_sha256"] for row in wire]
    return [{**outbound, **{key: issued[key] for key in ("source_id", "source_version_id", "span_id", "study_id")},
             "purpose_grant_sha256": canonical_hash(issued["grant_id"]), "issued_supplied_hash": issued["supplied_hash"]}
            for issued, outbound in zip(local, wire, strict=True)]


def _first_action(attempt):
    try:
        observation = json.loads(attempt["response_text"])["observe"]
        if not isinstance(observation, dict):
            return None
        options = attempt["paired_manifest"].get("observation_options", {})
        if "choice" not in observation:
            return {"primary": observation, "alternative": observation.get("alternative")}
        return {role: {"alias": alias, **options.get(alias, {})} if alias else None
                for role, alias in (("primary", observation.get("choice")), ("alternative", observation.get("alternative")))}
    except (KeyError, ValueError, TypeError):
        return None


def _run_common(browser, folder, database, trace, output, width, timeout, period, *, controlled_prior=False):
    clock, wrapper = _clock_script(ROOT, folder, trace=trace, paired=True, controlled_prior=controlled_prior)
    clock.write_text(COMMON_CUTOFF)
    with isolated_app(ROOT, folder, script=wrapper) as base, _sandbox_request(browser, base, width) as context:
        page = context.new_page()
        _consent(page, base)
        _nav(page, width, "复盘")
        choose(page, "本周" if period == "week" else "本月", name="复盘范围")
        started = perf_counter()
        try:
            identity = generate_report(page, REPORT_CONTROL, period, ready_timeout=int((timeout + 45) * 1000))
        except Exception:
            (output / "common-browser-error.txt").write_text(page.locator("body").inner_text())
            raise
        elapsed = round(perf_counter() - started, 3)
        with closing(Repository(database)) as repo:
            report = load_report(repo, identity)
            judgment = read_muscle_judgment(repo, report, CHEST)
        download = _download(page, report, current=True)
        (output / f"common-{period}.md").write_bytes(report["markdown"].encode())
        attempts = _read_trace(trace)
        assert len(attempts) == 1, attempts
        attempt, = attempts
        reading = None
        if judgment["status"] == "completed":
            originals = judgment["personal_refs"]
            original = max(originals.values(), key=lambda row: row.get("date") or "")
            reading = _report_evidence(page, base, original["id"], judgment)
    return report, {"id": identity, "judgment": judgment, "download": download, "elapsed": elapsed,
                    "first_response": attempt, "first_action": _first_action(attempt), "reading": reading,
                    "sources": _source_identity(judgment, attempt)}


def _plan_digest(session):
    return canonical_hash({"goals": (session.get("plan_snapshot") or {}).get("template_goals"),
                           "actions": [{"exercise": row["catalog_id"], "condition": row["condition"],
                                        "position": row["position"], "targets": row["planned"],
                                        "groups": [group["planned"] for group in row["sets"]]}
                                       for row in session["exercises"]]})


def _reading(check, judgment, actuals):
    panel = check.testid("muscle-judgment")
    expect(panel).to_be_visible()
    reading = {"text": panel.inner_text(), "priority": None, "opened_originals": [], "opened_method_span_ids": []}
    if judgment["status"] != "completed":
        return reading
    step = judgment["next_step"]
    priority = check.testid("muscle-judgment-priority")
    expect(priority).to_be_visible()
    assert step["condition"].rstrip("。") in priority.inner_text()
    reading["priority"] = priority.inner_text()
    if previous := judgment.get("monthly_action_followup"):
        source_link = priority.get_by_role("link", name="打开原月报", exact=True)
        expect(source_link).to_be_visible()
        link = urlsplit(source_link.get_attribute("href"))
        assert parse_qs(link.query) == {"workspace": ["review"], "report": [previous["report_id"]]}
        reading["linked_monthly_report"] = previous["report_id"]
    current = {row["set_uuid"] for row in actuals}
    chosen = step["exercise"]["exercise_id"]
    decisive = [ref for ref in step.get("reason_records", ()) if judgment["personal_refs"][ref]["id"] in current]
    if decisive:
        ref = decisive[-1]
        original_id = judgment["personal_refs"][ref]["id"]
        priority.get_by_text("定位行动原组", exact=True).click()
        button = priority.locator(f'button[data-id$="-{ref}"]')
        expect(button).to_have_count(1)
        button.click()
        linked = panel.locator(f'[data-record-ref="{original_id}"]')
        expect(linked.get_by_text("原记录", exact=False)).to_be_visible()
        reading["linked_action_original"] = original_id
    original_heading = panel.get_by_text("依据哪些训练", exact=True)
    if not original_heading.evaluate("(element) => element.parentElement.open"):
        original_heading.click()
    originals = [row for row in judgment["personal_refs"].values() if row.get("id") in current]
    for row in originals:
        locator = panel.locator(f'[data-record-ref="{row["id"]}"]')
        expect(locator).to_have_count(1)
        if not locator.evaluate("(element) => element.open"):
            locator.locator("summary").click()
        expect(locator.get_by_text(f'原记录 {row["id"]} · 修订 {row["revision"]}', exact=False)).to_be_visible()
        reading["opened_originals"].append(row["id"])
    if step.get("reason_sources"):
        priority.get_by_role("button", name="核对观察方法", exact=True).first.click()
        ref = step["reason_sources"][0]
        linked = panel.locator(f'details[id$="-{ref}"][data-testid="muscle-judgment-source"]')
        expect(linked.locator("p.helper")).to_be_visible()
        reading["linked_action_method"] = judgment["source_refs"][ref]["span_id"]
    method_heading = panel.get_by_text("知识库如何帮助判断", exact=True)
    if not method_heading.evaluate("(element) => element.parentElement.open"):
        method_heading.click()
    for method in judgment["methods"]:
        source = judgment["source_refs"][method["source"]]
        locator = panel.locator(f'details[id$="-{method["source"]}"][data-testid="muscle-judgment-source"]')
        if not locator.evaluate("(element) => element.open"):
            locator.locator("summary").click()
        expect(locator.locator("p.helper")).to_be_visible()
        assert "当前许可限制" not in locator.inner_text()
        reading["opened_method_span_ids"].append(source["span_id"])
    reading["chosen_action"] = chosen
    return reading


def _run_lane(browser, folder, database, trace, output, width, timeout, *, lane, report, actuals):
    clock, wrapper = _clock_script(ROOT, folder, trace=trace, paired=True, reorder_records=lane == "order-only")
    clock.write_text(NEXT_CUTOFF)
    with isolated_app(ROOT, folder, script=wrapper) as base, _sandbox_request(browser, base, width) as context:
        page = context.new_page()
        _consent(page, base)
        _nav(page, width, "训练")
        check = BrowserCheck(page, database, output)
        session, review, timings = _start_and_time(check, TEMPLATE, ready_timeout=int((timeout + 40) * 1000))
        judgment, = review["muscle_judgments"]
        attempt, = _read_trace(trace)
        issued_trace = trace.read_bytes()
        result = {"width_px": width, "review_id": review["review_id"], "cutoff": review["cutoff_time"],
                  "judgment": judgment, "first_response": attempt, "plan_sha256": _plan_digest(session),
                  "first_action": _first_action(attempt),
                  "sources": _source_identity(judgment, attempt), "new_originals": actuals, **timings}
        _write(output / f"{lane}.json", result)
        primary = _reading(check, judgment, actuals)
        (output / f"{lane}-pretraining.txt").write_text(primary["text"] + "\n", encoding="utf-8")
        result["primary_reading"] = primary
        other = 390 if width == 1440 else 1440
        page.set_viewport_size({"width": other, "height": 844})
        assert check.testid("session-review").get_attribute("data-review-id") == review["review_id"]
        # Read after a real remount so viewport controls and disclosures are exercised independently.
        page.reload()
        check.wait(lambda: check.testid("session-review").get_attribute("data-review-id") == review["review_id"],
                   "same frozen session review")
        replay = _reading(check, judgment, actuals)
        assert replay["priority"] == primary["priority"]
        with context.new_page() as reader:
            reader.set_viewport_size({"width": other, "height": 844})
            open_report(reader, base, {"id": report["report_id"]})
            downloaded = _download(reader, report)
        assert trace.read_bytes() == issued_trace
        result["replay"] = {"width_px": other, "review_id": review["review_id"], "reading": replay,
                            "common_report_download": downloaded, "model_calls": 0}
    return result


def _compare(result):
    a, b = (result["lanes"][key] for key in ("A", "B"))
    af, bf = [x["first_response"]["paired_manifest"] for x in (a, b)]
    common = result["common"]
    firsts = [x["first_response"] for x in (a, b)]
    assert instant(a["cutoff"]) == instant(b["cutoff"]) == instant(NEXT_CUTOFF)
    assert a["sources"] == b["sources"] and len(a["sources"]) >= 2
    assert a["plan_sha256"] == b["plan_sha256"] and af["plan_sha256"] == bf["plan_sha256"]
    assert {x["system_sha256"] for x in firsts} == {firsts[0]["system_sha256"]}
    assert {x["model"] for x in firsts} == {firsts[0]["model"]} and firsts[0]["wire_sha256"] != firsts[1]["wire_sha256"]
    assert firsts[0]["temperature"] == firsts[1]["temperature"]
    assert a["judgment"]["audit"]["model"] == b["judgment"]["audit"]["model"]
    for key in ("response_format", "max_tokens", "seed_in_request", "days_to_cutoff", "outcomes", "prior"):
        assert af[key] == bf[key], key
    assert af["prior"] is not None and af["prior"]["direction"] == common["judgment"]["direction"]
    for row, facts in ((a, af), (b, bf)):
        assert facts["candidate_count"] == 0
        assert facts["actions_in_request"] == af["actions_in_request"]
        planned_names = {facts["actions_in_request"][ref] for ref in facts["actions_in_schema"]}
        assert any("平板卧推" in name for name in planned_names) and any("上斜" in name for name in planned_names)
        assert row["replay"]["common_report_download"] == common["download"]
        assert row["saving_model_calls"] == 0
        assert row["judgment"].get("prior_report_id") == common["id"]
        if row["judgment"]["status"] == "completed":
            raw = json.loads(row["first_response"]["response_text"])
            step = row["judgment"]["next_step"]
            observe = raw["observe"]
            first_action = (facts["choice_action_bindings"][observe["choice"]] if "choice" in observe
                            else observe["action_ref"])
            assert first_action == step["action_ref"]
            assert facts["actions_in_request"][step["action_ref"]] == step["exercise"]["exercise"]
            if result["prior_period"] == "month":
                assert row["judgment"]["monthly_action_followup"]["report_id"] == common["id"]
                assert "打开原月报" in row["primary_reading"]["priority"]
    new_values = []
    for left, right in zip(a["new_originals"], b["new_originals"], strict=True):
        assert {key: value for key, value in left.items() if key != "reps"} == {
            key: value for key, value in right.items() if key != "reps"}, (left, right)
        if left["reps"] != right["reps"]:
            new_values.append({"date": left["date"], "exercise": left["exercise"], "id": left["set_uuid"],
                               "revision": left["revision"], "A_actual_reps": left["reps"], "B_actual_reps": right["reps"]})
    ab_changed = [key for key in af["case_section_sha256"] if af["case_section_sha256"][key] != bf["case_section_sha256"][key]]
    stable = {key: digest for key, digest in af["case_section_sha256"].items() if key not in ab_changed}
    findings = {"actual_fields_changed": ["reps"], "changed_actuals": new_values,
                "changed_wire_case_sections": ab_changed, "stable_wire_case_sha256": stable,
                "common_previous_id": common["id"], "independent_model_calls": [1, 1]}
    if other := result["lanes"].get("order-only"):
        manifest = other["first_response"]["paired_manifest"]
        findings["order_only"] = {"same_semantic_sections": manifest["case_section_sha256"] == bf["case_section_sha256"],
                                  "same_schema": manifest["schema_sha256"] == bf["schema_sha256"],
                                  "wire_record_order_changed": manifest["record_aliases"] == bf["record_aliases"][::-1],
                                  "same_action": bool(other.get("primary_reading", {}).get("chosen_action"))
                                                 and other["primary_reading"]["chosen_action"] ==
                                                 b.get("primary_reading", {}).get("chosen_action")}
    if body := result["lanes"].get("body-only"):
        body_manifest = body["first_response"]["paired_manifest"]
        assert a["new_originals"] == body["new_originals"]
        assert a["sources"] == body["sources"] and a["plan_sha256"] == body["plan_sha256"]
        assert body["replay"]["common_report_download"] == common["download"]
        body_sections = af["case_section_sha256"], body_manifest["case_section_sha256"]
        assert body_sections[0]["body"] != body_sections[1]["body"]
        assert body_sections[0]["records"] == body_sections[1]["records"]
        findings["body_only"] = {"changed_sleep_minutes": [450, 270],
                                 "changed_case_sections": [key for key in body_sections[0]
                                                           if body_sections[0][key] != body_sections[1][key]],
                                 "same_action": body.get("primary_reading", {}).get("chosen_action") ==
                                 a.get("primary_reading", {}).get("chosen_action")}
    findings["action_id_score"] = {lane: result["lanes"][lane].get("primary_reading", {}).get("chosen_action") == expected
                                   for lane, (_, expected) in LANES.items() if lane in result["lanes"] and expected}
    return findings


def _controlled(phase):
    def reply(body, mode):
        facts = json.loads(body["messages"][1]["content"])["case"]
        lane = phase[0]
        expected = LANES[lane][1] if lane in LANES else INCLINE
        fragment = ("上斜" if expected == INCLINE else "平板卧推") if expected else "上斜"
        action = next(ref for ref, plan in facts["action_options"].items() if fragment in facts["exercises"][plan["exercise"]])
        direction = "declining" if lane in LANES and lane != "equivocal" else "indeterminate"
        return json.dumps(controlled_selection_response(body, direction=direction, action=action, mode=mode), ensure_ascii=False)
    return reply


def _issue(args, config, output, phase):
    result = {"mode": "controlled" if args.controlled else "real loopback",
              "model": config.model, "source_commit": _source_revision(ROOT), "source_dirty": _source_dirty(ROOT),
              "local_weight_sha256": args.model_weight_sha256, "backend": args.backend,
              "timezone": ZONE, "common_cutoff": COMMON_CUTOFF, "next_cutoff": NEXT_CUTOFF, "prior_period": args.prior_period,
              "common_provider": "controlled" if args.controlled or args.controlled_prior else "real loopback",
              "authorized_uses": ["local", "model_input", "display", "export"], "lanes": {}}
    manifest = output / "paired.json"
    with TemporaryDirectory(prefix="healthzip-paired-browser-") as dirname, sync_playwright() as playwright:
        folder = Path(dirname)
        knowledge = folder / "publication-library"
        seed_public_judgment_knowledge(knowledge, endpoint=chat_completions(config.base_url), sources=args.public_sources)
        base = folder / "root"
        database = base / ".local" / "healthzip.sqlite3"
        _bind_knowledge(database, knowledge)
        with closing(Repository(database)) as repo:
            result["common_seed"] = _seed(repo)
        trace = output / "common-first-response.jsonl"
        trace.touch(exist_ok=False)
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        result["chromium"] = browser.version
        with browser:
            report, result["common"] = _run_common(browser, base, database, trace, output, args.width,
                                                   config.timeout_seconds, args.prior_period, controlled_prior=args.controlled_prior)
            _write(manifest, result)
            if (common := result["common"]["judgment"])["status"] != "completed":
                raise RuntimeError(f"Common judgment unavailable ({common.get('reason_code')}). See {manifest}.")
            included = {"A", "B"} | ({"order-only", "equivocal"} if args.controls else set())
            if args.body_control:
                included.add("body-only")
            paths = {key: folder / str(index) for index, key in enumerate(LANES) if key in included}
            clones = {key: leaf / ".local" / "healthzip.sqlite3" for key, leaf in paths.items()}
            _backup(database, clones.values())
            for key, clone in clones.items():
                phase[0] = key
                _bind_knowledge(clone, knowledge)
                followup_trace = output / f"{key}-first-response.jsonl"
                followup_trace.touch(exist_ok=False)
                savings = []
                with closing(Repository(clone)) as repo:
                    reopened = load_report(repo, report["report_id"])
                    assert reopened["markdown"].encode() == report["markdown"].encode()
                    actuals = _save_sessions(repo, LANES[key][0], timings=savings)
                    import_sleep(repo, datetime.fromisoformat(NEXT_CUTOFF), 270 if key == "body-only" else 450)
                assert followup_trace.stat().st_size == 0
                row = _run_lane(browser, paths[key], clone, followup_trace, output, args.width, config.timeout_seconds,
                                lane=key, report=report, actuals=actuals)
                row["saving_model_calls"] = 0
                row["training_save_seconds"] = savings
                result["lanes"][key] = row
                _write(manifest, result)
    result["pair_checks"] = _compare(result)
    _write(manifest, result)
    print(json.dumps({"model_kind": result["mode"], "score": result["pair_checks"]["action_id_score"],
                      "receipt": str(manifest)}, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--public-sources", type=Path, required=True)
    parser.add_argument("--width", type=int, choices=(390, 1440), default=1440)
    parser.add_argument("--prior-period", choices=("week", "month"), default="week")
    parser.add_argument("--controlled", action="store_true")
    parser.add_argument("--controlled-prior", action="store_true", help="Issue a fixed controlled baseline before real A/B calls")
    parser.add_argument("--controls", action="store_true", help="Also send the input-order and ambiguous counterfactual")
    parser.add_argument("--body-control", action="store_true", help="Also change only the final pretraining sleep record")
    parser.add_argument("--model-weight-sha256")
    parser.add_argument("--backend", help="Version and fixed decoding configuration of the dedicated loopback model")
    args = parser.parse_args()
    config = None if args.controlled else AIConfig.from_env()
    if not args.controlled and (not config or not config.muscle_judgment_selection
                                or urlsplit(config.base_url).hostname != "127.0.0.1"
                                or not args.model_weight_sha256 or not args.backend):
        parser.error("Configure a dedicated IPv4 loopback model in selection mode and supply its backend and weights hash")
    args.output.mkdir(parents=True, mode=0o700)
    phase = ["common"]
    environment = {"TZ": ZONE, "HEALTHZIP_AI_MUSCLE_JUDGMENT_SCHEMA": "selection",
                   "HEALTHZIP_AI_ALLOW_SENSITIVE": "0", "no_proxy": "127.0.0.1,localhost,::1"}
    with (_endpoint(_controlled(phase)) if args.controlled else nullcontext((None, None, None))) as (endpoint, _, _):
        if args.controlled:
            environment.update(HEALTHZIP_AI_API_KEY="controlled-synthetic", HEALTHZIP_AI_BASE_URL=endpoint,
                               HEALTHZIP_AI_MODEL=FIXTURE_MODEL, HEALTHZIP_AI_TIMEOUT_SECONDS="20")
        with patch.dict(os.environ, environment):
            _issue(args, AIConfig.from_env(), args.output, phase)


if __name__ == "__main__":
    main()
