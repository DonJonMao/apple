"""Inspect fresh service results, independently of all old replay assertions."""

import json
import sys
from pathlib import Path


def verify(root):
    def data(path):
        return json.loads((root / path).read_text())

    chains = {f.parent.name: data(f) for f in (root / "chain").glob("*/timeline.json")}
    short = data("follow/summary.json")
    assert len(chains) == 11 and len(short) == 14
    assert all(len(c) == 3 for c in chains.values())
    assert sum(bool(c.get("question")) for t in chains.values() for c in t) == 27
    assert len(list((root / "chain").glob("*/month.md"))) == 11
    assert all(data("follow/" + c + ".json")["reopened"] for c in short)
    checks = {}

    def check(case, result):
        checks[case] = bool(result)

    for key in ("fall_after_omit", "fall_after_gain", "consistently_filled"):
        other = (
            key + "_no_intermediate_week"
            if key != "consistently_filled"
            else "filled_no_intermediate_week"
        )
        a, b = (chains[k][-1] for k in (key, other))
        check(
            key + "_eligibility", a["status"] == b["status"] == "observed_under_changed_conditions"
        )
        check(key + "_action", a["brief"]["action"] == b["brief"]["action"])
        for k, count in ((key, 1), (other, 3)):
            t = chains[k]
            x = t[-1]["question"]["followup"]
            check(k + "_origin", x["before"] == 8 and x["from_date"] == "2026-11-25")
            check(k + "_new_actuals", len(x["points"]) == count)
            check(
                k + "_history",
                [(q["date"], q["value"], q["rest_seconds"]) for q in x.get("history", [])]
                == [(q["day"], q["reps"], q["rest"]) for q in t],
            )
            check(
                k + "_new_ids",
                all(p.get("revision") and p["id"] in x["record_ids"] for p in x["points"]),
            )
            if k.startswith("fall_after_omit"):
                check(
                    k + "_both_directions",
                    all(
                        term in t[-1]["brief"]["finding"]
                        for term in ("少 2 次", "多 1 次", "185 秒", "11 月 25 日", "未填")
                    ),
                )
            else:
                check(
                    k + "_rest_filled",
                    "先记下实际休息" not in t[-1]["brief"]["action"]
                    and "185 秒" in t[-1]["brief"]["finding"],
                )

    for key in short:
        item = data("follow/" + key + ".json")
        q = item["followup"]
        refs = [(q["followup"]["from_ref"]["id"], q["followup"]["from_ref"]["revision"])]
        refs += [(p["id"], p["revision"]) for p in q["followup"]["points"]]
        check(
            key + "_matched_origins",
            refs == [(p["set_uuid"], p["revision"]) for p in item["actuals"]],
        )
    check(
        "both_changes",
        short["now185"]["week"] != short["rir_and_rest"]["week"]
        and "185 秒" in short["rir_and_rest"]["week"]["finding"]
        and "2→0" in short["rir_and_rest"]["week"]["finding"],
    )
    check(
        "method",
        short["same_value_different_method"]["status"] == "observed_under_changed_conditions"
        and all(
            term in short["same_value_different_method"]["week"]["finding"]
            for term in ("手记", "计时")
        ),
    )
    check(
        "keep_rebound",
        all(term in short["blank"]["next"]["action"] for term in ("上斜", "保持", "8", "10")),
    )
    print(
        json.dumps(
            {"checks": checks, "passed": sum(checks.values()), "total": len(checks)},
            ensure_ascii=False,
            indent=2,
        )
    )
    assert all(checks.values()), [k for k, v in checks.items() if not v]


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve())
