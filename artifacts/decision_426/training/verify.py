"""Read the synthetic training receipts without a running app or an external model."""

import json
import sys
from pathlib import Path

folder = Path(sys.argv[1]) if sys.argv[1:] else Path(__file__).parent


def data(name):
    return json.loads((folder / name).read_text())


def cases(rows):
    return {r["case"]: r for r in rows}


def verify(stage):
    baseline = stage == "before"
    observations = data(f"{stage}/replay.json")
    assert sum(map(len, observations.values())) == 40
    editor = cases(observations["edit_form"])
    for name in ["pain", "pain_old", "flag", "stop", "no_reason", "pain_timed", "abort_pain"]:
        d = editor[name]
        saved = name == "no_reason" or (baseline and name not in ("pain_timed", "abort_pain"))
        assert d["confirmation"] == ("saved" if saved else "error")
        assert d["plan"] == ([65, 8, 8] if saved else [60, 8, 12]) and d["actual"] == [None, None]
    earlier = cases(observations["previous"])
    assert earlier["pain"]["new"] == ("saved" if baseline else "error")
    assert earlier["no_reason"]["new"] == "saved"
    assert earlier["timed"]["new"] == earlier["abort"]["new"] == "error"
    sides = observations["side2"]
    assert len(sides) == 4 and not any(row["count"] for row in sides)
    assert sum(("左侧" in row["alert"]) != (row["origin"] == "left") for row in sides) == (
        2 if baseline else 0
    )
    dual = data(f"{stage}/side_receipts.json")
    assert len(dual) == 4
    for result in dual:
        assert result["count"] and not result["renewed_count"]
        assert result["saved"] == result["initial"] and not result["adoption_events"]
        assert result["source"] == result["stop"]["session_exercise_id"]
        assert result["stop"]["side"] == result["side"] and result["stop"]["reps"] == 0
        for check in (result["stale"], *result["attempts"]):
            assert check["request"]["id"] == check["receipt"]["id"]
            assert check["receipt"]["status"] == "error"
        if not baseline:
            position = result["order"].index(result["side"])
            side = "左侧" if result["side"] == "left" else "右侧"
            name = f"第 {position + 1} 项{side}"
            assert result["reading"]["instance_id"] == result["source"]
            assert all(name in result["reading"][k] for k in ("alert", "current_plan"))
            for i, trial in enumerate(result["attempts"]):
                msg = trial["receipt"]["message"]
                assert msg.count(name) == 1
                assert ("最近可比" in msg) == (i == position)
                assert ("也需先核对" in msg) == (i != position)
    switch = cases(observations["side"])["switch"]
    assert switch["old"] == "error" and switch["fresh"] == "saved"
    ui = {k: " ".join(v["ui"]) for k, v in observations["progress"].items()}
    assert ("12 → 6" if baseline else "6 → 12") in ui["order_cross"]
    assert "12 → 6" in ui["order_ok"]
    for key in ("tie_extra", "tie_extra_order"):
        assert ("12 → 6" in ui[key]) == baseline
        if not baseline:
            assert "先后不明" in ui[key] and "→" not in ui[key]
    assert "10 → 11" in ui["pri_stop"] and ("中止" in ui["pri_stop"]) != baseline
    txns = data(f"{stage}/transactions.json")
    for case in ("ordinary", "corrected", "fresh", "stale"):
        t = txns[case]
        assert t["initial_count"] > 0 and t["request"]["id"] == t["receipt"]["id"]
        assert t["initial"]["set_uuid"] == t["saved"]["set_uuid"]
        assert t["saved"]["load_value"] is None and t["saved"]["reps"] is None
        assert t["warmup"]["started_at"] is t["warmup"]["ended_at"] is None
        if baseline or case in ("ordinary", "corrected"):
            assert t["receipt"]["status"] == "saved" and t["saved"]["planned"]["load_value"] == 65
            assert t["adoption_events"] == ["update_set_target", "apply_session_review_option"]
        else:
            assert t["receipt"]["status"] == "error" and t["initial"] == t["saved"]
            assert t["state"] == "stale" and t["adoption_events"] == []
    if not baseline:
        assert "第 2 组已有同条件新实绩" in ui["pri_resumed"]
        assert "6 → 12" in txns["mixed"]["display"] and "9 → 7" in txns["mixed"]["display"]
        for case in ("lighter", "machine", "side"):
            assert "第 2 组仍待核对" in txns[case]["display"]
    for width in [390] if baseline else [320, 390, 1440]:
        for case in ("left", "right", "skip", "cross", "stopped"):
            path = f"{stage}/{case}-{width}"
            d = data(f"{path}/proof.json")
            assert not d["errors"] and not d["remote"]
            assert d["scheme"] == (width != 390)
            if width == 320:
                assert d["root_fonts"][0] == "24px"
            for focus in ("focus", "detail_focus"):
                if focus in d:
                    assert d[focus]["focused"] and d[focus]["exposed"]
            for step in d["steps"].values():
                for which in ("page", "frame"):
                    dim = step[which]
                    assert not dim or dim["width"] == dim["client"]
            if case in ("cross", "stopped"):
                assert d["before"] == d["after"]
                if case == "cross":
                    assert ("12 → 6" if baseline else "6 → 12") in d["text"]
                elif not baseline:
                    stop = next(r for r in d["history"] if r["completion_state"] == "aborted")
                    assert stop["set_uuid"] in d["details"]
                continue
            assert d["initial"] == d["plan_after"]
            if baseline:
                if case == "skip":
                    assert d["before_refresh"] == "ready" and d["applicable"] == [True]
            else:
                assert d["before_refresh"] == "stale" and not any(d["applicable"])
                row = d["stop"]
                ref = d["refs"][0]
                assert ref["sourceInstance"] == d["instance"] == row["session_exercise_id"]
                assert (
                    ref["historySetId"] == row["set_uuid"]
                    and int(ref["revision"]) == row["revision"]
                )
                if case == "skip":
                    assert (
                        d["manual"]["reps"] == 6
                        and d["manual"]["planned"] == d["initial"]["planned"]
                    )
                else:
                    side = "左侧" if case == "left" else "右侧"
                    assert all(side in d[k] for k in ("plan", "alert", "original"))
                    assert d["refs"][1]["historySetId"] in [r["set_uuid"] for r in d["history"]]
    print(stage, "40 probe cases, 12 additional cases,", 5 if baseline else 15, "browser journeys")


if __name__ == "__main__":
    for version in ("before", "after"):
        verify(version)
