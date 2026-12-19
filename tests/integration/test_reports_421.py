"""A signed question never replaces this month's course or a different set's result."""

from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_catalog import _observation_links
from tests.report_fixture_421 import (
    BENCH,
    DAYS,
    INCLINE,
    MID,
    MONTH_CUTOFF,
    NEXT,
    WEEK_CUTOFF,
    replay,
)


def _reports(tmp_path, case):
    with closing(Repository(tmp_path / f"{case}.db")) as repo:
        inputs, docs = replay(repo, case)
        for doc, summary in docs.values():
            assert doc["markdown"] == load_report(repo, doc["report_id"])["markdown"]
            assert all(line in doc["markdown"] for line in summary["brief"].values())
        return inputs["result"], {c: s for c, (_, s) in docs.items()}


def test_identical_month_survives_different_signature_times(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    months = {
        case: _reports(tmp_path, case)[1][MONTH_CUTOFF] for case in ("main", "midweek", "none")
    }
    plain = months["none"]["brief"]
    for month in months.values():
        card = month["brief"]
        assert card["finding"].startswith(plain["finding"])
        for role in ("body", "action", "update"):
            assert card[role] == plain[role]
        assert "月初 8 次" in card["finding"] and "第 1 组" in card["finding"]
        assert "16 日达到高点 12 次" in card["finding"] and "10、8 次" in card["finding"]
        assert "夹胸" in card["finding"] and "6 场均为 12 次" in card["finding"]
        assert "6 小时 45 分" in card["body"] and "7 小时 30 分" in card["body"]
        assert "9 增至 10 次" in card["body"] and "中位数" in card["action"]
        assert month["coverage"]["sessions"] == 6 and month["coverage"]["recorded_work_sets"] == 18
        assert month["last_training_date"] == DAYS[-1]
        by_ref = {p["id"]: p for p in month["records"]}
        for role in ("body", "action"):
            rows = [month["evidence"][i] for i in month["brief_links"][role]]
            assert {by_ref[ref]["exercise_id"] for e in rows for ref in e["refs"]} == {
                BENCH,
                INCLINE,
            }
            if role == "body":
                # The paragraph counts all five adjacent edges of both exercises.
                # Its dedicated counterexample route preserves the earlier narrow set.
                def endpoints(entries):
                    return [(by_ref[e["refs"][0]]["exercise_id"], *[by_ref[u]["date"] for u in e["refs"]])
                            for e in entries]
                assert endpoints(rows) == [
                    (ex, DAYS[i], DAYS[i+1]) for ex in (BENCH, INCLINE) for i in (6, 5, 4, 3, 2)
                ]
                group = month["body_review"]["groups"]["counterexamples"]
                assert endpoints([month["evidence"][i] for i in group]) == [
                    (ex, DAYS[i], DAYS[i+1]) for ex in (BENCH, INCLINE) for i in (6, 5, 3)
                ]
        assert (
            len(
                [
                    c
                    for c in month["brief_claims"]
                    if "夹胸" in c["text"] and len(c["evidence"]) == 1
                ]
            )
            == 1
        )
        assert (
            sum(
                "中位数 9.5 次" in detail
                and "2 条参照中位数 8 次" in detail
                and "本期高 1.5 次" in detail
                for detail in month["targets"][0]["findings"]
            )
            == 2
        )
    assert MID[:10] in months["midweek"]["brief"]["finding"]
    assert "有新实绩" in months["midweek"]["brief"]["finding"]
    assert "上次关注" not in plain["finding"]


@pytest.mark.parametrize(
    "case,expected",
    [
        ("partial", ("65 kg", "9 次", "另记", "没有新记录")),
        ("rise", ("65 kg", "11 次", "8→10 次", "回升", "减弱", "保持")),
        ("level", ("没再降", "未看到回升", "10 次")),
        ("corrected", ("订正", "不能直接")),
        ("late", ("补录", "历史")),
    ],
)
def test_previous_question_and_fresh_record_are_linked_independently(
    tmp_path, monkeypatch, case, expected
):
    monkeypatch.chdir(tmp_path)
    data, docs = _reports(tmp_path, case)
    s = docs[NEXT]
    line = s["brief"]["finding"]
    assert "上次关注" in line and all(t in line for t in expected)
    assert "按建议" not in line
    assert WEEK_CUTOFF[:10] in line
    links = list(_observation_links(s))
    for movement in (BENCH, INCLINE):
        old = data["records"][DAYS[-1]][movement]
        claims = [
            c
            for c in s["brief_claims"]
            if c["role"] == "finding" and ("上斜" if movement == INCLINE else "平板") in c["text"]
        ]
        refs = [p for c in claims for i in c["evidence"] for p in links[i]["observations"]]
        assert any(
            p["record_ref"] == old["set_uuid"]
            and p["set_position"] == 1
            and p["revision"]
            == (
                data["correction"]["revision"]
                if case == "corrected" and movement == BENCH
                else old["revision"]
            )
            for p in refs
        )
        if case == "partial" and movement == INCLINE:
            assert all(p["date"] <= "2026-11-25" for p in refs)
        if case == "rise" or movement == BENCH:
            row = data["saved"]["exercises"][int(movement == INCLINE)]["sets"][0]
            assert any(
                p["record_ref"] == row["set_uuid"] and p["revision"] == row["revision"]
                for p in refs
            )
    if case == "late":
        assert "本周尚无" in line and "已回升" not in line


def test_back_holdout_rise_and_fall_have_separate_originals(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _, docs = _reports(tmp_path, "back")
    for report in docs.values():
        card = report["brief"]
        assert (
            "高位下拉" in card["finding"]
            and "划船" in card["finding"]
            and "分化" in card["finding"]
        )
        assert "高位下拉" in card["action"] and "划船" not in card["action"]
        assert "前序" not in card["action"] and "已完成" not in card["action"]
    week = docs[WEEK_CUTOFF]
    for change, expected in (("8→6", "高位下拉"), ("8→9", "划船")):
        (claim,) = [c for c in week["brief_claims"] if change in c["text"]]
        assert expected in claim["text"]
        points = {p["id"]: p for p in week["records"]}
        assert all(
            expected in points[ref]["exercise"]
            for i in claim["evidence"]
            for ref in week["evidence"][i]["refs"]
        )


def test_new_rest_was_not_an_old_measurement(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _, docs = _reports(tmp_path, "rest_changed")
    s = docs[NEXT]
    card = s["brief"]
    (question,) = [a for a in s["actions"] if a["exercise_id"] == INCLINE]
    assert question["status"] == "observed_under_changed_conditions"
    assert question["followup"]["from_ref"]["rest_seconds"] is None
    assert question["followup"]["points"][0]["rest_seconds"] == 185
    assert "8→10" in card["finding"] and "休息待确认" in card["finding"]
    assert "实际休息" in card["action"]
    assert not any(x in str(card) for x in ("已回升", "末次回升", "进阶", "回升能否保持"))


@pytest.mark.parametrize("case", ["before_anchor", "before_signature"])
def test_a_late_entry_never_supplies_a_new_answer(tmp_path, monkeypatch, case):
    monkeypatch.chdir(tmp_path)
    data, docs = _reports(tmp_path, case)
    detail = docs[NEXT]
    (item,) = [a for a in detail["actions"] if a["exercise_id"] == BENCH]
    uid = data["saved"]["exercises"][0]["sets"][0]["set_uuid"]
    assert item["status"] == "awaiting_observation"
    assert item["historical_additions"][0]["id"] == uid
    line = detail["brief"]["finding"]
    assert "补录" in line and "已回升" not in line
    assert any(uid in detail["evidence"][i]["refs"] for i in detail["brief_links"]["finding"])


def test_non_chest_order_holdout(tmp_path, monkeypatch):
    """Predeclared expectations for changed chronology and an intervening unrelated workout."""
    monkeypatch.chdir(tmp_path)
    cards = {}
    for case in ("back", "back_reversed", "back_extra"):
        _, docs = _reports(tmp_path, case)
        cards[case] = docs[WEEK_CUTOFF]["brief"]
    assert cards["back"]["finding"] == cards["back_extra"]["finding"]
    assert cards["back"]["action"] == cards["back_extra"]["action"]
    reversed_order = cards["back_reversed"]
    assert "高位下拉 8→10 次" in reversed_order["finding"]
    assert "坐姿绳索划船 8→7 次" in reversed_order["finding"]
    assert "划船" in reversed_order["action"] and "高位下拉" not in reversed_order["action"]


def test_first_group_only_does_not_clear_the_other_work_positions(tmp_path, monkeypatch):
    from healthzip.training.service import TrainingService
    from tests.decision_fixture_421 import build
    from tests.muscle_judgment_fixture import training_clock
    from tests.report_fixture_421 import issue

    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "partial-set.db")) as repo:
        service = TrainingService(repo)
        session = build(repo, "third-week", issue=False)["session"]
        first = session["exercises"][0]["sets"][0]
        with training_clock("2026-12-05T17:14:40+08:00"):
            saved = service.edit_set(
                first["set_uuid"],
                dict(
                    completion_state="completed",
                    load_value=60,
                    load_unit="kg",
                    reps=10,
                    rir=2,
                    quality_status="acceptable",
                    pain_flag=False,
                    started_at="2026-12-05T17:14:00+08:00",
                    ended_at="2026-12-05T17:14:40+08:00",
                ),
                base_revision=first["revision"],
            )
        with training_clock("2026-12-05T17:25:00+08:00"):
            service.end_session(session["id"])
        _, s = issue(repo, NEXT)
        assert "第 2 组没有新记录，是否回升仍待观察" in s["brief"]["finding"]
        assert "第 1 组，近期持平" in s["brief"]["action"]
        assert "未安排的组不加练" in s["brief"]["update"]
        (claim,) = [c for c in s["brief_claims"] if c["role"] == "action" and "持平" in c["text"]]
        points = {p["id"]: p for p in s["records"]}
        references = [r for i in claim["evidence"] for r in s["evidence"][i]["refs"]]
        assert saved["set_uuid"] in references and all(
            points[r]["set_position"] == 1 for r in references
        )
