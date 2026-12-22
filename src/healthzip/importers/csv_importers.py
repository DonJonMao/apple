"""Validated CSV imports for user-maintained strength, nutrition and logs."""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from contextlib import nullcontext
from datetime import date, datetime
from pathlib import Path
from typing import Any, Union

from healthzip.db.repository import Repository
from healthzip.normalize import LEGACY_SET_FIELDS, parse_number, stable_fingerprint
from healthzip.training import TrainingService
from healthzip.training.exchange_receipts import record_legacy
from healthzip.training.semantics import LB_TO_KG, numeric

from .tabular import CSVImportError, csv_rows


def _read(path: Union[str, Path]) -> tuple[list[dict[str, str]], list[str]]:
    return csv_rows(Path(path).read_bytes().decode("utf-8-sig"))


def _required(fields: list[str], required: set[str]) -> None:
    missing = sorted(required - set(fields))
    if missing:
        raise CSVImportError("missing columns: " + ", ".join(missing))


def _bool(value: str) -> int:
    if value.strip().lower() in {"1", "true", "yes", "y", "是"}:
        return 1
    if value.strip().lower() in {"0", "false", "no", "n", "否"}:
        return 0
    raise CSVImportError("warmup/is_warmup 列无效 " + value)


def _strength_fields(raw):
    row = {k: v.strip() for k, v in raw.items() if v.strip()}

    def alias(a, b, convert=str):
        values = {convert(row[k]) for k in (a, b) if k in row}
        if len(values) > 1:
            raise CSVImportError(f"{a}/{b} 列相互矛盾")
        return next(iter(values), None)

    if not (exercise := alias("exercise_name", "exercise")):
        raise CSVImportError("exercise_name 列不能为空")
    started = alias("datetime", "started_at")
    try:
        day = date.fromisoformat(row.get("date") or (started or "")[:10])
        if started and datetime.fromisoformat(started).date() != day:
            raise ValueError
    except ValueError as exc:
        raise CSVImportError("date/datetime 列无效或相互矛盾") from exc
    unit = row.get("weight_unit", "kg").lower()
    if unit not in {"kg", "lb", "lbs"} or (unit != "kg" and "weight" not in row):
        raise CSVImportError("weight_unit 列无效或与 weight_kg 矛盾")
    weight = numeric(row.get("weight"), "weight")
    kilos = numeric(row.get("weight_kg"), "weight_kg")
    if weight is not None:
        if unit != "kg":
            weight *= float(LB_TO_KG)
        if kilos is not None and not math.isclose(weight, kilos, rel_tol=1e-12):
            raise CSVImportError("weight/weight_kg 列相互矛盾")
        kilos = weight
    numbers = {"weight_kg": kilos}
    for key in ("reps", "set_number", "rir", "rpe"):
        if key in {"reps", "set_number"} and (numeric(row.get(key), key) or 0) > 2**63:
            raise CSVImportError(f"{key} 列数值过大")
        numbers[key] = numeric(row.get(key), key, integer=key in {"reps", "set_number"})
    for key, value in numbers.items():
        if value is None:
            if key in {"reps", "weight_kg"}:
                raise CSVImportError(f"{key} 列不能为空")
        elif (value > 2**63 - 1 if isinstance(value, int) else not math.isfinite(value)):
            raise CSVImportError(f"{key} 列数值过大")
    return {
        **numbers, "set_date": day.isoformat(), "started_at": started,
        "exercise_id": row.get("exercise_id"), "exercise_name": exercise,
        "variation": alias("variation", "exercise_variant") or "",
        "warmup": alias("warmup", "is_warmup", _bool),
        "legacy_raw_value": row.get("weight") or row["weight_kg"],
        **{k: raw.get(k, "") for k in ("notes", "equipment", "side", "range_of_motion")},
    }


def _strength_plan(rows, fields, repo, sha256):
    for names in ("date datetime", "exercise_name exercise", "weight weight_kg", "reps"):
        if not set(names.split()).intersection(fields):
            raise CSVImportError(f"CSV 第1行缺少列 {names}")
    if {"schema_version", "session_json", "instance_json", "manifest_json"}.intersection(fields):
        raise CSVImportError("CSV 第1行含训练交换协议列，请使用完整训练导入")
    plan, history = [], {}
    for line, raw in enumerate(rows, 2):
        key = stable_fingerprint(["legacy_csv", sha256, line])
        item = {"line": line, "fingerprint": key, "raw": raw, "status": "pending"}
        plan.append(item)
        try:
            data = _strength_fields(raw)
        except ValueError as exc:
            item.update(status="invalid", error=f"第{line}行列值无效 {exc}")
            continue
        item["values"] = data
        if repo is None:
            continue
        _resolve_occurrence(repo, item, history, sha256, line)
    return plan


def _resolve_occurrence(repo, item, history, sha256, line):
    """A CSV occurrence has one owner, including after transfer, edits or deletion."""
    key, data = item["fingerprint"], item["values"]
    receipt = repo.one(
        "SELECT raw_json,local_uuid FROM training_import_record WHERE source_name='legacy_csv' AND source_uuid=?",
        ("legacy:csv:" + key,),
    )
    if receipt:
        saved = json.loads(receipt["raw_json"])
        match = saved.get("matched")
        owner = repo.one(
            "SELECT deleted_at FROM strength_set WHERE fingerprint=? AND user_id='local' "
            "AND set_uuid IS NULL AND session_id IS NULL", (match,),
        )
        if (saved.get("sha256") != sha256 or saved.get("line") != line or saved.get("fingerprint") != key
                or not owner or receipt["local_uuid"] != "legacy:" + match):
            raise CSVImportError(f"第{line}行来源或原组与已存回执不一致")
        if saved.get("raw") is not None and "raw" in item:
            if saved["raw"] != item["raw"]:
                raise CSVImportError(f"第{line}行来源列与已存回执不一致")
        elif "raw" not in item:
            expected = saved.get("values") or _strength_fields(saved["raw"])
            if data != expected or (item["deleted"] and not owner["deleted_at"] and not saved.get("deleted")):
                raise CSVImportError(f"第{line}行已在来源端修订，请单独核对原组")
        item.update(status="duplicate", matched=match)
        return
    delivered = repo.one(
        "SELECT * FROM strength_set WHERE fingerprint=? "
        "AND user_id='local' AND set_uuid IS NULL AND session_id IS NULL", (key,),
    )
    if delivered and (delivered["source_method"], delivered["source_record_id"]) == ("legacy_csv", f"{sha256}:{line}"):
        if "raw" not in item:
            first = repo.one("SELECT raw_json FROM training_import_record WHERE source_uuid=?",
                             ("legacy:" + key,))
            original = json.loads(first[0]) if first else dict(delivered)
            if (any(original.get(k) != v for k, v in data.items())
                    or bool(original.get("deleted_at")) != item["deleted"]):
                raise CSVImportError(f"第{line}行与首次交换原件不一致，不能覆盖或忽略来源更改")
        item.update(status="duplicate", matched=key)
        return
    day = data["set_date"]
    if day not in history:
        history[day] = [dict(x) for x in repo.rows(
            "SELECT id,fingerprint,revision,deleted_at,exercise_name,exercise_id,started_at,"
            "set_number,weight_kg,reps,rir,rpe,warmup,range_of_motion,notes,equipment,variation,"
            "side,source_method,source_record_id FROM strength_set WHERE user_id='local' "
            "AND session_id IS NULL AND set_uuid IS NULL AND set_date=? ORDER BY id", (day,),
        )]
    candidates = [x for x in history[day] if (x["exercise_name"] or "").strip() == data["exercise_name"]
                  or (data["exercise_id"] and data["exercise_id"] == x["exercise_id"])]
    if candidates:
        item["candidates"] = candidates
    else:
        item["status"] = "new"


def transfer_occurrences(repo, rows, *, attached=False):
    """Only unattached rows with an explicit file/line can reuse a CSV decision."""
    history, plan, seen = {}, [], set()
    for offset, row in enumerate(rows, 1):
        key = row.get("fingerprint")
        if row.get("source_method") != "legacy_csv":
            if repo.one("SELECT 1 FROM training_import_record WHERE source_uuid=?", ("legacy:csv:" + str(key),)):
                raise CSVImportError("交换旧组缺少已确认的 CSV 来源")
            continue
        if attached:
            raise CSVImportError("独立 CSV 原组不能转入其他场次")
        sha, _, number = str(row.get("source_record_id")).partition(":")
        if (len(sha) != 64 or set(sha) - set("0123456789abcdef")
                or not number.isascii() or not number.isdecimal() or number.startswith("0") or int(number) < 2
                or key != stable_fingerprint(["legacy_csv", sha, int(number)])):
            raise CSVImportError("交换旧组来源与文件行号不一致")
        if key in seen:
            raise CSVImportError("同一 CSV 来源行重复出现，请核对交换文件")
        seen.add(key)
        values = {k: row.get(k) for k in (*LEGACY_SET_FIELDS, "exercise_id", "legacy_raw_value")}
        item = {"line": offset, "fingerprint": key, "values": values, "status": "pending",
                "sha256": sha, "source_line": int(number), "deleted": bool(row.get("deleted_at"))}
        _resolve_occurrence(repo, item, history, sha, int(number))
        plan.append(item)
    return plan


def select_occurrences(plan, choices):
    """Bind a one-to-one choice within each file, before any rows are written."""
    matched = {(x.get("sha256"), x["matched"]) for x in plan if "matched" in x}
    remaining = dict(choices or {})
    for item in plan:
        if item["status"] != "pending":
            continue
        line = item["line"]
        choice = remaining.pop(str(line), None)
        if choice is None:
            continue
        if choice == "new":
            item["status"] = "new"
            continue
        scope = (item.get("sha256"), choice)
        if not isinstance(choice, str) or not choice or scope in matched or choice not in {
            x["fingerprint"] for x in item["candidates"]
        }:
            raise CSVImportError(f"第{line}行须核对不同的原组")
        item.update(status="duplicate", matched=choice, selected=True)
        matched.add(scope)
    if remaining:
        raise CSVImportError("选择包含非待核行，请重新预览")


def _summary(plan):
    counts = Counter(x["status"] for x in plan)
    return {
        "rows": len(plan), "plan": plan,
        **{k: counts[k] for k in ("new", "duplicate", "pending", "invalid")},
        "errors": [{"line": x["line"], "error": x["error"]} for x in plan if "error" in x],
    }


def preview_strength_rows(rows, fields, repo, sha256):
    with repo.transaction() if repo else nullcontext():
        return _summary(_strength_plan(rows, fields, repo, sha256))


def import_strength_csv(path: Union[str, Path], repo: Repository) -> dict[str, Any]:
    raw = Path(path).read_bytes()
    return import_strength_rows(*csv_rows(raw.decode("utf-8-sig")), repo, sha256=hashlib.sha256(raw).hexdigest())


def import_strength_rows(rows, fields, repo: Repository, *, sha256=None, preview=None, choices=None):
    """Recheck the same dependency set and commit the accepted file occurrences together."""
    sha256 = sha256 or stable_fingerprint([fields, rows])
    if choices is not None and (preview is None or not isinstance(choices, dict)):
        raise CSVImportError("请先预览，再按行核对旧记录")
    svc = TrainingService(repo, initialize=False)
    with svc._transaction():
        plan = _strength_plan(rows, fields, repo, sha256)
        if preview is not None and plan != preview.get("plan"):
            raise CSVImportError("原组或导入回执已变化，请重新预览")
        select_occurrences(plan, choices)
        inserted = []
        for item in plan:
            if not item.pop("selected", False) and item["status"] != "new":
                continue
            line, key = item["line"], item["fingerprint"]
            if item["status"] == "new":
                values = dict(item["values"], fingerprint=key, source_method="legacy_csv",
                              source_record_id=f"{sha256}:{line}")
                uid, created = svc._insert_legacy_set(None, values)
                if not created:
                    raise CSVImportError(f"第{line}行未写入，已撤回整批")
                inserted.append(uid)
                item["matched"] = key
            record_legacy(svc, "legacy_csv", {
                "fingerprint": key, "sha256": sha256, "line": line, "raw": item["raw"],
                "matched": item["matched"],
            }, csv_line=True)
        svc.record_legacy_creation({"set_ids": inserted}, inserted, {"source": "legacy_csv", "sha256": sha256},
                                   imported=True)
        return {"kind": "strength", "inserted": len(inserted), **_summary(plan)}


def _import_observations(repo, rows, kind, table, convert):
    """The non-training formats accept individual rows and keep line diagnostics."""
    inserted = 0
    errors = []
    with repo.transaction(immediate=True):
        for line, row in enumerate(rows, 2):
            try:
                data = convert(row)
            except (ValueError, TypeError) as exc:
                errors.append({"line": line, "error": str(exc)})
                continue
            if repo.insert_external(table, data, data.keys()):
                inserted += 1
    return {"kind": kind, "rows": len(rows), "inserted": inserted, "errors": errors}


def import_nutrition_csv(path: Union[str, Path], repo: Repository) -> dict[str, Any]:
    rows, fields = _read(path)
    _required(fields, {"date", "log_status"})
    return _import_observations(repo, rows, "nutrition", "nutrition_day", _nutrition_fields)


def _nutrition_fields(row):
    day = row.get("date", "").strip()
    status = row.get("log_status", "unknown").strip().lower()
    if not day:
        raise CSVImportError("date is required")
    if status not in {"complete", "partial", "unknown"}:
        raise CSVImportError("log_status must be complete, partial or unknown")
    data = {
        "day": day,
        "energy_kcal": parse_number(row.get("energy_kcal")),
        "protein_g": parse_number(row.get("protein_g")),
        "carbohydrates_g": parse_number(
            row.get("carbohydrates_g") or row.get("carbohydrate_g")
        ),
        "fat_g": parse_number(row.get("fat_g")),
        "log_status": status,
        "source": row.get("source") or "csv",
        "notes": row.get("notes") or "",
        "import_batch_id": None,
    }
    data["fingerprint"] = stable_fingerprint(
        [
            data["day"],
            data["energy_kcal"],
            data["protein_g"],
            data["carbohydrates_g"],
            data["fat_g"],
            data["log_status"],
            data["source"],
        ]
    )
    return data


def import_measurements_csv(path: Union[str, Path], repo: Repository) -> dict[str, Any]:
    rows, fields = _read(path)
    _required(fields, {"value", "unit"})
    if not ({"date", "datetime"} & set(fields)):
        raise CSVImportError("missing date or datetime column")
    if not ({"measurement_type", "measurement"} & set(fields)):
        raise CSVImportError("missing measurement_type or measurement column")
    return _import_observations(repo, rows, "measurements", "body_measurement", _measurements_fields)


def _measurements_fields(row):
    measured = (row.get("datetime") or row.get("date") or "").strip()
    value = parse_number(row.get("value"))
    unit = row.get("unit", "").strip()
    if not measured or value is None or not unit:
        raise CSVImportError("date, value and unit are required")
    typ = (row.get("measurement_type") or row.get("measurement") or "").strip().lower()
    canonical = {
        "weight": "body_mass_kg",
        "body_mass": "body_mass_kg",
        "waist": "waist_cm",
        "height": "height_cm",
        "body_fat": "body_fat_fraction",
    }.get(typ, typ)
    if canonical == "body_mass_kg" and unit.lower() in {"lb", "lbs"}:
        value *= 0.45359237
        unit = "kg"
    elif canonical == "height_cm" and unit.lower() == "m":
        value *= 100
        unit = "cm"
    elif canonical == "body_fat_fraction" and (unit == "%" or value > 1):
        value /= 100
        unit = "fraction"
    data = {
        "measured_at": measured,
        "local_date": measured[:10],
        "body_part": row.get("body_part") or "",
        "value": value,
        "unit": unit,
        "canonical_type": canonical,
        "source": row.get("source") or "csv",
        "notes": row.get("notes") or "",
        "import_batch_id": None,
    }
    data["fingerprint"] = stable_fingerprint(
        [
            data[k]
            for k in (
                "measured_at",
                "body_part",
                "value",
                "unit",
                "canonical_type",
                "source",
            )
        ]
    )
    return data


def import_subjective_csv(path: Union[str, Path], repo: Repository) -> dict[str, Any]:
    rows, fields = _read(path)
    _required(fields, {"date"})
    return _import_observations(repo, rows, "subjective", "subjective_log", _subjective_fields)


def _subjective_fields(row):
    day = row.get("date", "").strip()
    if not day:
        raise CSVImportError("date is required")
    data = {
        "day": day,
        "energy_level": parse_number(row.get("energy_level")),
        "fatigue": parse_number(row.get("fatigue")),
        "soreness": parse_number(row.get("soreness")),
        "stress": parse_number(row.get("stress")),
        "sleep_quality": parse_number(row.get("sleep_quality")),
        "pain_location": row.get("pain_location") or "",
        "pain_level": parse_number(row.get("pain_level")),
        "illness_or_travel": row.get("illness_or_travel") or "",
        "notes": row.get("notes") or "",
        "import_batch_id": None,
    }
    data["fingerprint"] = stable_fingerprint(
        [
            data["day"],
            data["energy_level"],
            data["fatigue"],
            data["soreness"],
            data["stress"],
            data["sleep_quality"],
            data["pain_location"],
            data["pain_level"],
        ]
    )
    return data
