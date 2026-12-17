"""Run explicitly with pytest. The local response fixture makes no network call."""

from contextlib import closing

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.report_objects import read_multi_period
from tests.integration.test_muscle_judgment_issuance import (
    _checked,
    _make_report,
    _runtime,
)
from tests.integration.test_muscle_judgment_issuance import (
    seeded as seeded,
)
from tests.muscle_judgment_fixture import PULLDOWN, _condition, training_clock


def test_optional_interpretation_keeps_unassigned_sets_out_of_muscle_packets(seeded):
    database, _, _ = seeded
    with closing(Repository(database)) as repo, training_clock("2026-11-28T20:30:00+08:00"):
        service = TrainingService(repo)
        sid = service.start_session("未指定部位", started_at="2026-11-28T20:00:00+08:00")["id"]
        instance = service.add_exercise(sid, PULLDOWN, _condition(PULLDOWN), populate_sets=False)
        row = service.add_set(
            instance["id"],
            dict(
                completion_state="completed",
                set_type="work",
                reps=9,
                load_unit="level",
                load_value=6,
                started_at="2026-11-28T20:01:00+08:00",
                ended_at="2026-11-28T20:01:40+08:00",
                quality_status="acceptable",
                rir=2,
                pain_flag=False,
            ),
        )
        service.end_session(sid, ended_at="2026-11-28T20:03:00+08:00")
    uid = row["set_uuid"]
    calls = []

    def local(_endpoint, _config, body, _timeout):
        calls.append(body)
        return _checked(body)

    offline, _ = _make_report(seeded, None, period="month", identity="optional-off")
    enabled, result = _make_report(seeded, _runtime(local), period="month", identity="optional-on")
    assert len(calls) == 1 and result["status"] == "completed"
    assert uid not in str(calls) and PULLDOWN not in str(calls)
    assert uid not in {p["id"] for p in result["input_record_refs"].values()}
    with closing(Repository(database)) as repo:
        left, right = [
            read_multi_period(repo, r, fields=("observation_summary",))["observation_summary"]
            for r in (offline, enabled)
        ]
    for key in ("coverage", "records", "body_review", "evidence", "graph", "overview", "brief"):
        assert left[key] == right[key], key
    assert uid in left["graph"]["marks"]
    for scope in left["graph"]["scopes"]:
        assert (uid in {ref for r in scope["rows"] for ref in r["refs"]}) == (
            scope["target_id"] is None
        )
