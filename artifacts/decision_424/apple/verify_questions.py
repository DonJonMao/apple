"""Offline check of the final3 real Streamlit and Chromium question pages."""

import json
import sys
from pathlib import Path

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent / "questions"


def get(path):
    return json.loads((root / path).read_text())


def check(case, name, *phrases, absent=()):
    text = (root / case / (name + ".txt")).read_text()
    for word in phrases:
        assert word in text, (case, name, word)
    for word in absent:
        assert word not in text, (case, name, word)


if not __debug__:
    raise SystemExit("Run without -O to check all assertions.")
cases = dict(empty=3, strength=4, weight=3, sleep=4, sdnn=4, combined=19, known=6)
for name, n in cases.items():
    assert (root / (name + ".exit")).read_text().strip() == "0"
    receipt = get(name + "/receipt.json")
    assert not receipt["errors"] and not receipt["blocked"]
    assert receipt["before"] == receipt["after"]
    assert len(receipt["steps"]) == n
    for step in receipt["steps"]:
        assert step["width"][:2] == [390, 390]
        assert (root / name / (step["label"] + ".png")).stat().st_size > 0
        check(
            name,
            step["label"],
            "问题分析",
            absent=("恢复完成", "肌肉增长了", "削弱这项解释的记录", "支持这项解释的记录"),
        )
    print(name, n)
check("empty", "W4-month", "尚无相关训练、体重或静息心率记录")
check("empty", "W5-month", "尚无体重、体组成或相关能量记录")
check("empty", "W6-month", "尚无同条件配对日")
check(
    "strength",
    "W4-sets",
    "杠铃平板卧推第 1 组",
    "60 kg × 9 次",
    "60 kg × 11 次",
    "动作、条件与组位",
)
check(
    "weight",
    "W5-month",
    "最近实测82 kg",
    "日中位数 80 kg",
    "中位数 80.5 kg",
    "旅行秤 最近实测74 kg",
    absent=("负荷/体重 0.",),
)
check("sleep", "W6-evidence", "0 个已配对日期", "7.5 小时", "6.0 小时", "当前缺少心率变异性 SDNN")
check("sdnn", "W6-evidence", "0 个已配对日期", "当前缺少睡眠事件", "实际 SDNN")
for q in ("W4", "W5", "W6"):
    for suffix in ("-custom", "-again"):
        check("combined", q + suffix, "按当前资料查看", "2026-12-12 00:00 — 2026-12-14 00:00")
    check(
        "combined", q + "-replay", "回放至所选范围结束时", absent=("家用秤", "旅行秤", "实际 SDNN")
    )
for q in ("W4", "W5"):
    check("combined", q + "-家用秤", "80.5 kg", absent=("旅行秤",))
    check("combined", q + "-旅行秤", "74.0 kg", absent=("家用秤",))
    check("combined", q + "-again", "80.5 kg", "74.0 kg")
check("combined", "W4-replay", "60 kg × 9 次", "60 kg × 11 次")
check(
    "combined",
    "W5-家用秤",
    "60 kg × 11 次，同时段此前称重 78 kg",
    "最近实测82 kg",
    "日中位数 80 kg",
)
check("combined", "W5-旅行秤", "60 kg × 9 次，同时段此前称重 74 kg")
check("combined", "W5-replay", "尚无体重")
check("combined", "W6-腕表", "实际 SDNN", "缺少同条件")
check("combined", "W6-手机", "当前缺少心率变异性 SDNN", absent=("实际 SDNN",))
check("combined", "W6-replay", "尚无相关睡眠或生理记录")
check("combined", "W6-again", "实际 SDNN", "未能配对的记录")
check("known", "W6-month", "08:30:00", "1 个配对日期、1 条 SDNN", "本组暂不能估计条件关联")
pair = get("known/paired.json")
assert (
    pair["status"] == "descriptive_only"
    and pair["pairs"][0]["value"] == 46
    and pair["pairs"][0]["sleep_hours"] == 7.5
)
assert pair["unmatched"][0]["reason"] == "同日测量前未见睡眠结束记录"
check(
    "known",
    "W6-unpaired",
    "06:15:00",
    "SDNN 99 ms",
    "同日测量前未见睡眠结束记录",
    "2026-10-19 17:00 — 2026-12-14 17:00",
    absent=("None", "00:00:00+00:00"),
)
check("empty", "W6-month", "尚无相关睡眠或生理记录", "核对所选范围")
assert pair["unmatched"][0]["value"] == 99
assert pair["unmatched"][0]["source_record_id"] == "health_sample:6"
print(len(cases), "isolated DBs,", sum(cases.values()), "question page captures passed")
