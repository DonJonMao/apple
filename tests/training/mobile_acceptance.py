"""Independent browser restart, backlog performance and report acceptance.

For --mode perf run the same file twice with PYTHONPATH pointing exclusively
at the selected tree's src directory. Each iteration starts a fresh profile
and database. No persistent browser state is reused between samples.
"""

from __future__ import annotations

import argparse
import json
import os
import resource
import sqlite3
import statistics
import tempfile
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from mobile_matrix import (
    EXERCISE,
    TOKEN,
    button,
    check,
    connection,
    emit,
    fill,
    open_phone,
    receiver,
    snapshot,
    sync,
)
from playwright.sync_api import expect, sync_playwright

from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.training.offline import recorder_html


def browser_profile(pw, folder):
    return pw.chromium.launch_persistent_context(
        user_data_dir=folder,
        executable_path=os.environ["CHROME"],
        has_touch=True,
        is_mobile=True,
        timezone_id="Asia/Shanghai",
        viewport={"width": 390, "height": 844},
    )


def record(page, n):
    page.locator("#sessionName").fill(f"合成训练 {n}")
    page.locator("#start").tap()
    page.get_by_text("添加动作或自定义动作", exact=True).tap()
    page.get_by_label("搜索动作 / 别名").fill(EXERCISE)
    page.get_by_label("我确认上述重量口径").check()
    button(page, "加入本次训练").tap()
    fill(page, 7)
    page.evaluate("""()=>{
        const x=current().exercises[0];
        for(let i=1;i<49;i++){
          const r=addDraft(x);
          saveSet(x,r,{load_value:50,reps:7+i%6,completion_state:'completed'});
        }
        render();
    }""")
    button(page, "结束并保存反馈").tap()


def benchmark(pw, directory, count):
    directory.mkdir()
    db, file = directory / "receiver.db", directory / "recorder.html"
    os.environ["HOME"] = str(directory / "isolated-home")
    file.write_bytes(recorder_html())
    errors = []
    with tempfile.TemporaryDirectory(dir=directory) as profile:
        context = browser_profile(pw, profile)
        page = context.pages[0]
        page.on("pageerror", lambda e: errors.append(str(e)))
        with receiver(db) as port:
            page.goto(file.as_uri())
            connection(page)
            page.locator("#base").fill(f"http://127.0.0.1:{port}")
            page.locator("#token").fill(TOKEN)
            page.locator("#connect").tap()
            expect(page.locator("#notice")).to_contain_text("已缓存")
        context.set_offline(True)
        start = time.perf_counter()
        for n in range(count):
            record(page, n)
        recorded = time.perf_counter() - start
        queue = json.loads(page.evaluate("JSON.stringify(state.outbox)"))
        assert len(queue) == 101 * count
        cache = page.evaluate("new Blob([localStorage.getItem(KEY)]).size")
        page.screenshot(path=directory / "offline.png")
        context.close()
        start = time.perf_counter()
        context = browser_profile(pw, profile)
        page = context.pages[0]
        page.on("pageerror", lambda e: errors.append(str(e)))
        context.set_offline(True)
        page.goto(file.as_uri())
        expect(page.locator("#start")).to_be_enabled()
        assert json.loads(page.evaluate("JSON.stringify(state.outbox)")) == queue
        reopened = time.perf_counter() - start
        page.screenshot(path=directory / "cold-open.png")
        context.set_offline(False)
        with receiver(db) as port:
            connection(page)
            page.locator("#base").fill(f"http://127.0.0.1:{port}")
            started = time.perf_counter()
            sync(page)
            elapsed = time.perf_counter() - started
            local = page.evaluate(
                "({pending:state.outbox,conflicts:state.conflicts,sessions:state.sessions})"
            )
            page.screenshot(path=directory / "synchronized.png")
            assert not local["pending"] and not local["conflicts"]
            assert all(s["status"] == "completed" for s in local["sessions"])
        memory = page.evaluate("performance.memory?.usedJSHeapSize")
        context.close()
    assert not errors
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        events = conn.execute(
            "SELECT event_id FROM training_event WHERE status='applied'"
        ).fetchall()
        values = conn.execute(
            "SELECT x.set_uuid,x.revision,x.reps,x.load_value,x.load_unit,x.completion_state,s.session_status "
            "FROM strength_set x JOIN strength_session s ON x.session_id=s.id "
            "WHERE x.deleted_at IS NULL AND s.deleted_at IS NULL ORDER BY s.id,x.id"
        ).fetchall()
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert {e[0] for e in events}.issuperset(e["event_id"] for e in queue)
    assert len(set(x[0] for x in values)) == len(values) == count * 49
    assert [r[1:] for r in values] == [
        (2, 7 + i % 6, "50", "kg", "completed", "completed")
        for _ in range(count)
        for i in range(49)
    ]
    emit(directory / "trace.jsonl", queue=queue, events=events, actual=values)
    return dict(
        events=len(queue),
        rows=len(values),
        offline_s=recorded,
        cold_s=reopened,
        replay_s=elapsed,
        sqlite_bytes=db.stat().st_size,
        cache_bytes=cache,
        js_heap_bytes=memory,
        python_peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    )


def report_path(pw, directory):
    """A phone's stale edit must not silently revive a deleted observation."""
    from healthzip.workflows.period_report import create_report, load_report

    db = directory / "mobile-report.db"
    file = directory / "offline.html"
    file.write_bytes(recorder_html())
    log = directory / "combined.jsonl"
    clock = datetime.now(ZoneInfo("Asia/Shanghai"))
    started = clock.replace(day=1, hour=7, minute=1, second=0, microsecond=0)
    with closing(Repository(db)) as repo:
        svc = TrainingService(repo)
        svc.start_session("月报合成训练", session_id="s", started_at=started.isoformat())
        svc.add_exercise(
            "s",
            EXERCISE,
            {"load_basis": "external_total_kg", "load_basis_confirmed": True},
            session_exercise_id="x",
        )
        svc.add_set(
            "x",
            {
                "load_value": 50,
                "load_unit": "kg",
                "reps": 7,
                "completion_state": "completed",
                "started_at": started.replace(minute=3).isoformat(),
                "ended_at": started.replace(minute=4).isoformat(),
            },
            set_id="r",
        )
    browser = pw.chromium.launch(executable_path=os.environ["CHROME"])
    with receiver(db) as port:
        b = open_phone(browser, file, port, 390, log)
        b.context.set_offline(True)
        fill(b, 11)
        with closing(Repository(db)) as repo:
            TrainingService(repo).delete_set("r", base_revision=1, event_id="desktop-delete")
        b.context.set_offline(False)
        sync(b)
        assert snapshot(b, db, directory, "deleted")["decisions"][0]["action"] == "edit_set"
        expect(b.locator("#conflicts")).to_contain_text("该组在电脑端已删除")
        lost = []

        def lose(route):
            reply = route.fetch().json()
            lost.append(reply)
            route.abort()

        b.route("**/v1/training/events", lose, times=1)
        b.locator("#conflicts button").first.tap()
        b.wait_for_function("!syncing")
        assert (
            lost[0]["results"][0]["status"] == "applied"
            and not lost[0]["results"][0]["undo_target"]
        )
        emit(log, lost=lost)
        assert snapshot(b, db, directory, "lost")["queue"][0]["delivery"] == "unknown"
        check(db, [(2, 7, True)])
        with closing(Repository(db)) as repo:
            svc = TrainingService(repo)
            assert not svc.list_conflicts()
            svc.undo_event("desktop-delete", base_revision=2, event_id="desktop-undo")
            svc.end_session("s", ended_at=started.replace(minute=31).isoformat(), event_id="end")
    b.reload()
    with receiver(db) as port:
        connection(b)
        b.locator("#base").fill(f"http://127.0.0.1:{port}")
        sync(b)
        done = snapshot(b, db, directory, "reopened")
        assert not done["decisions"] and not done["queue"]
        row = done["session"]["exercises"][0]["sets"][0]
        assert not row["deleted"] and row["actual"]["reps"] == 7 and row["revision"] == 3
    browser.close()
    check(db, [(3, 7, False)])
    with closing(Repository(db)) as repo:
        analysis = {
            "cutoff_time": datetime.now(timezone.utc).isoformat(),
            "timezone": "Asia/Shanghai",
        }
        issued = create_report(
            repo,
            analysis,
            period="month",
            report_month=started.strftime("%Y-%m"),
            knowledge_root=directory / "absent",
            request_id="phone-review",
            include_details=True,
        )
        rows = issued["multi_period"]["raw_training_records"]
        emit(log, source=rows, report_id=issued["report_id"])
        assert [(row["set_uuid"], row["revision"], row["reps"]) for row in rows] == [("r", 3, 7)]
    with closing(Repository(db)) as repo:
        assert load_report(repo, issued["report_id"], include_details=True) == issued
    return {"reopened": True, "signed_rows": len(rows), "report_id": issued["report_id"]}


def relay(pw, directory):
    """Three independent phone stores inspect an unresolved edit and a deletion."""
    file = directory / "offline.html"
    file.write_bytes(recorder_html())
    browser = pw.chromium.launch(executable_path=os.environ["CHROME"])
    results = {}
    for name in ["edit", "delete", "original-keep"]:
        db = directory / (name + ".db")
        os.environ["HOME"] = str(directory / (name + "-home"))
        original = name == "original-keep"
        before = 7 if original else 8
        sessions, groups = (1, 1) if original else (5, 3)
        with closing(Repository(db)) as repo:
            svc = TrainingService(repo)
            for i in range(sessions):
                started = datetime.now(ZoneInfo("Asia/Shanghai")) - timedelta(days=sessions - i)
                sid = "s" if i == sessions - 1 else f"s{i}"
                svc.start_session("合成核对", session_id=sid, started_at=started.isoformat())
                svc.add_exercise(
                    sid,
                    EXERCISE,
                    {"load_basis": "external_total_kg", "load_basis_confirmed": True},
                    session_exercise_id=sid + "-x",
                )
                for k in range(groups):
                    svc.add_set(
                        sid + "-x",
                        {
                            "completion_state": "completed",
                            "reps": before,
                            "load_value": 50,
                            "load_unit": "kg",
                            "ended_at": (started + timedelta(minutes=3 * k + 3)).isoformat(),
                        },
                        set_id=sid + f"-r{k}",
                    )
                if sid != "s":
                    svc.end_session(sid, ended_at=(started + timedelta(minutes=18)).isoformat())
        log = directory / (name + ".jsonl")
        after = 12 if original else 9
        with receiver(db) as port:
            a, b = (open_phone(browser, file, port, width, log) for width in [1440, 390])
            b.context.set_offline(True)
            if name == "edit":
                fill(b, 5)
            else:
                button(b.locator("section.set").last, "删除（可撤销）").tap()
            fill(a, after)
            sync(a)
            b.context.set_offline(False)
            sync(b)
            preview = snapshot(b, db, directory, name + "-preview")
            assert len(preview["decisions"]) == 1
            c = open_phone(browser, file, port, 320, log)
            third = snapshot(c, db, directory, name + "-dispute")
            group = third["session"]["exercises"][0]["sets"][-1]
            assert group["disputed"] and not group["deleted"] and group["actual"]["reps"] == after
            disputed = c.locator("section.set").last
            expect(disputed).to_contain_text("不能当作确定实绩")
            assert not button(disputed, "复制为新组草稿").count()
            b.locator("#conflicts button").first.tap()
            b.wait_for_function("!syncing")
            check(db, [(1, before, False)] * (groups * sessions - 1) + [(2, after, False)])
            for index, page in enumerate((a, b, c)):
                connection(page)
                page.locator("#connect").tap()
                expect(page.locator("#notice")).to_contain_text("已缓存")
                page.wait_for_function("!current().exercises[0].sets.at(-1).disputed")
                final = snapshot(page, db, directory, name + "-resolved-" + str(index))
                group = final["session"]["exercises"][0]["sets"][-1]
                assert not final["queue"] and not final["decisions"]
                assert (
                    not group["disputed"]
                    and not group["deleted"]
                    and group["actual"]["reps"] == after
                )
                page.close()
        results[name] = {"rows": groups * sessions, "reps": after, "phones": 3}
    browser.close()
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mode", choices=["perf", "report", "relay"], default="perf")
    parser.add_argument("--repeat", type=int, default=3)
    args = parser.parse_args()
    directory = args.output.resolve()
    directory.mkdir(parents=True)
    results = {}
    with sync_playwright() as pw:
        if args.mode == "relay":
            results["relay"] = relay(pw, directory)
        elif args.mode == "report":
            results["report"] = report_path(pw, directory)
        else:
            for count in (1, 3):
                samples = []
                for i in range(args.repeat):
                    sample = benchmark(pw, directory / f"{count}-{i}", count)
                    samples.append(sample)
                    emit(directory / "performance.jsonl", **sample)
                    print(sample, flush=True)
                results[str(101 * count)] = {
                    key: statistics.median(r[key] for r in samples) for key in samples[0]
                }
    (directory / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
