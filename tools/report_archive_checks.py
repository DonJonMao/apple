"""Check historical synthetic replays and time issuance on separate SQLite backups.

Use only the six generated kit directories and the monthly_report_v3_scale output.
Run once with the baseline on PYTHONPATH and once with the updated code.
"""
import argparse
import hashlib
import json
import sqlite3
import statistics
import tempfile
import time
from collections import Counter
from contextlib import closing
from pathlib import Path

from healthzip.analytics.cache import clear
from healthzip.db.repository import Repository
from healthzip.workflows.period_report import REPORT_VERSION, create_report, load_report
from healthzip.workflows.report_catalog import report_finding_links, trajectory_page
from healthzip.workflows.report_objects import audit_bundle, read_multi_period, reconstruct_report

BATCHES = {"40": 40, "18": 18, "28": 28, "45": 45, "48": 48, "matrix": 56}
OLD = "joint-period-report-4.29.2"


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def replay_database(folder):
    if (folder / "body.json").is_file():
        return folder / "records.db"
    return folder / ".local/healthzip.sqlite3"


def archive(root, expected_version=OLD):
    """Read real old receipts. No calls to the report builder or migrations."""
    view, graph = {OLD: ("report-reading-view-18", "working-set-graph-9"),
                   "joint-period-report-4.30.0": ("report-reading-view-19", "working-set-graph-10"),
                   "joint-period-report-4.30.1": ("report-reading-view-19", "working-set-graph-10"),
                   "joint-period-report-4.31.0": ("report-reading-view-19", "working-set-graph-10")}[expected_version]
    rows = []
    counts = Counter()
    for name, expected in BATCHES.items():
        cases = sorted((root / name).rglob("month.md"))
        assert len(cases) == expected
        for md in cases:
            folder = md.parent
            db = replay_database(folder)
            key = str(folder.relative_to(root))
            raw = md.read_bytes()
            summary = read(folder / "body.json")["summary"] if name == "18" else read(folder / "summary.json")
            before = digest(db.read_bytes())
            with closing(Repository(db, read_only=True)) as repo:
                repo.conn.execute("PRAGMA query_only=ON")
                rid, saved, text = repo.one("SELECT report_id,payload_json,markdown FROM joint_period_report")
                manifest = json.loads(saved)
                assert manifest["version"] == expected_version and text.encode() == raw
                preview = load_report(repo, rid)
                detail = load_report(repo, rid, include_details=True)
                for report in (preview, detail):
                    assert report["version"] == expected_version and report["report_id"] == rid
                    assert report["content_signature"] == manifest["content_signature"]
                    assert report["markdown"].encode() == raw
                assert detail["multi_period"]["observation_summary"] == summary
                assert preview["multi_period"]["observation_summary"]["evidence"] == summary["evidence"]
                assert preview["reading_view"]["version"] == view
                assert summary["graph"]["version"] == graph
                links = report_finding_links(repo, preview)
                assert links == preview["finding_links"]
                directory = trajectory_page(repo, rid)
                bundle = audit_bundle(repo, rid)
                assert reconstruct_report(bundle) == detail
                assert repo.conn.total_changes == 0
                rows.append(dict(case=key, report_id=rid, markdown_sha256=digest(raw),
                                 content_signature=manifest["content_signature"], database_sha256=before,
                                 links=len(links), series=directory["total"], objects=len(bundle["content_objects"])))
                counts[name] += 1
            assert digest(db.read_bytes()) == before, key
        print("checked", name, counts[name], flush=True)
    assert counts == BATCHES
    return dict(generated_with=expected_version, opened_with=REPORT_VERSION, batches=counts, count=len(rows),
                read_only=True, reissued=0, rows=rows)


def check_graph(conn, doc, expected):
    """Reconcile the full six-month graph and its separate November denominator."""
    # The scale fixture omits ROM every eleventh historical session.
    # Those rows have no confirmed reference series. This exclusion must
    # never apply to November's actual work, including its unknowns.
    originals = {
        uid: (revision, date)
        for uid, revision, date, rom in conn.execute("""SELECT set_uuid,revision,set_date,
            json_extract(condition_json,'$.rom_protocol') FROM strength_set
            WHERE set_type='work' AND completion_state='completed' AND deleted_at IS NULL
            AND set_date >= '2026-06-01' AND set_date < '2026-12-01'""")
        if date >= "2026-11-01" or rom
    }
    summary = doc["multi_period"]["observation_summary"]
    marks = summary["graph"]["marks"]
    assert {i: (p["revision"], p["date"]) for i, p in marks.items()} == originals
    month = {i: rev for i, (rev, date) in originals.items() if date.startswith("2026-11")}
    assert len(month) == summary["record_count"] == summary["coverage"]["recorded_work_sets"] == expected
    return {i: rev for i, (rev, date) in originals.items()}


def measure(source, scenario, expected, days):
    def timed(fn, target):
        start = time.monotonic()
        result = fn()
        target.append(round(time.monotonic() - start, 6))
        return result

    timings = {"cold": [], "hot": [], "reopen": []}
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as src:
        if scenario == "targets":
            assert src.execute("SELECT file_sha256 FROM import_batch").fetchall() == [
                ("synthetic-personal-two-years-27112026",)
            ]
        else:
            assert src.execute("SELECT count(*) FROM strength_set").fetchone()[0] == expected
            assert src.execute("SELECT json_extract(payload_json,'$.version') FROM joint_period_report").fetchone()[0] == OLD
        for _ in range(3):
            with tempfile.TemporaryDirectory() as temp:
                db = Path(temp) / "trial.db"
                with closing(sqlite3.connect(db)) as dest:
                    src.backup(dest)
                clear()
                with closing(Repository(db)) as repo:
                    args = {"timezone": "Asia/Shanghai", "cutoff_time": days, "selection_context": {}}
                    steps = []

                    def publish():
                        steps.clear()
                        return create_report(repo, args, period="month", report_month="2026-11",
                                             knowledge_root=db.parent / "absent", progress=steps.append)

                    first = timed(publish, timings["cold"])
                    assert "复用已核对的报告内容" not in steps
                    marks = check_graph(src, first, expected)
                    ids = {first["report_id"]}
                    for _ in range(8):
                        hot = timed(publish, timings["hot"])
                        assert "复用已核对的报告内容" in steps
                        assert hot["content_signature"] == first["content_signature"]
                        assert hot["report_id"] not in ids
                        ids.add(hot["report_id"])
                        opened = timed(lambda: load_report(repo, first["report_id"]), timings["reopen"])
                        assert opened["markdown"] == first["markdown"] == hot["markdown"]
                    # After all timed calls, verify even unqualified historical
                    # sets against the separate frozen detailed inventory.
                    if len(timings["cold"]) == 3:
                        source_work = dict(src.execute("""SELECT set_uuid,revision FROM strength_set
                            WHERE set_type='work' AND completion_state='completed' AND deleted_at IS NULL
                            AND set_date >= '2026-06-01' AND set_date < '2026-12-01'"""))
                        detail = read_multi_period(repo, first, fields=("raw_training_records",))
                        saved = {r["set_uuid"]: r["revision"] for r in detail["raw_training_records"]}
                        assert source_work.items() <= saved.items()
                print(scenario, timings["cold"][-1], flush=True)
    return dict(work_sets=expected, prior_marks=len(marks) - expected, markdown_bytes=len(first["markdown"].encode()),
                detailed_work_sets=len(source_work), unplotted_history=len(source_work) - len(marks),
                seconds={kind: dict(n=len(values), raw=values, median=statistics.median(values),
                                    maximum=max(values), **({"p95": sorted(values)[22]} if len(values) == 24 else {}))
                         for kind, values in timings.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replay", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--from-version", choices=[OLD, "joint-period-report-4.30.0", "joint-period-report-4.30.1", "joint-period-report-4.31.0"], default=OLD)
    parser.add_argument("--benchmark", type=Path, help="Generated 966-work-set synthetic database")
    args = parser.parse_args()
    if not __debug__ or args.output.exists():
        raise ValueError("Use normal Python and a new output file")
    if args.benchmark:
        cutoff = "2026-12-02T12:00:00+08:00"
        cases = [("split", replay_database(args.replay / "40/split"), 132, cutoff),
                 ("row_cost_split", replay_database(args.replay / "48/row_cost_split"), 136, cutoff),
                 ("targets", args.benchmark, 966, "2026-12-01T00:00:00+08:00")]
        result = dict(version=REPORT_VERSION, synthetic_only=True, scope="service",
                      cold="fresh SQLite backup and cleared analytics cache, same process",
                      trials={s: measure(db, s, size, at) for s, db, size, at in cases})
    else:
        result = archive(args.replay, args.from_version)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
