"""Collect independent repair feedback after the unchanged publication gate fails."""
from __future__ import annotations

import json

from .muscle_body import selected_body
from .muscle_judgment import CONFIDENCE, DIRECTIONS, JUDGMENT_SCOPES, _has_fields
from .muscle_selection import (
    _DIRECTION_SUPPORT,
    InvalidComparison,
    _change_statement,
    _evidence,
    _recent_statement,
    _selected_evidence,
    _transition_statement,
    selection_month_turns,
)
from .muscle_selection_action import selected_observation, selection_action


def comparison_error(receipt, records):
    """Keep outbound diagnostics on public aliases; full originals stay in audit."""
    aliases = {row.get("id"): ref for ref, row in records.items()}
    error = {key: receipt[key] for key in ("comparison", "assertion", "allowed_patterns")}
    error["originals"] = [{"original": aliases[row["id"]], "value": row.get("value"), "unit": row.get("unit")}
                          for row in receipt["originals"] if row["id"] in aliases]
    return error


def selection_diagnostics(response, *, choices, model_case, exception_weights, primary_options, records, methods,
                          actions, candidates, prior, excerpts, companions, kind, new_aliases, recent_aliases):
    """Inspect independent dependencies without rewriting or accepting an answer.

    Every probe uses the existing local validators. A broken reference prevents
    only checks depending on that reference; other fields still get feedback.
    The release resolver remains the sole publication authority.
    """
    errors, conflicts = [], []
    comparisons = model_case["comparisons"]

    def add(error):
        if error not in errors:
            errors.append(error)

    def probe(check, fallback, **details):
        try:
            result = check()
        except InvalidComparison as exc:
            conflicts.append(exc.receipt)
            add(comparison_error(exc.receipt, records))
            return None
        except (AttributeError, TypeError, ValueError, KeyError) as exc:
            code = str(exc) if isinstance(exc, ValueError) and str(exc).startswith("selection_") else fallback
            add({"code": code, **details})
            return None
        if result is None:
            add({"code": fallback, **details})
        return result

    for field, allowed in (("direction", DIRECTIONS), ("confidence", CONFIDENCE), ("judgment_scope", JUDGMENT_SCOPES)):
        if response[field] not in allowed:
            add({"code": "selection_contract_value", "field": field, "allowed": list(allowed)})
    recent = response["recent"]
    if not isinstance(recent, list) or recent or recent_aliases:
        probe(lambda: _recent_statement(recent, recent_aliases, records), "selection_recent_records")
    required_recent = set(model_case.get("required_recent_originals", ()))
    if isinstance(recent, list) and all(isinstance(ref, str) for ref in recent):
        missing = sorted(required_recent - set(recent))
        if missing:
            add({"code": "selection_recent_must_cover_latest_primary_findings", "missing_originals": missing})

    raw = response["evidence"]
    valid_roles = _has_fields(raw, ("primary", "secondary", "exception")) and isinstance(raw["secondary"], list)
    verified, selected = {}, []
    if valid_roles:
        selected = [("primary", raw["primary"]), *(("secondary", item) for item in raw["secondary"])]
        if raw["exception"] is not None:
            selected.append(("exception", raw["exception"]))
        for index, (role, item) in enumerate(selected):
            choice = probe(lambda item=item: _evidence(item, choices, comparisons, records, methods, companions),
                           "selection_evidence_option_mismatch", role=role, index=index)
            if choice is not None:
                verified[index] = choice
        probe(lambda: _selected_evidence(raw, choices, comparisons, records, methods, companions, exception_weights),
              "selection_evidence_dependencies")
    else:
        add({"code": "selection_evidence_roles"})

    primary_item = raw["primary"] if valid_roles and isinstance(raw["primary"], dict) else {}
    primary = primary_item.get("comparison")
    primary_option = comparisons.get(primary) if isinstance(primary, str) else None
    if not isinstance(primary, str) or primary not in primary_options:
        add({"code": "selection_primary_must_cover_supplied_scope_and_latest_originals",
             "allowed_comparisons": sorted(primary_options)})
    if response["sensitivity"] not in [item.get("comparison") for _, item in selected if isinstance(item, dict)]:
        add({"code": "selection_sensitivity_must_reference_selected_evidence"})

    direction, scope = response["direction"], response["judgment_scope"]
    support = [(index, role, item, verified[index]) for index, (role, item) in enumerate(selected)
               if role != "exception" and index in verified and (scope != "single_action" or role == "primary")]
    if isinstance(direction, str) and (required := _DIRECTION_SUPPORT.get(direction)):
        for _, role, item, choice in support:
            allowed = required if role == "primary" else required | {"steady"}
            if not choice["matched"] or choice["pattern"] not in allowed:
                receipt = InvalidComparison(item["comparison"], direction,
                    [records[ref] for ref in choices[item["comparison"]]],
                    comparisons[item["comparison"]]["pattern_options"]).receipt
                conflicts.append(receipt)
                add({"code": "selection_primary_direction_pattern_mismatch" if role == "primary" else
                             "selection_target_tasks_secondary_direction_mismatch",
                     "role": role, "direction": direction, "judgment_scope": scope,
                     "selected_pattern": choice["pattern"], "matched": choice["matched"],
                     "required_patterns": sorted(allowed), **comparison_error(receipt, records)})
    if valid_roles and 0 in verified and len(support) == sum(
            role != "exception" and (scope != "single_action" or role == "primary") for role, _ in selected):
        supported = {records[ref]["exercise_id"] for _, _, _, item in support for ref in item["points"]
                     if records[ref].get("comparison_eligible")}
        expected = {"single_action": 1, "target_tasks": 2}.get(scope) if isinstance(scope, str) else None
        if expected is not None and len(supported) != expected:
            add({"code": "selection_judgment_scope_requires_distinct_supported_actions", "judgment_scope": scope,
                 "supported_actions": len(supported), "required_actions": expected})

    if primary_option is not None:
        turns = primary_option.get("turning_points") if primary_item.get("pattern") != "steady" else None
        transition = response["transition"]
        # None is legal when there is no suggested turn, so do not treat the
        # renderer's absent statement as an error in that case.
        if transition is not None or turns:
            probe(lambda: _transition_statement(transition, records, kind, turns), "selection_transition",
                  selected_transition=transition, allowed_primary_turning_points=turns or [])
    if response["transition"] is not None and response["transition"] not in selection_month_turns(comparisons):
        add({"code": "selection_transition_must_match_a_supplied_ordered_turn",
             "allowed_turning_points": selection_month_turns(comparisons)})

    observation = probe(lambda: selected_observation(response["observe"], model_case["observation_options"],
                                                     pretraining=kind == "pretraining"),
                        "selection_observation_must_match_supplied_option",
                        allowed_choices=list(model_case["observation_options"]))
    if observation is not None:
        probe(lambda: selection_action(observation, records, actions, candidates, options=model_case["action_options"],
                    choices=choices, methods=methods, companions=companions, entry=kind),
              "selection_action_dependencies_must_match_supplied_options")
        focus = model_case.get("focus_actions", ())
        if kind == "month" and focus and observation["action_ref"] not in focus:
            add({"code": "selection_action_must_address_monthly_finding", "allowed_actions": list(focus)})
    probe(lambda: selected_body(response["body_explanation"], model_case.get("body_options") or {}, records),
          "selection_body_context", allowed_choices=list(model_case.get("body_options") or {}))
    if response["change"] is not None:
        refs = list(dict.fromkeys(ref for _, _, _, item in support for ref in item["points"]))
        exercises = {records[ref]["exercise_id"] for ref in refs}
        probe(lambda: _change_statement(response["change"], prior, records, new_aliases, {"records": refs},
                                        direction, response["confidence"], scope, exercises), "selection_change")
    return errors, conflicts[0] if conflicts else None


def merge_selection_errors(existing, diagnostics):
    """Preserve established specific errors while replacing unhelpful fallback."""
    generic = "selected_direction_scope_or_observation_dependencies_do_not_match_supplied_options"
    errors = [item for item in existing if item != generic or not diagnostics]
    identities = {json.dumps(item, sort_keys=True, ensure_ascii=False) for item in errors}
    for item in diagnostics:
        identity = json.dumps(item, sort_keys=True, ensure_ascii=False)
        if identity not in identities:
            errors.append(item)
            identities.add(identity)
    return errors
