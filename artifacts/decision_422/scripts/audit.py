"""Offline cross-check of delivered synthetic evidence. Run from any directory."""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

root = Path(__file__).resolve().parents[1]


def read(file):
    return json.loads((root / file).read_text())


def sha(file):
    return hashlib.sha256((root / file).read_bytes()).hexdigest()


def verify():
    base = read("checks/files.json")
    assert sha("healthzip-4.22.patch") == base["patch_sha256"]
    for row in base["files"]:
        assert sha("../../" + row["path"]) == row["after_sha256"], row["path"]
    match = [
        "before/main/A",
        "after/main/A",
        "training/A/before",
        "training/A/after",
        "training/A/rest",
        "visual/A",
    ]
    assert all(read(path + "/inputs.json") == read("visual/A/inputs.json") for path in match)
    x = read("visual/A/revision.json")
    assert x["id"] == x["pretraining"]["id"] == x["original"]["set_uuid"] == x["later"]["set_uuid"]
    assert x["later"]["reps"] == 7 and x["original"]["reps"] == 8
    assert x["later"]["revision"] > x["pretraining"]["revision"]
    assert all(
        p["revision"] == x["pretraining"]["revision"] and p["value"] == 8
        for p in x["weekly_and_monthly"]
    )
    visuals = {}
    for name in ["A/week", "A/month", "A-wed/wed", "A-wed/month"]:
        path = "visual/" + name + "/"
        doc = read(path + "signature.json")
        g = doc["observation_summary"]["graph"]
        r = read(path + "receipt.json")
        assert (
            not r["model_attempts"]
            and not r["errors"]
            and not r["console"]
            and not r["external"]
            and r["before"] == r["after"]
        )
        assert (
            sha(path + "report.md")
            == sha(path + "download.md")
            == r["download"]["sha256"]
            == doc["sha256"]
        )
        for k, m in r["views"].items():
            if k in ("390", "light-390", "dark-390", "light-1440", "dark-1440"):
                assert all(b["visible"] for b in m["boxes"].values())
            assert m["scroll"] <= m["width"] and not m["bad"]
            for key, ratio in m["ratios"].items():
                assert ratio >= (3 if key.startswith(("old-", "focus-")) else 4.5), (key, ratio)
        for key, info in r.items():
            if isinstance(info, dict) and "refs" in info:
                assert info["focus_returned"]
                for uid in info["refs"]:
                    mark = g["marks"][uid]
                    assert uid in info["text"] and mark["date"] in info["text"]
                    assert uid in (root / path / "download.md").read_text()
        if name.endswith("month"):
            assert len(g["sleep"]) == 6
            assert "405 分钟" in r["2026-11-10-sleep"]["text"]
            assert [len(r[f"median-{n}"]["refs"]) for n in range(3)] == [8] * 3
        else:
            assert len(g["sleep"]) == 2
            assert x["id"] in r["incline-last"]["refs"] if name == "A/week" else True
            assert all(
                "上斜" in g["marks"][uid]["exercise"]
                for k in ("incline-last", "incline-aligned")
                for uid in r[k]["refs"]
            )
        visuals[name] = dict(
            first_s=r["open_s"],
            switch_ms=[
                round(x["seconds"] * 1000, 1)
                for s in r["switches"].values()
                for x in (s if isinstance(s, list) else [s])
            ],
            profiles=len(r["views"]),
        )
    saved = read("training/A/after/actual-0.json")
    second = read("training/A/rest/actual-1.json")
    assert (saved["weight_kg"], saved["reps"], saved["rir"], saved["rest_recorded_s"]) == (
        60,
        10,
        2,
        None,
    )
    assert (second["rir"], second["rest_recorded_s"], second["rest_recorded_method"]) == (
        0,
        185,
        "manual",
    )
    week = (root / "training/A/after/next/report.md").read_text()
    assert all(
        text in week
        for text in ["已回升，持续回落的判断减弱", "是否回升仍待观察", "此前持平，本次没有新记录"]
    )
    legacy = Counter()
    for version in range(417, 422):
        for case in ["M01", "ordinary", "W02"]:
            path = f"compat/{version}/"
            rec = read(path + "reopened/" + case + "/receipt.json")
            assert rec["begin"] == rec["end"] and rec["reads"] == 31
            assert (
                len(
                    {
                        sha(path + stage + "/" + case + "/" + file + ".md")
                        for file in ("report", "history-390", "history-1440")
                        for stage in ("old", "reopened")
                    }
                )
                == 1
            )
            legacy.update({"reports": 1, "reads": rec["reads"], "browser_downloads": 2})
    stats = read("scale/summary.json")
    assert len(stats) == 4
    for m in stats:
        assert m["browser_first_reopen_s"] <= 3 and m["browser_hot_reopen_p95_s"] <= 1
        assert m["downloads_verified"] == 31 and m["read_only"]
        ui = read("scale/" + m["period"] + "-ui/" + m["scenario"] + ".json")
        assert ui["before"] == ui["after"] and all(
            r["download"]["frozen_exact"] and not r["model_attempts"] for r in ui["reads"]
        )
        assert sorted(x["seconds"] for x in ui["reads"][1:])[28] == m["browser_hot_reopen_p95_s"]
    assert read("original/receipt.json")["count"] == dict(
        cases=49, changed=14, groups=147, checks=49, phones=26, focus=20
    )
    assert read("branches/summary.json")["count"] == 18
    assert read("explanation/summary.json")["transport"] == 0
    return dict(
        base=base["base"],
        verified_paths=len(base["files"]),
        inputs_matched=match,
        legacy=legacy,
        revisions=x["id"],
        visuals=visuals,
        scale_downloads=sum(m["downloads_verified"] for m in stats),
    )


if __name__ == "__main__":
    print(json.dumps(verify(), ensure_ascii=False, indent=2))
    if "--manifest" in sys.argv:
        for line in (root / "manifest.sha256").read_text().splitlines():
            digest, name = line.split("  ", 1)
            assert sha(name) == digest, name
        print("All delivered evidence digests match.")
