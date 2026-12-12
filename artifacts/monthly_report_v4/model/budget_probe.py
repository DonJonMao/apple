"""Offline diagnostic. Run at repository root with PYTHONPATH=src:."""
import json
import socket
from copy import deepcopy
from datetime import datetime,timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from healthzip.ai.consent import NetworkConsent
from healthzip.ai.muscle_judgment import JudgmentBudget
from healthzip.analytics.muscle_judgment import _case as assemble_case, _target_metadata
from tests.integration.test_monthly_semantic_contract import case_from_service
from tests.integration.test_monthly_selection_baselines import _sources
from tests.unit.test_muscle_judgment_model import _case, _client, CHEST, BENCH, INCLINE
from tests.muscle_judgment_selection_fixture import controlled_selection_response


def measure(case, context):
    budget=JudgmentBudget(30)
    calls=[]
    def injected(_,__,wire,___):
        calls.append(1)
        return controlled_selection_response(wire, direction="indeterminate")
    sources=_sources()
    if context:
        sources[0]["context"]=["测"*(context//3)+"a"*(context%3)]
    result=_client(injected,selection=True).judge(case,sources,allow_network=NetworkConsent(True).grant(),budget=budget)
    assert result['descriptive_facts']==case['descriptive_facts']
    assert budget.repairs_used == 0
    return dict(status=result["status"], reason=result.get("reason_code"), request_bytes=result["audit"].get("request_bytes"),
                tracks_full=len(case["descriptive_facts"]),points_full=len(case["all_points"]),
                tracks_projected=len(case["tracks"]),points_projected=len(case["points"]),
                local_facts_identical=True, controlled_calls=len(calls), real_model_calls=0, repairs=budget.repairs_used)


def long_case(tracks,extra):
    seed=_case()
    rows=[]
    for track in range(tracks):
        for index in range(8+int(extra and track==0)):
            row=deepcopy(seed["points"][0])
            at=datetime.fromisoformat("2026-11-01T18:00:00+08:00")+timedelta(days=3*index,minutes=track)
            row.update(id=f"probe-{track}-{index}",series_id=f"track-{track}",session_id=f"session-{index}",
                       exercise_id=INCLINE if track==tracks-1 else BENCH,exercise="合成上斜推" if track==tracks-1 else "合成卧推",
                       occurred_at=at.isoformat(),date=at.date().isoformat(),relative_day=index-30,
                       value=8+index if track==tracks-1 else 20-index,set_position=track+1,is_reference=track==0,
                       limitations=[],sleep=None,physiology=[],prior_completed_work_sets=None,rir_interval=None)
            rows.append(row)
    return assemble_case(_target_metadata()[CHEST],seed["scope"],rows,seed["plan"],[])

with patch.object(socket.socket,"connect",side_effect=AssertionError("Offline only")), TemporaryDirectory() as tmp:
    case=case_from_service(Path(tmp),fixture="M04")
    base=measure(case,1)["request_bytes"]-1
    for goal in (74999,75000,75001):
        result=measure(case,goal-base)
        print(json.dumps(result),flush=True)
        assert result["request_bytes"]==goal and result["controlled_calls"]==int(goal<=75000)
        assert result["status"]==("completed" if goal<=75000 else "unavailable")
    for n,extra in ((12,False),(12,True),(13,False)):
        result=measure(long_case(n,extra),0)
        print(json.dumps(result),flush=True)
        assert result["tracks_projected"]<=12 and result["points_projected"]<=96
        if extra or n>12:
            assert result["reason"]=="context_budget_exceeded" and not result["controlled_calls"]
