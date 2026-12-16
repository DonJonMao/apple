"""Read isolated signed menu runs and compare each linked mark with a fresh SQL connection."""

import json
import sqlite3
import sys
from contextlib import chdir, closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import monthly_report_v3_browser as web
from journey import issue

from artifacts.decision_425.periods.build import independently
from healthzip.db.repository import Repository
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_objects import read_multi_period


def read(p):
    return json.loads(p.read_text())


def snapshot(doc):
    return {k: doc[k] for k in ("report_id", "cutoff_time", "period", "version")} | dict(
        sha256=sha256(doc["markdown"].encode()).hexdigest()
    )


def verify(db, uid, expected):
    with closing(Repository(db)) as repo:
        doc = load_report(repo, uid)
        summary = read_multi_period(repo, doc, fields=("observation_summary",))[
            "observation_summary"
        ]
        if expected:
            assert doc["markdown"].encode() == expected.read_bytes()
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as c:
        c.row_factory = sqlite3.Row
        rows = {r["set_uuid"]: dict(r) for r in c.execute("select * from strength_set")}
    marks = summary["graph"]["marks"]
    assert all(uid in doc["markdown"] for uid in marks)
    for key, p in marks.items():
        r = rows[key]
        assert (
            r["revision"],
            r["session_id"],
            r["session_exercise_id"],
            r["reps"],
            r["ended_at"],
            r["set_number"],
            float(r["load_value"]),
            r["rest_recorded_s"],
        ) == (
            p["revision"],
            p["session_id"],
            p["session_exercise_id"],
            p["value"],
            p["occurred_at"],
            p["set_position"],
            p["load_value"],
            p["rest_seconds"],
        )
    return doc, summary


def main(base, dest, old):
    dest.mkdir(parents=True, exist_ok=False)
    results = {}
    for name, last in [("eight", 8), ("five", 5), ("early", None)]:
        folder = base / "pages" / name / "week-390-menu"
        session = read(base / "quick" / name / "quick.json")
        report = read(folder / "result.json")
        assert not session["errors"] and all(session["checks"].values()) and not report["errors"]
        assert [r["reps"] for r in session["rows"]] == ([11] if last is None else [11, 8, 7, last])
        with TemporaryDirectory() as tmp, chdir(tmp):
            db = Path(tmp) / ".local/healthzip.sqlite3"
            web.copy_database(folder / "signed.sqlite3", db)
            original = independently(db)
            weeks, sw = verify(db, report["id"], folder / "download.md")
            mid = issue(db, dest, name, "2026-12-06T14:10:00+08:00", monthly=True)
            month, sm = verify(db, mid, None)
            assert independently(db) == original
            (dest / (name + "-month.md")).write_bytes(month["markdown"].encode())
            (dest / (name + "-week.json")).write_text(json.dumps(sw, ensure_ascii=False))
            graphs = sw["graph"]["scopes"]
            focus = graphs[0].get("followup_focus") or {}
            assert focus["before"] == 6 and focus["after"] == last and focus["position"] == 4
            assert set(focus["refs"]) == {r[0] for r in report["dialogs"][0]["refs"]}
            actions = []
            for s in (sw, sm):
                a = next(
                    (
                        a
                        for a in s["actions"]
                        if "平板" in a["exercise"]
                        and a["set_position"] == 4
                        and a.get("prior_observation")
                    ),
                    None,
                )
                if not a:
                    assert old
                    continue
                prior = a["prior_observation"]
                observed = a.get("followup") or prior
                if not old:
                    assert set(src["kind"] for src in prior["sources"]) == {"week", "month"}
                    if last is not None:
                        assert observed["history"][-1]["value"] == last
                        assert observed["history"][-1]["id"] == session["rows"][-1]["set_uuid"]
                        assert ("记录值增加 2 次" if last == 8 else "记录值减少 1 次") in s[
                            "brief"
                        ]["finding"]
                    else:
                        assert not observed.get("history") and a["status"] == "awaiting_observation"
                actions.append(dict(status=a["status"], prior=prior, followup=a.get("followup")))
            results[name] = dict(
                week=snapshot(weeks),
                month=snapshot(month),
                focus=focus,
                detail=actions,
                rows=session["rows"],
                n=len(original),
            )
    (dest / "receipts.json").write_text(json.dumps(results, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), "--before" in sys.argv)
