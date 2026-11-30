"""Actual comparable fly sessions with two repeated clues and a counterexample."""
from __future__ import annotations

import json
import tempfile
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from healthzip.db.repository import Repository
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report
from tests.product_refresh_fixture import CONDITION, EXERCISE

folder = Path(tempfile.mkdtemp(prefix="healthzip-repeated-clue-"))
with closing(Repository(folder / "synthetic.sqlite3")) as repo:
    service = TrainingService(repo)
    service.create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
    service.create_equipment("合成拉索", "cable", equipment_id="synthetic-cable")
    fly_condition = {**CONDITION, "equipment_instance_id": "synthetic-cable", "load_basis": "machine_setting",
                     "settings": {"pulley_height": 4}}
    sessions = []
    for day, prior, repetitions in ((7, 2, 10), (14, 4, 8), (21, 6, 10), (28, 8, 8)):
        start = datetime.fromisoformat(f"2026-11-{day:02d}T17:00:00+08:00")
        recorded = (start + timedelta(hours=1)).isoformat()
        with patch("healthzip.training.service.timestamp", side_effect=lambda value=None: timestamp(value) if value else recorded):
            session = service.start_session("合成推举与夹胸", started_at=start.isoformat())
            press = service.add_exercise(session["id"], EXERCISE, CONDITION)
            for index in range(prior):
                at = start + timedelta(minutes=2 + index * 4)
                service.add_set(press["id"], {"completion_state": "completed", "set_type": "work", "load_value": 30,
                    "load_unit": "kg", "reps": 10, "rir": 2, "started_at": at.isoformat(),
                    "ended_at": (at + timedelta(seconds=30)).isoformat()})
            fly = service.add_exercise(session["id"], "psa.ex.cable_chest_fly", fly_condition)
            service.add_set(fly["id"], {"completion_state": "completed", "set_type": "work", "load_value": 15,
                "load_unit": "kg", "reps": repetitions, "rir": 2, "started_at": (start + timedelta(minutes=45)).isoformat(),
                "ended_at": (start + timedelta(minutes=46)).isoformat()})
            service.end_session(session["id"], ended_at=(start + timedelta(minutes=55)).isoformat())
            sessions.append(session["id"])
    report = create_report(repo, {"cutoff_time": "2026-11-29T23:00:00+08:00", "timezone": "Asia/Shanghai"},
        period="week", knowledge_root="/home/sn_maozhifang/.cache/healthzip-product-validation-20261130/public-knowledge", include_details=True)
    clues = [c for c in report["multi_period"]["context"]["clues"] if "夹胸" in c["exercise"]]
    assert len(clues) == 1, clues
    clue = clues[0]
    assert (clue["contrast_count"], clue["lower_count"], clue["extra_prior_work_count"], clue["counterexample_count"]) == (3, 2, 2, 1)
    assert clue["support_dates"] == ["2026-11-14", "2026-11-28"]
    assert clue["counterexample_dates"] == ["2026-11-21"]
    assert clue["missing_rir_contrasts"] == 0
    assert clue["summary"] in report["markdown"]
    assert repo.one("SELECT COUNT(*) FROM review_action")[0] == 0
    output = Path("artifacts/product_20261130/reports/repeated-clue")
    output.mkdir(parents=True, exist_ok=True)
    (output / "week-report.md").write_text(report["markdown"])
    (output / "receipt.json").write_text(json.dumps({"synthetic_only": True, "complete": True,
        "session_ids": sessions, "clue": clue, "observations": {"fly_reps": [10, 8, 10, 8],
        "prior_press_work_sets": [2, 4, 6, 8], "recorded_rir": 2},
        "limitation": "同负荷同组位的记录线索及反例；不证明推举组数导致夹胸降低，也不构成个人风险或处方。"}, ensure_ascii=False, indent=2) + "\n")
print("Repeated clue 2/3, counterexample 1/3: passed")
