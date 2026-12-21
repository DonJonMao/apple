"""Faults before and after document composition must not be publishable."""

from contextlib import closing
from unittest.mock import patch

import pytest

from healthzip.db.repository import Repository
from healthzip.workflows import monthly_facts
from healthzip.workflows.period_report import create_report, load_report
from tests.integration.test_highlight_scope_4292 import RDL, SQUAT
from tests.integration.test_highlight_scope_4292 import sign as sign
from tests.report_fixture_421 import _clock


@pytest.mark.parametrize("damage", ["swap", "quantity", "overview", "counts", "progress", "sealed"])
def test_independent_statement_membership_and_atomic_retry(sign, tmp_path, damage):
    history = [
        (day, [(SQUAT, 77, [5 + i] * 3), (RDL, 64, [12 - i] * 3)])
        for i, day in enumerate((2, 8, 15, 22))
    ]
    sign(history)
    cutoff = "2026-12-03T15:00:00+08:00"
    original = monthly_facts.freeze_document
    with (
        closing(Repository(tmp_path / "cases.db")) as repo,
        patch("healthzip.workflows.period_report.datetime", _clock(cutoff)),
    ):

        def ledger():
            return [
                tuple(r)
                for r in repo.rows(
                    "SELECT set_uuid, revision, exercise_id, reps, load_value FROM strength_set ORDER BY ended_at"
                )
            ]

        sql = ledger()
        assert len(sql) == 24
        sources = {r[0]: r[2:] for r in sql}

        def check(summary):
            claims = [c for c in summary["brief_claims"] if c.get("kind") == "task"]
            assert len(claims) == 2
            for c in claims:
                (ex,) = {sources[u][0] for u in c["run_refs"]}
                assert c["run_refs"] == [r[0] for r in sql if r[2] == ex]
                assert (
                    ("77 kg" in c["text"] and "5→8" in c["text"])
                    if ex == SQUAT
                    else (ex == RDL and "64 kg" in c["text"] and "12→9" in c["text"])
                )
            return claims

        def sabotage(summary, *args):
            a, b = check(summary)
            if damage == "swap":
                a["text"], b["text"] = b["text"], a["text"]
            elif damage == "quantity":
                c = next(c for c in (a, b) if "77 kg" in c["text"])
                c["text"] = c["text"].replace("77 kg", "177 kg")
            elif damage == "overview":
                x, y = summary["graph"]["overview"]["highlights"]
                x["refs"], y["refs"] = y["refs"], x["refs"]
            elif damage == "counts":
                summary["graph"]["overview"]["total"] += "额外场次"
            elif damage == "progress":
                summary["graph"]["scopes"][0]["progress"][0]["title"] += "错误"
            summary["brief"]["finding"] = "".join(
                c["text"] for c in summary["brief_claims"] if c["role"] == "finding"
            )
            original(summary, *args)
            if damage == "sealed":
                summary["brief"]["finding"] += "封印后修改"

        def publish():
            return create_report(
                repo,
                {"cutoff_time": cutoff, "timezone": "Asia/Shanghai"},
                period="month",
                report_month="2026-11",
                request_id="semantic-retry", mode="retrospective",
                knowledge_root=".local/knowledge",
            )

        old_id, old_text = repo.one("SELECT report_id, markdown FROM joint_period_report")
        before = repo.one("SELECT count(*) FROM report_content_object")[0]
        with (
            patch.object(monthly_facts, "freeze_document", sabotage),
            pytest.raises(
                ValueError,
                match="monthly_fact_(statement_subject|overview_reading|overview_counts|progress_reading|changed_after_validation)",
            ),
        ):
            publish()
        assert repo.one("SELECT count(*) FROM report_content_object")[0] == before
        assert repo.one("SELECT count(*) FROM joint_period_report")[0] == 1
        new = publish()
        assert new["archive_kind"] == "custom"
        check(new["multi_period"]["observation_summary"])
        assert new["report_id"] != old_id and publish()["report_id"] == new["report_id"]
        assert repo.one("SELECT count(*) FROM joint_period_report")[0] == 2
        assert load_report(repo, old_id)["markdown"] == old_text
        assert ledger() == sql


@pytest.mark.parametrize("damage", ["ordinary", "peak", "attempt", "evidence_order"])
def test_derived_sentences_must_keep_original_contributors(sign, tmp_path, damage):
    from tests.muscle_judgment_fixture import BENCH, PULLDOWN

    if damage in {"ordinary", "evidence_order"}:
        days = [(d, [(BENCH, 50, [7 + n])]) for n, d in enumerate((4, 11, 18, 25))]
    else:
        days = [(d, [(PULLDOWN, 5, [9, 9, last])])
                for d, last in zip((4, 11, 18, 25), (9, 12, 10, 8), strict=True)]
    limited = (25, PULLDOWN) if damage == "attempt" else None
    freeze = monthly_facts.freeze_document

    def corrupt(s, *args):
        if damage == "attempt":
            claim = s["attempt_notes"][-1]
        else:
            kind = "peak" if damage == "peak" else None
            claim = next(c for c in s["brief_claims"]
                         if c["role"] == "finding" and c.get("kind") == kind and c["evidence"])
        if damage == "evidence_order":
            members = s["evidence"][claim["evidence"][0]]["refs"]
            assert len(members) == 4
            members.reverse()
        else:
            old = claim["text"]
            claim["text"] = old + "本次为 175 次。"
            s["brief"]["finding"] = s["brief"]["finding"].replace(old, claim["text"])
        freeze(s, *args)

    error = {
        "attempt": "monthly_fact_attempt_statement",
        "evidence_order": "body_observation_membership",
    }.get(damage, "monthly_fact_statement_subject")
    with (
        patch.object(monthly_facts, "freeze_document", corrupt),
        pytest.raises(ValueError, match=error),
    ):
        sign(days, limited=limited)
    with closing(Repository(tmp_path / "cases.db")) as repo:
        assert not repo.rows("SELECT report_id FROM joint_period_report")
        assert not repo.rows("SELECT object_id FROM report_content_object")
        assert len(repo.rows("SELECT set_uuid FROM strength_set")) == sum(
            len(actions[0][2]) for _, actions in days
        )
