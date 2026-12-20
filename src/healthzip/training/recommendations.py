"""Persistence boundary for immutable recommendations and their user feedback.

The live display may mark an existing suggestion stale. A dated read uses
the original candidate and retains only feedback available at that cutoff.
"""
import json
from datetime import datetime

from healthzip.db.publication import (
    check_training_receipt,
    recommendation_publication_time,
    recommendation_visibility,
    training_publication_time,
    training_visibility,
)

from .followup import validate_frozen_window
from .ledger import _decode, _uuid
from .semantics import TrainingError, json_text


class TrainingRecommendations:
    def _mark_recommendations_stale(self):
        if not self.conn.in_transaction:
            raise TrainingError("建议状态须随原始修改一起提交")
        self.conn.execute(
            "UPDATE training_recommendation SET stale=1 WHERE user_id=? AND stale=0", (self.user_id,)
        )

    def _require_visible_sources(self, identities, cutoff):
        """A recommendation may only refer to the exact visible set revisions."""
        sources = [self.get_set(identity) for identity in identities]
        if not sources:
            return
        events = self.events_as_of(cutoff_time=cutoff, _session_ids={row["session_id"] for row in sources},
                                   _replay_only=True)
        visible = {row["set_uuid"]: row["revision"] for row in self.history_as_of(
            cutoff_time=cutoff, include_incomplete=True, _events=events)}
        for row in sources:
            when = row.get("ended_at") or row.get("started_at")
            if not when or not row.get("available_at"):
                raise TrainingError("来源记录缺少事件时间或可用时间")
            if (max(datetime.fromisoformat(when), datetime.fromisoformat(row["available_at"])) > datetime.fromisoformat(cutoff)
                    or visible.get(row["set_uuid"]) != row["revision"]):
                raise TrainingError("来源记录在建议截止时间之后发生或才可用")

    def record_recommendation(
        self,
        candidate: dict,
        input_snapshot: dict,
        *,
        cutoff_time: str,
        theory_version: str,
        data_version=None,
    ) -> dict:
        required = {
            "candidate_id",
            "target_session",
            "action_kind",
            "proposed_change",
            "target_range",
            "reason_evidence_ids",
            "eligibility",
            "uncertainty",
            "verification_protocol",
            "followup_window",
            "rule_version",
            "user_choice",
        }
        missing = required - set(candidate)
        if missing:
            raise TrainingError("候选缺少字段: " + ",".join(sorted(missing)))
        cutoff = self._timestamp(cutoff_time)
        if not theory_version:
            raise TrainingError("必须记录理论版本或明确 none_reviewed")
        identity = str(candidate["candidate_id"])
        with self._transaction():
            version = str(data_version if data_version is not None else self.data_version())
            old = self.conn.execute(
                "SELECT * FROM training_recommendation WHERE candidate_id=?", (identity,)
            ).fetchone()
            if old:
                if (
                    old["user_id"] != self.user_id
                    or old["candidate_json"] != json_text(candidate)
                    or old["input_snapshot_json"] != json_text(input_snapshot)
                    or old["cutoff_time"] != cutoff
                    or old["theory_version"] != theory_version
                    or (data_version is not None and old["data_version"] != version)
                ):
                    raise TrainingError("已冻结建议不得重写；请创建新 candidate_id")
                return _decode(old)
            self._require_visible_sources(input_snapshot.get("source_record_ids", ()), cutoff)
            created_at = self._timestamp()
            validate_frozen_window(candidate["followup_window"], created_at=created_at)
            self.conn.execute(
                "INSERT INTO training_recommendation(candidate_id,user_id,target_session,cutoff_time,data_version,theory_version,rule_version,input_snapshot_json,candidate_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    identity,
                    self.user_id,
                    candidate["target_session"],
                    cutoff,
                    version,
                    theory_version,
                    candidate["rule_version"],
                    json_text(input_snapshot),
                    json_text(candidate),
                    created_at,
                ),
            )
            self._invalidate(
                "recommendation:" + identity,
                "recommendation",
                identity,
                self._timestamp(),
                mark_recommendations_stale=False,
            )
            return _decode(
                self.conn.execute(
                    "SELECT * FROM training_recommendation WHERE candidate_id=?", (identity,)
                ).fetchone()
            )

    def recommendation_feedback(
        self,
        candidate_id: str,
        *,
        user_choice=None,
        execution_state=None,
        nonexecution_reason=None,
        actual_record_ids=None,
        outcome=None,
        occurred_at=None,
        event_id=None,
    ) -> dict:
        candidate = self.conn.execute(
            "SELECT * FROM training_recommendation WHERE candidate_id=? AND user_id=?",
            (candidate_id, self.user_id),
        ).fetchone()
        if candidate is None:
            raise TrainingError("找不到此建议")
        if user_choice not in {None, "accepted", "declined", "modified", "deferred"}:
            raise TrainingError("用户选择无效")
        if execution_state not in {
            None,
            "executed",
            "partially_executed",
            "not_executed",
            "unknown",
        }:
            raise TrainingError("执行状态无效")
        if execution_state == "not_executed" and not nonexecution_reason:
            raise TrainingError("未执行须记录原因或明确 unknown")
        actual_record_ids = actual_record_ids or []
        payload = {
            "candidate_id": candidate_id,
            "user_choice": user_choice,
            "execution_state": execution_state,
            "nonexecution_reason": nonexecution_reason,
            "actual_record_ids": actual_record_ids,
            "outcome": outcome or {},
            "occurred_at": occurred_at,
        }

        def apply(old, eid, now):
            # Resolve each source under the same writer as the receipt. An
            # idempotent retry returns the original receipt without re-binding.
            for identity in actual_record_ids:
                self.get_set(identity)
            self.conn.execute(
                "INSERT INTO training_recommendation_feedback(event_id,candidate_id,user_id,user_choice,execution_state,nonexecution_reason,actual_record_ids_json,outcome_json,occurred_at,recorded_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    eid,
                    candidate_id,
                    self.user_id,
                    user_choice,
                    execution_state,
                    nonexecution_reason,
                    json_text(actual_record_ids),
                    json_text(outcome or {}),
                    self._timestamp(occurred_at) if occurred_at else now,
                    now,
                ),
            )
            self._invalidate(
                eid,
                "recommendation_feedback",
                candidate_id,
                now,
                mark_recommendations_stale=False,
            )
            return {**payload, "recorded_at": now}

        with self._transaction():
            if event_id is None:
                latest = self.conn.execute("SELECT payload_json,result_json,event_id FROM training_event "
                    "WHERE user_id=? AND entity_type='recommendation' AND entity_id=? AND action='recommendation_feedback' "
                    "AND status='applied' ORDER BY rowid DESC LIMIT 1",
                    (self.user_id, candidate_id)).fetchone()
                if latest and json.loads(latest["payload_json"]) == payload:
                    check_training_receipt(self.conn, latest["event_id"])
                    return {**json.loads(latest["result_json"]), "replayed": True}
                event_id = _uuid(candidate_id, json_text({"previous": latest["event_id"] if latest else None, "payload": payload}))
            return self._mutate(
                "recommendation_feedback", "recommendation", candidate_id, payload, apply,
                event_id=event_id, occurred_at=occurred_at, invalidates=False,
            )

    def list_recommendations(self, *, cutoff_time=None, window_start=None, window_end=None) -> list[dict]:
        """Only visible feedback may nominate a candidate for a past window."""
        window = self._query_window(window_start, window_end)
        if window:
            window_start, window_end = (value.isoformat() for value in window)
        cutoff_time = self._timestamp(cutoff_time) if cutoff_time else None
        columns, feedback_columns = "*", "*"
        feedback_filter = ""
        feedback_args = ()
        visible, args = "1", ()
        if cutoff_time:
            columns += f", {recommendation_publication_time(self.conn)} AS published_at"
            feedback_columns += f", {training_publication_time(self.conn, 'training_recommendation_feedback')} AS published_at"
            visible, args = recommendation_visibility(self.conn, cutoff_time)
            visible += " AND julianday(created_at)<=julianday(?)+0.001/86400"
            args = (*args, cutoff_time)
            feedback_visible, visibility_args = training_visibility(self.conn, cutoff_time, "training_recommendation_feedback")
            feedback_filter = (f" AND {feedback_visible} AND healthzip_instant_us(recorded_at)<=healthzip_instant_us(?)"
                               " AND healthzip_instant_us(occurred_at)<=healthzip_instant_us(?)")
            feedback_args = (*visibility_args, cutoff_time, cutoff_time)
        sql = f"SELECT {columns} FROM training_recommendation WHERE user_id=? AND {visible}"
        args = [self.user_id, *args]
        if window:
            sql += (" AND candidate_id IN ("
                "SELECT candidate_id FROM training_recommendation WHERE user_id=? "
                "AND julianday(created_at)>=julianday(?)-0.001/86400 AND julianday(created_at)<=julianday(?)+0.001/86400 UNION "
                "SELECT candidate_id FROM training_recommendation_feedback WHERE user_id=? "
                "AND julianday(occurred_at)>=julianday(?)-0.001/86400 AND julianday(occurred_at)<=julianday(?)+0.001/86400 "
                f"{feedback_filter} UNION "
                "SELECT candidate_id FROM training_recommendation WHERE user_id=? "
                "AND julianday(json_extract(candidate_json,'$.followup_window.end'))>=julianday(?)-0.001/86400 "
                "AND julianday(json_extract(candidate_json,'$.followup_window.start'))<=julianday(?)+0.001/86400)")
            bounds = self.user_id, window_start, window_end
            args.extend((*bounds, *bounds, *feedback_args, *bounds))
        feedback = (f"SELECT {feedback_columns} FROM training_recommendation_feedback "
                    f"WHERE candidate_id=? AND user_id=?{feedback_filter}")
        rows = [
            _decode(r)
            for r in self.conn.execute(sql + " ORDER BY created_at DESC", args)
            if not cutoff_time or datetime.fromisoformat(r["created_at"]) <= datetime.fromisoformat(self._timestamp(cutoff_time))
        ]
        for row in rows:
            # This mutable live flag has no dated revision in old stores.
            # Historical advice must not inherit a later edit or clearance.
            if cutoff_time:
                row.pop("stale", None)
            row["feedback"] = [
                _decode(r)
                for r in self.conn.execute(
                    feedback + (" ORDER BY healthzip_instant_us(published_at),rowid" if cutoff_time else " ORDER BY rowid"),
                    (row["candidate_id"], self.user_id, *feedback_args),
                )
            ]
        return rows
