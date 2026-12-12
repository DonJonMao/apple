"""Replay local synthetic 2.7.1 first response without making any request."""
import json
import sys
import socket
from contextlib import ExitStack, closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from jsonschema import Draft202012Validator
from tools.monthly_offline_matrix import (
    _seed, AIConfig, CHEST, JudgmentRequest, MuscleJudgmentClient, NetworkConsent,
    PROMPT_VERSION, Repository, REPORT_MONTH, create_report, load_report, read_muscle_judgment,
    seed_monthly_v3, write_json,
)

folder=Path("artifacts/monthly_report_v3/compatibility-probe-01/M01-1")
out=Path(__file__).parent / "history-replay"
out.mkdir(exist_ok=False)
raw=(folder/"response-1.txt").read_bytes()
attempt=json.loads((folder/"attempt-1.json").read_text())
assert sha256(raw).hexdigest()==attempt["response_sha256"]
old=json.loads((folder/"judgment.json").read_text())["audit"]["model"]["prompt_version"]
assert old.endswith("2.7.1")
original=json.loads(json.loads((folder/"request-1.json").read_text())["messages"][1]["content"])["case"]
calls=[]

def transport(_,__,wire,___):
    assert not calls
    case=json.loads(wire["messages"][1]["content"])["case"]
    choice=json.loads(raw)
    old_body=original["body_options"][choice["body_explanation"]]
    new_body=case["body_options"][choice["body_explanation"]]
    assert all(new_body[key]==value for key,value in old_body.items())
    for role, ref in choice["observe"].items():
        assert case["observation_options"][ref]==original["observation_options"][ref],role
    for evidence in (choice["evidence"]["primary"], *choice["evidence"]["secondary"], choice["evidence"]["exception"]):
        ref=evidence["comparison"]
        assert case["comparisons"][ref]["originals"]==original["comparisons"][ref]["originals"]
    Draft202012Validator(wire["response_format"]["json_schema"]["schema"]).validate(choice)
    calls.append(1)
    return raw.decode()

def never(*args,**kwargs):
    raise AssertionError("Offline only")

with TemporaryDirectory() as tmp, ExitStack() as stack:
    stack.enter_context(patch.object(socket.socket,"connect",never))
    stack.enter_context(patch.object(socket.socket,"connect_ex",never))
    stack.enter_context(patch.object(socket,"create_connection",never))
    root=Path(tmp)
    config=AIConfig("http://127.0.0.1:9/v1","history-replay","synthetic",timeout_seconds=120,muscle_judgment_selection=True)
    client=MuscleJudgmentClient(config,transport=transport)
    _seed(stack,root/"kb",client.endpoint,(Path(sys.argv[1]) if len(sys.argv)>1 else None))
    repo=stack.enter_context(closing(Repository(root/"replay.db")))
    fixture=seed_monthly_v3(repo,"M01")
    report=create_report(repo,fixture["analysis"],period="month",report_month=REPORT_MONTH,knowledge_root=root/"kb",
                         judgment_request=JudgmentRequest(client,NetworkConsent(True).grant()))
    result=read_muscle_judgment(repo,report,CHEST)
    assert len(calls)==1 and result["status"]=="completed",result.get("reason_code")
    assert result["audit"]["attempts"][0]["publication_valid"]
    assert load_report(repo,report["report_id"])["markdown"]==report["markdown"] and len(calls)==1
    text=report["markdown"]
    (out/"month.md").write_text(text)
    write_json(out/"receipt.json",dict(identity="offline_replay_of_historical_M01_only",original_prompt=old,current_prompt=PROMPT_VERSION,
               original_response_sha256=sha256(raw).hexdigest(),submitted_unchanged=True,comparison_membership_matches=True,
               body_and_action_options_match=True,structured=True,publication_valid=True,external_calls=0,real_model_verified=False,
               body_applies_to_observation=result["body_selection"]["applies_to_observation"],
               summary=result["summary"]["text"],body=result["body_explanation"]["text"],action=result["next_step"]["condition"],
               markdown_sha256=sha256(text.encode()).hexdigest()))
