"""Verify first-attempt immutability and evaluation boundaries without inference."""
import json

import pytest

from tests.muscle_judgment_fixture import BENCH, INCLINE
from tests.muscle_judgment_model_fixture import expand_timeline_records
from tests.training.muscle_judgment_evaluate import (
    FirstAttempt,
    _fixture_checks,
    _observations,
    blind_holdout,
    reordered_prompt,
    review_run,
)


def _payload():
    facts = {"records": {"P1": {"relative_day": -2, "value": 8}, "P2": {"relative_day": -1, "value": 9}},
             "action_options": {"A1": {"applicability": "included_in_current_plan"}}}
    sources = {"S1": {"text": "First excerpt", "method_claims": {"M1": {"topic": "specificity"}}, "study": "R1"},
               "S2": {"text": "Second excerpt", "method_claims": {"M2": {"topic": "reliability"}}, "study": "R2"}}
    return {"model": "synthetic", "temperature": 0.1, "messages": [{"role": "system", "content": "Evidence contract"},
            {"role": "user", "content": json.dumps({"case": facts, "sources": sources})}]}


def _simulate(folder, payload, output, *, held_out=False):
    folder.mkdir()
    attempt = FirstAttempt(folder, 1, payload, timeout=2)
    assert attempt.send(lambda *_: output, "local", None) == output
    receipt = {"synthetic_only": True, "held_out": held_out, "real_loopback_model": {"model": "synthetic"},
               "calls": [attempt.receipt], "receipts": [{"entry": "week", "attempts": [1],
                    "judgment": {"status": "unavailable", "reason_code": "model_response_invalid"}}]}
    (folder / "receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
    return attempt


def test_reordering_compares_same_packet_and_reports_first_disagreement(tmp_path):
    first = _payload()
    reordered = reordered_prompt(first)
    raw = json.loads(reordered["messages"][1]["content"])
    assert list(raw) == ["sources", "case"] and list(raw["sources"]) == ["S2", "S1"]
    assert list(raw["case"]["records"]) == ["P1", "P2"]
    _simulate(tmp_path / "J14-first", first, '{"direction":"improving"}')
    _simulate(tmp_path / "J14-reordered", reordered, '{"direction":"indeterminate"}')
    review = review_run(tmp_path)
    pair = review["comparisons"]["J14_prompt_order"]
    assert pair["expected_input_equivalence"] and pair["wire_order_changed"]
    assert pair["publication"] == ["unavailable", "unavailable"]
    assert pair["changed_decision_fields"] == {"direction": ["improving", "indeterminate"]}
    assert review["new_model_calls"] == 0 and review["independent_scientific_reviewers"] == 0


def test_first_invalid_response_remains_frozen_and_detects_changed_bytes(tmp_path):
    folder = tmp_path / "J02"
    payload = _payload()
    attempt = _simulate(folder, payload, '{"direction":"improving","direction":"stable"}')
    with pytest.raises(FileExistsError):
        attempt.send(lambda *_: "ignored", "local", None)
    with pytest.raises(FileExistsError):
        FirstAttempt(folder, 1, payload, timeout=2)
    first, = review_run(tmp_path)["cases"][0]["attempts"]
    assert first["raw_format"] == "malformed" and first["integrity"]["response_matches_receipt"]
    attempt.response.write_text("changed", encoding="utf-8")
    changed, = review_run(tmp_path)["cases"][0]["attempts"]
    assert not changed["integrity"]["response_matches_receipt"]


def test_blind_holdout_omits_model_answer_and_expectations(tmp_path):
    output = '{"direction":"declining","diagnostic":"unique marker"}'
    _simulate(tmp_path / "J14-holdout", _payload(), output, held_out=True)
    packet = blind_holdout(tmp_path)
    assert packet["synthetic_only"] and packet["training_facts"]["records"]["P1"]["value"] == 8
    assert packet["review_fields"]["direction"] is None
    assert "unique marker" not in json.dumps(packet) and "J14-holdout" not in json.dumps(packet)


def test_compact_timeline_preserves_observation_fingerprint_with_sparse_aliases():
    additions = {"action": "E1", "relative_day": -2, "phase": "reference", "value": 8, "exercise_position": 0, "rir": 2}
    case = {
        "exercises": {"E1": "卧推"},
        "tracks": {"G1": {"exercise": "E1", "common": {"load": 60, "load_unit": "kg", "unit": "repetitions"},
                          "timeline": [["P1", -2, "reference", 8, 0, 2], ["P10", -2, "reference", 9, 0, 1]]}},
        "records": {"P1": {"track": "G1", "session": "D1"}, "P2": {"relative_day": -1, "value": 9}},
        "sessions": {"D1": {"pre_session_sleep_minutes": [405]}},
    }
    expanded = expand_timeline_records(case)
    assert set(expanded) == {"P1", "P2"}
    assert expanded["P2"] == case["records"]["P2"]
    assert {key: expanded["P1"][key] for key in additions} == additions
    assert expanded["P1"]["pre_session_sleep_minutes"] == [405]
    previous = {**case, "records": {**case["records"], "P1": {**case["records"]["P1"], **additions}}}
    assert _observations({"case": case}) == _observations({"case": previous})


def test_reversal_fixture_reviews_independent_action_and_restoration_evidence():
    incline_original = "restored-incline-set"
    stage = {"entry": "pretraining", "new_incline_actual_id": incline_original}
    packet = {"case": {"prior_judgment": {"new_records": ["P2"]}, "action_options": {
        ref: {"applicability": "included_in_current_plan"} for ref in ("A1", "A2")}}}
    published = {"status": "completed", "personal_refs": {
        "P1": {"id": "bench-work", "exercise_id": BENCH}, "P2": {"id": incline_original, "exercise_id": INCLINE}},
        "source_refs": {"M1": {}}, "change": {"statement": {"records": ["P2"]}},
        "next_step": {"exercise": {"exercise_id": BENCH, "applicability": "included_in_current_plan"}, "action_ref": "A1",
                      "record": ["reps", "rir"], "reason": "Compare the bench work", "reason_records": ["P1"],
                      "reason_sources": ["M1"], "alternative_action_ref": "A2", "alternative_records": ["P2"]}}
    checks = _fixture_checks("J07-reversal", stage, published, packet)
    assert checks and all(checks.values())
