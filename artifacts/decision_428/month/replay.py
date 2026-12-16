"""Issue paired monthly variants through the normal training/import/report services."""

import json
import sys
from contextlib import chdir, closing
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from artifacts.decision_425.periods import build as f
from healthzip.importers.incremental import import_json_payload
from tests.integration.test_monthly_followup_handoff import _save_state
from tests.muscle_judgment_fixture import BACK, PULLDOWN, _condition

X, Y, Z = "custom.press", "custom.support", "custom.first"
CUSTOM = {X: "窄握卧推", Y: "辅助推举", Z: "新动作卧推"}
LONG = {
    X: "杠铃平板卧推（双手中握距，底部停顿，全程控制下降后上推）",
    Y: "杠铃平板卧推（双手窄握距，上端暂停，全程控制下降后上推）",
    Z: "杠铃上斜卧推（双手中握距，坐姿调节至第三级，按动作规范完成）",
}
B, F = f.B, f.F
REPS = {
    "up": [[7] * 3, [8] * 3, [9] * 3],
    "down": [[9] * 3, [8] * 3, [7] * 3],
    "flat": [[8] * 3] * 3,
    "middle": [[8, n, 8] for n in (9, 8, 7)],
    "peak": [[8, n, 8] for n in (8, 11, 9, 7)],
    "fronts": [[10, 7, 7, 8], [9, 7, 8, 8], [8] * 4],
    "offset": [[8] * 4, [8, 9, 7, 8], [8, 10, 6, 8]],
    "cancel": [[8] * 4, [9, 8, 8, 7], [10, 8, 8, 6]],
    "once": [[8, 8, n] for n in (9, 9, 7)],
    "twice": [[8, 8, n] for n in (9, 8, 7)],
    "rise": [[8, 8, n] for n in (9, 7, 9)],
    "partial": [[8, 8, n] for n in (9, 7, 8)],
    "planned": [[8] * 3, [8] * 2, [8] * 3],
    "actual": [[8] * 3, [8] * 2, [8] * 3],
}
SLEEP = {
    "shorter": [470, 420, 390],
    "equal": [450] * 3,
    "contrary": [450, 405, 450],
    "sparse": [450, 450, None],
    "shared": [450] * 3,
    "shared_actions": [450] * 3,
    "source": [450] * 3,
    "protocol": [450] * 3,
    "late": [450] * 3,
    "unrelated": [450] * 3,
    "tired": [450] * 3,
}
EFFORT = {
    "ease": [0, 1, 1, 2, 3, 3],
    "hard": [3, 2, 2, 1, 0, 0],
    "mixed": [
        0,
        None,
        dict(rir=2, rir_qualifier="at_least"),
        dict(rpe=8, rpe_scale="rir_rpe10"),
        3,
        3,
    ],
}
CASES = [*"ABCDEFGHIJ", "complex", *REPS, *EFFORT, *SLEEP, "long"]


def work(values):
    return [dict(reps=n, rir=2) for n in values]


def scenarios(name):
    if name in REPS or name in ("hold", "holdmix"):
        is_back = name == "hold"
        vals = (
            [[8] * 4, [8, 9, 7, 8], [7, 11, 6, 8]]
            if is_back
            else [[8] * 4, [8, 7, 9, 8], [8, 6, 10, 8]]
            if name == "holdmix"
            else REPS[name]
        )
        rows = []
        for ix, v in enumerate(vals):
            s = {PULLDOWN if is_back else B: work(v)}
            if name == "holdmix" and ix == len(vals) - 1:
                s[Z] = work([12])
            rows.append(
                dict(
                    day=f"2026-11-{4 + 7 * ix:02}",
                    sets=s,
                    target=BACK if is_back else f.CHEST,
                    planned={B: 3} if name == "actual" else {},
                )
            )
        return rows
    if name in SLEEP:
        vals = [9, 10, 8] if name == "contrary" else [10, 9, 8]
        return [
            dict(
                day=f"2026-11-{5 + 9 * i:02}",
                sleep=x,
                sets=(
                    {key: work([vals[i]]) for key in (B, f.I, F)}
                    if name == "shared_actions"
                    else {B: work([vals[i]] * (3 if name == "shared" else 1))}
                ),
            )
            for i, x in enumerate(SLEEP[name])
        ]
    if name in EFFORT:
        return [
            dict(
                day=f"2026-11-{3 + 5 * i:02}",
                sets={B: [dict(reps=10, **(n if isinstance(n, dict) else {"rir": n}))]},
            )
            for i, n in enumerate(EFFORT[name])
        ]
    if name == "long":
        return [
            dict(
                day=f"2026-11-{3 + i * 8:02}",
                sets={X: work([n]), Y: work([9]), Z: work([10])},
                alternate=X if i >= 2 else None,
            )
            for i, n in enumerate([8, 9, 8, 7])
        ]
    assert name in CASES
    src = Path(__file__).resolve().parents[2] / "decision_427/input/cases.json"
    rows = json.loads(src.read_text())["main"]["baseline"]["history"]
    for i, r in enumerate(rows[1:]):
        sets = r["sets"]
        if name in ("D", "complex"):
            sets[X] = work([11 - i, 6 + i])
        if name == "complex":
            sets[Y] = work([9] * (2 if i == 2 else 3))
            r["planned"] = {Y: 3}
        if name in ("B", "complex") and i == 4:
            sets[Z] = work([9])
        if name == "C" and i >= 3:
            sets[Z] = work([9 + i])
            if i == 4:
                r["alternate"] = Z
        if name == "G" and i >= 3:
            r["alternate"] = f.I
        if name == "H" and i == 4:
            del sets[F]
        if name == "J" and i == 2:
            sets[F].pop()
            r["planned"] = {F: 3}
    if name == "E":
        rows.append(dict(day="2026-11-27", sets={Z: work([9])}, target=None))
    if name == "F":
        rows.extend(
            dict(day=f"2026-11-{d:02}", sets={PULLDOWN: work([n])}, target=BACK)
            for d, n in ((5, 8), (13, 9), (27, 10))
        )
    if name == "I":
        rows = [dict(reversed(list(r.items()))) for r in reversed(rows)]
    return rows


def alternate_protocol(payload, *args, **kwargs):
    """Vary only the fixture's protocol before handing it to the real JSON importer."""
    payload["samples"][0]["protocol_id"] = "synthetic-confirmed-main-v2"
    return import_json_payload(payload, *args, **kwargs)


def seed(repo, name):
    svc = f.TrainingService(repo)
    rows = scenarios(name)
    with f.training_clock("2026-10-01T12:00:00+08:00"):
        for dev, kind, *_ in f.EQUIPMENT.values():
            for key in (dev, dev + "-alternate"):
                svc.create_equipment(key, kind, equipment_id=key)
        for key in CUSTOM:
            if any(key in r["sets"] for r in rows):
                svc.create_exercise(
                    LONG[key] if name == "long" else CUSTOM[key],
                    "repetitions",
                    "barbell",
                    "external_total_kg",
                    exercise_id=key,
                )
    if name == "unrelated":
        f.import_sleep(repo, datetime.fromisoformat("2026-11-28T18:00:00+08:00"), 360)
    for ix, r in enumerate(rows):
        t = datetime.fromisoformat(r["day"] + "T18:00:00+08:00")
        if r.get("sleep"):
            opts = {}
            if name == "source" and ix == 2:
                opts = dict(source="另一合成设备", device="other")
            if name == "late" and ix == 2:
                opts = dict(available_at=(t + timedelta(hours=1)).isoformat())
            if name == "protocol" and ix == 2:
                with patch("tests.sleep_strength_fixture.import_json_payload", alternate_protocol):
                    f.import_sleep(repo, t, r["sleep"], **opts)
            else:
                f.import_sleep(repo, t, r["sleep"], **opts)
        if name == "tired":
            with closing(f.Repository(repo.path)) as state_writer:
                _save_state(
                    state_writer,
                    (t - timedelta(minutes=15)).isoformat(),
                    fatigue=ix,
                    pain="denied",
                    muscle="chest",
                )
        target = r.get("target", f.CHEST)
        with f.training_clock(t) as clock:
            ses = svc.start_session(
                "合成记录",
                started_at=t.isoformat(),
                session_goals={"muscle_target_ids": [target]} if target else {},
            )
            counter = 0
            for pos, (exercise, values) in enumerate(r["sets"].items()):
                model = B if exercise in CUSTOM else exercise
                cond = _condition(model, r.get("alternate") == exercise)
                _, _, basis, unit, weight = f.EQUIPMENT[model]
                goals = None
                if target:
                    goals = f._selection(target, 1 if pos == 0 else None)
                    goals["sets"] = [
                        dict(
                            load_value=weight,
                            load_unit=unit,
                            load_basis=basis,
                            reps_min=8,
                            reps_max=12,
                        )
                    ] * r.get("planned", {}).get(exercise, len(values))
                act = svc.add_exercise(ses["id"], exercise, cond, goals, populate_sets=False)
                for valueset in values:
                    stamp = t + timedelta(minutes=3 + 4 * counter)
                    clock[0] = stamp - timedelta(minutes=1)
                    s = svc.add_set(
                        act["id"],
                        dict(set_type="work", completion_state="draft", reference_set=not counter),
                    )
                    clock[0] = stamp + timedelta(seconds=40)
                    svc.edit_set(
                        s["set_uuid"],
                        dict(
                            **valueset,
                            completion_state="completed",
                            load_unit=unit,
                            load_value=weight,
                            started_at=stamp.isoformat(),
                            ended_at=clock[0].isoformat(),
                            quality_status="acceptable",
                            pain_flag=False,
                        ),
                        base_revision=s["revision"],
                    )
                    counter += 1
            clock[0] += timedelta(minutes=4)
            svc.end_session(ses["id"], ended_at=clock[0].isoformat())
    return rows


def generate(out, name):
    dest = out / name
    dest.mkdir(parents=True)
    db = dest / ".local/healthzip.sqlite3"
    with chdir(dest), closing(f.Repository(db)) as repo:
        history = seed(repo, name)
        f.save(dest / "input.json", history)
        raw = f.independently(db)
        f.save(dest / "raw.json", raw)
        doc, s = f.issue(repo, f.MONTH_CUTOFF)
        txt = doc["markdown"].encode()
        (dest / "month.md").write_bytes(txt)
        f.save(dest / "month-summary.json", s)
        f.save(
            dest / "month.json",
            dict(
                report=doc["report_id"],
                version=doc["version"],
                sha256=sha256(txt).hexdigest(),
                cutoff=f.MONTH_CUTOFF,
                brief=s["brief"],
            ),
        )
        assert f.load_report(repo, doc["report_id"])["markdown"].encode() == txt
        assert raw == f.independently(db)
        for uid, mark in s["graph"]["marks"].items():
            assert [raw[uid]["revision"], raw[uid]["reps"]] == [mark["revision"], mark["value"]]
        print(name, s["brief"]["finding"], flush=True)


if __name__ == "__main__":
    for key in sys.argv[2:] or CASES:
        generate(Path(sys.argv[1]).resolve(), key)
