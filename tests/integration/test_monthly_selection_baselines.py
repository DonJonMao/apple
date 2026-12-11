"""Replay real synthetic responses without repeating the network calls.

The historical reports failed independent semantic review. Their raw choices
must now be rejected or rendered with explicit recent, scoped update baselines.
"""
import json
from contextlib import closing
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import pytest

from healthzip.ai.client import AIConfig
from healthzip.ai.consent import NetworkConsent
from healthzip.ai.muscle_judgment import MuscleJudgmentClient
from healthzip.analytics.muscle_judgment import prepare_report_judgments
from healthzip.db.repository import Repository
from healthzip.workflows.period_report import create_report
from tests.monthly_report_v3_fixture import REPORT_MONTH, seed_monthly_v3
from tests.muscle_judgment_fixture import CHEST, INCLINE
from tests.muscle_judgment_model_fixture import controlled_response
from tests.unit.test_muscle_judgment_model import _source

HISTORICAL = Path(__file__).parents[1] / "fixtures/monthly_v3/diagnostic_02"


def _sources():
    sources = []
    for topic, companion in (("specificity", True), ("effort", False), ("order", True), ("reliability", False)):
        first = _source(topic)
        if companion:
            second = deepcopy(first)
            second.update(span_id=first["span_id"] + "-companion", grant_id=first["grant_id"] + "-companion")
            for row in (first, second):
                row["claims"][0]["scope"]["required_span_ids"] = [first["span_id"], second["span_id"]]
            sources.extend((first, second))
        else:
            sources.append(first)
    return sources


@pytest.fixture
def monthly_case(tmp_path):
    def build(name):
        with closing(Repository(tmp_path / (name + ".sqlite3"))) as repo:
            fixture = seed_monthly_v3(repo, name)
            report = create_report(repo, fixture["analysis"], period="month", report_month=REPORT_MONTH,
                                   knowledge_root=tmp_path / "missing-knowledge", include_details=True)
            return next(case for case in prepare_report_judgments(
                {**report["multi_period"], "calendar_facts":report["calendar_facts"]}) if case["target_id"] == CHEST)
    return build


def _judge(case, transport):
    client = MuscleJudgmentClient(AIConfig("https://controlled.invalid", "controlled", "synthetic",
                                           muscle_judgment_schema=True), transport=transport)
    return client.judge(case, _sources(), allow_network=NetworkConsent(True).grant())


@pytest.mark.parametrize("name", ["M01", "M06", "M08", "M09"])
def test_historical_first_response_replay_keeps_latest_facts_and_unambiguous_updates(monthly_case, name):
    manifest = json.loads((HISTORICAL / "manifest.json").read_text())
    expected = next(row for row in manifest["responses"] if row["case"] == name)
    raw = (HISTORICAL / expected["file"]).read_bytes()
    assert sha256(raw).hexdigest() == expected["sha256"]
    result = _judge(monthly_case(name), lambda *_:raw.decode())
    if name == "M06":
        assert result["status"] == "unavailable"
        assert "selection_recent_must_cover_latest_primary_findings" in result["audit"]["attempts"][0]["validation_errors"]
        return
    assert result["status"] == "completed", result.get("audit")
    step = result["next_step"]
    baseline = result["personal_refs"][step["baseline_record_ref"]]
    assert baseline["date"] == "2026-11-25" and baseline["value"] == 8
    assert "更低的记录会增加下行证据" in step["would_support"]
    assert "相同值只说明未继续减少" in step["would_support"]
    assert "高于最近实际基线 2026-11-25 8 次" in step["would_weaken"]
    assert "不要求达到历史最高值" in step["would_weaken"]
    assert "回到较早记录的水平" not in step["would_weaken"]


def test_order_probe_binds_latest_result_and_separate_original_order_reference(monthly_case):
    case = monthly_case("M06")
    sent = []

    def choose(_, __, wire, ___):
        packet = json.loads(wire["messages"][1]["content"])
        sent.append(packet["case"])
        return controlled_response(wire, direction="indeterminate")

    result = _judge(case, choose)
    assert result["status"] == "completed", result.get("audit")
    wire = sent[0]
    incline = next(ref for ref, action in wire["action_options"].items() if action["exercise"] == "E2")
    assert wire["action_options"][incline]["monthly_order_probe"] is True
    assert all(option["focus"] == "order" and option["action_ref"] == incline
               for option in wire["observation_options"].values())
    step = result["next_step"]
    assert step["exercise"]["exercise_id"] == INCLINE and step["focus"] == "order"
    recent = result["personal_refs"][step["baseline_record_ref"]]
    condition = result["personal_refs"][step["condition_reference_ref"]]
    assert recent["date"] == "2026-11-25" and recent["value"] == 8
    assert condition["date"] == "2026-11-16" and condition["exercise_position"] == 1
    assert step["baseline_record_ref"] in result["recent"]["records"]
    assert "按参照原组的动作顺序复测" in step["condition"]
    assert "较早次数仅作历史背景，不是达标要求" in step["condition"]
    assert "高于最近实际基线 2026-11-25 8 次" in step["would_weaken"]
