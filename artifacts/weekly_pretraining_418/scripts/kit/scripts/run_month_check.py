"""Run from the repository root, with PYTHONPATH=src:. and project deps.
Local synthetic data only, no LLM endpoint. Use an empty output directory.
"""

import hashlib
import json
import sys
import tempfile
from contextlib import closing
from datetime import datetime
from pathlib import Path

from healthzip.ai.muscle_judgment import _case_packet
from healthzip.analytics.muscle_judgment import prepare_report_judgments
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_muscle_judgment
from healthzip.workflows.report_reading import observation_action_reading
from tests.monthly_report_v3_fixture import (
    BENCH,
    CASES,
    CHEST,
    DAYS,
    TURN,
    append_monthly_v3_followup,
    import_sleep,
    seed_monthly_v3,
    training_clock,
)

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("local_month_run")
root.mkdir(parents=True, exist_ok=False)
for directory in ["reports", "inputs", "results"]:
    (root / directory).mkdir()


def put(path, value):
    (root / path).write_text(
        json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )


def digest(data):
    return hashlib.sha256(data.encode()).hexdigest()


custom = {
    "X01": ("止跌但仍处低位", (8, 9, 12, 10, 8, 8)),
    "X02": ("末次回升", (8, 9, 12, 10, 8, 9)),
    "X03": ("相同中位数，后段上升", tuple(sorted(TURN))),
    "X04": ("相同中位数，后段下降", tuple(sorted(TURN, reverse=True))),
    "X05": ("仅最后一次减少", (10, 10, 10, 10, 10, 9)),
    "X06": ("两次下降前睡眠均缩短", TURN),
    "X07": ("转折但未选择当前计划", TURN),
    "X08": ("全部动作记录持平", (12,) * 6),
    "X09": ("最近一场才回落", (8, 9, 10, 11, 12, 10)),
}
for key, (title, series) in custom.items():
    CASES[key] = dict(title=title, bench=series, incline=series, sleep=key != "X06")
rows = {}


def gen(repo, s, key, title, expected, month="2026-11"):
    a = dict(s["analysis"])
    if month == "2026-12":
        a["cutoff_time"] = "2026-12-03T00:00:00+08:00"
    r = create_report(
        repo,
        a,
        period="month",
        report_month=month,
        knowledge_root=tmp / "no-knowledge",
        include_details=True,
    )
    md = r["markdown"]
    suffix = (
        md.split("## 关键记录", 1)[-1].split("<details>", 1)[0]
        if "## 关键记录" in md
        else ""
    )
    keyrows = [line for line in suffix.splitlines() if line.startswith("|20")]
    assert sorted(keyrows) == sorted(expected), (key, keyrows, expected)
    (root / "reports" / (key + ".md")).write_bytes(md.encode())
    obs = r["multi_period"]["observation_summary"]
    assert load_report(repo, r["report_id"])["markdown"].encode() == md.encode()
    entry = (
        read_muscle_judgment(repo, r, r["muscle_judgments"][0]["target_id"])
        if r["muscle_judgments"]
        else {}
    )
    front = md.partition("<details>")[0]
    action = front.partition("## 下一步")[2].partition("## 关键记录")[0].strip()
    lines = [observation_action_reading(item) for item in obs["actions"]]
    packet = None
    if key in ("M01", "X07"):
        case = next(
            c
            for c in prepare_report_judgments(
                {**r["multi_period"], "calendar_facts": r["calendar_facts"]}
            )
            if c["target_id"] == CHEST
        )
        packet = _case_packet(case, False)[0]["target"]
    rows[key] = dict(
        title=title,
        month=month,
        report_id=r["report_id"],
        sha256=digest(md),
        chars=len(md),
        utf8_bytes=len(md.encode()),
        main_chars=len(front.rstrip()),
        main_before_table_chars=len(front.partition("## 关键记录")[0].rstrip()),
        key_records_checked=len(expected),
        expected_records=expected,
        identical_on_reload=True,
        coverage=obs["coverage"],
        last_date=obs["last_training_date"],
        status=entry.get("status"),
        model_packet_target_dry_run=packet,
        targets=obs["targets"],
        body=obs["body"],
        actions=lines,
        action_states=[(o["exercise"], o["status"]) for o in obs["actions"]],
        action_text_sha256=digest("\n".join(sorted(lines))),
        action_section_sha256=digest(action),
        raw_next_step=action,
    )
    put(
        "results/" + key + ".json",
        dict(
            summary=obs,
            entry_status=entry.get("status"),
            entry_reason=entry.get("reason"),
            descriptive_facts=entry.get("descriptive_facts"),
        ),
    )
    print(key, len(md), len(expected), rows[key]["action_states"], packet, flush=True)
    return r


def table(day, b=None, i=None, f=None):
    return [
        f"|{day}|{name}／1|{load}|{n}|2|"
        for name, load, n in [
            ("杠铃平板卧推", "合计外重60 kg", b),
            ("上斜哑铃卧推", "每只20 kg", i),
            ("绳索夹胸", "器械刻度4 level", f),
        ]
        if n is not None
    ]


for key in ["M01", "M03", "M04", "M06", "M07", "M08", "M09", *custom]:
    with (
        tempfile.TemporaryDirectory() as tmpd,
        closing(Repository(Path(tmpd) / "core.db")) as repo,
    ):
        tmp = Path(tmpd)
        data = CASES[key]
        s = seed_monthly_v3(repo, key, with_plan=key != "X07")
        if key == "X06":
            for day, minutes in zip(DAYS, [450, 450, 450, 450, 450, 450, 405, 375]):
                item = import_sleep(
                    repo,
                    datetime.fromisoformat(day + "T18:00:00+08:00"),
                    minutes,
                    source="v3 合成主睡眠手表",
                    namespace="v3-synthetic-sleep-exporter",
                )
                s["sleep"].append(
                    dict(
                        training_date=day,
                        minutes=minutes,
                        start=item["start"],
                        end=item["end"],
                    )
                )
        put("inputs/" + key + ".json", s)
        expected = sum(
            [
                table(day, b, i, 12)
                for day, b, i in zip(DAYS[2:], data["bench"], data["incline"])
            ],
            [],
        )
        original = gen(repo, s, key, data["title"], expected)
        if key in ["M01", "M03", "M04", "M06", "M07", "M08"]:
            follow = {
                "M01": ("F01", "仅平板回升，未练上斜", 10, None),
                "M03": ("F02", "下降后两项均维持8次", 8, 8),
                "M04": ("F03", "原先分化，新增两项反向变动", 11, 9),
                "M06": ("F04", "恢复原顺序后上斜回升", 9, 10),
                "M07": ("F05", "修订后原基线受限，仅新增平板", 10, None),
                "M08": ("F06", "一项升一项降", 10, 7),
            }
            k, t, b, i = follow[key]
            extra = dict(original=key, day="2026-12-02", bench=b, incline=i)
            if k == "F05":
                base = s["sessions"]["2026-11-25"]["records"][BENCH]
                with training_clock("2026-12-01T12:00:00+08:00"):
                    extra["correction"] = TrainingService(repo).edit_set(
                        base["set_uuid"],
                        {
                            "reps": 6,
                            "pain_flag": True,
                            "quality_status": "technique_limited",
                        },
                        base_revision=base["revision"],
                        event_id="check-baseline-correction",
                    )
            extra["new_session"] = append_monthly_v3_followup(repo, bench=b, incline=i)
            put("inputs/" + k + ".json", extra)
            gen(repo, s, k, t, table("2026-12-02", b, i), "2026-12")
            assert (
                load_report(repo, original["report_id"])["markdown"]
                == original["markdown"]
            )
            rows[k].update(original=key, original_unchanged=True)
            if k == "F05":
                points = json.loads((root / "results/F05.json").read_text())[
                    "descriptive_facts"
                ]
                rows[k]["revised_base"] = [
                    {
                        field: p.get(field)
                        for field in (
                            "date",
                            "revision",
                            "value",
                            "comparison_eligible",
                            "limitations",
                        )
                    }
                    for f in points
                    for p in f["points"]
                    if p["id"] == base["set_uuid"]
                ]
    put("receipt.json", rows)
