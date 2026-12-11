"""Per-process pytest node receipts used by monthly_pytest_shards.py only."""
from __future__ import annotations

import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic

_STATE = {}
_PATH = None
_EVENTS = None
_CHECKPOINT = 0.0


def _now():
    return datetime.now(timezone.utc).isoformat()


def node_outcome(reports):
    outcomes = [item["outcome"] for item in reports]
    if "failed" in outcomes:
        return "failed"
    if "skipped" in outcomes:
        return "skipped"
    if any(item["when"] == "call" and item["outcome"] == "passed" for item in reports):
        return "passed"
    return "incomplete"


def _persist():
    global _CHECKPOINT
    if _PATH is None:
        return
    _STATE["node_outcomes"] = {node: node_outcome(reports) for node, reports in _STATE["reports"].items()}
    _STATE["outcome_counts"] = dict(Counter(_STATE["node_outcomes"].values()))
    temporary = _PATH.with_suffix(".writing")
    temporary.write_text(json.dumps(_STATE, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(_PATH)
    _CHECKPOINT = monotonic()


def _event(kind, **fields):
    if _EVENTS is not None:
        _EVENTS.write(json.dumps({"kind": kind, "at": _now(), **fields}, ensure_ascii=False) + "\n")
        _EVENTS.flush()


def pytest_configure(config):
    global _STATE, _PATH, _EVENTS
    _PATH = Path(os.environ["HEALTHZIP_PYTEST_RECEIPT"])
    _PATH.parent.mkdir(parents=True, exist_ok=True)
    _EVENTS = _PATH.with_suffix(".events.jsonl").open("x", encoding="utf-8")
    _STATE = {"version": "monthly-pytest-node-receipt-1", "pid": os.getpid(),
              "started_at": _now(), "finished_at": None, "exitstatus": None,
              "collect_only": bool(config.option.collectonly), "collected_nodeids": [],
              "executed_nodeids": [], "finished_nodeids": [], "reports": {},
              "collection_reports": []}
    _event("configure", collect_only=_STATE["collect_only"])
    _persist()


def pytest_collectreport(report):
    if report.outcome in {"failed", "skipped"}:
        _STATE["collection_reports"].append({"nodeid": report.nodeid, "outcome": report.outcome,
                                             "longrepr": str(report.longrepr)})
        _event("collection_report", **_STATE["collection_reports"][-1])


def pytest_collection_finish(session):
    _STATE["collected_nodeids"] = [item.nodeid for item in session.items]
    _event("collection_finished", count=len(session.items))
    _persist()


def pytest_runtest_logstart(nodeid, location):
    _STATE["executed_nodeids"].append(nodeid)
    _event("node_started", nodeid=nodeid, location=list(location))


def pytest_runtest_logreport(report):
    item = {"when": report.when, "outcome": report.outcome, "duration_seconds": report.duration}
    if hasattr(report, "wasxfail"):
        item["wasxfail"] = str(report.wasxfail)
    if report.outcome != "passed":
        item["longrepr"] = str(report.longrepr)
    _STATE["reports"].setdefault(report.nodeid, []).append(item)
    _event("phase_report", nodeid=report.nodeid, **item)
    if report.failed:
        _persist()


def pytest_runtest_logfinish(nodeid, location):
    _STATE["finished_nodeids"].append(nodeid)
    _event("node_finished", nodeid=nodeid)
    if monotonic() - _CHECKPOINT > 2:
        _persist()


def pytest_sessionfinish(session, exitstatus):
    _STATE.update(finished_at=_now(), exitstatus=int(exitstatus),
                  pytest_testscollected=session.testscollected, pytest_testsfailed=session.testsfailed)
    _persist()
    _event("session_finished", exitstatus=int(exitstatus))


def pytest_unconfigure(config):
    global _EVENTS
    if _EVENTS is not None:
        _EVENTS.close()
        _EVENTS = None
