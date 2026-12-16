"""Check submitted synthetic receipts offline. This does not launch the product."""

import json
import struct
from pathlib import Path

HOME = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_text())


def audit(phase, name):
    folder = HOME / phase / name
    receipt = read(folder / "result.json")
    before = phase == "before"
    case = receipt["case"]
    viewport = receipt["viewport"]
    width, height = viewport["width"], viewport["height"]
    assert receipt["before"] == before
    assert struct.unpack(">II", (folder / "first.png").read_bytes()[16:24]) == (width, height)
    assert receipt["original"] + "\n" == (folder / "signed.txt").read_text()
    assert receipt["before_check"] == receipt["after_check"]
    assert (
        all(receipt["clicks"].values())
        and not receipt["errors"]
        and not receipt["console"]
        and not receipt["remote"]
    )
    assert receipt["landing"]["set"] == receipt["route"] == receipt["groups"][0]["set_uuid"]
    assert receipt["landing"]["instance"] == receipt["groups"][0]["instance_id"]
    assert receipt["landing"]["expected"]["role_number"] == 1
    assert receipt["theme"] == ("light" if width == 390 else "dark")
    assert receipt["font"] == ("24px" if width == 320 else "16px")
    for step in receipt["steps"].values():
        for view in ("page", "frame"):
            assert step[view]["client"] >= step[view]["width"]
    refs = []
    for field in ("review-pair", "review-later", "review-body"):
        if field in receipt:
            assert receipt[field + "-closed"]
            refs += receipt[field + "-refs"]
    for other in receipt["other"]:
        for row in other["opened"]:
            refs += row["refs"]
    for ref in refs:
        assert receipt["verified"][ref["sourceId"]][0] == int(ref["revision"])
    signed = receipt["signed"]
    task = signed["later_observation"]
    for check in signed["checks"]:
        assert any(
            g["set_uuid"] == check["set_uuid"]
            and g["revision"] == check["revision"]
            and g["instance_id"] == check["instance_id"]
            and g["set_position"] == check["set_position"]
            for g in receipt["groups"]
        )
        for point in check["records"]:
            assert receipt["verified"][point["id"]][:2] == [point["revision"], point["value"]]
    if task:
        assert task["prompt"] in receipt["boxes"]["later"]["text"]
        shown = {ref["sourceId"] for ref in receipt["review-later-refs"]}
        assert {p["id"] for p in task["records"]} <= shown
    if before:
        if case == "different":
            assert "看能否回升" in task["prompt"] and "看能否回升" in signed["action"]
        if case == "short" and width == 390:
            assert receipt["boxes"]["body"]["y"] > height
        if case == "baseline":
            assert task["set_position"] == 3
        return
    assert receipt["version"] == "session-pretraining-review-1.13.0"
    assert signed["version"] == "pretraining-reading-9"
    assert "有意进阶" not in receipt["visible"] + receipt["original"]
    boxes = receipt["boxes"]
    if width != 320:
        for k, v in boxes.items():
            assert 0 <= v["y"] < v["bottom"] <= height, (name, k, v)
        assert boxes["body"]["bottom"] < boxes["button"]["y"]
        assert boxes["button"]["height"] >= 44
    if case in ("different", "chest", "short", "nosleep", "unknown", "fatigue"):
        assert len(receipt["groups"]) == 9
        assert "8–12 次" in boxes["pair"]["text"] and "11/25" in boxes["pair"]["text"]
    if case in ("short", "chest", "different"):
        source = receipt["sources"]
        assert source["value"] == (225 if case == "short" else 480)
        assert source["baseline_daily_n"] == 3 and source["baseline_median"] == 450
        body = boxes["body"]["text"]
        assert "7 小时 30 分" in body and ("3 小时 45 分" if case == "short" else "8 小时") in body
        assert all(
            ref in receipt["review-body"]
            for ref in source["baseline_source_ids"] + source["current_source_ids"]
        )
        assert len(receipt["other"]) == 2 and sum(len(o["opened"]) for o in receipt["other"]) == 4
        assert "primary" in receipt["primary"]
    if case == "different":
        assert (task["set_position"], task["lower"], task["upper"], task["planned_rir"]) == (
            2,
            5,
            7,
            2,
        )
        assert "5–7 次" in task["prompt"] and "仅作参考" in task["prompt"]
        assert all(
            "看能否回升" not in value
            for value in (receipt["original"], receipt["visible"], receipt["accessible"])
        )
    elif case == "short":
        assert "核对记录是否完整" in body and "看能否回升" in task["prompt"]
    elif case == "fatigue":
        assert "明显疲劳" in receipt["visible"] and not task
    elif case == "unknown":
        assert "未自评" in receipt["visible"] and not task
    elif case == "nosleep":
        assert "暂无" in boxes["body"]["text"] and not signed["body"]
    elif case == "baseline":
        assert task["set_position"] == 4 and [p["value"] for p in task["records"]] == [7, 7, 6]
        assert "11 次" in boxes["pair"]["text"] and "计划余力" not in boxes["pair"]["text"]
        assert sum(receipt["verified"][p["id"]][1] for p in task["preceding_sets"]) == 26
        assert all(word in boxes["later"]["text"] for word in ("前 3 组合计 26 次", "实际休息未填"))
    elif case in ("eight", "five", "early"):
        assert receipt["historical_digest"] and task["set_position"] == 4
        if case == "early":
            assert "尚无新记录" in task["prompt"]
        else:
            assert task["missing_start"] and not task["relation"]
            assert [r["value"] for r in task["records"]] == [6, 8 if case == "eight" else 5]
            assert "手记 180 秒" in task["prompt"] and "缺组开始时刻" in task["prompt"]
            assert "→" not in task["sequence"]


def main():
    if not __debug__:
        raise RuntimeError("Run without -O")
    before = read(HOME / "before-service.json")
    after = read(HOME / "after-service.json")
    assert len(before) == len(after) == 20 and set(before) == set(after)
    assert set(before) == set(read(HOME / "samples.json")) - {"baseline"}
    assert (
        "看能否回升" in before["different"]["action"]
        and "看能否回升" not in after["different"]["action"]
    )
    assert "有意进阶" in before["under"]["action"]
    assert "保持" in after["allmax"]["action"]
    assert all("有意进阶" not in v["action"] for v in after.values())
    assert not after["noprotocol"].get("later") and "另记" in after["new_load"]["action"]
    assert "起点" in after["first"]["action"]
    names = sorted(p.name for p in (HOME / "before").iterdir() if p.is_dir())
    assert len(names) == 15
    for name in names:
        audit("before", name)
        audit("after", name)
    navigation = read(HOME / "navigation.json")
    assert len(navigation) == 25 and all(
        not row["errors"] and all(row["checks"].values()) for row in navigation.values()
    )
    appearance = read(HOME / "appearance.json")
    assert appearance["previous_unchanged"] and all(appearance["checks"].values())
    assert appearance["motion"]["transition"] == "0s"
    assert all(appearance[k]["filter"] == "none" for k in ("contrast", "solid", "forced"))
    for case, row in read(HOME / "legacy.json").items():
        assert (
            row["checked_before_and_after"]
            == read(HOME / "before" / f"{case}-390" / "result.json")["historical_digest"]
        )
    print(
        "20 paired service outputs, 15 paired browser captures, 25 navigation regressions and appearance/legacy receipts verified."
    )


if __name__ == "__main__":
    main()
