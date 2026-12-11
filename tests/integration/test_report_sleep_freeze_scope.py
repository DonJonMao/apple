"""Only private report freezing shares fully detached sleep reference copies."""

from contextlib import closing
from copy import deepcopy
from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from healthzip.ai.consent import NetworkConsent
from healthzip.ai.muscle_judgment import unavailable_judgment
from healthzip.analytics import sleep_strength
from healthzip.analytics.cache import clear
from healthzip.analytics.muscle_judgment import prepare_report_judgments
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows import multi_period, period_report, report_objects
from healthzip.workflows.evidence import report_evidence
from healthzip.workflows.muscle_judgment import JudgmentRequest, run_muscle_judgments
from healthzip.workflows.report_inputs import shared_report_inputs
from tests.monthly_report_v3_fixture import seed_monthly_v3
from tests.sleep_strength_fixture import CUTOFF, START, make_sleep_strength


def reference_pair(metric):
    first, second = (group["rows"][0] for group in metric["value"]["groups"][:2])
    assert first["sleep_episode_id"] == second["sleep_episode_id"]
    return first["reference"], second["reference"]


def test_owner_copies_once_detaches_cycles_and_cleans_up_after_exception():
    shared = ["source"]
    prototype = {"ids": shared, "same_ids": shared}
    prototype["self"] = prototype
    owner = sleep_strength._SleepReferenceFreeze()
    with pytest.raises(RuntimeError, match="controlled abort"):
        with owner:
            copies = owner.reference_copies(prototype)
            with patch.object(sleep_strength, "isolated_copy",
                              wraps=sleep_strength.isolated_copy) as detached:
                first, second = copies.copy(), copies.copy()
            assert detached.call_count == 1
            assert first is second and first["self"] is first
            assert first["ids"] is first["same_ids"] is not shared
            shared.append("case mutation")
            assert first["ids"] == ["source"]
            raise RuntimeError("controlled abort")
    assert owner._state == "closed" and owner._copies == []
    assert copies._freeze_owner is copies._snapshot is None
    with pytest.raises(RuntimeError, match="report_freeze_scope_required"):
        sleep_strength._build_sleep_strength_for_freeze(None, [], _freeze_owner=owner)
    with pytest.raises(RuntimeError, match="report_freeze_scope_not_new"):
        with owner:
            pass


def test_private_extension_graph_keeps_per_row_hooks_and_isolation():
    events = []

    class Extension:
        def __deepcopy__(self, memo):
            events.append("copied")
            return {"mutable": []}

    with sleep_strength._SleepReferenceFreeze() as owner:
        copies = owner.reference_copies({"extension": Extension()})
        rows = [copies.copy() for _ in range(3)]
        assert events == ["copied"] * 3
        assert rows[0] == rows[1] == rows[2]
        assert rows[0] is not rows[1]
        rows[0]["extension"]["mutable"].append("consumer")
        assert rows[1]["extension"]["mutable"] == []


def test_private_builds_match_whole_public_result_and_never_change_public_reentry(tmp_path):
    path = tmp_path / "synthetic-scope.sqlite3"
    fields = make_sleep_strength(path, extra_sets=True)
    with closing(Repository(path)) as repo:
        args = dict(period="week", display_count=3)
        with sleep_strength._SleepReferenceFreeze() as owner:
            private = multi_period._build_multi_period_for_freeze(
                repo, fields, _freeze_owner=owner, **args)
            ordinary = multi_period.build_multi_period(repo, fields, **args)
            another = multi_period._build_multi_period_for_freeze(
                repo, fields, _freeze_owner=owner, **args)
            assert private == ordinary == another
            first, second = reference_pair(private["sleep_strength"])
            assert first is second
            assert reference_pair(ordinary["sleep_strength"])[0] is not reference_pair(
                ordinary["sleep_strength"])[1]
            assert reference_pair(another["sleep_strength"])[0] is not first
            assert reference_pair(private["sleep_strength_current"])[0] is not first
            sessions = TrainingService(repo).sessions_as_of(cutoff_time=CUTOFF)
            reentrant = sleep_strength.build_sleep_strength(repo, private["strength"], sessions,
                window_start=START, window_end=CUTOFF, cutoff_time=CUTOFF)
            assert reference_pair(reentrant)[0] is not reference_pair(reentrant)[1]


def test_controlled_client_case_and_episode_mutation_cannot_change_detached_facts(tmp_path, monkeypatch):
    # Exercise the real issuance dispatch with an in-process client stub. No
    # model/transport is called; retrieval is an explicit synthetic boundary.
    knowledge = tmp_path / "controlled-knowledge"
    knowledge.mkdir()
    for name in ("sources.sqlite3", "theories.sqlite3"):
        (knowledge / name).touch()

    class Library:
        def close(self):
            pass

    monkeypatch.setattr("healthzip.knowledge.KnowledgeWorkbench", lambda *a, **k: Library())
    monkeypatch.setattr("healthzip.knowledge.muscle_judgment.retrieve_muscle_judgment",
                        lambda *a, **k: {"status": "ready", "sources": [{"text": "synthetic"}]})
    monkeypatch.setattr("healthzip.knowledge.muscle_judgment.muscle_judgment_evidence_current",
                        lambda *a, **k: True)
    with closing(Repository(tmp_path / "controlled.sqlite3")) as repo:
        seeded = seed_monthly_v3(repo)
        with sleep_strength._SleepReferenceFreeze() as owner:
            private = multi_period._build_multi_period_for_freeze(repo, seeded["analysis"],
                period="month", report_month="2026-11", display_count=2,
                with_calendar_facts=True, with_judgment_history=True, _freeze_owner=owner)
            cases = prepare_report_judgments(private)
            assert cases
            references = [row["reference"] for group in private["sleep_strength"]["value"]["groups"]
                          for row in group["rows"]]
            frozen = deepcopy(references)

            class Client:
                identity, endpoint, timeout_seconds = "controlled-mutation", "https://controlled.invalid", 10
                calls = 0

                def judge(self, case, sources, **kwargs):
                    self.calls += 1
                    for point in case["all_points"]:
                        for observed in point.get("sleep") or ():
                            observed["protocol"].append("case mutation")
                            observed["record_refs"].append("case mutation")
                            if observed["revisions"]:
                                observed["revisions"][0]["record_ref"] = "case mutation"
                    for episode in private["sleep_strength"]["value"]["sleep_episodes"]:
                        episode["protocol"].append("episode mutation")
                        episode["source_record_ids"].append("episode mutation")
                    reentrant = multi_period.build_multi_period(repo, seeded["analysis"],
                        period="month", report_month="2026-11", display_count=2)
                    first, second = reference_pair(reentrant["sleep_strength"])
                    assert first is not second
                    return unavailable_judgment(case, "controlled_stub_no_model")

            client = Client()
            request = JudgmentRequest(client, NetworkConsent(True).grant())
            entries = run_muscle_judgments(repo, cases, request=request,
                knowledge_root=knowledge, still_current=lambda: True)
            assert client.calls > 0 and entries
            assert references == frozen


def test_complete_assemble_payload_and_markdown_equal_the_ordinary_builder(tmp_path, monkeypatch):
    class ClockType(type):
        def __instancecheck__(cls, instance):
            return isinstance(instance, datetime)

    class Clock(datetime, metaclass=ClockType):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 11, tzinfo=timezone.utc).astimezone(tz)

    # Compare every payload field with an identical execution clock, rather
    # than omitting the original MetricResult computed_at fields.
    monkeypatch.setattr("healthzip.science.contracts.datetime", Clock)
    knowledge = tmp_path / "missing"
    with closing(Repository(tmp_path / "assembly.sqlite3")) as repo:
        seeded = seed_monthly_v3(repo)
        args = (repo, seeded["analysis"], "month", knowledge, {},
                period_report._knowledge_identity(knowledge), lambda stage: None, False, 2)
        with shared_report_inputs(repo), report_evidence(knowledge):
            ordinary = period_report._assemble(*args, report_month="2026-11")
        with sleep_strength._SleepReferenceFreeze() as owner:
            with shared_report_inputs(repo), report_evidence(knowledge):
                private = period_report._assemble_for_freeze(*args,
                    report_month="2026-11", _freeze_owner=owner)
            assert private == ordinary
            assert private[0]["multi_period"]["report_plan"]["actions"]
            first, second = reference_pair(private[0]["multi_period"]["sleep_strength"])
            assert first is second
        first, second = reference_pair(ordinary[0]["multi_period"]["sleep_strength"])
        assert first is not second


@pytest.mark.parametrize("save_fails", [False, True])
def test_create_report_owner_spans_save_and_releases_before_public_frozen_read(
        tmp_path, monkeypatch, save_fails):
    clear()
    owners = []
    original_assemble = period_report._assemble_for_freeze
    original_save = report_objects.save_content

    def assemble(*args, _freeze_owner, **kwargs):
        owners.append(_freeze_owner)
        return original_assemble(*args, _freeze_owner=_freeze_owner, **kwargs)

    def save(repo, payload, **kwargs):
        owners[-1].require_active()
        first, second = reference_pair(payload["multi_period"]["sleep_strength"])
        assert first is second
        if save_fails:
            raise RuntimeError("controlled save failure")
        return original_save(repo, payload, **kwargs)

    monkeypatch.setattr(period_report, "_assemble_for_freeze", assemble)
    monkeypatch.setattr(report_objects, "save_content", save)
    with closing(Repository(tmp_path / "published.sqlite3")) as repo:
        seeded = seed_monthly_v3(repo)
        kwargs = dict(period="month", report_month="2026-11", display_count=2,
                      knowledge_root=tmp_path / "missing", include_details=True,
                      request_id="synthetic-freeze-scope")
        if save_fails:
            with pytest.raises(RuntimeError, match="controlled save failure"):
                period_report.create_report(repo, seeded["analysis"], **kwargs)
            assert repo.one("SELECT count(*) FROM joint_period_report")[0] == 0
        else:
            report = period_report.create_report(repo, seeded["analysis"], **kwargs)
            first, second = reference_pair(report["multi_period"]["sleep_strength"])
            assert first == second and first is not second
            first["window"]["timezone"] = "consumer mutation"
            assert first != second
            reread = period_report.load_report(repo, report["report_id"], include_details=True)
            assert reference_pair(reread["multi_period"]["sleep_strength"])[0] == second
        assert owners and all(owner._state == "closed" and owner._copies == [] for owner in owners)
    clear()
