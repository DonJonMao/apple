"""Exercise the production services with an independently varied multi-set history."""

from copy import deepcopy
from datetime import datetime, timedelta
from unittest.mock import patch

from healthzip.training.service import TrainingService
from tests import decision_fixture_421 as journey
from tests.report_fixture_421 import BENCH, FLY, INCLINE, issue, training_clock


def prepare(repo, publications=("week", "month"), *, past_start=True, day="2026-12-05"):
    spec = journey.inputs("A")
    spec["history"] = []
    spec["publications"] = publications
    for date, first, last in ((3, 7, 10), (9, 8, 9), (15, 9, 9), (21, 10, 8), (27, 12, 7)):
        spec["history"].append(
            dict(
                day=f"2026-11-{date:02}",
                sleep=None,
                sets={
                    exercise: [dict(reps=v, rir=2) for v in values]
                    for exercise, values in (
                        (BENCH, (first, 9, last)),
                        (INCLINE, (10,)),
                        (FLY, (11,)),
                    )
                },
            )
        )
    spec["plan"][0]["targets"]["sets"] *= 3
    edit = TrainingService.edit_set

    def record(self, uid, fields, *args, **kwargs):
        actual = deepcopy(fields)
        if not past_start:
            actual.pop("started_at", None)
        return edit(self, uid, actual, *args, **kwargs)

    with (
        patch.object(journey, "START", day + "T17:00:00+08:00"),
        patch.object(journey, "inputs", return_value=spec),
        patch.object(TrainingService, "edit_set", record),
    ):
        return journey.build(repo, "A", issue=False)


def save(repo, pack, *, current_start=False, last=6, rest=None, edit=None):
    service = TrainingService(repo)
    day = pack["session"]["started_at"][:10]
    old = pack["records"]["2026-11-27"][2]
    if edit:
        with training_clock(day + "T17:10:00+08:00"):
            service.edit_set(old["set_uuid"], edit, base_revision=old["revision"])
    rows = []
    for j, n in enumerate([12] if last is None else [12, 9, last]):
        t = datetime.fromisoformat(f"{day}T17:{14 + 4 * j:02d}:00+08:00")
        actual = dict(
            completion_state="completed",
            load_value=60,
            load_unit="kg",
            reps=n,
            rir=2,
            ended_at=t.isoformat(),
        )
        if current_start:
            actual["started_at"] = (t - timedelta(seconds=40)).isoformat()
        if rest and j:
            actual.update(rest_recorded_s=rest, rest_recorded_method="manual")
        row = pack["session"]["exercises"][0]["sets"][j]
        with training_clock(t):
            rows.append(service.edit_set(row["set_uuid"], actual, base_revision=row["revision"]))
    with training_clock(day + "T17:35:00+08:00"):
        service.end_session(pack["session"]["id"])
    cutoff = datetime.fromisoformat(day + "T14:00:00+08:00") + timedelta(days=1)
    doc, summary = issue(repo, cutoff.isoformat())
    action = next(
        a
        for a in summary["actions"]
        if a["exercise_id"] == BENCH
        and a["set_position"] == 3
        and (not pack["reports"] or a.get("prior_observation"))
    )
    return dict(original=old, rows=rows, doc=doc, summary=summary, action=action)
