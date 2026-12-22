"""Read-only replay of committed training events at a historical cutoff.

Window indexes only nominate sessions. All visible revisions of each selected
session must be replayed, including later tombstones and conflict decisions.
"""

import hashlib
import json
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone

from healthzip.db.publication import training_publication_time, training_visibility

from .rest import infer_rest
from .schema import EVENT_END_SQL, EVENT_SESSION_SQL, EVENT_START_SQL
from .semantics import TrainingError, json_text, timestamp

_REPORT_EVENT_READS = ContextVar("healthzip_report_training_events", default=None)
_REPORT_EVENT_ROW_CACHE_LIMIT = 32768


@contextmanager
def report_event_reads(repo):
    """Bounded, read-only replay input sharing for one explicit report."""
    # Complete query results and pure row decodes have separate lifetimes.
    # A transaction must re-read SQL after a savepoint rollback, while an exact
    # row value remains safe to decode once across different query windows.
    token = _REPORT_EVENT_READS.set((repo, OrderedDict(), OrderedDict()))
    try:
        yield
    finally:
        _REPORT_EVENT_READS.reset(token)


def visible_at(event, cutoff):
    """An earlier replay of a shared event stream must recheck both clocks."""
    published = event.get("published_at", event["recorded_at"])
    return (published is not None and datetime.fromisoformat(published) <= cutoff
            and datetime.fromisoformat(event["recorded_at"]) <= cutoff)


def _published_revision(row, event, previous=None):
    """Expose the effective arrival without rebasing an unchanged nested child.

    A reorder or a parent edit can carry older sets again. The authoritative
    arrival for an already observed revision stays at its first publication.
    An unknown legacy arrival remains unknown.
    """
    if not row.get("available_at") or not event.get("published_at"):
        return row
    if (previous and row.get("revision") is not None and previous.get("revision") == row["revision"]
            and all(previous.get(key) == value for key, value in row.items() if key != "available_at")):
        return previous
    available = max(row["available_at"], event["published_at"], key=datetime.fromisoformat)
    return row if row["available_at"] == available else {**row, "available_at": available}


def child_signature(versions):
    return hashlib.sha256(json_text(sorted(versions)).encode()).hexdigest()


def summarize(session, *, confirmed=False):
    """Never reuse a parent event's projection after replaying individual edits."""
    rows = session["sets"]
    live = [r for r in rows if not r.get("deleted_at") and not session.get("deleted_at")]
    # Raw session receipts include the physical rows under review. A calendar
    # shows the confirmed subset and reports its exclusions separately.
    session["completed_sets"] = sum(r.get("completion_state") == "completed" for r in live
                                    if not confirmed or not r.get("conflicted"))
    session["disputed_sets"] = sum(bool(r.get("conflicted")) for r in live)
    session["pending_time_sets"] = sum(
        (r.get("completion_state") in {"completed", "aborted", "in_progress"}
         and not (r.get("started_at") or r.get("ended_at")))
        or (r.get("completion_state") == "in_progress" and session.get("session_status") in {"completed", "aborted"})
        for r in live)
    session["child_digest"] = child_signature(
        [("exercise", e["id"], e["revision"]) for e in session["exercises"]]
        + [("set", r.get("set_uuid") or r["id"], r["revision"]) for r in rows])
    return session


def _disputes(events, cutoff, user_id):
    pending = {}
    for event in events:
        if event.get("user_id", user_id) != user_id or not visible_at(event, cutoff):
            continue
        if event["status"] == "conflicted":
            key = (event.get("result") or {}).get("conflict_id")
            pending[key] = (event["entity_type"], event["entity_id"])
        elif event["entity_type"] == "conflict" and event["action"] == "resolve_conflict":
            pending.pop(event["entity_id"], None)
    return set(pending.values())


def _disputed(row, session, conflicts, instances):
    parent = instances.get(row.get("session_exercise_id"))
    if parent and row.get("condition_json") and parent.get("condition_json") != row["condition_json"]:
        return True
    return bool(conflicts and (
        ("set", row.get("set_uuid") or str(row.get("id"))) in conflicts
        or ("session_exercise", row.get("session_exercise_id")) in conflicts
        or ("session", session.get("session_uuid") or str(row.get("session_id"))) in conflicts))


class TrainingHistory:
    """Historical reads shared by the training service and report projections."""

    @contextmanager
    def _current_snapshot(self):
        """Pin reads to this connection without turning a viewer into a writer."""
        if self.conn.in_transaction:
            yield
        elif getattr(self.conn, "binding", None) and self.conn.binding.state:
            with self.repo.transaction():
                yield
        else:
            # A standalone reader can outlive the first activation of its
            # file. Never rebind it or grant its old handle a commit.
            readonly = self.conn.execute("PRAGMA query_only").fetchone()[0]
            try:
                self.conn.execute("PRAGMA query_only=ON")
                self.conn.execute("SAVEPOINT training_inventory")
                yield
            finally:
                self.conn.rollback()
                if not readonly:
                    self.conn.execute("PRAGMA query_only=OFF")

    def _current_sets(self, *, session_id=None, exercise_id=None, set_ids=None, session_ids=None,
                      exercise_ids=None, row_id=None, summary=False, for_coverage=False):
        """Current inventory, using the same parent and conflict rule as replay."""
        if row_id is not None:
            where, args = "g.id=?", row_id
        elif set_ids is not None:
            where, args = "g.set_uuid IN (SELECT value FROM json_each(?))", json_text(list(set_ids))
        elif session_ids is not None:
            where, args = "g.session_id IN (SELECT value FROM json_each(?))", json_text(list(session_ids))
        elif exercise_ids is not None:
            where, args = "g.session_exercise_id IN (SELECT value FROM json_each(?))", json_text(list(exercise_ids))
        elif session_id is not None:
            where, args = "g.session_id=?", session_id
        elif for_coverage and exercise_id is None:
            # Independent legacy CSV observations have no parent or execution
            # state. A modern planned set cannot establish training coverage.
            where = """g.deleted_at IS NULL AND (g.set_uuid IS NULL OR g.completion_state=?)
                       AND (g.session_id IS NULL OR (p.id IS NOT NULL AND p.deleted_at IS NULL))
                       AND (g.session_exercise_id IS NULL OR (e.session_id=g.session_id AND e.deleted_at IS NULL))"""
            args = "completed"
        else:
            where, args = "g.session_exercise_id=?", exercise_id
        fields = ("g.id,g.session_id,g.session_exercise_id,g.set_uuid,g.revision,g.condition_json,"
                  "g.started_at,g.ended_at,g.completion_state,g.deleted_at" if summary else "g.*")
        if for_coverage:
            fields = ("g.id,g.session_id,g.session_exercise_id,g.set_uuid,g.condition_json,"
                      "g.set_date,g.exercise_name,g.equipment,g.variation")
        order = "" if summary or for_coverage else " ORDER BY g.set_number,g.id"
        with self._current_snapshot():
            conflicts = {tuple(c) for c in self.conn.execute(
                "SELECT entity_type,entity_id FROM training_conflict WHERE user_id=? AND resolved_by_event_id IS NULL",
                (self.user_id,))}
            result = []
            for raw in self.conn.execute(
                f"SELECT {fields},p.session_uuid AS parent_session,e.condition_json AS parent_condition "
                "FROM strength_set g LEFT JOIN strength_session p ON p.id=g.session_id AND p.user_id=g.user_id "
                "LEFT JOIN training_session_exercise e ON e.id=g.session_exercise_id AND e.user_id=g.user_id "
                f"WHERE g.user_id=? AND {where}{order}", (self.user_id, args),
            ):
                row = dict(raw) if summary or for_coverage else self._decode_event(raw)
                parent = {"session_uuid": row.pop("parent_session")}
                instance = {row["session_exercise_id"]: {"condition_json": row.pop("parent_condition")}}
                if _disputed(row, parent, conflicts, instance):
                    if for_coverage:
                        continue
                    row["conflicted"] = True
                result.append(row)
            return result

    def recorded_exercises(self, catalog_id=None):
        """Keep repeated instances selectable without using catalog defaults as execution evidence."""
        query = (
            "SELECT e.id,e.session_id,e.catalog_id,e.position,s.name,s.started_at,s.session_date,"
            "s.session_uuid,MAX(julianday(COALESCE(g.ended_at,g.started_at))) AS start_jd,"
            "COALESCE(json_extract(e.definition_snapshot_json,'$.name_zh'),"
            "json_extract(e.definition_snapshot_json,'$.name'),e.catalog_id) AS exercise_name "
            "FROM training_session_exercise e JOIN strength_session s ON s.id=e.session_id "
            "JOIN strength_set g ON g.session_exercise_id=e.id AND g.deleted_at IS NULL "
            "WHERE s.deleted_at IS NULL AND e.deleted_at IS NULL AND s.user_id=? AND e.user_id=s.user_id "
            "AND g.user_id=s.user_id AND g.completion_state IN ('completed','aborted') AND g.set_type='work' "
        )
        args = [self.user_id]
        if catalog_id is not None:
            query += "AND e.catalog_id=? "
            args.append(catalog_id)
        return [dict(row) for row in self.conn.execute(query + "GROUP BY e.id ORDER BY start_jd DESC,e.position", args)]

    def session_summaries(self, rows):
        """Fetch names, physical child revisions and confirmed counts once per page."""
        by_id = {row["id"]: {**row, "sets": [], "exercises": []} for row in rows}
        if not by_id:
            return []
        with self._current_snapshot():
            for item in self.conn.execute(
                "SELECT id,session_id,revision,definition_snapshot_json FROM training_session_exercise "
                "WHERE user_id=? AND session_id IN (SELECT value FROM json_each(?)) ORDER BY position,id",
                (self.user_id, json_text(list(by_id))),
            ):
                by_id[item["session_id"]]["exercises"].append(dict(item))
            for row in self._current_sets(session_ids=by_id, summary=True):
                by_id[row["session_id"]]["sets"].append(row)
        for session in by_id.values():
            summarize(session, confirmed=True)
            session["definitions"] = [json.loads(x["definition_snapshot_json"] or "{}")
                                      for x in session.pop("exercises")]
            session.pop("sets")
        return list(by_id.values())

    @staticmethod
    def _query_window(window_start, window_end):
        if bool(window_start) != bool(window_end):
            raise TrainingError("查询窗口必须同时指定起止时间")
        if not window_start:
            return None
        start, end = (datetime.fromisoformat(timestamp(value)) for value in (window_start, window_end))
        if start >= end:
            raise TrainingError("查询窗口结束时间必须晚于开始时间")
        return start, end

    def events_as_of(self, *, cutoff_time, window_start=None, window_end=None,
                     support_windows=(), required_set_ids=(), _session_ids=None, _share_report_readonly=False,
                     _summary_projection=False, _replay_only=False, _parents_only=False):
        """Read one availability-safe event stream for sets, sessions and plans.

        Any visible revision can nominate a session, but *all* its visible events are
        replayed, including later moves and tombstones. Old session starts do
        not hide later completed sets. Required execution/baseline IDs and
        declared follow-up windows expand support explicitly, without sampling.
        """
        cutoff = datetime.fromisoformat(timestamp(cutoff_time))
        cutoff_time = cutoff.isoformat()
        window = self._query_window(window_start, window_end)
        clauses, args = ["user_id=?", "julianday(recorded_at)<=julianday(?)+0.001/86400"], [self.user_id, cutoff_time]
        visible, visibility_args = training_visibility(self.conn, cutoff_time)
        clauses.append(visible)
        args.extend(visibility_args)
        if _parents_only:
            clauses.append("entity_type='session'")
        elif _session_ids is not None:
            if not _session_ids:
                return []
            clauses.append(f"({EVENT_SESSION_SQL}) IN (SELECT value FROM json_each(?))")
            args.append(json_text(sorted(set(_session_ids))))
        elif window:
            windows = {tuple(value.isoformat() for value in window)}
            for first, last in support_windows:
                parsed = self._query_window(first, last)
                if parsed:
                    windows.add(tuple(value.isoformat() for value in parsed))
            fields = (f"{EVENT_SESSION_SQL} AS session_id,recorded_at,"
                      "COALESCE(json_extract(after_json,'$.ended_at'),json_extract(after_json,'$.started_at')) AS support_end,"
                      "COALESCE(json_extract(after_json,'$.started_at'),json_extract(after_json,'$.ended_at')) AS support_start")
            # SQLite dates have millisecond precision. Fetch only indexed scalar
            # metadata first, and check exact time before nominating a session.
            # A future correction cannot change a past snapshot's support set.
            candidates = [f"SELECT {fields},0 AS required FROM json_each(?) bounds CROSS JOIN training_event "
                f"ON user_id=? AND {EVENT_END_SQL}>=julianday(json_extract(bounds.value,'$[0]'))-0.001/86400 "
                f"AND {EVENT_START_SQL}<=julianday(json_extract(bounds.value,'$[1]'))+0.001/86400 "
                f"WHERE julianday(recorded_at)<=julianday(?)+0.001/86400 AND {visible}"]
            candidate_args = [json_text(sorted(windows)), self.user_id, cutoff_time, *visibility_args]
            if required_set_ids:
                candidates.append(f"SELECT {fields},1 AS required FROM training_event "
                    "WHERE user_id=? AND entity_type='set' AND entity_id IN (SELECT value FROM json_each(?)) "
                    f"AND julianday(recorded_at)<=julianday(?)+0.001/86400 AND {visible}")
                candidate_args.extend((self.user_id, json_text(sorted({str(x) for x in required_set_ids})), cutoff_time, *visibility_args))
            parsed_windows = [(datetime.fromisoformat(first), datetime.fromisoformat(last)) for first, last in windows]
            session_ids = set()
            for candidate in self.conn.execute(" UNION ALL ".join(candidates), candidate_args):
                if candidate["session_id"] is None or datetime.fromisoformat(candidate["recorded_at"]) > cutoff:
                    continue
                if not candidate["required"]:
                    first, last = datetime.fromisoformat(candidate["support_start"]), datetime.fromisoformat(candidate["support_end"])
                    # Day-precision legacy receipts are read by the legacy
                    # projection, never promoted to midnight in an arbitrary zone.
                    if first.utcoffset() is None or last.utcoffset() is None:
                        continue
                    if not any(start <= last < end or (last > start and first < end) for start, end in parsed_windows):
                        continue
                session_ids.add(candidate["session_id"])
            if not session_ids:
                return []
            clauses.append(f"({EVENT_SESSION_SQL}) IN (SELECT value FROM json_each(?))")
            args.append(json_text(sorted(session_ids)))
        else:
            clauses.append("entity_type IN ('session','session_exercise','set','conflict')")
        scope = _REPORT_EVENT_READS.get()
        active_scope = scope if scope and scope[0] is self.repo else None
        # total_changes catches this connection's raw writes; data_version
        # catches other connections. Never retain whole query results inside a
        # transaction: rollback does not rewind total_changes.
        cache = active_scope[1] if active_scope and not self.conn.in_transaction else None
        row_cache = active_scope[2] if active_scope else None
        key = ((self.data_version(), self.conn.execute("PRAGMA data_version").fetchone()[0],
                self.conn.total_changes, _summary_projection, _replay_only, tuple(clauses),
                tuple([args[0], cutoff.astimezone(timezone.utc).isoformat(), *args[2:]]))
               if cache is not None else None)
        if cache is not None and key in cache:
            cache.move_to_end(key)
            return cache[key] if _share_report_readonly else self._copy_history(cache[key])
        published = training_publication_time(self.conn)
        selected = (f"SELECT rowid AS event_order,*,{published} AS published_at "
                    "FROM training_event WHERE " + " AND ".join(clauses))
        resolution_visible, resolution_args = training_visibility(self.conn, cutoff_time, "e")
        resolution_time = training_publication_time(self.conn, "e")
        # Keep-current conflict decisions have no session payload. Join their
        # explicit conflict identity to the already selected original event.
        sql = ("WITH selected AS (" + selected + ") SELECT * FROM selected UNION ALL "
               f"SELECT e.rowid AS event_order,e.*,{resolution_time} AS published_at FROM training_event e "
               "JOIN training_conflict c ON c.id=e.entity_id AND c.user_id=e.user_id "
               "WHERE e.user_id=? AND e.entity_type='conflict' "
               "AND c.event_id IN (SELECT event_id FROM selected) "
               "AND e.event_id NOT IN (SELECT event_id FROM selected) "
               f"AND julianday(e.recorded_at)<=julianday(?)+0.001/86400 AND {resolution_visible}")
        if _summary_projection or _replay_only:
            # History/analysis replay consumes final snapshots and conflict
            # results, never the duplicate request and before payloads.
            sql = ("SELECT event_order,event_id,user_id,entity_type,entity_id,action,status,recorded_at,published_at,"
                   "after_json,CASE WHEN status<>'conflicted' AND result_json=after_json "
                   "THEN NULL ELSE result_json END AS result_json FROM (" + sql + ")")
        rows = [row for row in self.conn.execute(sql, (*args, self.user_id, cutoff_time, *resolution_args))
                if datetime.fromisoformat(row["recorded_at"]) <= cutoff]
        rows.sort(key=lambda row: (datetime.fromisoformat(row["published_at"]), row["event_order"]))
        if row_cache is None:
            decoded = [self._decode_event(row) for row in rows]
        else:
            decoded = []
            for row in rows:
                # Include every selected scalar, not merely an event ID or its
                # ordering. Direct edits, rollback and projection differences
                # cannot reuse a differently valued after/result snapshot.
                row_key = (self.user_id, _summary_projection, _replay_only,
                           tuple(row.keys()), tuple(row))
                if row_key in row_cache:
                    row_cache.move_to_end(row_key)
                    value = row_cache[row_key]
                else:
                    value = self._decode_event(row)
                    row_cache[row_key] = value
                    while len(row_cache) > _REPORT_EVENT_ROW_CACHE_LIMIT:
                        row_cache.popitem(last=False)
                decoded.append(value)
        if cache is not None:
            cache[key] = decoded
            while len(cache) > 4:
                cache.popitem(last=False)
        return self._copy_history(decoded) if active_scope and not _share_report_readonly else decoded

    def history_summary_as_of(self, *, cutoff_time, window_start, window_end):
        """Minimal calendar facts with the exact normal event replay semantics."""
        events = self.events_as_of(cutoff_time=cutoff_time, window_start=window_start,
                                   window_end=window_end, _summary_projection=True)
        return self.history_as_of(cutoff_time=cutoff_time, window_start=window_start,
                                  window_end=window_end, _events=events)

    def _replay_state(self, events, cutoff, include_source_events):
        """Rebuild the same parent, action and set versions for every projection."""
        state, sessions, instances = {}, {}, {}
        conflicts = _disputes(events, cutoff, self.user_id)

        def save_observation(row, event):
            previous = state.get(row["set_uuid"])
            row = _published_revision(row, event, previous)
            if row is previous:
                return
            state[row["set_uuid"]] = (
                {**row, "source_training_event_id": event["event_id"],
                 "source_training_event_at": event.get("published_at", event["recorded_at"])}
                if include_source_events else row
            )

        for event in events:
            if event.get("user_id", self.user_id) != self.user_id or not visible_at(event, cutoff):
                continue
            row = event.get("after")
            if event["status"] != "applied" or not isinstance(row, dict):
                continue
            if event["entity_type"] == "session" and row.get("id"):
                sessions[row["id"]] = row
                instances.update((i["id"], i) for i in row.get("exercises", []))
                for child in row.get("sets", []):
                    if child.get("set_uuid") and child["set_uuid"] not in state:
                        save_observation(child, event)
            elif event["entity_type"] == "session_exercise":
                instances[row["id"]] = row
                for child in row.get("sets", []):
                    if child.get("set_uuid"):
                        save_observation(child, event)
            elif event["entity_type"] == "set" and row.get("set_uuid"):
                save_observation(row, event)
        # A pre-v3 inferred value may have depended on insertion order. Derive
        # from this cutoff's visible session only, leaving saved events intact.
        legacy = {r["session_id"] for r in state.values()
                  if (r.get("rest_derivation") or {}).get("algorithm_version") == "adjacent_endpoints_v2"}
        if legacy:
            groups = {sid: [] for sid in legacy}
            for row in state.values():
                occurrence = row.get("ended_at") or row.get("started_at")
                if row["session_id"] in groups and (not occurrence or datetime.fromisoformat(occurrence) <= cutoff):
                    groups[row["session_id"]].append(row)
            for group in groups.values():
                for row, seconds, derivation in infer_rest(group):
                    state[row["set_uuid"]] = {**row, "rest_actual_s": seconds,
                                              "rest_derivation": derivation,
                                              "rest_derivation_json": json_text(derivation)}
        return state, sessions, instances, conflicts

    def history_as_of(
        self,
        *,
        cutoff_time: str,
        condition_key=None,
        include_incomplete: bool = False,
        include_deleted: bool = False,
        include_source_events: bool = False,
        window_start=None,
        window_end=None,
        _events=None,
        _inventory=None,
    ) -> list[dict]:
        """Replay only facts and revisions available by the decision cutoff.

        Planned/draft/aborted records remain available when requested for metric
        denominators. Session tombstones hide all child facts until an undo event;
        future corrections, deletion, and conflicts never rewrite prior snapshots.
        """
        cutoff = datetime.fromisoformat(timestamp(cutoff_time))
        window = self._query_window(window_start, window_end)
        events = self.events_as_of(cutoff_time=cutoff_time, window_start=window_start,
                                  window_end=window_end, _replay_only=True) if _events is None else _events
        state, sessions, instances, conflicts = self._replay_state(events, cutoff, include_source_events)
        if _inventory is not None:
            _inventory.update(sessions=sessions, instances=instances, sets=state)
        result = []
        for row in state.values():
            session = sessions.get(row["session_id"], {})
            when = row.get("ended_at") or row.get("started_at")
            if not when and include_incomplete:
                when = session.get("started_at")
            if not when or datetime.fromisoformat(when) > cutoff:
                continue
            if window and not window[0] <= datetime.fromisoformat(when) < window[1]:
                continue
            if not include_incomplete and row.get("completion_state") != "completed":
                continue
            session_deleted = session.get("deleted_at")
            if not include_deleted and (row.get("deleted_at") or session_deleted):
                continue
            if condition_key and row.get("condition_key") != condition_key:
                continue
            result.append(
                {
                    **row,
                    "session_deleted_at": session_deleted,
                    "session_status": session.get("session_status"),
                    "session_started_at": session.get("started_at"),
                    "conflicted": _disputed(row, session, conflicts, instances),
                }
            )
        return sorted(
            result,
            key=lambda x: (
                datetime.fromisoformat(x.get("ended_at") or x.get("started_at") or x["session_started_at"]),
                x["set_uuid"],
            ),
        )

    def sessions_as_of(self, *, cutoff_time: str, include_deleted: bool = False, _events=None) -> list[dict]:
        """Availability-safe session metadata, including independently recorded sRPE."""
        cutoff = datetime.fromisoformat(timestamp(cutoff_time))
        sessions = {}
        # A parent dispute and its keep-current resolution have separate
        # events. Both must be visible at this cutoff, even for metadata-only reads.
        events = (self.events_as_of(cutoff_time=cutoff_time, _parents_only=True, _replay_only=True)
                  if _events is None else _events)
        disputed = _disputes(events, cutoff, self.user_id)
        for event in events:
            if event["entity_type"] != "session" or event["status"] != "applied":
                continue
            if event.get("user_id", self.user_id) != self.user_id or not visible_at(event, cutoff):
                continue
            row = event.get("after")
            if isinstance(row, dict) and row.get("id") and row.get("session_uuid"):
                # Freeze checks compare the stored revision to the live row. Never
                # substitute that earlier storage clock for report visibility.
                source = {**row, "recorded_available_at": row.get("available_at")}
                sessions[row["id"]] = _published_revision(source, event, sessions.get(row["id"]))
        for row in sessions.values():
            if ("session", row["session_uuid"]) in disputed:
                row["conflicted"] = True
        return [
            row
            for row in sessions.values()
            if row.get("started_at")
            and datetime.fromisoformat(row["started_at"]) <= cutoff
            and (include_deleted or not row.get("deleted_at"))
        ]

    def session_as_of(self, session_id, *, cutoff_time: str, include_deleted: bool = False,
                      _events=None, _share_report_readonly=False) -> dict:
        """Reconstruct session, exercise definitions/conditions and set targets.

        Never resolve historical objects through today's catalog or targets.
        Session events may contain full nested snapshots (start, reorder, undo);
        later visible exercise/set events supersede those snapshots in order.
        """
        # Resolve numeric-looking UUIDs before filtering by cutoff or report
        # scope. A hidden UUID must never redirect to an unrelated row number.
        if type(session_id) is int:
            key = session_id
        else:
            identity = self._entity_row("session", session_id)
            if identity is None:
                raise TrainingError("该训练在截止时点不可见或已删除")
            key = identity["id"]
        if _events is None:
            events = self.events_as_of(cutoff_time=cutoff_time, _session_ids=[key],
                                       _share_report_readonly=True, _replay_only=True)
        else:
            cutoff = datetime.fromisoformat(timestamp(cutoff_time))
            events = [event for event in _events if event["user_id"] == self.user_id
                      and visible_at(event, cutoff)]
        visible = self.sessions_as_of(cutoff_time=cutoff_time, include_deleted=include_deleted, _events=events)
        session = next((row for row in visible if key == row["id"]), None)
        if session is None:
            raise TrainingError("该训练在截止时点不可见或已删除")
        instances, known_sets = {}, {}
        for event in events:
            row = event.get("after")
            if event["status"] != "applied" or not isinstance(row, dict):
                continue
            if event["entity_type"] == "session" and row.get("id") == session["id"]:
                for item in row.get("exercises", []):
                    instances[item["id"]] = item
                for child in row.get("sets", []):
                    known_sets[child["set_uuid"]] = _published_revision(child, event, known_sets.get(child["set_uuid"]))
            elif event["entity_type"] == "session_exercise" and row.get("session_id") == session["id"]:
                if event["action"] == "replace_exercise" and (previous := instances.get(event["entity_id"])):
                    instances[event["entity_id"]] = {**previous, "replaced_by_instance_id": row["id"],
                        "replacement_reason": row.get("replacement_reason"), "revision": previous["revision"] + 1}
                instances[row["id"]] = row
                for child in row.get("sets", []):
                    known_sets[child["set_uuid"]] = _published_revision(child, event, known_sets.get(child["set_uuid"]))
            elif event["entity_type"] == "set" and row.get("session_id") == session["id"]:
                known_sets[row["set_uuid"]] = _published_revision(row, event, known_sets.get(row["set_uuid"]))
        # A target can already be visible although its planned/entered execution
        # time is future. This is the object/plan view; scientific observations
        # still go through history_as_of's independent event-time checks.
        conflicts = _disputes(events, datetime.fromisoformat(timestamp(cutoff_time)), self.user_id)
        sets = []
        for row in known_sets.values():
            clean = dict(row)
            clean.pop("conflicted", None)
            if _disputed(row, session, conflicts, instances):
                clean["conflicted"] = True
            sets.append(clean)
        sets.sort(key=lambda r: (r.get("set_number") or 0, r["id"]))
        exercises = []
        for item in instances.values():
            rows = [row for row in sets if row.get("session_exercise_id") == item["id"]]
            rows.sort(key=lambda row: (row["set_number"], row["id"]))
            exercises.append({**item, "sets": rows})
        exercises.sort(key=lambda item: (item["position"], item["id"]))
        result = summarize({**session, "exercises": exercises, "sets": sets,
                            "snapshot_cutoff": timestamp(cutoff_time)})
        scope = _REPORT_EVENT_READS.get()
        # Only audited read-only goal consumers may borrow the report's replay
        # inputs. Public results retain isolation, including during savepoints.
        if scope and scope[0] is self.repo:
            if _share_report_readonly and not self.conn.in_transaction:
                return result
            return self._copy_history(result)
        return result
