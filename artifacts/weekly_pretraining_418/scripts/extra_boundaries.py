"""Replay an unfinished visit across a year and reject mismatched job ownership."""
import json
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory

from healthzip.db.repository import Repository
from healthzip.ui import report_jobs
from tests.integration.test_monthly_reader_routes import wait_for_report
from tests.integration.test_weekly_counterexamples import _bench, _full
from tests.weekly_fixture import ZONE
from tools.weekly_replay import issue

result = {"synthetic_only": True, "external_requests": 0, "jobs": {}}
with TemporaryDirectory() as directory, chdir(directory):
    database = Path(directory) / "boundary.db"
    with closing(Repository(database)) as repo:
        records = _bench(repo, [("2026-12-31T18:00", 10), ("2027-01-01T18:00", 8)])
        cutoff = "2027-01-01T18:10:00+08:00"
        signed = issue(repo, {"timezone": ZONE, "cutoff_time": cutoff})
        s = _full(repo, signed)
        assert s["coverage"]["sessions"] == 2 and s["coverage"]["recorded_work_sets"] == 2
        assert "2026-12-31" in s["brief"]["finding"] and "2027-01-01" in s["brief"]["finding"]
        assert "10→8" in s["brief"]["finding"]
        assert {x["set_uuid"] for x in records} == {p["id"] for p in s["records"]}
        result.update(brief=s["brief"], period=s["period_label"], coverage=s["coverage"], id=signed["report_id"])
    other = Path(directory) / "other.db"
    with closing(Repository(other)):
        pass
    for count in (4, 8, 52):
        opts = dict(timezone_name=ZONE, period="week", context_id=None, display_count=count, week_start="2026-12-28")
        key = report_jobs.submit_report(database, **opts, cutoff_time=cutoff, revision={})
        assert wait_for_report(database, key, None)["status"] == "ready"
        report_jobs._OWNERS.pop(key, None)
        scope = report_jobs.request_scope(**opts)
        checks = {}
        for name, args in (("valid", {}), ("authority", {"judgment_authority": "revoked"}),
                           ("db", {"database": other})):
            call = {"database": database, "request_scope": scope, **args}
            checks[name] = report_jobs.poll_report(key, **call)["status"]
        for field, value in (("display_count", 3), ("context_id", "other"), ("timezone_name", "UTC"),
                             ("week_start", "2026-12-21"), ("plan_session_id", "other")):
            changed = report_jobs.request_scope(**{**opts, field: value})
            checks[field] = report_jobs.poll_report(key, database=database, request_scope=changed)["status"]
        assert all(status == ("ready" if test == "valid" else "expired") for test, status in checks.items())
        result["jobs"][count] = checks
print(json.dumps(result, ensure_ascii=False, indent=2))
