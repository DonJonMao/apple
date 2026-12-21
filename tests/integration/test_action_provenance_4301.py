"""Next-step links have to support the actual instruction, not an earlier selection."""

import json
import sqlite3
from contextlib import closing

import pytest

from tests.integration.test_highlight_scope_4292 import sign as sign
from tests.muscle_judgment_fixture import BENCH, FLY, INCLINE, ROW


def originals():
    with closing(sqlite3.connect("file:cases.db?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        return [
            dict(r)
            for r in db.execute(
                "SELECT * FROM strength_set WHERE completion_state='completed' "
                "AND set_type='work' AND deleted_at IS NULL ORDER BY ended_at"
            )
        ]


def checks(summary):
    doc = summary["month_document"]
    return [
        (p["text"], doc["facts"][p["fact_id"]]) for p in doc["layout"]["action"] if p["fact_id"]
    ]


@pytest.mark.parametrize("exercise,load", [(BENCH, 60), (ROW, 7)])
def test_two_visits_link_only_the_recorded_rest(sign, exercise, load):
    s, _, _ = sign(
        [(day, [(exercise, load, [8, 8], 2, rest)]) for day, rest in [(3, 180), (10, 240)]]
    )
    raw = originals()
    second = [r for r in raw if r["set_number"] == 2]
    assert len(raw) == 4 and [r["rest_recorded_s"] for r in second] == [180, 240]
    wanted = [r["set_uuid"] for r in second]
    (entry,) = checks(s)
    assert "第 2 组" in entry[0] and "180→240" in entry[0]
    assert entry[1]["refs"] == wanted
    assert s["overview"]["action_refs"] == wanted
    assert s["graph"]["scopes"][0]["action_refs"] == wanted


@pytest.mark.parametrize("aux", [False, True])
def test_condition_windows_stay_separate_even_when_another_lift_drops(sign, aux):
    days = []
    for i, day in enumerate([2, 9, 16, 23]):
        tasks = [(BENCH, 55, [9] * 4, 3 - i, 120 + i * 30)]
        if aux:
            tasks.append((INCLINE, 20, [10, 10, 10 - int(i == 3)]))
        days.append((day, tasks))
    s, _, _ = sign(days)
    raw = originals()
    expected = {}
    for slot in range(2, 5):
        ids = [r["set_uuid"] for r in raw if r["exercise_id"] == BENCH and r["set_number"] == slot]
        expected[slot, "180→210"] = ids[-2:]
        expected[slot, "3→2→1→0"] = ids
    entries = checks(s)
    assert len(entries) == len(expected), s["brief"]["action"]
    for (slot, values), ids in expected.items():
        (fact,) = [f for t, f in entries if f"第 {slot} 组" in t and values in t]
        assert fact["subjects"] == [BENCH] and fact["refs"] == ids
    assert set(s["overview"]["action_refs"]) == {i for ids in expected.values() for i in ids}


def test_another_exercise_does_not_take_over_the_only_changed_rest(sign):
    s, _, _ = sign(
        [
            (d, [(INCLINE, 18, [9, 9, 9], 2, rest), (FLY, 4, [12])])
            for d, rest in [(4, 135), (12, 210)]
        ]
    )
    raw = originals()
    expected = [
        [r["set_uuid"] for r in raw if r["exercise_id"] == INCLINE and r["set_number"] == slot]
        for slot in (2, 3)
    ]
    assert "135→210" in s["brief"]["action"]
    assert sorted(f["refs"] for _, f in checks(s)) == sorted(expected)


def test_correlated_faults_cannot_be_signed_even_when_every_address_agrees(sign, monkeypatch):
    from copy import deepcopy

    from healthzip.workflows import monthly_facts

    freeze = monthly_facts.freeze_document
    drafts = []

    def capture(s, multi, calendar):
        drafts.append((deepcopy(s), multi, calendar))
        freeze(s, multi, calendar)

    monkeypatch.setattr(monthly_facts, "freeze_document", capture)
    good, _, _ = sign(
        [
            (d, [(BENCH, 52, [9] * 3, 2, rest), (INCLINE, 16, [10] * 3)])
            for d, rest in [(6, 125), (18, 200)]
        ]
    )
    base, multi, calendar = drafts.pop()
    assert "document_seal" not in base and "month_document" not in base
    raw = originals()

    def slot(exercise, n):
        return [r["set_uuid"] for r in raw if r["exercise_id"] == exercise and r["set_number"] == n]

    original = slot(BENCH, 2)
    assert [f["refs"] for _, f in checks(good)] == [original, slot(BENCH, 3)]
    monthly_facts.validate_document(good)

    def inject(reason, change):
        draft = deepcopy(base)
        first = draft["next_checks"][0]
        tr = first["tracks"][0]
        (scope,) = draft["graph"]["scopes"]
        records = {r["id"]: r for r in draft["records"]}
        change(tr, first, records, draft["graph"])
        # Rebuild even the compatibility exports. Move the evidence to a new index,
        # so failures cannot be caused by a stale index, count or prior seal.
        claim = next(c for c in draft["brief_claims"] if c["role"] == "action")
        idx = claim["evidence"][0]
        evidence = draft["evidence"]
        old = evidence[idx]
        new = dict(old, text=first["text"], refs=tr["refs"], series_id=tr["series_id"])
        claim.update(text=first["text"], evidence=[len(evidence)], series_ids=[tr["series_id"]])
        draft["brief_links"]["action"][0] = len(evidence)
        evidence.append(new)
        action = "".join(p["text"] for p in draft["next_checks"])
        scope["checks"] = draft["next_checks"]
        scope["guide"]["next"] = draft["brief"]["action"] = action
        members = list(
            dict.fromkeys(u for p in draft["next_checks"] for t in p["tracks"] for u in t["refs"])
        )
        draft["overview"]["action_refs"] = scope["action_refs"] = members
        with pytest.raises(ValueError, match=reason):
            freeze(draft, multi, calendar)
        assert "month_document" not in draft and "document_seal" not in draft

    def substitute(ids, *, full=False):
        def change(t, part, records, scope):
            t.update(
                refs=ids,
                **{
                    k: [records[u][col] for u in ids]
                    for k, col in (
                        ("revisions", "revision"),
                        ("instances", "session_exercise_id"),
                        ("dates", "date"),
                    )
                },
            )
            if full:
                p = records[ids[0]]
                t.update(
                    position=p["set_position"],
                    exercise_id=p["exercise_id"],
                    series_id=p["series_id"],
                )

        return change

    inject("action_position", substitute(slot(BENCH, 1)))
    inject("action_exercise", substitute(slot(INCLINE, 2)))
    # Another perfectly valid rest comparison with the very same numbers.
    inject("action_wording", substitute(slot(BENCH, 3), full=True))
    inject("action_window", substitute(original[:-1]))
    inject("action_window", substitute(original[::-1]))
    inject("action_revisions", lambda t, *_: t["revisions"].__setitem__(-1, 1))
    inject("action_dates", lambda t, *_: t["dates"].reverse())
    inject("action_instances", lambda t, *_: t["instances"].reverse())
    inject("action_values", lambda t, p, *_: p["values"].update(sequence=[125, 190]))
    inject("action_values", lambda t, p, *_: p["values"].update(methods=["manual", "timer"]))
    inject("action_wording", lambda t, p, *_: p.update(text=p["text"].replace("200", "240")))
    inject(
        "monthly_fact_mark",
        lambda t, p, r, graph: graph["marks"][original[-1]].update(rest_seconds=190),
    )

    def planned(t, part, records, scope):
        records[original[0]].update(
            rest_seconds=180, rest_recorded_method="manual", rest_planned=180
        )
        part["values"]["sequence"][0] = 180
        part["text"] = part["text"].replace("125", "180")

    inject("source_rest_seconds", planned)
    # Rejection leaves the actual rows and the accepted projection usable.
    assert originals() == raw
    freeze(deepcopy(base), multi, calendar)
    monthly_facts.validate_document(good)


@pytest.mark.parametrize(
    "case", ["only_one", "different", "missing", "restored", "limited", "multi"]
)
def test_changed_slot_selection_uses_actual_recorded_endpoints(sign, monkeypatch, case):
    from healthzip.training.service import TrainingService

    series = (
        [(121, 120), (155, 120), (121, 120)]
        if case == "restored"
        else [(121, 120), (121, 120), (155, 170 if case == "different" else 120)]
    )
    values = iter(v for day in series for v in day)
    edit = TrainingService.edit_set

    def record(service, uid, data, **kw):
        if "rest_recorded_s" in data:
            rest = next(values)
            data = dict(data, rest_recorded_s=rest)
            if case == "missing":
                data.pop("rest_recorded_s")
                data.pop("rest_recorded_method")
        return edit(service, uid, data, **kw)

    monkeypatch.setattr(TrainingService, "edit_set", record)
    days = [(day, [(ROW, 7, [11] * 3)]) for day in (2, 13, 22)]
    if case == "multi":
        for day, tasks in days:
            tasks.append((FLY, 4, [9]))
    s, _, _ = sign(days, limited=(22, ROW) if case == "limited" else None)
    raw = originals()
    scope = next(g for g in s["graph"]["scopes"] if g["rows"][0]["exercise_id"] == ROW)
    doc = s["month_document"]
    rest = [
        doc["facts"][p["fact_id"]]
        for p in scope["check_layout"]
        if p["fact_id"] and doc["facts"][p["fact_id"]]["sources"]["kind"] == "rest_seconds"
    ]
    if case == "limited":
        assert not rest and "不适" in s["brief"]["action"] + s["brief"]["safety"]
        return
    if case == "missing":
        assert not rest and all(r["rest_recorded_s"] is None for r in raw)
        return
    slots = (2, 3) if case == "different" else (2,)
    assert len(rest) == len(slots)
    for n, fact in zip(slots, rest, strict=True):
        expected = [r for r in raw if r["exercise_id"] == ROW and r["set_number"] == n][-2:]
        assert fact["refs"] == [r["set_uuid"] for r in expected]
        assert fact["values"]["sequence"] == [r["rest_recorded_s"] for r in expected]
        assert fact["values"]["sequence"] == [d[n - 2] for d in series[-2:]]


@pytest.mark.parametrize("variant", ["repeat", "different_device", "auxiliary_order"])
def test_execution_never_bridges_distinct_instances_or_devices(sign, monkeypatch, variant):
    from healthzip.training.service import TrainingService

    original = TrainingService.add_exercise

    def add(service, sid, exercise, condition, *args, **kw):
        if exercise == INCLINE and variant == "different_device":
            if not calls:
                service.create_equipment(
                    "另一套哑铃", condition["equipment_type"], equipment_id="another"
                )
            else:
                condition = dict(condition, equipment_instance_id="another")
            calls.append(sid)
        return original(service, sid, exercise, condition, *args, **kw)

    calls = []
    monkeypatch.setattr(TrainingService, "add_exercise", add)
    days = []
    for day, seconds in ((5, 130), (19, 205)):
        tasks = [(INCLINE, 15, [11, 11], 2, seconds)]
        if variant == "repeat":
            tasks.append((INCLINE, 15, [9, 9], 2, seconds + 25))
        if variant == "auxiliary_order":
            others = [(BENCH, 45, [9]), (FLY, 3, [10])]
            tasks.extend(others if day == 5 else reversed(others))
        days.append((day, tasks))
    s, _, _ = sign(days)
    raw = originals()
    links = [f for _, f in checks(s) if f["sources"]["kind"] == "rest_seconds"]
    if variant == "auxiliary_order":
        assert [f["refs"] for f in links] == [[r["set_uuid"] for r in raw if r["set_number"] == 2]]
    else:
        assert not links
        assert len({r["session_exercise_id"] for r in raw}) == (4 if variant == "repeat" else 2)
        if variant == "different_device":
            assert len({json.loads(r["condition_json"])["equipment_instance_id"] for r in raw}) == 2


def test_bad_action_aborts_real_issue_then_same_request_can_retry(sign, monkeypatch, tmp_path):
    from unittest.mock import patch

    from healthzip.db.repository import Repository
    from healthzip.workflows import monthly_facts
    from healthzip.workflows.period_report import create_report, load_report
    from tests.report_fixture_421 import _clock

    sign([(d, [(INCLINE, 21, [8, 8], 2, rest)]) for d, rest in ((1, 130), (8, 155))])
    raw = originals()
    expected = [r["set_uuid"] for r in raw if r["set_number"] == 2]
    wrong = [r["set_uuid"] for r in raw if r["set_number"] == 1]
    cutoff = "2026-12-02T13:00:00+08:00"
    freeze = monthly_facts.freeze_document

    def bad(summary, multi, calendar):
        part = summary["next_checks"][0]
        assert part["kind"] == "rest_seconds" and part["tracks"][0]["refs"] == expected
        part["tracks"][0]["refs"] = wrong
        for i in summary["brief_links"]["action"]:
            summary["evidence"][i]["refs"] = wrong
        scope = summary["graph"]["scopes"][0]
        scope["checks"][0]["tracks"][0]["refs"] = scope["action_refs"] = wrong
        summary["overview"]["action_refs"] = wrong
        freeze(summary, multi, calendar)

    with (
        closing(Repository(tmp_path / "cases.db")) as repo,
        patch("healthzip.workflows.period_report.datetime", _clock(cutoff)),
    ):

        def retry():
            return create_report(
                repo,
                {"cutoff_time": cutoff, "timezone": "Asia/Shanghai"},
                period="month",
                report_month="2026-11",
                request_id="retry-after-invalid-action",
                display_count=5,  # Custom recomputation still validates every original group.
                knowledge_root=".local/knowledge",
            )

        rid, old = repo.one("SELECT report_id,markdown FROM joint_period_report")
        with monkeypatch.context() as m:
            m.setattr(monthly_facts, "freeze_document", bad)
            with pytest.raises(ValueError, match="monthly_action_position"):
                retry()
        assert originals() == raw
        assert repo.one("SELECT count(*) FROM joint_period_report")[0] == 1
        assert load_report(repo, rid)["markdown"].encode() == old.encode()
        fixed = retry()
        assert fixed["report_id"] != rid
        assert fixed["multi_period"]["observation_summary"]["overview"]["action_refs"] == expected
        assert retry()["report_id"] == fixed["report_id"]
        assert repo.one("SELECT count(*) FROM joint_period_report")[0] == 2
        assert load_report(repo, rid)["markdown"].encode() == old.encode()
