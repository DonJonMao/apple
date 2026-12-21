"""Business time, integrity and freshness use the same issued observations."""
import json
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.ui.phase4_report import _report_notices
from healthzip.workflows.muscle_judgment_reading import comparison_reading
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_muscle_judgment
from tests.integration.test_muscle_judgment_issuance import (
    _SIGNED_AT,
    CHEST,
    ZONE,
    _checked,
    _runtime,
)
from tests.integration.test_muscle_judgment_issuance import seeded as seeded
from tests.monthly_report_v3_fixture import append_monthly_v3_followup, seed_monthly_v3
from tests.muscle_judgment_fixture import report_clock


@pytest.mark.parametrize("reverse", [False, True])
def test_retroactive_order_before_model_transport(seeded, reverse):
    database, knowledge, _ = seeded
    calls = []

    def adapter(_endpoint, _config, request, _timeout):
        calls.append(json.loads(request["messages"][1]["content"])["case"].get("prior_judgment"))
        return _checked(request)

    weeks = ["2026-11-16", "2026-11-23"]
    if reverse:
        weeks.reverse()
    with closing(Repository(database)) as repo:
        for day, week in enumerate(weeks, 1):
            cutoff = f"2026-12-{day:02}T12:00:00+08:00"
            token = _SIGNED_AT.set(cutoff)
            try:
                report = create_report(repo, dict(cutoff_time=cutoff, timezone=ZONE), period="week",
                                       week_start=week, judgment_request=_runtime(adapter),
                                       knowledge_root=knowledge)
            finally:
                _SIGNED_AT.reset(token)
            judgment = read_muscle_judgment(repo, report, CHEST)
            assert judgment["status"] == "completed"
            if day == 1:
                first = report["report_id"]
        assert len(calls) == 2 and calls[0] is None
        assert (calls[1] is None) == reverse
        assert judgment["prior_report_id"] == (None if reverse else first)
        if not reverse:
            assert weeks[0] in comparison_reading(judgment)


@pytest.mark.parametrize("damage", ["markdown", "reading_ref", "member", None])
def test_cached_history_rechecks_parent_and_member(tmp_path, monkeypatch, damage):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "ledger.db")) as repo:
        seed = seed_monthly_v3(repo, with_plan=False)
        with report_clock(seed["analysis"]["cutoff_time"]):
            first = create_report(repo, seed["analysis"], period="month", report_month="2026-11")
        rid = first["report_id"]
        assert not list(_report_notices(repo, load_report(repo, rid)))
        append_monthly_v3_followup(repo, bench=10)
        assert any("已有更新" in s for s in _report_notices(repo, load_report(repo, rid)))

        def later():
            doc = create_report(repo, {**seed["analysis"], "cutoff_time": "2026-12-03T00:00:00+08:00"},
                                period="month", report_month="2026-12")
            summary = doc["multi_period"]["observation_summary"]
            assert summary["actions"] and load_report(repo, doc["report_id"])["markdown"] == doc["markdown"]
            return {a["prior_observation"]["source_id"] for a in summary["actions"]
                    if a.get("prior_observation")}, doc

        assert later()[0] == {rid}
        if damage == "markdown":
            repo.conn.execute("UPDATE joint_period_report SET markdown=markdown||'!' WHERE report_id=?", (rid,))
        elif damage:
            manifest = json.loads(repo.one("SELECT payload_json FROM joint_period_report WHERE report_id=?", (rid,))[0])
            key = (manifest["reading_ref"] if damage == "reading_ref" else
                   manifest["observation_index"]["entries"][0]["details_ref"]["$frozen_object"])
            repo.conn.execute("UPDATE report_content_object SET payload_json=payload_json||' ' WHERE object_id=?", (key,))
        repo.conn.commit()
        sources, new = later()
        assert sources == (set() if damage else {rid})
        assert ("未通过核验" in new["markdown"]) == bool(damage)
