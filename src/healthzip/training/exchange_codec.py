"""Private transfer encodings. Both carry the same session, receipt edges and seal.

The seal proves transport completeness, never authorship. Changes in provenance
alone remove *all* permission to advance, even if the values are still intact.
"""
from __future__ import annotations

import csv
import fcntl
import hashlib
import io
import json
import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from healthzip.db.workspace import check_output, exchange_journal, staged_output
from healthzip.importers.tabular import CSVImportError, csv_rows

from .exchange_history import digest
from .semantics import ACTUAL_FIELDS, TrainingError, json_text

VERSION = "1.4.0"
LEGACY = "1.3.0"
FORMAT = "healthzip.training.bundle"
_COLUMNS = (
    "schema_version", "session_json", "instance_json", "exercise_definition_json",
    "equipment_json", "set_uuid", "source_revision", "available_at", "planned_json",
    "deleted_at", "reference_declared_at", "source_bases_json", *ACTUAL_FIELDS,
)
_FIELDS = (*_COLUMNS[:12], "condition_json", "set_meta_json", "manifest_json", *_COLUMNS[12:])
_INDEX = ("set_uuid", "available_at", "deleted_at", "reference_declared_at")


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise TrainingError("JSON 中字段重复，请保留原件并重新导出")
    return obj


def _load(value):
    return json.loads(value, object_pairs_hook=_unique)


def _except(data, *keys):
    return {k: v for k, v in data.items() if k not in keys}


def _entities(session):
    yield "session:" + session["session_uuid"], session
    for move in session["exercises"]:
        yield "exercise:" + move["id"], move
        for row in move["sets"]:
            yield row["set_uuid"], row


def _seal(session):
    """Ordered members and typed values cover nulls, empty strings and omitted rows."""
    return {
        "session_uuid": session["session_uuid"],
        "members": digest([(uid, _except(record, "exercises", "sets", "source_bases"))
                           for uid, record in _entities(session)]),
        "edges": digest([(uid, record.get("source_bases")) for uid, record in _entities(session)]),
        "sets": [r["set_uuid"] for move in session["exercises"] for r in move["sets"]],
        "rows": sum(max(1, len(m["sets"])) for m in session["exercises"]) or 1,
    }


def _legacy(bundle):
    return {key: bundle[key] for key in ("legacy_sessions", "legacy_unassigned_sets")}


def _summary(bundle):
    return {
        "exported_at": bundle["exported_at"], "blocked": bundle["blocked"],
        "dependencies": digest([bundle["exercise_definitions"], bundle["equipment"]]),
        "legacy": digest(_legacy(bundle)) if any(_legacy(bundle).values()) else None,
        "sessions": digest({s["session_uuid"]: s["integrity"] for s in bundle["sessions"]}),
        "audit": digest(bundle.get("source_events", [])),
    }


def seal(bundle, bases):
    for session in bundle["sessions"]:
        session.pop("rest_timer", None)
        for uid, record in _entities(session):
            record["source_bases"] = bases.get(uid)
        # The flat array is a compatibility projection only.
        session["sets"] = [r for move in session["exercises"] for r in move["sets"]]
        session["integrity"] = _seal(session)
    bundle["manifest"] = _summary(bundle)
    return bundle


def _verify(bundle, *, csv_file):
    manifest = bundle["manifest"]
    # Check the index before looking at the rows, including an entirely
    # missing last session. A bad session never authorizes its own deletion.
    summary = _summary(bundle)
    if any(summary[key] != manifest[key] for key in summary if key != "audit"):
        raise TrainingError("训练文件清单、依赖或旁件不完整，请重新导出")
    for session in bundle["sessions"]:
        expected = session.pop("integrity")
        actual = _seal(session)
        nested = [r for move in session["exercises"] for r in move["sets"]]
        if any(actual[k] != expected[k] for k in actual if k != "edges") or (
            session.get("sets", nested) != nested
        ):
            session["_invalid"] = "本场动作、原组或字段与完整性清单不符，请重新导出"
        if actual["edges"] != expected["edges"] or (
            not csv_file and manifest["audit"] != summary["audit"]
        ):
            for _, record in _entities(session):
                record.pop("source_bases", None)
            session["_unverified"] = True
        session["sets"] = nested
    return bundle


def _csv_rows(bundle):
    machines = {x["id"]: x for x in bundle["equipment"]}
    for session in bundle["sessions"]:
        parent = {"session_json": json_text(_except(session, "sets", "exercises"))}
        if not session["exercises"]:
            yield parent
        for instance in session["exercises"]:
            action = {
                **parent, "instance_json": json_text(_except(instance, "sets", "exercise")),
                "exercise_definition_json": json_text(instance["exercise"]),
                "equipment_json": json_text(machines.get(instance["condition"].get("equipment_instance_id"))),
            }
            if not instance["sets"]:
                yield action
            for row in instance["sets"]:
                fields = {key: row.get(key) for key in (*_INDEX, *ACTUAL_FIELDS)}
                metadata = _except(row, *fields, "revision", "source_bases", "condition", "planned")
                yield {
                    **action, **fields, "source_revision": row["revision"],
                    "source_bases_json": json_text(row["source_bases"]),
                    "condition_json": json_text(row["condition"]),
                    "planned_json": json_text(row["planned"]),
                    "set_meta_json": json_text({
                        "fields": metadata, "empty": [k for k, v in fields.items() if v == ""],
                        "number": [k for k, v in fields.items() if type(v) in (int, float)],
                    }),
                }


def _decode_row(record, instance, *, legacy):
    metadata = {} if legacy else _load(record["set_meta_json"])
    fields = {k: record[k] if record[k] or k in metadata.get("empty", ()) else None
              for k in (*_INDEX, *ACTUAL_FIELDS)}
    for key in metadata.get("number", ()):
        if fields[key] is not None:
            fields[key] = _load(fields[key])
    if legacy:
        for key in ("reference_set", "pain_flag"):
            if fields[key] is not None:
                flag = fields[key].lower()
                if flag not in {"true", "false", "1", "0"}:
                    raise TrainingError(f"{key} 必须明确布尔或空")
                fields[key] = flag in {"true", "1"}
    return {
        **metadata.get("fields", {}), **fields,
        "revision": int(record["source_revision"]) if record["source_revision"] else None,
        "source_bases": _load(record.get("source_bases_json") or "null"),
        "planned": _load(record["planned_json"] or "{}"),
        "condition": instance["condition"] if legacy else _load(record["condition_json"]),
        **({"_implicit_condition": True} if legacy else {}),
    }


def _decode_csv(records, sidecar):
    sessions, definitions, machines = {}, {}, {}
    legacy = records[0]["schema_version"] == LEGACY
    manifest = {} if legacy else _load(records[0]["manifest_json"])
    for record in records:
        if not record["session_json"] and not legacy and len(records) == 1:
            continue
        meta = _load(record["session_json"])
        session = sessions.setdefault(json_text(meta), {**meta, "exercises": [], "sets": []})
        if not record["instance_json"]:
            if record["set_uuid"]:
                raise TrainingError("训练组缺少动作")
            continue
        instance = _load(record["instance_json"])
        definition = _load(record["exercise_definition_json"])
        machine = _load(record["equipment_json"] or "null")
        key = (definition["exercise_id"], definition["definition_version"])
        if definitions.setdefault(key, definition) != definition:
            raise TrainingError("同一动作定义存在多个版本")
        if machine and machines.setdefault(machine["id"], machine) != machine:
            raise TrainingError("同一器械存在多个配置")
        current = next((x for x in session["exercises"] if x["id"] == instance["id"]), None)
        if current is None:
            current = {**instance, "exercise": definition, "sets": []}
            session["exercises"].append(current)
        elif _except(current, "sets", "exercise") != instance or current["exercise"] != definition:
            raise TrainingError("同一动作实例在文件内有多个版本，请核对后再导入")
        if record["set_uuid"]:
            row = _decode_row(record, instance, legacy=legacy)
            current["sets"].append(row)
            session["sets"].append(row)
    bundle = {
        "schema_version": LEGACY if legacy else VERSION, "format": FORMAT,
        "sessions": list(sessions.values()), "exercise_definitions": list(definitions.values()),
        "equipment": list(machines.values()), "source_events": [], "manifest": manifest,
        "legacy_sessions": [], "legacy_unassigned_sets": [], "blocked": manifest.get("blocked", []),
        "exported_at": manifest.get("exported_at"),
    }
    if manifest.get("legacy"):
        if sidecar is None or hashlib.sha256(sidecar).hexdigest() != manifest["sidecar"]:
            raise TrainingError("训练文件缺少配套旧记录旁件或旁件发生变化")
        bundle.update(_legacy(_load(sidecar)))
    return bundle if legacy else _verify(bundle, csv_file=True)


def _read_csv(text, sidecar):
    try:
        rows, names = csv_rows(text)
    except CSVImportError as exc:
        raise TrainingError(str(exc)) from exc
    if "schema_version" not in names:
        if {"session_json", "instance_json", "manifest_json"}.intersection(names):
            raise TrainingError("训练 CSV 第1行缺少版本列")
        return {"legacy_csv": True, "rows": rows, "columns": names}
    if not text.endswith("\n"):
        raise TrainingError("训练 CSV 末尾不完整，请等待写入完成或重新导出")
    groups = {}
    for index, row in enumerate(rows, 2):
        version = row["schema_version"]
        if version not in (LEGACY, VERSION):
            raise TrainingError(f"第{index}行版本不受支持")
        columns = set(_COLUMNS if version == LEGACY else _FIELDS)
        if set(names) not in (columns, columns - {"source_bases_json"}):
            raise TrainingError(f"第{index}行字段数不符、缺列或包含额外列")
        groups.setdefault(row.get("manifest_json"), []).append(row)
    if not groups:
        raise TrainingError("训练 CSV 缺少完整数据行")
    bundles = [_decode_csv(rows, sidecar) for rows in groups.values()]
    return _combine(bundles)


def _combine(bundles):
    combined = bundles[0]
    for bundle in bundles[1:]:
        if bundle["schema_version"] != combined["schema_version"]:
            raise TrainingError("同一文件中不允许混用交换版本")
        for key in ("sessions", "exercise_definitions", "equipment", "blocked"):
            combined[key].extend(bundle[key])
    return combined


def _sidecar(path):
    return path.with_suffix(path.suffix + ".legacy.json")


def read_document(path):
    path = Path(path).expanduser()
    with _generation(path):
        raw = path.read_bytes()
        side = _optional(_sidecar(path)) if path.suffix.lower() == ".csv" else None
    text = raw.decode("utf-8-sig")
    if path.suffix.lower() == ".json":
        data = _load(text)
        if data.get("schema_version") == VERSION:
            if "session" in data and data["session"] != (
                data["sessions"] or [i["session"] for i in data["legacy_sessions"]]
            )[0]:
                raise TrainingError("单场训练与整包快照不一致")
            if "events" in data and data["events"] != data["source_events"]:
                raise TrainingError("单场训练来源信息不一致")
            if data.get("format") != FORMAT:
                raise TrainingError("缺少训练完整性清单")
            _verify(data, csv_file=False)
        elif data.get("schema_version") != LEGACY:
            raise TrainingError("不支持此训练交换 schema_version")
        elif data.get("format") != FORMAT:
            if "session" not in data:
                raise TrainingError("不是 HealthZIP 训练交换文件")
            session = data["session"]
            data.update(sessions=[session], source_events=data.get("events", []),
                        exercise_definitions=[i["exercise"] for i in session.get("exercises", [])])
    elif path.suffix.lower() == ".csv":
        data = _read_csv(text, side)
    else:
        raise TrainingError("请选择 JSON 或 CSV 文件")
    wire = data.get("manifest", {}).get("wire")
    if wire is not None:
        # Hash the exact bytes, omitting only the digest itself. Per-session
        # seals still isolate bad records and unproven ancestry in a damaged
        # multi-session transfer, so those records can never write as trusted.
        if not isinstance(wire, str) or len(wire) != 96:
            raise TrainingError("文件完整性标记损坏")
        expected = hashlib.sha256(raw.replace(wire.encode(), wire[:32].encode())).hexdigest()
        sessions = data.get("sessions", [])
        if (wire[32:] != expected and len({s["session_uuid"] for s in sessions}) == len(sessions)
                and not any(s.get("_invalid") or s.get("_unverified") for s in sessions)):
            message = "训练交换文件字节发生变化，请重新导出"
            if not sessions or data.get("legacy_sessions"):
                raise TrainingError(message)
            for session in sessions:
                session["_invalid"] = message
    data["_sha256"] = hashlib.sha256(raw).hexdigest()
    return data


def _write(path, encoded):
    with path.open("xb") as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(encoded)
        stream.flush()
        os.fsync(stream)


def _optional(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _pair(path):
    return _optional(path), _optional(_sidecar(path))


def _proof(path, old, new):
    # A missing member differs from an empty file. The journal never supplies a target path.
    hashes = [hashlib.sha256(data).hexdigest() if data is not None else None
              for data in (*old, *new)]
    return json_text([path.name, hashes]).encode()


def _check_pair(database, path):
    check_output(database, path, pair=True)
    check_output(database, _sidecar(path), pair=True)


def _owned_side(main, side):
    if side is not None:
        if main is not None:
            data = _read_csv(main.decode("utf-8-sig"), side)
            manifest = data.get("manifest", {})
            if manifest.get("legacy") and manifest.get("sidecar") == hashlib.sha256(side).hexdigest():
                return
        raise TrainingError("既有旁件不属于该 CSV，请保留原件并另选路径")


def _recover(path, fd, *, database=None, rollback=False):
    """CSV is installed last. A crash before that restores the previous companion."""
    journal = exchange_journal(path)
    if not os.path.lexists(journal):
        return
    error = "无法确认 CSV 和旁件的完整代次，请保留原件并核对 " + str(journal)
    _check_pair(database, path)
    if journal.is_symlink() or not journal.is_dir() or journal.stat().st_uid != os.getuid():
        raise TrainingError(error)
    allowed = {"proof", "old.csv", "new.csv", "old.csv.legacy.json", "new.csv.legacy.json",
               "data.csv", "data.csv.legacy.json"}
    if any(p.name not in allowed or p.is_symlink() or not p.is_file() for p in journal.iterdir()):
        raise TrainingError(error)
    old, new = _pair(journal / "old.csv"), _pair(journal / "new.csv")
    if new[0] is None or _optional(journal / "proof") != _proof(path, old, new):
        raise TrainingError(error)
    _owned_side(*old)
    _owned_side(*new)
    for staged, expected in zip(_pair(journal / "data.csv"), new):
        if staged is not None and staged != expected:
            raise TrainingError(error)
    current = _pair(path)
    if current not in (old, (old[0], new[1]), new):
        raise TrainingError(error)
    wanted = new if current == new and not rollback else old
    with TemporaryDirectory(dir=path.parent) as stage:
        # Restore the CSV first if the final rename itself raised after taking effect.
        # A second interruption still leaves a recognizable old-main/new-side pair.
        for target, before, after in zip((path, _sidecar(path)), current, wanted):
            if before == after:
                continue
            check_output(database, target, pair=True)
            if after is None:
                target.unlink()
            else:
                temp = Path(stage) / "restore"
                _write(temp, after)
                os.replace(temp, target)
            os.fsync(fd)
        if _pair(path) != wanted:
            raise TrainingError(error)
        journal.rename(Path(stage) / "finished")
        os.fsync(fd)


@contextmanager
def _generation(path, database=None):
    """Serialize HealthZIP file access only. External programs can see the two renames."""
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        if path.name.endswith(".legacy.json") and path.name != ".legacy.json":
            main = path.with_name(path.name.removesuffix(".legacy.json"))
            _recover(main, fd, database=database)
            if database is not None and main.exists():
                raise TrainingError("此文件可能是 CSV 旁件，请另选导出路径")
        _recover(path, fd, database=database)
        yield fd
    finally:
        os.close(fd)


def _commit_pair(database, path, temp, fd):
    _check_pair(database, path)
    old, new = _pair(path), _pair(temp)
    _owned_side(*old)
    pending = temp.parent
    for name, pair in (("old.csv", old), ("new.csv", new)):
        main = pending / name
        for part, content in zip((main, _sidecar(main)), pair):
            if content is not None:
                _write(part, content)
    _write(pending / "proof", _proof(path, old, new))
    directory = os.open(pending, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
    pending.rename(exchange_journal(path))
    temp = exchange_journal(path) / temp.name
    try:
        os.fsync(fd)
        _check_pair(database, path)
        if _pair(path) != old:
            raise TrainingError("导出目标已改变，请保留原件并核对")
        if new[1] is not None:
            _sidecar(temp).replace(_sidecar(path))
        elif old[1] is not None:
            _sidecar(path).unlink()
        os.fsync(fd)
        check_output(database, path, pair=True)
        temp.replace(path)
        os.fsync(fd)
        if _pair(path) != new:
            raise TrainingError("导出复读不一致，请保留原件并核对")
        exchange_journal(path).rename(pending)
        os.fsync(fd)
    except BaseException:
        if pending.exists() and not exchange_journal(path).exists():
            pending.rename(exchange_journal(path))
        _recover(path, fd, database=database, rollback=True)
        raise


def _csv_payload(bundle, temp):
    if bundle["manifest"]["legacy"]:
        side_data = {**bundle, "sessions": [], "source_events": [], "exercise_definitions": [],
                     "equipment": []}
        side = (json_text(seal(side_data, {})) + "\n").encode()
        _write(_sidecar(temp), side)
        bundle["manifest"]["sidecar"] = hashlib.sha256(side).hexdigest()
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=_FIELDS)
    writer.writeheader()
    meta = {"schema_version": VERSION, "manifest_json": json_text(bundle["manifest"])}
    if not bundle["sessions"]:
        writer.writerow(meta)
    for record in _csv_rows(bundle):
        writer.writerow({**meta, **record})
    return stream.getvalue().encode("utf-8-sig")


def _stage(temp, bundle):
    marker = bundle["manifest"]["wire"] = uuid4().hex
    payload = (json_text(bundle) + "\n").encode() if temp.suffix == ".json" else _csv_payload(bundle, temp)
    payload = payload.replace(marker.encode(), (marker + hashlib.sha256(payload).hexdigest()).encode())
    _write(temp, payload)
    verified = read_document(temp)
    if (verified["_sha256"] != hashlib.sha256(payload).hexdigest()
            or any(s.get("_invalid") or s.get("_unverified") for s in verified["sessions"])):
        raise TrainingError("导出文件复读不一致，未发布，请使用整库备份")


def publish(database, path, fmt, bundle):
    if fmt not in ("json", "csv"):
        raise TrainingError("支持 json 或 csv 导出")
    path = check_output(database, path, pair=fmt == "csv")
    path.parent.mkdir(parents=True, exist_ok=True)
    with _generation(path, database) as fd:
        if fmt == "json":
            with staged_output(database, path, suffix=".json") as temp:
                _stage(temp, bundle)
        else:
            with TemporaryDirectory(dir=path.parent) as directory:
                temp = Path(directory) / "data.csv"
                _stage(temp, bundle)
                _commit_pair(database, path, temp, fd)
    return path
