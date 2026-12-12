"""Additional synthetic boundary inputs. Run at repository root with PYTHONPATH=src:."""

import hashlib
import json
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report, load_report
from tests.monthly_report_v3_fixture import _actual_session
from tests.muscle_judgment_fixture import (
    BENCH,
    FLY,
    INCLINE,
    ZONE,
    seed_judgment_back_history,
    seed_judgment_user,
    training_clock,
)

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("local_boundaries")
root.mkdir(parents=True, exist_ok=False)
results = {}
for n, title in enumerate(
    (
        "完全空白",
        "仅有上月训练",
        "一条工作组",
        "中途换器械",
        "多部位同时展示，胸部动作分化",
        "加重后次数下降",
        "未填 RIR",
        "12 月四场下行",
    ),
    1,
):
    k = f"B{n:02d}"
    month = "2026-12" if n == 8 else "2026-11"
    with (
        tempfile.TemporaryDirectory() as folder,
        closing(Repository(Path(folder) / "q.sqlite3")) as repo,
    ):
        db = {}
        if n == 2:
            db = seed_judgment_user(repo, through="2026-10-31")
        if n == 4:
            db = seed_judgment_user(
                repo,
                alternate_bench_after=4,
                incline_last_after=10,
                bench=(8, 8, 11, 12, 8, 9),
                incline=(None,) * 6,
                fly=(None,) * 6,
            )
        if n == 5:
            db = seed_judgment_user(
                repo,
                bench=(8, 8, 8, 9, 10, 12),
                incline=(8, 8, 12, 10, 9, 8),
                incline_last_after=10,
            )
            db["back"] = seed_judgment_back_history(
                repo,
                days=(
                    "2026-10-20",
                    "2026-10-27",
                    "2026-11-03",
                    "2026-11-10",
                    "2026-11-17",
                    "2026-11-24",
                ),
            )
        if n in (3, 6, 7, 8):
            db = seed_judgment_user(repo, through="2026-10-01")
            for j in range(1 if n == 3 else 4):
                day = month + "-" + ("02", "09", "16", "23")[j]
                values = (
                    {BENCH: (11, 12, 8, 9)[j]}
                    if n != 8
                    else {BENCH: (11, 8, 7, 6)[j], INCLINE: (10, 8, 7, 6)[j], FLY: 12}
                )
                session = _actual_session(
                    repo, day, values, tuple(values), rir=None if n == 7 else 2
                )
                if n == 6 and j > 1:
                    orig = session["records"][BENCH]
                    with training_clock(day + "T18:34:00+08:00"):
                        session["records"][BENCH] = TrainingService(repo).edit_set(
                            orig["set_uuid"],
                            {"load_value": 65},
                            base_revision=orig["revision"],
                            event_id="changed-" + day,
                        )
                db[day] = session
        a = {
            "timezone": ZONE,
            "cutoff_time": ("2027-01-01" if n == 8 else "2026-12-01")
            + "T00:00:00+08:00",
            "selection_context": {},
        }
        r = create_report(
            repo,
            a,
            period="month",
            report_month=month,
            knowledge_root=Path(folder) / "no-knowledge",
        )
        md = r["markdown"]
        assert load_report(repo, r["report_id"])["markdown"] == md
        (root / (k + ".md")).write_bytes(md.encode())
        (root / (k + "-input.json")).write_text(
            json.dumps(db, ensure_ascii=False, indent=2, default=str)
        )
        obs = r["multi_period"].get("observation_summary") or {}
        results[k] = dict(
            title=title,
            month=month,
            identical_on_reload=True,
            sha256=hashlib.sha256(md.encode()).hexdigest(),
            targets=obs.get("targets"),
            coverage=obs.get("coverage"),
            analysis=a,
        )
        print(
            k,
            title,
            str(obs.get("coverage")),
            md.partition("## 本月判断")[2].partition("## 身体背景")[0].strip()[:184],
        )
(root / "receipt.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))
