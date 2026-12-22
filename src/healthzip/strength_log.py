"""Validation and persistence helpers for manually logged strength sessions."""

from __future__ import annotations

import json
from datetime import date
from typing import TYPE_CHECKING, Any, Iterable, Optional

from healthzip.db.publication import check_training_receipt
from healthzip.db.transactions import atomic_write
from healthzip.normalize import LEGACY_SET_FIELDS, parse_number, stable_fingerprint
from healthzip.training import TrainingService

if TYPE_CHECKING:
    from healthzip.db.repository import Repository


class StrengthLogError(ValueError):
    """Raised when a strength session cannot be safely written."""


def _text(value: Any) -> str:
    return str(value or "").strip()


def _optional_number(value: Any, field: str) -> Optional[float]:
    if value is None or _text(value) == "":
        return None
    parsed = parse_number(value)
    if parsed is None:
        raise StrengthLogError(f"{field} 必须是数字")
    return parsed


def validate_strength_session(
    *,
    session_date: str,
    started_at: str,
    name: str,
    notes: str,
    sets: Iterable[dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Normalize a form payload and reject incomplete or impossible rows."""
    day = _text(session_date)
    try:
        date.fromisoformat(day)
    except ValueError as exc:
        raise StrengthLogError("训练日期必须是 YYYY-MM-DD") from exc

    normalized: list[dict[str, Any]] = []
    for index, raw in enumerate(sets, 1):
        exercise = _text(raw.get("exercise_name"))
        if not exercise:
            raise StrengthLogError(f"第 {index} 组缺少动作名称")
        weight = _optional_number(raw.get("weight_kg"), "重量")
        reps_number = _optional_number(raw.get("reps"), "次数")
        if weight is None or weight < 0:
            raise StrengthLogError(f"第 {index} 组重量必须是非负数字")
        if reps_number is None or reps_number < 1 or reps_number != int(reps_number):
            raise StrengthLogError(f"第 {index} 组次数必须是正整数")
        rir = _optional_number(raw.get("rir"), "RIR")
        rpe = _optional_number(raw.get("rpe"), "RPE")
        if rir is not None and not 0 <= rir <= 10:
            raise StrengthLogError(f"第 {index} 组 RIR 应在 0 到 10 之间")
        if rpe is not None and not 0 <= rpe <= 10:
            raise StrengthLogError(f"第 {index} 组 RPE 应在 0 到 10 之间")
        normalized.append(
            {
                "set_date": day,
                "started_at": _text(raw.get("started_at")) or _text(started_at) or day,
                "exercise_id": _text(raw.get("exercise_id")) or exercise,
                "exercise_name": exercise,
                "equipment": _text(raw.get("equipment")),
                "variation": _text(raw.get("variation")),
                "side": _text(raw.get("side")),
                "set_number": int(raw.get("set_number") or index),
                "weight_kg": weight,
                "reps": int(reps_number),
                "rir": rir,
                "rpe": rpe,
                "warmup": int(bool(raw.get("warmup"))),
                "range_of_motion": _text(raw.get("range_of_motion")),
                "notes": _text(raw.get("notes")),
            }
        )
    if not normalized:
        raise StrengthLogError("至少填写一组训练记录")
    return (
        {
            "session_date": day,
            "started_at": _text(started_at) or day,
            "name": _text(name),
            "source": "manual",
            "notes": _text(notes),
        },
        normalized,
    )


def save_strength_log(
    repo: Repository,
    *,
    session_date: str,
    started_at: str,
    name: str,
    notes: str,
    sets: Iterable[dict[str, Any]],
) -> dict[str, Any]:
    session, normalized_sets = validate_strength_session(
        session_date=session_date,
        started_at=started_at,
        name=name,
        notes=notes,
        sets=sets,
    )
    return save_strength_session(repo, session, normalized_sets)


def append_quick_strength_set(
    repo: Repository,
    *,
    session_key: str,
    session_date: str,
    started_at: str,
    exercise_name: str,
    equipment: str = "",
    variation: str = "",
    weight_kg: Any = None,
    reps: Any = None,
    rir: Any = None,
    rpe: Any = None,
    warmup: bool = False,
    client_event_id: Optional[str] = None,
) -> dict[str, Any]:
    """Validate and append one mobile set to a stable quick-log session."""
    _, normalized = validate_strength_session(
        session_date=session_date,
        started_at=started_at,
        name="手机快速记录",
        notes="",
        sets=[
            {
                "exercise_name": exercise_name,
                "equipment": equipment,
                "variation": variation,
                "weight_kg": weight_kg,
                "reps": reps,
                "rir": rir,
                "rpe": rpe,
                "warmup": warmup,
                "set_number": 0,
            }
        ],
    )
    return append_strength_set(
        repo,
        session_key=session_key,
        session_date=session_date,
        started_at=started_at,
        data=normalized[0],
        client_event_id=client_event_id,
    )


def save_strength_session(
    repo,
    session: dict[str, Any],
    sets: Iterable[dict[str, Any]],
) -> dict[str, Any]:
    """Insert one session and all sets in a single transaction."""
    # A session fingerprint must include its child sets.  Using only the
    # date/name would merge two same-day sessions (for example a morning
    # push workout and an evening pull workout) and silently attach the
    # second session's sets to the first one.  Materializing this small
    # form payload is safe and keeps repeated submissions idempotent while
    # allowing distinct same-day sessions.
    normalized_sets = list(sets)
    session_data = dict(session)
    complete_form = not session_data.get("fingerprint")
    if complete_form:
        session_data["fingerprint"] = stable_fingerprint(
            [
                session_data.get("session_date"),
                session_data.get("started_at") or "",
                session_data.get("name", "").strip(),
                session_data.get("source", "manual").strip(),
                session_data.get("notes", "").strip(),
                [
                    {
                        key: item.get(key)
                        for key in LEGACY_SET_FIELDS
                    }
                    for item in normalized_sets
                ],
            ]
        )
    with repo.transaction(immediate=True):
        session_id, session_inserted = repo.create_strength_session(**session_data, commit=False)
        sets = [repo.insert_strength_set(session_id, item, occurrence=i if complete_form else None, commit=False)
                for i, item in enumerate(normalized_sets, 1)]
        inserted = [key for key, new in sets if new]
        if complete_form and not session_inserted and (inserted or len(set(sets)) != len(sets)):
            raise StrengthLogError("整场记录已存在但有无法对应的旧组，未追加，请核对原件")
        result = {"session_id": session_id, "session_inserted": session_inserted,
                  "sets_inserted": len(inserted), "set_ids": [key for key, _ in sets]}
        if session_inserted or inserted:
            payload = {"session": session_data, "sets": normalized_sets}
            TrainingService(repo, initialize=False).record_legacy_creation(
                result, inserted, payload, stable_fingerprint(payload))
        return result


def append_strength_set(
    repo,
    *,
    session_key: str,
    session_date: str,
    started_at: str = "",
    name: str = "手机快速记录",
    notes: str = "",
    data: dict[str, Any],
    force_next: bool = True,
    client_event_id: Optional[str] = None,
) -> dict[str, Any]:
    """Append a real set; a supplied request UUID makes retries idempotent.

    Callers creating a new real set must allocate a new client_event_id even
    when every measurement equals the previous set. Old callers retain the
    explicit set-number retry behavior with force_next=False.
    """
    session_fingerprint = stable_fingerprint(["quick_strength_session", session_key])
    payload = {
        "session_key": session_key, "session_date": session_date,
        "started_at": started_at, "name": name, "notes": notes,
        "data": data, "force_next": force_next,
    }
    payload_hash = stable_fingerprint(payload)
    request_key = "legacy_quick:" + client_event_id if client_event_id else None
    with repo.transaction(immediate=True):
        if request_key:
            prior = repo.one("SELECT * FROM training_event WHERE event_id=?", (request_key,))
            if prior:
                if prior["payload_hash"] != payload_hash:
                    raise ValueError("client_event_id was reused with different content")
                check_training_receipt(repo.conn, request_key)
                saved = json.loads(prior["result_json"])
                return {**saved, "set_inserted": False, "session_inserted": False, "replayed": True}
        session_id, session_inserted = repo.create_strength_session(
            session_date=session_date, started_at=started_at or session_date,
            name=name, source="mobile_quick", notes=notes,
            fingerprint=session_fingerprint, commit=False,
        )
        next_number = repo.one(
            "SELECT COALESCE(MAX(set_number),0)+1 AS next_number FROM strength_set WHERE session_id=?",
            (session_id,),
        )["next_number"]
        item = dict(data)
        item["set_number"] = int(next_number if force_next else (item.get("set_number") or next_number))
        fingerprint = stable_fingerprint([request_key]) if request_key else None
        set_id, inserted = repo.insert_strength_set(
            session_id, item, fingerprint=fingerprint, quick_hash=payload_hash if request_key else None, commit=False
        )
        result = {
            "session_id": session_id, "session_inserted": session_inserted,
            "set_id": set_id, "set_inserted": inserted, "set_number": item["set_number"],
            "client_event_id": client_event_id,
        }
        if request_key and not inserted:
            # Full-file transfer keeps the set, not the sender's event log.
            # Only the original request digest can prove a retry after edits.
            row = repo.one("SELECT source_method,source_record_id FROM strength_set WHERE id=?", (set_id,))
            digest, _, number = (row["source_record_id"] or "").partition(":")
            if row["source_method"] != "legacy_quick" or digest != payload_hash or not number.isdecimal():
                raise StrengthLogError("同一请求已存在，原始内容不同或无法核实，请核对旧组")
            return {**result, "set_number": int(number), "replayed": True}
        if inserted or session_inserted:
            TrainingService(repo, initialize=False).record_legacy_creation(
                result, [set_id] if inserted else [], payload, payload_hash, request_key)
    return result


@atomic_write
def update_strength_session(
    repo, session_id: int, *, session_date: str, started_at: str, name: str, notes: str
) -> None:
    try:
        date.fromisoformat(str(session_date))
    except ValueError as exc:
        raise ValueError("训练日期必须是 YYYY-MM-DD") from exc
    if repo._legacy_session(session_id) is None:
        raise ValueError("训练记录不存在")
    TrainingService(repo).revise_legacy_session(int(session_id), {
        "session_date": session_date, "started_at": started_at, "name": name.strip(), "notes": notes.strip(),
    })


def delete_strength_session(repo, session_id: int) -> int:
    with repo.transaction(immediate=True):
        row = repo._legacy_session(session_id)
        if row is None or row["deleted_at"]:
            return 0
        TrainingService(repo).revise_legacy_session(int(session_id), {"deleted_at": True})
        return 1


def restore_strength_session(repo, session_id: int, *, deleted_at: str):
    return TrainingService(repo).revise_legacy_session(
        int(session_id), {"deleted_at": None}, restoring=deleted_at)


__all__ = [
    "StrengthLogError",
    "append_quick_strength_set",
    "save_strength_log",
    "validate_strength_session",
]
