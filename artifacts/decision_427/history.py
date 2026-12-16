"""Read pre-existing, synthetic frozen reports only, using disposable copies."""

import json
import shutil
import sqlite3
import sys
from contextlib import chdir, closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from healthzip.analytics.cache import clear
from healthzip.db.repository import Repository
from healthzip.workflows.period_report import create_report, load_report


def archives(root):
    for version in range(417, 424):
        for name in ("W02", "M01", "ordinary"):
            yield version, root / f"hz424/sealed-{version}/{name}.sqlite3"
    for version, name in [
        (424, "hz425/base1/tie"),
        (425, "hz425/release1/tie"),
        (426, "hz426/end/final/both_up"),
    ]:
        yield version, root / name / ".local/healthzip.sqlite3"


def audit(path, version):
    wal = Path(str(path) + "-wal")
    assert path.exists() and (not wal.exists() or wal.stat().st_size == 0)
    with TemporaryDirectory() as temp, chdir(temp):
        copy = Path(temp) / "archive.db"
        shutil.copyfile(path, copy)
        with closing(sqlite3.connect(copy)) as c:
            entries = c.execute(
                "select report_id,payload_json,markdown from joint_period_report order by report_id"
            ).fetchall()
        assert entries
        with closing(Repository(copy)) as repo:
            writes = repo.conn.total_changes
            for uid, payload, md in entries:
                stored = json.loads(payload)
                assert stored["version"].startswith(f"joint-period-report-4.{version - 400}.")
                for full in [False, True, False]:
                    doc = load_report(repo, uid, include_details=full)
                    assert (
                        doc["report_id"] == uid
                        and doc["version"] == stored["version"]
                        and doc["markdown"].encode() == md.encode()
                    )
                yield dict(
                    version=doc["version"],
                    kind=doc["period"],
                    id=uid,
                    sha256=sha256(md.encode()).hexdigest(),
                    bytes=len(md.encode()),
                )
            assert repo.conn.total_changes == writes
            assert entries == [
                tuple(r)
                for r in repo.conn.execute(
                    "select report_id,payload_json,markdown from joint_period_report order by report_id"
                )
            ]


def scale(folder, scenario, period):
    with TemporaryDirectory() as temp, chdir(temp):
        db = Path(temp) / "scale.db"
        shutil.copyfile(folder / (scenario + ".sqlite3"), db)
        target = scenario == "targets"
        with closing(Repository(db)) as repo:
            assert (
                repo.one("select file_sha256 from import_batch")[0]
                == "synthetic-personal-two-years-27112026"
            )
            instant = "2026-12-01T00:00:00+08:00" if target else "2026-11-22T00:00:00+08:00"
            options = (
                dict(report_month="2026-11")
                if period == "month"
                else dict(week_start="2026-11-23" if target else "2026-11-16")
            )
            start = perf_counter()
            report = create_report(
                repo,
                dict(cutoff_time=instant, timezone="Asia/Shanghai", selection_context={}),
                period=period,
                knowledge_root=Path(temp) / "absent",
                **options,
            )
            generation = perf_counter() - start
        clear()
        with closing(Repository(db)) as repo:
            writes = repo.conn.total_changes
            reopen, encode = [], []
            digest = sha256(report["markdown"].encode()).hexdigest()
            for _ in range(31):
                start = perf_counter()
                doc = load_report(repo, report["report_id"])
                reopen.append(perf_counter() - start)
                start = perf_counter()
                encoded = doc["markdown"].encode()
                encode.append(perf_counter() - start)
                assert sha256(encoded).hexdigest() == digest
            assert repo.conn.total_changes == writes
            p95 = sorted(reopen[1:])[28]
            print(scenario, period, generation, reopen[0], p95, flush=True)
            return dict(
                scenario=scenario,
                period=period,
                version=doc["version"],
                samples=repo.one("select count(*) from health_sample")[0],
                sets=repo.one("select count(*) from strength_set")[0],
                sha256=digest,
                bytes=len(encoded),
                generation=generation,
                first=reopen[0],
                hot=reopen[1:],
                p95=p95,
                encode=encode,
                passed=reopen[0] <= 3 and p95 <= 1,
            )


if __name__ == "__main__":
    mode, source, out = sys.argv[1:]
    folder = Path(source).resolve()
    output = Path(out).resolve()
    if mode == "archive":
        result = [row for version, path in archives(folder) for row in audit(path, version)]
    elif mode == "scale":
        result = [scale(folder, s, p) for s in ["personal", "targets"] for p in ["week", "month"]]
    else:
        raise ValueError(mode)
    output.write_text(json.dumps(result, indent=1) + "\n")
    assert result and all(row.get("passed", True) for row in result)
    print(len(result))
