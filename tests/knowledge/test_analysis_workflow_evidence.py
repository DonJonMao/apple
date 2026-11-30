"""Repository-backed prerequisites reach actual retrieval and current revocation."""
import json
import runpy
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from test_v15_retrieval import add

from healthzip.db.repository import Repository
from healthzip.knowledge import KnowledgeWorkbench, metric_retrieval
from healthzip.training.service import TrainingService
from healthzip.workflows import (
    WorkflowRequest,
    check_current_use,
    load_run,
    run_workflow,
    save_context,
)


@pytest.mark.parametrize("population,expected", [("adults", True), (None, False), ("trained_adults", False)])
def test_confirmed_context_reaches_automatic_review(kb, tmp_path, monkeypatch, population, expected):
    import healthzip.knowledge
    from healthzip.analytics.v13 import analyze
    from healthzip.knowledge.domains import configuration
    from healthzip.workflows.reports import review_analysis
    helpers = runpy.run_path(str(Path(__file__).parents[1] / "integration/test_analysis_w1_flow.py"))
    profile = configuration()["profiles"]["STR-10"]
    add(kb, identity="explicit-rir-context", mid="STR-10", assigned=profile["required_domains"],
        conditions=[{"field": "population", "op": "eq", "value": "adults", "origin": "measurement_contract"}],
        text="Synthetic fixture: repetitions in reserve RIR direct recorded effort measurement protocol uncertainty; no candidate authority.")
    metric_retrieval.freeze_index(kb, "context-release")
    monkeypatch.setattr(healthzip.knowledge, "KnowledgeWorkbench", lambda root: KnowledgeWorkbench(root, environment_kind="synthetic_test"))
    repo, svc, instance, target, ids = helpers["history"](tmp_path, monkeypatch, approved=False)
    cid = save_context(repo, {"population": population}) if population else None
    analysis = analyze(repo, context={"workflow_context_id": cid})
    manual = run_workflow(repo, WorkflowRequest("W1", cutoff_time=analysis["cutoff_time"], context_id=cid,
        session_id=instance["session_id"], session_exercise_id=instance["id"]), knowledge_root=kb.root)
    automatic = review_analysis(repo, analysis, knowledge_root=kb.root)[0]
    for run in (manual, automatic):
        query = next(q for q in run["knowledge"]["queries"] if q["metric_id"] == "STR-10")
        assert query.get("permissions", {}).get("source_explanation") is expected, json.dumps(query, ensure_ascii=False)
        assert query["permissions"]["candidate"] is False
        assert run["context_id"] == cid
    repo.close()


@pytest.mark.parametrize("period", ["week", "month"])
def test_cross_entry_context_multitask_candidate_reuse_and_calendar_download(kb, tmp_path, monkeypatch, period):
    import healthzip.knowledge
    from healthzip.advice import freeze_candidate
    from healthzip.analytics.v13 import analyze
    from healthzip.knowledge.domains import configuration
    from healthzip.workflows import load_analysis, resume_workflow
    from healthzip.workflows.reports import markdown, review_analysis
    from healthzip.workflows.storage import withdraw_context
    helpers = runpy.run_path(str(Path(__file__).parents[1] / "integration/test_analysis_w1_flow.py"))
    repairs = runpy.run_path(str(Path(__file__).parents[1] / "integration/test_workflow_six_repairs.py"))
    profile = configuration()["profiles"]["STR-10"]
    add(kb, identity="cross-entry-rir", mid="STR-10", assigned=profile["required_domains"],
        conditions=[{"field": "population", "op": "eq", "value": "adults", "origin": "measurement_contract"}],
        text="Synthetic fixture: repetitions in reserve RIR direct recorded effort measurement protocol uncertainty; no candidate authority.")
    metric_retrieval.freeze_index(kb, "cross-entry-release")
    # Only the synthetic workbench environment/root changes; retrieval, metric
    # prerequisites, source grouping and authority are the production services.
    monkeypatch.setattr(healthzip.knowledge, "KnowledgeWorkbench", lambda root: KnowledgeWorkbench(root, environment_kind="synthetic_test"))
    repo, svc, instance, target, ids = helpers["history"](tmp_path, monkeypatch, approved=False)
    (tmp_path / ".local").mkdir()
    (tmp_path / ".local/knowledge").symlink_to(kb.root, target_is_directory=True)
    repairs["record"](svc, monkeypatch, instance, days=300, reps=8)
    equipment = svc.create_equipment("Synthetic new task", "smith")["id"]
    new, row = repairs["record"](svc, monkeypatch, instance, days=0.1, equipment=equipment)
    cid = save_context(repo, {"population": "adults"})
    # An independently saved later declaration must not replace the selected one.
    save_context(repo, {"population": "trained_adults"})
    request = WorkflowRequest("W1", context_id=cid, window_days=30,
        session_id=instance["session_id"], session_exercise_id=instance["id"])
    manual = run_workflow(repo, request, knowledge_root=kb.root)
    effective = svc.current_targets(instance["id"])
    candidate = freeze_candidate(repo, svc, svc.get_session(instance["session_id"]), instance,
        effective, effective["sets"][0], [30, 32.5, 35], "heavier_lower_reps", review_request=request)
    frozen = candidate["input_snapshot"]
    pretraining = load_run(repo, frozen["analysis_review"]["run_id"])
    repeated = freeze_candidate(repo, svc, svc.get_session(instance["session_id"]), instance,
        effective, effective["sets"][0], [30, 32.5, 35], "heavier_lower_reps", review_request=request)
    assert repeated["candidate_id"] == candidate["candidate_id"] and repeated["input_snapshot"] == frozen
    assert len(svc.list_recommendations()) == 1
    svc.recommendation_feedback(candidate["candidate_id"], user_choice="declined", execution_state="not_executed", nonexecution_reason="user_choice")
    analysis = analyze(repo, context={"workflow_context_id": cid})
    automatic = review_analysis(repo, analysis, knowledge_root=kb.root)
    selected = next(r for r in automatic if r["task_selection"]["condition_key"] == instance["condition_key"])
    for run in (manual, pretraining, selected):
        assert run["context_id"] == cid
        assert run["nodes"][2]["long_term_review_trigger"] is True
        assert len(run["supplements"]["pretraining_contexts"]) == 6
        query = next(q for q in run["knowledge"]["queries"] if q["metric_id"] == "STR-10")
        assert query["permissions"]["source_explanation"] is True, json.dumps(query)
        assert query["permissions"]["candidate"] is False
    runs = review_analysis(repo, analysis, period=period, include_background=True, knowledge_root=kb.root)
    current = next(r for r in runs if r["task_selection"] and r["task_selection"]["condition_key"] == new["condition_key"])
    assert all(p["metric"] is None for p in current["supplements"]["calendar_comparison"]["periods"])
    assert current["supplements"]["partial_current_period"]["metric"]["value"][0]["reps"] == 10
    report = "\n".join(markdown(runs, repo=repo))
    assert "历史比较不足" in report and "本期未结束部分" in report and "RIR" in report and "not_executed" in report
    assert all(r["context_id"] == cid for r in runs)
    assert len({r["task_selection"]["task_id"] for r in runs if r["task_selection"]}) == 2
    old_snapshot = load_analysis(repo, manual["run_id"])
    actual = svc.get_set(ids[-1])
    svc.edit_set(actual["id"], {"reps": 12}, base_revision=actual["revision"])
    assert "\n".join(markdown(runs, repo=repo)) == report
    replacement = save_context(repo, {"population": "unknown"}, replaces_context_id=cid)
    assert "workflow_context_withdrawn_or_superseded" in check_current_use(repo, manual["run_id"], knowledge_root=kb.root)["reason_codes"]
    resumed = resume_workflow(repo, manual["run_id"], context_id=replacement, knowledge_root=kb.root)
    assert resumed["context_id"] == replacement
    assert not next(q for q in resumed["knowledge"]["queries"] if q["metric_id"] == "STR-10")["permissions"]["source_explanation"]
    withdraw_context(repo, replacement)
    assert check_current_use(repo, resumed["run_id"], knowledge_root=kb.root)["status"] == "needs_review"
    assert load_run(repo, manual["run_id"]) == manual and load_analysis(repo, manual["run_id"]) == old_snapshot
    assert "\n".join(markdown(runs, repo=repo)) == report
    repo.close()


@pytest.mark.parametrize("scale,timing,expected", [
    ("Foster_modified_CR10", "after", True), ("cr10", "after", False),
    ("Foster_modified_CR10", None, False), ("Foster_modified_CR10", "before", False),
])
def test_saved_session_prerequisites_and_revocation(kb, tmp_path, monkeypatch, scale, timing, expected):
    import healthzip.knowledge
    conditions = [{"field": key, "op": "eq", "value": value, "origin": "measurement_contract"}
        for key, value in (("srpe_scale", "Foster_modified_CR10"), ("srpe_collection", "retrospective_after_session"))]
    add(kb, identity="session-scope", mid="LOAD-SRPE-AU", assigned=["recovery"], conditions=conditions)
    metric_retrieval.freeze_index(kb, "synthetic-workflow")
    # This override exists solely inside the isolated synthetic test. The normal
    # workflow has no client switch that can declare a production review valid.
    monkeypatch.setattr(healthzip.knowledge, "KnowledgeWorkbench", lambda root: KnowledgeWorkbench(root, environment_kind="synthetic_test"))
    repo = Repository(tmp_path / "private.sqlite3")
    svc = TrainingService(repo)
    end = datetime.now(timezone.utc) - timedelta(hours=1)
    session = svc.start_session("PRIVATE-NOTE-DO-NOT-QUERY", started_at=(end-timedelta(minutes=50)).isoformat())
    collected = (end + timedelta(minutes=15 if timing == "after" else -15)).isoformat() if timing else None
    svc.end_session(session["id"], ended_at=end.isoformat(), session_rpe=6, rpe_scale=scale,
        rpe_collected_at=collected, duration_seconds=3000, duration_protocol="user_elapsed_including_rest")
    context_id = save_context(repo, {"population": "adults"})
    request = WorkflowRequest("W2", context_id=context_id, release_id="synthetic-workflow")
    run = run_workflow(repo, request, knowledge_root=kb.root)
    query = next(q for q in run["knowledge"]["queries"] if q["metric_id"] == "LOAD-SRPE-AU")
    assert query.get("permissions", {}).get("source_explanation") is expected, json.dumps(query, ensure_ascii=False)
    assert query["permissions"]["candidate"] is False
    assert query["audit"]["private_context_sent"] is False
    assert query["audit"]["personal_metric_values_sent"] is False
    assert query["audit"]["query_form"]["form_id"] == "en"
    assert len(run["knowledge"]["queries"]) <= 2
    assert "PRIVATE-NOTE-DO-NOT-QUERY" not in json.dumps(run["knowledge"])
    assert any(f["metric_id"] == "LOAD-SRPE-AU" for f in run["facts"])
    if expected:
        kb.core_state("claim", "session-scope", "1", "revoked", actor="Synthetic", rationale="Synthetic revoked dependency")
        decision = check_current_use(repo, run["run_id"], knowledge_root=kb.root)
        assert "source_use_dependencies_changed" in decision["reason_codes"]
        assert load_run(repo, run["run_id"]) == run
    repo.close()


@pytest.mark.parametrize("metric_id,canonical", [("STATE-RHR", "resting_heart_rate_bpm"), ("STATE-SDNN", "hrv_sdnn_ms")])
def test_selected_longitudinal_outcome_uses_its_own_source_and_current_check(kb, tmp_path, monkeypatch, metric_id, canonical):
    import healthzip.knowledge
    from healthzip.knowledge.domains import configuration
    from healthzip.workflows import load_analysis
    helpers = runpy.run_path(str(Path(__file__).parents[1] / "integration/test_analysis_observation_flows.py"))
    profile = configuration()["profiles"][metric_id]
    add(kb, identity="selected-outcome", mid=metric_id, assigned=profile["required_domains"],
        text="Synthetic software fixture: resting heart rate RHR and SDNN measurement protocol uncertainty and scope limitations; no individual recovery or candidate authority.")
    metric_retrieval.freeze_index(kb, "selected-outcome-release")
    monkeypatch.setattr(healthzip.knowledge, "KnowledgeWorkbench", lambda root: KnowledgeWorkbench(root, environment_kind="synthetic_test"))
    repo = Repository(tmp_path / "selected.sqlite3")
    bid = helpers["batch"](repo)
    now = datetime.now(timezone.utc)
    for days, value in ((4, 60), (2, 62)):
        helpers["sample"](repo, bid, str(days), canonical, value, (now-timedelta(days=days)).isoformat())
    repo.conn.commit()
    context_id = save_context(repo, {"population": "adults"})
    run = run_workflow(repo, WorkflowRequest("W4", result_metric_id=metric_id, context_id=context_id, release_id="selected-outcome-release"), knowledge_root=kb.root)
    assert [q["metric_id"] for q in run["knowledge"]["queries"]] == [metric_id]
    query = run["knowledge"]["queries"][0]
    assert query["permissions"]["source_explanation"] is True, json.dumps(query, ensure_ascii=False)
    assert query["permissions"]["candidate"] is False
    assert query["audit"]["retrieval_degraded"] is False
    metric = load_analysis(repo, run["run_id"])["metrics"][metric_id]
    assert [p["value"] for points in metric["value"].values() for p in points] == [60, 62]
    assert check_current_use(repo, run["run_id"], knowledge_root=kb.root)["status"] == "current"
    kb.core_state("claim", "selected-outcome", "1", "revoked", actor="Synthetic", rationale="Synthetic revocation")
    assert "source_use_dependencies_changed" in check_current_use(repo, run["run_id"], knowledge_root=kb.root)["reason_codes"]
    assert load_run(repo, run["run_id"]) == run
    repo.close()


@pytest.mark.parametrize("retirement", ["withdrawn", "superseded"])
def test_joint_report_retirement_blocks_dependent_claim_but_keeps_independent_action_authority(tmp_path, monkeypatch, retirement):
    from test_v15_retrieval import REVIEW

    import healthzip.knowledge
    from healthzip.analytics.v13 import analyze
    from healthzip.knowledge import domains
    from healthzip.knowledge.domains import configuration
    from healthzip.training.current import current_advice
    from healthzip.workflows.period_report import create_report, load_report
    from healthzip.workflows.reports import review_analysis
    from healthzip.workflows.storage import withdraw_context

    helpers = runpy.run_path(str(Path(__file__).parents[1] / "integration/test_current_training_acceptance.py"))
    repo, svc, instance, _, _ = helpers["FLOW"]["fixture"](tmp_path, monkeypatch)
    helpers["body"](repo)
    recorded = helpers["HELP"]["add_current"](svc, instance)
    helpers["FLOW"]["finish"](svc, svc.get_session_exercise(recorded["id"])["sets"][0])
    workbench = KnowledgeWorkbench(tmp_path / ".local/knowledge", environment_kind="synthetic_test")
    for mid, identity, conditions in (
        ("STR-10", "dependent-population-rir", [{"field": "population", "op": "eq", "value": "adults", "origin": "measurement_contract"}]),
        ("STATE-RHR", "independent-rhr-observation", []),
    ):
        _, span = add(workbench, identity=identity, mid=mid, assigned=configuration()["profiles"][mid]["required_domains"], conditions=conditions, bind=False,
            text="Synthetic fixture: repetitions in reserve RIR direct recorded effort; resting heart rate RHR measurement protocol uncertainty and scope limitations. No individual causal claim or candidate authority.")
        domains.link(workbench, origin={"type": "claim", "id": identity, "version": "1"}, relation="defines",
            target={"type": "metric", "id": mid, "version": "metric-domains-1.5.0"}, span_ids=[span],
            applicability={}, actor="Synthetic test", rationale="Only the claim's explicit conditions are required",
            evidence_types=configuration()["profiles"][mid]["required_evidence_types"], review=REVIEW)
    metric_retrieval.freeze_index(workbench, "synthetic-retired-joint")
    workbench.close()
    monkeypatch.setattr(healthzip.knowledge, "KnowledgeWorkbench", lambda root: KnowledgeWorkbench(root, environment_kind="synthetic_test"))
    selected = save_context(repo, {"population": "adults"})
    snapshot = analyze(repo, context={"workflow_context_id": selected})
    knowledge_root = tmp_path / ".local/knowledge"
    before = create_report(repo, snapshot, period="month", include_details=True,
                           knowledge_root=knowledge_root)
    # The default report no longer creates legacy numerical-method workflows.
    # Their conditional permissions remain covered through the explicit
    # advanced review entry, with the same selected declaration and real facts.
    legacy_before = review_analysis(repo, snapshot, include_background=True,
                                    knowledge_root=knowledge_root)
    before_queries = [q for run in legacy_before for q in run["knowledge"]["queries"]]
    assert any(q["metric_id"] == "STR-10" and q.get("permissions", {}).get("source_explanation") for q in before_queries)
    independent_before = run_workflow(repo, WorkflowRequest("W4", context_id=selected,
        cutoff_time=snapshot["cutoff_time"], result_metric_id="STATE-RHR", context_policy="preserve_facts"), knowledge_root=knowledge_root)
    independent_query_before = next(q for q in independent_before["knowledge"]["queries"]
                                    if q["metric_id"] == "STATE-RHR")
    assert independent_query_before["permissions"]["source_explanation"] is True
    if retirement == "withdrawn":
        withdraw_context(repo, selected)
    else:
        save_context(repo, {"population": "trained_adults"}, replaces_context_id=selected)
    current = create_report(repo, snapshot, period="month", include_details=True,
                            knowledge_root=knowledge_root)
    legacy_current = review_analysis(repo, snapshot, include_background=True,
                                     knowledge_root=knowledge_root)
    queries = [q for run in legacy_current for q in run["knowledge"]["queries"]]
    assert any(q["metric_id"] == "STR-10" for q in queries)
    assert all(not q.get("permissions", {}).get("source_explanation") for q in queries if q["metric_id"] == "STR-10")
    independent_current = run_workflow(repo, WorkflowRequest("W4", context_id=selected,
        cutoff_time=snapshot["cutoff_time"], result_metric_id="STATE-RHR", context_policy="preserve_facts"), knowledge_root=knowledge_root)
    independent = next(q for q in independent_current["knowledge"]["queries"] if q["metric_id"] == "STATE-RHR")
    assert any(c["claim_id"] == "independent-rhr-observation" for c in independent["claims"])
    # A matched independent claim still cannot waive the existing RHR profile's
    # population requirement. Preserve that restriction, while independently
    # applicable numerical rules below retain their own profile/record inputs.
    assert "missing_applicability_context:population" in independent["limitations"]
    assert independent["permissions"]["source_explanation"] is False
    automatic = current_advice(repo, instance["id"], context_id=selected)
    assert any(o["load"] == 34 for g in automatic["groups"] for o in g["options"])
    assert current["declaration"]["context_id"] == selected and current["declaration"]["status"] == "restricted_requires_reconfirmation"
    assert "依赖该声明的解释需重新确认" in current["markdown"] and "61" in current["markdown"]
    for report in (before, current):
        assert report["workflow_run_ids"] == [] and report["historical_run_ids"] == []
        assert not next(q for q in report["questions"] if q["id"] == "W4")["action_reviews"]
        assert "上次行动观察" not in report["markdown"]
    assert all(load_run(repo, run["run_id"]) == run for run in legacy_before)
    assert load_run(repo, independent_before["run_id"]) == independent_before
    assert load_report(repo, before["report_id"], include_details=True) == before
    assert not svc.list_recommendations()
    repo.close()
