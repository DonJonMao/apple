"""Offline audit. The expected outcomes here apply only to the replacement."""

import hashlib
import sys
from pathlib import Path

from collect import read


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def audit(root):
    for version in ("base", "candidate", "final"):
        folder = root / version
        reports, groups, views, dialogs, history = 0, 0, 0, 0, 0
        cases = sorted(folder.glob("*/raw.json"))
        assert len(cases) == 34
        for path in cases:
            raw = read(path)
            groups += len(raw)
            for md in path.parent.glob("*.md"):
                reports += 1
                result = read(md.with_suffix(".json"))
                assert result["sha256"] == digest(md)
                for uid, m in result["marks"].items():
                    assert (m["value"], m["revision"]) == (raw[uid]["reps"], raw[uid]["revision"])
            for receipt in path.parent.glob("*/result.json"):
                d = read(receipt)
                views += 1
                history += receipt.parent.name.startswith("reopen-")
                assert d["read_only"] and not d["errors"] and d["overflow"] == 0
                period = path.parent / d["period"]
                if d["entry"] == "menu":
                    md = receipt.parent / "generated.md"
                else:
                    md = period.with_suffix(".md")
                    assert d["id"] == read(period.with_suffix(".json"))["report"]
                assert digest(md) == d["download"]["sha256"] == d["reopen"]["sha256"]
                assert d["download"]["frozen_exact"] and d["reopen"]["frozen_exact"]
                for proof in d["dialogs"]:
                    dialogs += 1
                    assert proof["refs"]
                    for uid, revision in proof["refs"]:
                        assert revision == raw[uid]["revision"]
        assert reports == 47 and groups == 1462
        print(version, len(cases), groups, reports, views, history, dialogs)
    final = root / "final"

    def result(case, period="month"):
        return read(final / case / (period + ".json"))

    def ui(case, view="month-390"):
        return read(final / case / view / "result.json")

    for name, values in dict(
        tie=[5, 13],
        other=[6, 12],
        reverse=[5, 13],
        equal=[8, 8],
        three=[5, 7, 13],
        offset=[5, 13],
        sleeptie=[5, 13],
        tieload=[5, 13],
        barrier=[5, 13],
    ).items():
        j = result(name)
        assert sorted(j["marks"][uid]["value"] for uid in j["latest_tied_refs"]) == values
        assert not j["highlight"] and all(r["last"]["after"] is None for r in j["rows"])
        assert "先后不明" in j["titles"]["month"]
    for name in ("tie", "sleeptie", "tieload"):
        d = ui(name)
        assert (
            not d["active"]
            and len(set(d["sessions"])) == 2
            and d["reset"] == {"active": 0, "stale": 0}
        )
        assert len(d["dialogs"][0]["refs"]) == 2
    d = ui("tie", "week-390")
    assert "本周实记 2 场，可比 0 场" in d["aligned"]
    assert [len(item["refs"]) for item in d["dialogs"]] == [2, 4]
    assert (
        "多 8 次" in ui("morning", "week-390")["initial"]
        and "少 8 次" in ui("evening", "week-390")["initial"]
    )
    assert "未能展开大型图表" in ui("longtie", "month-390-fallback")["initial"]
    j = result("later")
    (row,) = j["rows"]
    assert not j["latest_tied_refs"] and row["last"]["after"] == 7 and "末次 7 次" in row["course"]
    assert any(len(e["refs"]) == 3 for e in ui("later")["dialogs"])
    assert "7→6" in result("later2")["titles"]["month"]
    for name, phrase in [
        ("confirm", "11/25 条件未确认，11/26 条件已确认"),
        ("missing", "11/26 条件已确认，11/28 条件未确认"),
    ]:
        assert phrase in ui(name)["initial"]
        assert any(len(x["refs"]) == 2 and phrase in x["text"] for x in ui(name)["dialogs"])
    assert (
        "10→11" in result("confirm")["titles"]["month"]
        and "8→10" in result("missing")["titles"]["month"]
    )
    for name in ("dense", "incline", "only", "short", "solo", "mixed", "many"):
        j = result(name)
        h = j["highlight"]
        values = [j["marks"][k]["value"] for k in h["refs"]]
        assert values == (list(range(20, 7, -1)) if name == "many" else [15, 12, 10, 9, 8])
        assert h["total"] == 13 and "未复测" in j["brief"]["update"]
    for name, view in [
        ("dense", "month-390"),
        ("dense", "month-320"),
        ("dense", "month-1440"),
        ("incline", "month-390"),
        ("only", "month-390"),
        ("many", "month-390"),
        ("solo", "month-390"),
    ]:
        d = ui(name, view)
        assert "末五条" in d["initial"] and len(d["bars"]) == 5
        if view == "month-390":
            assert d["safety"]["height"] + d["safety"]["y"] <= 844
        assert len({round(x["bottom"]) for x in d["bars"]}) == 1
        assert all(
            x["lines"] < 1.1 and x["width"] >= 44 and "修订" in x["label"] for x in d["bars"]
        )
        opened = [x["refs"][0][0] for x in d["dialogs"] if x["name"].startswith("point")]
        assert opened == result(name)["highlight"]["refs"][-5:]
    for name in ("moved", "split", "two", "effort", "longtie"):
        assert not result(name)["highlight"]
    for name in ("order", "forward", "again", "recover", "duplicate", "steady"):
        j = result(name)
        move = j["order"]
        assert "原位置" in move["title"] and "新位置" in move["title"]
        assert set(move["refs"]) == {
            x[0] for v in ui(name)["dialogs"] if v["name"] == "order" for x in v["refs"]
        }
    assert "移到其前" in result("forward")["order"]["title"]
    assert "移到其后" in result("order")["order"]["title"]
    assert "从第 1 项移到第 2 项" in result("duplicate")["order"]["title"]
    assert "最近一次" in result("again")["order"]["title"]
    assert len(result("steady")["order"]["refs"]) == 6
    print("Verified report originals, sources, navigation and frozen downloads.")


if __name__ == "__main__":
    audit(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent)
