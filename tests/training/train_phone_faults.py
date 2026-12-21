"""Run from the repository with CHROME and PYTHONPATH=src:tests/training:. in a synthetic directory."""

import json
import os
import sys
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from mobile_acceptance import browser_profile
from mobile_matrix import TOKEN, baseline, button, check, connection, fill, receiver, snapshot, sync
from playwright.sync_api import expect, sync_playwright

from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.training.offline import recorder_html


def run(pw, out, case):
    out.mkdir(parents=True)
    os.environ["HOME"] = str(out / "home")
    db = out / "local.db"
    file = out / "offline.html"
    file.write_bytes(recorder_html())
    baseline(db)
    with closing(Repository(db)) as dbi:
        TrainingService(dbi).add_set(
            "x",
            {"load_value": 30, "load_unit": "kg", "completion_state": "completed", "reps": 6},
            set_id="sibling",
        )
    errors, requests = [], []

    def journal(req):
        if req.method == "POST":
            requests.append((urlsplit(req.url).path.rsplit("/", 1)[-1], req.post_data_json))

    def pending(p):
        return p.evaluate("JSON.parse(localStorage.getItem(KEY)).outbox")

    @contextmanager
    def opened(first=False):
        ctx = browser_profile(pw, profile)
        try:
            ctx.set_offline(not first)
            p = ctx.pages[0]
            p.set_default_timeout(10000)
            p.on("pageerror", lambda e: errors.append(str(e)))
            p.on("dialog", lambda d: d.accept())
            p.on("request", journal)
            p.goto(file.as_uri())
            expect(p.locator("#start")).to_be_enabled()
            if first:
                connection(p)
                p.locator("#base").fill(f"http://127.0.0.1:{port}")
                p.locator("#token").fill(TOKEN)
                p.locator("#connect").tap()
                expect(p.locator("#notice")).to_contain_text("已缓存")
                p.locator("#resume").select_option("s")
                p.locator("#openSession").tap()
                ctx.set_offline(True)
            yield p
        except Exception:
            snapshot(p, db, out, "failed")
            raise
        finally:
            (out / "requests.json").write_text(json.dumps(requests, ensure_ascii=False, indent=2))
            ctx.close()

    def connect(p):
        connection(p)
        p.locator("#connect").tap()
        p.wait_for_function("!operations")

    def row(p):
        return p.locator('section.set[data-set-id="r"]')

    with receiver(db) as port, TemporaryDirectory(dir=out) as profile:
        with opened(True) as p:
            if case in {"undo_received", "undo_queued"}:
                button(row(p), "删除（可撤销）").tap()
                (first,) = pending(p)
                assert first["operation"] == "delete_set" and first["arguments"]["set_id"] == "r"
                if case == "undo_queued":
                    button(row(p), "撤销删除").tap()
            elif case == "refresh":
                fill(p, 8)
                with closing(Repository(db)) as dbi:
                    TrainingService(dbi).edit_set("sibling", {"reps": 12}, base_revision=1)
                p.context.set_offline(False)
                sync(p)
                saved = snapshot(p, db, out, "conflict")
                identity = saved["queue"][0]["event_id"]
                with closing(Repository(db)) as dbi:
                    TrainingService(dbi).resolve_conflict(
                        saved["decisions"][0]["conflict_id"], choice="apply_proposed"
                    )
                check(db, [(1, 7, False), (3, 8, False)])
                p.route("**/v1/training/inspect", lambda route: route.abort(), times=1)
                connect(p)
                failed = snapshot(p, db, out, "failed-refresh")
                assert failed["decisions"] == saved["decisions"] and failed["queue"] == saved["queue"]
                assert requests[-1] == ("inspect", {"event_id": identity})
            else:
                with closing(Repository(db)) as dbi:
                    TrainingService(dbi).delete_set("r", base_revision=1, event_id="desktop")
            queue = pending(p)
            snapshot(p, db, out, "before-shutdown")
        with opened() as p:
            assert pending(p) == queue
            snapshot(p, db, out, "cold-open")
            p.context.set_offline(False)
            if case in {"undo_received", "undo_queued"}:
                if case == "undo_received":
                    sync(p)
                    check(db, [(2, 7, True), (1, 6, False)])
                    snapshot(p, db, out, "deleted")
                    button(row(p), "撤销删除").tap()
                undo = pending(p)[-1]
                assert undo["operation"] == "undo_event"
                assert undo["arguments"]["original_event_id"] == first["event_id"]
                sync(p)
                check(db, [(3, 7, False), (1, 6, False)])
                assert len(requests) == 2
                assert [req["events"][0]["event_id"] for _, req in requests] == [
                    first["event_id"],
                    undo["event_id"],
                ]
            elif case == "refresh":
                connect(p)
                assert requests[-1] == ("inspect", {"event_id": identity})
                assert [path for path, _ in requests] == ["events", "inspect", "inspect"]
                expect(p.locator("#conflicts")).to_contain_text("电脑端已确认 8 次")
                assert pending(p) == queue
                button(p, "按已确认的记录更新本机").tap()
                check(db, [(1, 7, False), (3, 8, False)])
            else:
                connect(p)
                check(db, [(2, 7, True), (1, 6, False)])
                assert not requests and not button(p, "撤销删除").count()
            final = snapshot(p, db, out, "settled")
            assert not final["decisions"] and not final["queue"] and not errors
            first_row, sibling = final["session"]["exercises"][0]["sets"]
            assert first_row["uuid"] == "r" and first_row["actual"]["reps"] == 7
            assert first_row["deleted"] == (case == "desktop")
            assert sibling["uuid"] == "sibling" and sibling["actual"]["reps"] == (8 if case == "refresh" else 6)
            # localStorage serializes objects as JSON. Playwright direct value transport turns
            # an undefined property into null, whereas JSON.stringify properly omits it.
            persisted = json.loads(p.evaluate("JSON.stringify(current())"))
        with opened() as p:
            snapshot(p, db, out, "cold-final")
            assert (
                json.loads(p.evaluate("JSON.stringify(current())")) == persisted and not pending(p) and not errors
            )
    return {
        "initial_queue": len(queue),
        "posted": [path for path, _ in requests],
        "cold_restarts": 2,
        "final_rows": [
            [r["uuid"], r["actual"]["reps"], r["revision"], r["deleted"]] for r in (first_row, sibling)
        ],
    }


if __name__ == "__main__":
    src = Path(sys.argv[1]).resolve()
    results = {}
    with sync_playwright() as pw:
        for case in sys.argv[2:] or ["undo_received", "undo_queued", "desktop", "refresh"]:
            results[case] = run(pw, src / case, case)
            print(case, results[case], flush=True)
            (src / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))
