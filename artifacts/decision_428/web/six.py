"""Additional unchanged-repetitions branch, entered through the real workbench."""

import json
import os
import sys
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from artifacts.decision_425.periods import build as f
from artifacts.decision_427.follow import quick
from artifacts.decision_427.web.browser import run


def record(browser, work):
    work.mkdir(parents=True)
    path = Path("artifacts/decision_427/input/cases.json")
    inputs = json.loads(path.read_text())["main"]["baseline"]
    previous = {}

    def setup(service):
        with patch.object(quick.flow, "inputs", return_value=inputs):
            data = quick.flow.build(service.repo, "A", issue=False)
        previous.update({item["report_id"]: item["markdown"] for item in data["reports"].values()})
        return data["session"]

    db = work / ".local/healthzip.sqlite3"
    with (
        TemporaryDirectory() as folder,
        quick.app(browser, Path(folder) / "six", 390, setup, quick.CHECK) as c,
    ):
        c.page.goto(c.base + "/?workspace=strength")
        c.wait(lambda: c.testid("continue-training").is_visible())
        c.click("open-session")
        c.status("ready")
        initial = c.active()
        before = f.independently(c.database)
        check = {}
        quick.landing(c, "record-next", "first", quick.expected(initial, 1, 1), check)
        assert check["first-target"] and check["first-visible"]
        receipts = []
        for i, n in enumerate([11, 8, 7, 6]):
            uid = quick.expected(initial, 1, i + 1)["set"]
            stamp = f"2026-12-05T17:{14 + 4 * i:02}:00+08:00"
            c.clock(stamp)
            c.fill_row(uid, load="60", quantity=str(n), rir="2")
            if i:
                c.row(uid).locator('[data-field="rest_recorded_s"]').fill("180")
            c.complete_row(uid)
            c.status("locked")
            row = quick.original(c.database, uid)
            assert row["revision"] == before[uid]["revision"] + 1
            assert row["reps"] == n and float(row["load_value"]) == 60 and row["rir"] == 2
            assert row["ended_at"] == stamp and not row["started_at"]
            assert row["rest_recorded_s"] == (180 if i else None)
            receipts.append(row)
        c.clock("2026-12-05T17:35:00+08:00")
        c.click("open-finish")
        c.click("confirm-end")
        c.wait(
            lambda: (
                c.service_read(lambda svc: svc.get_session(initial["id"]))["session_status"]
                == "completed"
            )
        )
        assert [quick.original(c.database, r["set_uuid"]) for r in receipts] == receipts
        raw = f.independently(c.database)
        assert {key for key, record in before.items() if raw[key] != record} == {
            r["set_uuid"] for r in receipts
        }
        assert not c.proof["errors"]
        quick.web.copy_database(c.database, db)
    f.save(work / "raw.json", raw)
    f.save(work / "saved.json", receipts)
    cutoff = "2026-12-06T14:00:00+08:00"
    with chdir(work), closing(f.Repository(db)) as repo:
        doc, summary = f.issue(repo, cutoff)
        graph = summary["graph"]
        refs = graph["scopes"][0]["action_refs"]
        assert [graph["marks"][i]["value"] for i in refs] == [6, 6]
        assert "记录值持平" in doc["markdown"]
        assert all(f.load_report(repo, rid)["markdown"] == text for rid, text in previous.items())
        (work / "week.md").write_text(doc["markdown"])
        f.save(work / "week.json", dict(report=doc["report_id"], cutoff=cutoff))


if __name__ == "__main__":
    source, output = [Path(x).resolve() for x in sys.argv[1:3]]
    with quick.sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["CHROME"])
        record(browser, source / "six")
        run(browser, source, output, "six", 390, "week")
        browser.close()
