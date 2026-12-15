"""Check evidence against UI values, original IDs, revisions and independent readbacks."""

from pathlib import Path
import json, sys


def read(path):
    return json.loads(path.read_text())


def service_cases(root):
    data = {key: read(root / key / "cases.json") for key in ("base", "candidate", "after")}
    assert len(data["after"]) == 23
    assert data["base"]["warm"]["receipt"] == "saved"
    assert data["candidate"]["warm"]["receipt"] == "error"
    assert data["candidate"]["light"]["after"]["planned"]["load_value"] == 45
    for k in ("active-stopped", "active-untimed", "conflict-work", "conflict-warm"):
        assert data["candidate"][k]["prior"]["receipt"] == "saved"
    for case, r in data["after"].items():
        before, after = r["initial"], r["after"]
        assert before["set_uuid"] == after["set_uuid"] and after["completion_state"] == "draft"
        assert after["reps"] is after["rir"] is after["load_value"] is None
        if case in ("plain", "later", "normal", "active-ordinary"):
            assert after["planned"] == {**before["planned"], "load_value": 65, "reps_max": 8}
            assert after["revision"] == before["revision"] + 1
            if case == "active-ordinary":
                assert r["prior"]["receipt"] == "saved"
            else:
                assert r["receipt"] == "saved" and len(r["choices"]) == 1
        else:
            assert before == after and r["receipt"] == "error" and not r["choices"], case
            if case != "no-permission":
                assert r["eligible"] is r["daily"] is False and r["restrictions"], case
            if r["prior"]:
                assert r["prior"]["receipt"] == "error" and r["prior"]["row"] == before
            if case.startswith("conflict"):
                assert (
                    r["prior"]["resolved_state"] == "stale"
                    and len(r["prior"]["resolved_choices"]) == 1
                )
    for key in ("base", "candidate"):
        compat = read(root / key / "compat.json")
        assert len(compat) == 3
        for row in compat:
            old, now = row["original"], row["reopened"]
            assert old["digest"] == now["digest"] and old["row"] == now["row"]
            if old["case"] == "closed":
                assert old["state"] == now["state"] == "locked"
            else:
                assert now["state"] == "stale" and now["old_write"] == "error"
                assert now["refreshed_choices"] == int(old["case"] == "plain")
    return {
        case: {
            k: dict(
                plan=r[case]["after"]["planned"]["load_value"],
                choices=len(r[case]["choices"]),
                fresh=r[case]["receipt"],
                previous=(r[case]["prior"] or {}).get("receipt"),
            )
            for k, r in data.items()
        }
        for case in data["after"]
    }


def monitor(root, key):
    result = {}
    for path in sorted((root / key).glob("*/proof.json")):
        data = read(path)
        name = path.parent.name
        case = data["case"]
        assert not data["errors"] and not data["remote"]
        assert data["history"] == data["history_after"]
        for label, x in data["steps"].items():
            assert (path.parent / (label + ".png")).is_file()
            if key == "after":
                for side in ("page", "frame"):
                    assert not x[side] or x[side]["width"] <= x[side]["client"], (name, label, side)
        if case in ("live", "warm"):
            assert data["available"] == int(key == "base")
            source = data["aborted"] if case == "live" else data["history"][1]
            if case == "warm":
                assert (
                    data["recorded"]["reps"] == 6
                    and data["initial"]["planned"] == data["recorded"]["planned"]
                )
            else:
                assert data["aborted_after"] == source
            assert (
                source["set_type"] == "warmup"
                and int(source["load_value"]) == 24
                and source["reps"] == 0
            )
            assert source["completion_state"] == "aborted" and source["stop_reason"] == "pain"
            if key != "base":
                for info, r in zip(data["source"], [source, data["history"][0]], strict=True):
                    assert (
                        info["historySetId"] == r["set_uuid"]
                        and int(info["revision"]) == r["revision"]
                    )
                if key == "after":
                    assert all(
                        k in data["details"]["text"]
                        for k in ("中止", "疼痛或不适", "手动记录", "24 kg × 0 次", "60 kg × 12 次")
                    )
        elif case == "side":
            assert data["steps"]["stale-receipt"]["receipt"]["status"] == "error"
            assert data["steps"]["accepted"]["receipt"]["status"] == "saved"
            assert (
                data["draft_after"]
                == data["draft_before"]
                == dict(load_value="18", reps="6", rir="3")
            )
            assert (
                data["rejected"]["planned"]["load_value"] == 20
                and data["after"]["planned"]["load_value"] == 22.5
            )
            assert data["after"]["reps"] is data["after"]["load_value"] is None
            assert data["after"]["revision"] == data["rejected"]["revision"] + 1
            if key == "after":
                assert data["button"]["described_by"] and data["adopted"]["focused"]
                assert all(data[x]["visible"] for x in ("button", "target", "adopted"))
                for x in ("target", "adopted"):
                    assert all(
                        k in data[x]["text"]
                        for k in ("单臂哑铃划船", "右侧", "蓝架可调哑铃", "第 1 个工作组")
                    )
                assert (
                    "20 kg × 8–12 次" in data["adopted"]["text"]
                    and "22.5 kg × 8 次" in data["adopted"]["text"]
                )
        else:
            assert data["before"] == data["after"]
            if key == "after":
                assert data["shortcut"]
                values = lambda page: [r["value"][:10] for r in data[page]["selectors"][1:]]
                assert values("manual") == ["2026-11-25", "2026-11-21"]
                assert "7 → 9 次" in data["manual"]["body"]
                expected = {
                    "single": ["2026-11-28", "2026-11-26"],
                    "end": [""],
                    "earlier": ["2026-11-28", ""],
                }
                assert values("back") == expected[case], values("back")
                chosen = "back" if case == "single" else "chosen"
                pair = {"single": [10, 11], "end": [10, 14], "earlier": [14, 11]}[case]
                assert values(chosen) == ["2026-11-28", "2026-11-26"]
                assert f"{pair[0]} → {pair[1]} 次" in data[chosen]["body"]
                assert "11-30" in data[chosen]["body"] and "中止" in data[chosen]["body"]
                for n, iid in zip(pair, data[chosen]["sources"], strict=True):
                    (row,) = [r for r in data["history"] if r["session_exercise_id"] == iid]
                    assert row["reps"] == n and row["set_uuid"] in data["originals"]
                    assert "修订 " + str(row["revision"]) in data["originals"]
                    if case == "single" and n == 11:
                        assert data["actual_ids"] == [row["set_uuid"]]
        result[name] = dict(
            browser=data["browser"], viewport=data["width"], screens=len(data["steps"])
        )
    assert len(result) == (10 if key == "after" else 6)
    return result


if __name__ == "__main__":
    root = Path(sys.argv[1])
    summary = dict(
        service=service_cases(root),
        ui={key: monitor(root, key) for key in ("base", "candidate", "after")},
    )
    (root / "audit.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    print(
        "PASS",
        len(summary["service"]),
        "service cases per build",
        sum(map(len, summary["ui"].values())),
        "browser journeys",
    )
