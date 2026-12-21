"""Content-addressed observations inside a single signed month.

Numbers and selectors share the same ordered source selection. The document stores
references into the frozen record table, not additional copies of those records.
"""

from collections import defaultdict
from itertools import pairwise
from zoneinfo import ZoneInfo

from healthzip.analytics.report_observations import exact_reserve, prior_work_unknown
from healthzip.science.contracts import canonical_hash, instant
from healthzip.science.semantics import flatten_record

from .monthly_actions import _work_point
from .report_attempts import restriction
from .report_versions import GRAPH_VERSION, OBSERVATION_VERSION

VERSION = "monthly-facts-1"
ROLES = ("finding", "body", "action")


def require(ok, reason):
    if not ok:
        raise ValueError("monthly_fact_" + reason)


def _source_id(row):
    return canonical_hash(
        [
            row.get(k)
            for k in (
                "id",
                "revision",
                "session_id",
                "session_exercise_id",
                "exercise_id",
                "date",
                "occurred_at",
                "set_position",
                "condition",
                "unit",
                "load_basis",
                "load_unit",
                "load",
                "comparison_eligible",
                "limitations",
                "source_event_id",
                "exercise_position",
                "prior_completed_work_sets",
            )
        ] + ([row["eligibility"]] if "eligibility" in row else [])
    )


def _validate_sources(summary, multi, calendar):
    """Compare to the independent calendar and event replay before producing a seal."""
    from .work_inventory import _check_mark, work_counts

    window = summary["window"]
    zone = ZoneInfo(window["timezone"])
    graph = summary.get("graph") or {}
    marks = graph.get("marks", {})
    current = {r["id"]: r for r in summary["records"] if r["phase"] == "in_period"}
    original = {r["set_uuid"]: r for r in multi["raw_training_records"] if r.get("set_uuid")}
    expected = set(calendar["periods"][-1]["training"]["work_set_ids"])
    other = [u["id"] for u in summary.get("unplotted", ())]
    plotted = {uid for uid, r in current.items() if r["value"] is not None}
    require(
        len(other) == len(set(other))
        and not plotted.intersection(other)
        and plotted.union(other) == expected
        and expected <= original.keys(),
        "inventory",
    )
    if expected:
        counts = work_counts([original[u] for u in expected], len(other), zone)
        require(all(summary["overview"].get(k) == v for k, v in counts.items()), "overview_counts")
    for uid, row in current.items():
        src = original[uid]
        mark = marks[uid]
        _check_mark(src, mark, row)
        raw = flatten_record(src)
        when = instant(raw["ended_at"])
        require(
            instant(window["start"]) <= when < instant(window["observed_end"])
            and when.astimezone(zone).date().isoformat() == row["date"],
            "date",
        )
        if window.get("cutoff_time") and raw.get("available_at"):
            require(instant(raw["available_at"]) <= instant(window["cutoff_time"]), "cutoff")
        require(row.get("available_at") == raw.get("available_at"), "availability")
        for key, source in (
            ("rir", "rir"),
            ("rest_seconds", "rest_recorded_s"),
            ("rest_recorded_method", "rest_recorded_method"),
            ("pain_flag", "pain_flag"),
            ("quality", "quality"),
            ("set_started_at", "started_at"),
            ("occurred_at", "ended_at"),
        ):
            require(row.get(key) == raw.get(source), "source_" + key)
        require(row.get("source_event_id") == raw.get("event_id"), "source_revision")
        require(
            row.get("condition", {}).get("equipment_instance_id")
            == raw.get("equipment_instance_id"),
            "device",
        )


class _Document:
    def __init__(self, summary):
        self.summary = summary
        self.graph = summary.get("graph") or {}
        self.points = {r["id"]: r for r in summary["records"]}
        require(len(self.points) == len(summary["records"]), "duplicate_record")
        for bucket in ("reference_records", "stopped_sets"):
            for p in summary.get(bucket, ()):
                require(p["id"] not in self.points, "overlap")
                self.points[p["id"]] = p
        self.identities = {k: _source_id(v) for k, v in self.points.items()}
        self.points = {k: _work_point(v) for k, v in self.points.items()}
        self.window = {
            k: summary["window"].get(k)
            for k in ("start", "end", "observed_end", "timezone", "cutoff_time")
        }
        self.facts = {}
        self.tasks = {}
        self.directory = []
        self.layout = {r: [] for r in ROLES}
        self.source_links = []

    def add(self, kind, refs, *, role="finding", values=None, sources=None):
        refs = list(refs)
        require(
            bool(refs) and len(set(refs)) == len(refs) and set(refs) <= self.points.keys(),
            "membership",
        )
        subjects = sorted({self.points[i]["exercise_id"] for i in refs}, key=str)
        if kind in (
            "task",
            "slot",
            "rir",
            "rest_seconds",
            "decline",
            "visit",
            "event",
            "body_pair",
        ):
            require(len(subjects) == 1, "subject")
        identity = [VERSION, self.window, kind, role, [self.identities[i] for i in refs], sources]
        key = canonical_hash(identity)
        fact = dict(kind=kind, role=role, subjects=subjects, refs=refs)
        if values is not None:
            fact["values"] = values
        if sources is not None:
            fact["sources"] = sources
        require(self.facts.setdefault(key, fact) == fact, "conflicting_values")
        return key

    def execution(self, item):
        for detail in item.get("execution", ()):
            field = detail["field"]
            require(field in {"rir", "rest_seconds"}, "execution_field")
            slots = detail["slots"]
            ids = [u for u in item["refs"] if self.points[u]["set_position"] in slots]
            require(detail["refs"] == ids, "execution_members")
            rows = [self.points[u] for u in ids]
            values = [exact_reserve(p) if field == "rir" else p.get(field) for p in rows]
            methods = (
                [p.get("rest_recorded_method") for p in rows] if field == "rest_seconds" else []
            )
            count = len(slots)
            require(
                count > 0
                and len(ids) == count * detail["visits"]
                and sum(v is not None for v in values) == count * detail["covered"],
                "execution_coverage",
            )
            available = [u for u, v in zip(ids, values, strict=True) if v is not None]
            if not available:
                state = "unknown"
            elif len(available) < len(ids):
                state = "partial"
            elif methods and (not all(methods) or len(set(methods)) > 1):
                state = "method"
            else:
                state = "constant" if len(set(values)) == 1 else "changed"
            require(detail["state"] == state, "execution_state")
            detail["fact_id"] = self.add(
                field,
                ids,
                values=dict(
                    sequence=values,
                    slots=slots,
                    methods=methods,
                    covered=detail["covered"],
                    visits=detail["visits"],
                    state=state,
                    observed=available,
                    missing=[u for u, v in zip(ids, values, strict=True) if v is None],
                ),
            )

    def task(self, item, members):
        exercise = item["exercise_id"]
        refs = item["refs"]
        require(set(refs) == members and len(refs) == item["sets"] == len(members), "task_members")
        vectors = []
        positions = defaultdict(list)
        for visit in item["rows"]:
            ids = visit["refs"]
            rows = [self.points[i] for i in ids]
            require(
                all(
                    p["exercise_id"] == exercise
                    and p["phase"] == "in_period"
                    and p["session_id"] == visit["session_id"]
                    and p["session_exercise_id"] == visit["session_exercise_id"]
                    for p in rows
                ),
                "instance",
            )
            require(
                [p["set_position"] or 0 for p in rows]
                == sorted(p["set_position"] or 0 for p in rows),
                "visit_slots",
            )
            require(rows[0]["date"] == visit["date"], "visit_date")
            for p in rows:
                positions[p["set_position"]].append(p["id"])
            vectors.append([p["value"] for p in rows])
            visit["fact_id"] = self.add(
                "visit", ids, values=dict(vector=vectors[-1], date=visit["date"])
            )
        require(
            refs == [u for v in item["rows"] for u in v["refs"]] and vectors == item["vectors"],
            "vector",
        )
        totals = [
            sum(v)
            if None not in v and all(self.points[u]["unit"] == "repetitions" for u in visit["refs"])
            else None
            for visit, v in zip(item["rows"], vectors, strict=True)
        ]
        require(item["sessions"] == len({self.points[u]["session_id"] for u in refs}), "sessions")
        require(
            all(
                instant(self.points[a["refs"][0]]["occurred_at"])
                <= instant(self.points[b["refs"][0]]["occurred_at"])
                for a, b in pairwise(item["rows"])
            ),
            "visit_order",
        )
        if item.get("equal_total") is not None:
            require(set(totals) == {item["equal_total"]}, "distribution")
        key = self.add(
            "task",
            refs,
            values=dict(
                vectors=vectors,
                totals=totals,
                kind=item["kind"],
                units=list(dict.fromkeys(self.points[i]["unit"] for i in refs)),
                loads=[self.points[i]["load"] for i in refs],
            ),
        )
        item["fact_id"] = key
        self.tasks[frozenset(refs)] = key
        if key not in self.directory:
            self.directory.append(key)
        item["slot_facts"] = []
        for slot, ids in positions.items():
            points = [self.points[u] for u in ids]
            item["slot_facts"].append(
                self.add(
                    "slot",
                    ids,
                    values=dict(
                        position=slot,
                        sequence=[p["value"] for p in points],
                        dates=[p["date"] for p in points],
                    ),
                )
            )
        self.execution(item)

    def scope(self, scope):
        by_task = defaultdict(set)
        by_series = {}
        for row in scope["rows"]:
            by_series[row["series_id"]] = row
            for u in row["refs"]:
                point = self.points[u]
                require(
                    point["exercise_id"] == row["exercise_id"]
                    and point["set_position"] == row["position"],
                    "series_position",
                )
                by_task[row["exercise_id"]].add(u)
            require(len(set(row["refs"])) == len(row["refs"]), "duplicate_series")
            require(
                row["qualified_edges"]
                == [
                    [a, b]
                    for a, b in row["recorded_edges"]
                    if b not in row["breaks"]
                    and not prior_work_unknown(self.points[a], self.points[b])
                ],
                "edge_set",
            )
            adjacent = set(pairwise(row["refs"]))
            for left, right in row["qualified_edges"]:
                a, b = self.points[left], self.points[right]
                require(
                    (left, right) in adjacent
                    and right not in row["breaks"]
                    and a["comparison_eligible"]
                    and b["comparison_eligible"]
                    and instant(a["occurred_at"]) < instant(b["occurred_at"])
                    and a["session_id"] != b["session_id"]
                    and all(
                        a[k] == b[k]
                        for k in (
                            "exercise_id",
                            "set_position",
                            "load",
                            "load_unit",
                            "unit",
                            "load_basis",
                            "condition",
                            "exercise_position",
                            "prior_completed_work_sets",
                        )
                    )
                    and not (restriction(a) or restriction(b)),
                    "invalid_comparison",
                )
            recent = row["recent_refs"]
            if row["direction"] == "fall" and len(recent) >= 3:
                edges = {tuple(e) for e in row["qualified_edges"]}
                if all((a, b) in edges and b not in row["breaks"] for a, b in pairwise(recent)):
                    seq = [self.points[i]["value"] for i in recent]
                    require(all(a > b for a, b in pairwise(seq)), "decline_sequence")
                    row["decline_id"] = self.add(
                        "decline", recent, values=dict(sequence=seq, steps=len(recent) - 1)
                    )
            for end, edge in row["break_details"].items():
                expected = row["break_groups"].get(end) or (
                    [row["break_refs"][end], end] if end in row["break_refs"] else [end]
                )
                require(edge["refs"] == expected, "break_endpoints")
                # The start can be a reference from the preceding period.
                if set(edge["refs"]) <= self.points.keys():
                    require(
                        edge["restricted_refs"]
                        == [i for i in edge["refs"] if restriction(self.points[i])],
                        "break_origin",
                    )
                    edge["fact_id"] = self.add(
                        "break", edge["refs"], sources=dict(restricted=edge["restricted_refs"])
                    )
        require(
            {item["exercise_id"] for item in scope.get("progress", ())} == by_task.keys(),
            "directory",
        )
        for item in scope.get("progress", ()):
            self.task(item, by_task[item["exercise_id"]])
            rows = [r for r in scope["rows"] if r["exercise_id"] == item["exercise_id"]]
            if item["kind"] == "restricted":
                qualifier = "受限组单列，比较中断"
            elif item["sessions"] < 2:
                qualifier = "仅有一场"
            elif item["missing"] or item["prior_unknown"] or item.get("prior_varied"):
                qualifier = "执行条件待核，仅列实绩"
            elif any(r["breaks"] or r["unconfirmed"] or r["ambiguous"] for r in rows):
                qualifier = "条件有别或未确认，分段看"
            elif all(
                len(r["qualified_edges"]) == len(r["refs"]) - 1 and len(r["refs"]) > 1 for r in rows
            ):
                qualifier = "各组位可按同条件核对"
            else:
                qualifier = "仅按已核实的组位对照"
            item["qualification"] = qualifier
        for table in scope.get("tables", ()):
            for v in table["rows"]:
                rows = [self.points[u] for u in v["refs"]]
                require(
                    all(
                        p["exercise_id"] == table["exercise_id"]
                        and p["session_exercise_id"] == v["session_exercise_id"]
                        for p in rows
                    ),
                    "table_subject",
                )
                require(
                    [p["value"] for p in rows] == v["values"]
                    and (v["total"] is None or v["total"] == sum(v["values"])),
                    "table_values",
                )
            if "delta" in table:
                a, b = table["rows"][0], table["rows"][-1]
                require(
                    table["delta"]
                    == [y - x for x, y in zip(a["values"], b["values"], strict=True)],
                    "delta",
                )
                table["delta_facts"] = [
                    self.add("delta", [x, y], values=dict(delta=d))
                    for x, y, d in zip(a["refs"], b["refs"], table["delta"], strict=True)
                ]
        require(
            {e["ref"] for e in scope.get("restrictions", ())}
            == {u for ids in by_task.values() for u in ids if restriction(self.points[u])},
            "event_members",
        )
        for event in scope.get("restrictions", ()):
            u = event["ref"]
            if u in self.points:
                p = self.points[u]
                require(
                    all(
                        event[k] == p[k]
                        for k in ("date", "revision", "set_position", "session_exercise_id")
                    ),
                    "restriction",
                )
                require(restriction(p) == event["status"], "event_status")
                event["fact_id"] = self.add("event", [u], values=dict(status=event["status"]))
        if peak := scope.get("highlight"):
            row = by_series[peak["series_id"]]
            refs = peak["refs"]
            require(
                refs == row["recent_refs"] == row["refs"][-len(refs) :] and "decline_id" in row,
                "decline_range",
            )
            seq = [self.points[i]["value"] for i in refs]
            require(
                all(a > b for a, b in pairwise(seq))
                and not set(refs[1:]).intersection(row["breaks"])
                and all(self.points[i]["comparison_eligible"] for i in refs),
                "decline_eligibility",
            )
            peak["fact_id"] = row["decline_id"]
            self.execution(peak)

        main = scope.get("highlight") or scope.get("order")
        if main:
            if scope.get("order"):
                main["fact_id"] = self.add("order", main["refs"])
            for sibling in main["companions"]:
                ids = [u for sid in sibling["series_ids"] for u in by_series[sid]["refs"]]
                require(
                    set(ids) == set(sibling["refs"]) and len(ids) == len(sibling["refs"]),
                    "companion",
                )
                sibling["fact_id"] = self.tasks.get(frozenset(ids)) or self.add("companion", ids)
        if scope.get("finding_refs", {}).get("month"):
            scope["heading_id"] = (
                main["fact_id"]
                if main
                else self.add("card", dict.fromkeys(scope["finding_refs"]["month"]))
            )

    def evidence(self):
        for entry in self.summary.get("evidence", ()):
            role = entry["role"]
            ids = entry["refs"]
            sources = None
            if role == "finding":
                require(
                    all(self.points[u]["series_id"] == entry["series_id"] for u in ids),
                    "series_source",
                )
            if role == "body":
                require(len(ids) == 2, "pair_size")
                sources = {
                    k: entry.get(k)
                    for k in ("metric", "body_refs", "body_revisions", "sleep_outcome_direction")
                }
            key = self.add(
                "body_pair" if role == "body" else "series", ids, role=role, sources=sources
            )
            self.source_links.append(key)

    def fragment(self, role, text, key=None):
        if text:
            self.layout[role].append(dict(text=text, fact_id=key))

    def check(self, part):
        from .monthly_actions import references

        if not part["tracks"]:
            return None
        return self.add(
            "check",
            references([part]),
            role="action",
            values=part.get("values"),
            sources={"kind": part["kind"], "tracks": part["tracks"]},
        )

    def compose(self):
        summary = self.summary
        brief = summary["brief"]
        claims = summary.get("brief_claims", [])
        links = summary.get("brief_links", {})
        sources = iter(summary.pop("_finding_sources", ()))
        for claim in claims:
            role = claim["role"]
            if role != "finding":
                continue
            members = claim["evidence"]
            require(
                set(members) <= set(links[role]) and len(members) == len(set(members)),
                "claim_links",
            )
            require(
                all(
                    summary["evidence"][n]["series_id"] in claim["series_ids"]
                    and summary["evidence"][n]["role"] == role
                    for n in members
                ),
                "claim_series",
            )
            ids = list(
                dict.fromkeys(u for n in claim["evidence"] for u in summary["evidence"][n]["refs"])
            )
            if selected := claim.get("run_refs"):
                require(ids, "missing_claim_evidence")
                require(set(ids) == set(selected), "claim_range")
                ids = selected
            source = next(sources, None)
            require(source == (
                claim.get("kind", "observation"), claim["text"],
                tuple((uid, self.points[uid]["revision"]) for uid in ids),
            ), "statement_subject")
            kind, text, _ = source
            if not ids:
                self.fragment(role, text)
                continue
            if kind in {"task", "distribution", "decline", "order", "coverage", "companion", "event", "peak"}:
                require((kind, tuple(ids), text) in self.readings, "statement_subject")
            key = (
                self.tasks.get(frozenset(ids))
                if kind in {"task", "distribution", "companion"}
                else None
            )
            if kind == "event":
                require(len(ids) == 1 and bool(restriction(self.points[ids[0]])), "event_subject")
                key = self.add("event", ids, values=dict(status=restriction(self.points[ids[0]])))
            if kind == "decline":
                key = next(
                    (
                        k
                        for k, f in self.facts.items()
                        if f["kind"] == "decline" and f["refs"] == ids
                    ),
                    None,
                )
                require(key is not None, "decline_source")
            if kind in {"task", "distribution"}:
                require(key is not None, "task_source")
            if key is None:
                key = self.add(kind, ids)
            claim["fact_id"] = key
            self.fragment(role, text, key)
        require(next(sources, None) is None, "statement_members")
        notes = summary.get("attempt_notes", ())
        require(tuple((n["ref"], n["text"]) for n in notes) == summary.pop("_attempt_sources", ()),
                "attempt_statement")
        if not self.layout["finding"]:
            # Empty months can have only a workout or an unfinished attempt.
            self.fragment("finding", summary.get("before_attempts", brief["finding"]))
        for note in notes:
            u = note["ref"]
            refs = next(
                (
                    a["refs"]
                    for s in self.graph.get("scopes", ())
                    for a in s.get("attempts", ())
                    if a["refs"][0] == u
                ),
                [u],
            )
            if u in self.points:
                if len(refs) > 1 or self.points[u].get("completion_state") == "aborted":
                    key = self.add("attempt", refs)
                else:
                    key = self.add("event", [u], values=dict(status=restriction(self.points[u])))
                self.fragment("finding", note["text"], key)
        if summary.get("stopped_sets"):
            self.fragment("finding", "中止不计入完成组或趋势。")
        for role in ("body",):
            indices = links.get(role, [])
            ids = list(dict.fromkeys(u for i in indices for u in summary["evidence"][i]["refs"]))
            sources = list(dict.fromkeys(self.source_links[i] for i in indices))
            key = self.add("pair_summary", ids, role=role, sources=sources) if ids else None
            self.fragment(role, brief[role], key)
            for claim in claims:
                if claim["role"] == role:
                    claim.update(fact_id=key, text=brief[role], evidence=indices)
        checks = iter(c for c in claims if c["role"] == "action")
        for part in summary["next_checks"]:
            key = self.check(part)
            self.fragment("action", part["text"], key)
            if key:
                next(checks)["fact_id"] = key
        for scope in self.graph.get("scopes", ()):
            scope["check_layout"] = [
                dict(text=p["text"], fact_id=self.check(p)) for p in scope.pop("checks")
            ]
            for item in scope.get("progress", ()):
                item["checks"] = [
                    p
                    for p in scope["check_layout"]
                    if p["fact_id"]
                    and self.facts[p["fact_id"]]["subjects"] == [item["exercise_id"]]
                ]
        for role, parts in self.layout.items():
            require("".join(p["text"] for p in parts) == brief[role], "layout_" + role)

    def verify_readings(self, marks):
        """Recreate the allowed (statement, ordered contributors) from checked points.

        Graph decorators, including session notes, are added after task selection.
        Only those explicit user annotations are outside the computed reading.
        """
        from .recorded_progress import recorded_progress
        from .report_synthesis import _coverage, peak_reading, scope_finding
        from .work_inventory import _highlights, _task_finding, local_findings, supplements

        scopes = self.graph.get("scopes", [])
        allowed = set()
        for scope in scopes:
            computed = recorded_progress(scope["rows"], self.points, marks)
            actual = [
                {**item, "rows": [
                    {k: v for k, v in visit.items() if k not in {"session_note", "session_revision"}}
                    for visit in item["rows"]
                ]}
                for item in scope.get("progress", ())
            ]
            tables = {t["exercise_id"]: t for t in scope["tables"]}
            for item in computed:
                if item["kind"] == "restricted":
                    item["restriction_note"] = _coverage(tables[item["exercise_id"]])
            consistent = actual == computed
            self.scope(scope)
            require(consistent, "progress_reading")
            if "unrestricted_titles" in scope:
                scope = dict(scope, titles=scope["unrestricted_titles"])
                if prior := scope.get("prior_decline"):
                    scope["highlight"] = prior
            if scope.get("synthesis") in {"distribution", "progress"} and len(computed) == 1:
                allowed.add(("task", tuple(computed[0]["refs"]), scope_finding(scope, "month")))
            if "peak_note" in scope:
                row = next(r for r in scope["rows"] if r["series_id"] == scope["highlight"]["series_id"])
                refs = row["refs"]
                values = {u: self.points[u]["value"] for u in refs if self.points[u]["value"] is not None}
                high = max(values.values(), default=None)
                maxima = [u for u, value in values.items() if value == high]
                require(len(maxima) == 1 and row["peaks"] == maxima, "peak_members")
                title = peak_reading(row, self.points)
                require(title == scope["peak_note"], "peak_reading")
                for prefix in ("", scope["label"] + "｜"):
                    allowed.add(("peak", tuple(refs), prefix + title))
            lines = [_task_finding(scope, task) for task in computed]
            for line in [*lines, *local_findings(scope), *supplements(scope)]:
                if ids := line.get("run_refs"):
                    for prefix in ("", scope["label"] + "｜"):
                        allowed.add((line["kind"], tuple(ids), prefix + line["text"]))
        self.readings = allowed
        if self.graph:
            overview = self.summary["overview"]
            require(self.graph["overview"] == overview and
                    overview["highlights"] == _highlights(scopes), "overview_reading")

    def build(self):
        if self.graph:
            require(self.graph["version"] == GRAPH_VERSION, "graph_version")
        marks = self.graph.get("marks", {})
        for u, p in self.points.items():
            if u not in marks:
                continue
            mark = marks[u]
            require(
                all(
                    p.get(k) == mark.get(k)
                    for k in (
                        "revision",
                        "value",
                        "date",
                        "exercise_id",
                        "session_exercise_id",
                        "session_id",
                        "set_position",
                        "load_unit",
                        "rir",
                        "rest_seconds",
                        "rest_recorded_method",
                        "rir_interval",
                        "rir_qualifier",
                        "comparison_eligible",
                        "comparison_scope",
                        "eligibility",
                    )
                ),
                "mark",
            )
        self.verify_readings(marks)
        for entry in self.graph.get("overview", {}).get("highlights", ()):
            ids = entry["refs"]
            if not ids:
                require(
                    any(
                        not p["refs"] and p.get("prominent")
                        for scope in self.graph["scopes"]
                        for p in scope.get("pending", ())
                    ),
                    "empty_notice",
                )
                entry["unavailable"] = "先前依据已更正或撤销，保留待核对事项"
                continue
            key = self.tasks.get(frozenset(ids))
            if key is None:
                key = next(
                    (
                        s["highlight"]["fact_id"]
                        for s in self.graph["scopes"]
                        if s.get("highlight", {}).get("refs") == ids
                    ),
                    None,
                )
            entry["fact_id"] = key or self.add("notice", ids)
        from .monthly_actions import validate_checks

        validate_checks(self.summary, self.points)
        self.evidence()
        self.compose()
        # Connective text belongs solely to layout. Compatibility claims are
        # exported in reading order and carry no positional navigation state.
        if "brief_claims" in self.summary:
            self.summary["brief_claims"] = [
                c for c in self.summary["brief_claims"] if c.get("fact_id")
            ]
        collections = {}
        for role in ("body", "finding"):
            keys = list(
                dict.fromkeys(key for key in self.source_links if self.facts[key]["role"] == role)
            )
            if keys:
                refs = dict.fromkeys(u for key in keys for u in self.facts[key]["refs"])
                collections[role] = self.add("collection", refs, role=role, sources=keys)
        body_groups = {}
        for group, indices in self.summary.get("body_review", {}).get("groups", {}).items():
            keys = list(dict.fromkeys(self.source_links[i] for i in indices))
            if keys:
                refs = dict.fromkeys(u for key in keys for u in self.facts[key]["refs"])
                body_groups[group] = self.add("collection", refs, role="body", sources=keys)
        ordinary = [
            u
            for scope in self.graph.get("scopes", ())
            if scope["target_id"] is None
            for row in scope["rows"]
            for u in row["refs"]
        ]
        return dict(
            version=VERSION,
            algorithm=OBSERVATION_VERSION,
            window=self.window,
            facts=self.facts,
            layout=self.layout,
            ordinary=ordinary,
            all=collections,
            body_groups=body_groups,
            directory=self.directory,
            evidence=self.source_links,
        )


def _seal(summary):
    return canonical_hash({k: v for k, v in summary.items() if k != "document_seal"})


def freeze_document(summary, multi, calendar):
    from .month_body_facts import validate_body

    _validate_sources(summary, multi, calendar)
    validate_body(summary, multi)
    summary["month_document"] = _Document(summary).build()
    summary["document_seal"] = _seal(summary)


def validate_document(summary):
    """Validate the signed projection again before publication or cache reuse."""
    from .month_body_facts import validate_body

    require(
        summary.get("period") == "month" and summary.get("version") == OBSERVATION_VERSION,
        "version",
    )
    document = summary.get("month_document") or {}
    require(document.get("version") == VERSION, "document_version")
    require(summary.get("document_seal") == _seal(summary), "changed_after_validation")
    validate_body(summary)


def route_for(report_id, document, key):
    """Bind an internal identity to the report only after it has been published."""
    role = document["facts"][key]["role"]
    binding = canonical_hash([document["version"], report_id, role, key])
    return f"f1-{role}-{key}-{binding}"


def resolve_route(report_id, document, value):
    if not isinstance(value, str) or document.get("version") != VERSION:
        return None
    fields = value.split("-")
    if len(fields) != 4 or fields[1] not in ROLES:
        return None
    key = fields[2]
    if key not in document["facts"] or route_for(report_id, document, key) != value:
        return None
    return key
