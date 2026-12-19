"""Independent sleep/work controls for the monthly document and publication boundary."""

from contextlib import closing
from datetime import datetime

import pytest

from artifacts.decision_425.periods import build as f
from healthzip.workflows import month_body_review
from tests.sleep_strength_fixture import import_sleep


@pytest.fixture
def database(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(f.Repository(tmp_path / "synthetic.sqlite3")) as repo:
        yield repo


def _write(repo, reps, minutes, loads=(60,) * 4, arrival=None):
    sessions = []
    for day, value, duration, load in zip((3, 10, 17, 24), reps, minutes, loads, strict=True):
        clock = datetime.fromisoformat(f"2026-11-{day:02}T17:00:00+08:00")
        if duration is not None:
            import_sleep(repo, clock, duration, available_at=arrival if day == 10 else None)
        sessions.append(dict(day=day, hour=17, entries=[(f.B, [value] * 3)], load=load))
    f.make(repo, sessions)
    sets = repo.conn.execute("SELECT set_uuid, revision, reps, load_value, ended_at FROM strength_set "
                             "WHERE completion_state='completed' AND set_type='work' ORDER BY ended_at").fetchall()
    nights = repo.conn.execute("SELECT record_id, available_at FROM source_revision "
                               "WHERE table_name='health_sample' ORDER BY revision_id").fetchall()
    assert len(sets) == 12 and len(nights) == sum(n is not None for n in minutes)
    return sets, nights


@pytest.mark.parametrize(("reps", "index", "other"), [
    ((10, 11, 9, 8), 2, ("11/03→11/10", "60 kg", "10→11 次")),
    ((11, 10, 8, 9), 0, ("11/17→11/24", "62.5 kg", "8→9 次")),
])
def test_selected_load_and_counterexample_are_readable_and_traceable(database, reps, index, other):
    sets, nights = _write(database, reps, (420, 450, 420, 450), (60, 60, 62.5, 62.5))
    report, summary = f.issue(database, f.MONTH_CUTOFF)
    before, after = sets[index * 3], sets[(index + 1) * 3]
    brief = summary["brief"]["body"]
    dates = "→".join(row["ended_at"][5:10].replace("-", "/") for row in (before, after))
    assert all(word in brief for word in (
        dates, f"{float(before['load_value']):g} kg", "卧推", "第 1 组", "7 小时→7 小时 30 分",
        f"{before['reps']}→{after['reps']} 次", "1 次反例", "只对上这两次",
    )), brief
    assert brief in report["markdown"] and other[0] not in brief
    full = "\n".join(summary["body"])
    assert all(word in full for word in (*other, "分开", "回落")) and full != brief
    assert any(all(word in line for word in other) and line in report["markdown"] for line in summary["body"])
    selected, = [summary["evidence"][i] for i in summary["brief_links"]["body"]]
    assert selected["refs"] == [row["set_uuid"] for row in (before, after)]
    assert selected["revisions"] == [row["revision"] for row in (before, after)]
    assert selected["body_refs"] == [[f"health_sample:{n['record_id']}"] for n in nights[index:index + 2]]
    assert selected["available_at"] == [n["available_at"] for n in nights[index:index + 2]]
    assert selected["body_values"] == [420, 450]
    assert selected["outcome_values"] == [before["reps"], after["reps"]]
    assert selected["relation"] == "counterexample"
    assert summary["body_review"]["sample"] == {
        "sessions": 4, "nights": 4, "comparisons": 2, "position_pairs": 6,
    }


def test_shared_nights_and_latest_reversal_use_their_own_denominators(database):
    _write(database, (10, 9, 8, 10), (480, 450, 420, 390))
    _, summary = f.issue(database, f.MONTH_CUTOFF)
    text = summary["brief"]["body"]
    assert all(word in text for word in ("11/17→11/24", "60 kg", "420→390 分钟", "8→10 次",
                                         "2 次共同", "1 次反例", "4 晚", "4 场", "3 次相邻", "不能")), text
    assert "导致" not in text
    assert summary["body_review"]["sample"] == {
        "sessions": 4, "nights": 4, "comparisons": 3, "position_pairs": 9,
    }
    assert any("组位" in row and "9 对" in row and "共用" in row for row in summary["body"])


@pytest.mark.parametrize(("arrival", "reason"), [
    ("2026-11-27T18:00:00+08:00", "仅供回看"),
    ("2026-12-02T19:00:00+08:00", "缺少"),
])
def test_late_or_invisible_gap_is_dated_without_bridging(database, arrival, reason):
    sets, _ = _write(database, (10, 9, 8, 10), (480, 450, 420, 390), arrival=arrival)
    report, summary = f.issue(database, f.MONTH_CUTOFF)
    text = summary["brief"]["body"]
    assert all(word in text for word in ("11/10", reason, "11/17→11/24", "只对上这两次")), text
    assert (arrival in report["markdown"]) == (reason == "仅供回看")
    assert {tuple(e["refs"]) for e in summary["evidence"] if e["role"] == "body"} == {
        (a["set_uuid"], b["set_uuid"]) for a, b in zip(sets[6:9], sets[9:], strict=True)
    }


@pytest.mark.parametrize("fault", ["source", "revision", "visibility", "count", "order", "duration"])
def test_corrupt_body_observation_prevents_issue_and_retry_preserves_work(database, monkeypatch, fault):
    _write(database, (10, 9, 8, 10), (480, 450, 420, 390))
    bind = month_body_review.bind_body_review

    def corrupt(graph, ordered, brief, body, evidence, facts, sources):
        review = bind(graph, ordered, brief, body, evidence, facts, sources)
        pair = next(e for e in evidence if e["role"] == "body")
        row = next(r for r in ordered if r["id"] == pair["refs"][0])
        if fault == "source":
            pair["body_refs"] = list(reversed(pair["body_refs"]))
        elif fault == "revision":
            pair["body_revisions"][0][0]["revision_sha256"] = "0" * 64
        elif fault == "visibility":
            row["sleep"][0]["available_at"] = "2026-11-29T00:00:00+08:00"
        elif fault == "count":
            review["series"][0]["counterexamples"] = 0
        elif fault == "order":
            pair["refs"].reverse()
        else:
            row["sleep"][0]["minutes"] += 60
        return review

    with monkeypatch.context() as m:
        m.setattr(month_body_review, "bind_body_review", corrupt)
        with pytest.raises(ValueError, match="body_observation_"):
            f.issue(database, f.MONTH_CUTOFF)
    assert not database.conn.execute("SELECT report_id FROM joint_period_report").fetchall()
    assert database.conn.execute("SELECT count(*) FROM strength_set").fetchone()[0] == 12
    f.issue(database, f.MONTH_CUTOFF)
    assert database.conn.execute("SELECT count(*) FROM joint_period_report").fetchone()[0] == 1


def test_missing_day_in_other_load_is_visible_but_does_not_supply_evidence(database):
    sets, _ = _write(database, (10, 11, 9, 8), (420, None, 420, 450), (60, 60, 62.5, 62.5))
    report, summary = f.issue(database, f.MONTH_CUTOFF)
    lines = summary["body"]
    assert any(all(word in line for word in ("60 kg", "11/10", "缺少"))
               and line in report["markdown"] for line in lines)
    expected = [sets[6]["set_uuid"], sets[9]["set_uuid"]]
    chosen, = summary["brief_links"]["body"]
    assert summary["evidence"][chosen]["refs"] == expected
    assert summary["body_review"]["sample"] == {
        "sessions": 4, "nights": 3, "comparisons": 1, "position_pairs": 3,
    }


@pytest.mark.parametrize("fault", ["duplicate", "target", "negative_index", "duplicate_index", "claim_target"])
def test_body_entries_reject_ambiguous_ownership_or_indices(database, fault):
    from healthzip.workflows.month_body_facts import validate_body

    _write(database, (10, 9, 8, 10), (480, 450, 420, 390))
    _, summary = f.issue(database, f.MONTH_CUTOFF)
    validate_body(summary)
    evidence = summary["evidence"]
    track = summary["body_review"]["series"][-1]
    index = track["pairs"][0]
    if fault == "duplicate":
        evidence.append(evidence[index].copy())
    elif fault == "target":
        evidence[index]["target_id"] = "another_target"
    elif fault == "claim_target":
        claim, = [row for row in summary["brief_claims"] if row["role"] == "body"]
        claim["series_ids"] = ["another_series"]
    elif fault == "negative_index":
        track["evidence"][0] -= len(evidence)
    else:
        track["evidence"].append(track["evidence"][0])
    with pytest.raises(ValueError, match="body_observation_"):
        validate_body(summary)


def test_partly_shared_target_credits_do_not_expand_other_targets_pairs(database, monkeypatch):
    original = f._selection
    shared = iter((False, True, True, True))

    def target(day_target, position):
        item = original(day_target, position)
        if next(shared):
            item["muscle_target_ids"] = [day_target, "muscle.deltoid"]
        return item

    with monkeypatch.context() as m:
        m.setattr(f, "_selection", target)
        sets, _ = _write(database, (10, 9, 8, 10), (480, 450, 420, 390))
    _, summary = f.issue(database, f.MONTH_CUTOFF)
    assert summary["body_review"]["sample"] == {
        "sessions": 4, "nights": 4, "comparisons": 3, "position_pairs": 9,
    }
    for target_id, start in ((f.CHEST, 0), ("muscle.deltoid", 3)):
        required = {(x["set_uuid"], y["set_uuid"]) for x, y in zip(sets[start:-3], sets[start+3:], strict=True)}
        actual = [tuple(e["refs"]) for e in summary["evidence"] if e["role"] == "body" and e["target_id"] == target_id]
        assert len(actual) == len(required) and set(actual) == required
        for track in summary["body_review"]["series"]:
            if len(track["refs"]) == (4 - start // 3):
                assert all(summary["evidence"][i]["target_id"] == target_id for i in track["pairs"])


@pytest.mark.parametrize(("sleep", "last_date"), [((480, 450, 420, None), "11/24"), ((None, 450, 420, None), "11/03")])
def test_partial_coverage_keeps_both_values_on_the_last_paired_fall(database, sleep, last_date):
    _write(database, (10, 9, 8, 7), sleep)
    _, summary = f.issue(database, f.MONTH_CUTOFF)
    text = summary["brief"]["body"]
    for value in ("11/10→11/17", "450→420 分钟", "9→8 次"):
        assert text.count(value) == 1, text
    assert last_date in text and "8→7" not in text and "3 次回落" in text


@pytest.mark.parametrize("changed", [False, True])
def test_equal_trajectories_share_one_finding_only_when_each_slot_agrees(database, changed):
    values = [(n, n, n) for n in (10, 9, 8, 10)]
    if changed:
        values[-1] = (10, 10, 7)
    f.make(database, [dict(day=3 + 7*i, hour=17, entries=[(f.B, row)]) for i, row in enumerate(values)])
    rows = database.rows("SELECT set_uuid, reps FROM strength_set ORDER BY ended_at")
    assert [r["reps"] for r in rows] == [v for visit in values for v in visit]
    report, summary = f.issue(database, f.MONTH_CUTOFF)
    finding = summary["brief"]["finding"]
    assert finding in report["markdown"]
    if changed:
        assert "第 3 组" in finding and "7 次" in finding and "最近各多做 2 次" not in finding
    else:
        assert finding.count("末次从 8 次回升至 10 次") == 1
        assert "第 1、2、3 组" in finding and "60 kg" in finding
        only, = [c for c in summary["brief_claims"] if c["role"] == "finding"]
        assert {u for n in only["evidence"] for u in summary["evidence"][n]["refs"]} == {
            r["set_uuid"] for r in rows
        }


@pytest.mark.parametrize("fault", ["duration", "coverage", "unit"])
def test_correlated_body_text_mutations_abort_signing_and_allow_one_clean_retry(database, monkeypatch, fault):
    from healthzip.workflows import monthly_facts

    _write(database, (10, 9, 8, 10), (480, 450, 420, 390))
    freeze = monthly_facts.freeze_document

    def corrupt(summary, multi, calendar):
        claim, = [c for c in summary["brief_claims"] if c["role"] == "body"]
        old = claim["text"]
        before, after = {
            "duration": ("420→390 分钟", "420→290 分钟"),
            "coverage": ("3 次相邻", "4 次相邻"),
            "unit": ("8→10 次", "8→10 秒"),
        }[fault]
        assert before in old
        changed = old.replace(before, after)
        claim["text"] = summary["brief"]["body"] = changed
        summary["graph"]["scopes"][0]["guide"]["sleep"] = changed
        freeze(summary, multi, calendar)

    with monkeypatch.context() as m:
        m.setattr(monthly_facts, "freeze_document", corrupt)
        with pytest.raises(ValueError, match="body_observation_statement"):
            f.issue(database, f.MONTH_CUTOFF)
    assert not database.rows("SELECT report_id FROM joint_period_report")
    report, summary = f.issue(database, f.MONTH_CUTOFF)
    assert "420→390 分钟" in summary["brief"]["body"]
    assert "8→10 次" in report["markdown"]
    assert len(database.rows("SELECT report_id FROM joint_period_report")) == 1
