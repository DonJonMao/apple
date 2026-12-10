"""Trace the unmodified transport for public-source, synthetic-only browser runs."""
from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from time import perf_counter
from urllib.parse import urlsplit


def _digest(value, *, sort_keys=True):
    serialized = json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=sort_keys, separators=(",", ":"))
    return hashlib.sha256(serialized.encode()).hexdigest()


def _action_refs(schema, field="action_ref"):
    if action := schema.get("properties", {}).get(field):
        return action.get("enum", [])
    return list(dict.fromkeys(ref for key in ("anyOf", "oneOf") for option in schema.get(key, ())
                              for ref in _action_refs(option, field)))


def _paired_manifest(payload, packet):
    case = packet["case"]
    response_format = payload["response_format"]
    schema = response_format.get("json_schema", {}).get("schema", {}).get("properties", {}).get("observe", {})
    actions = case["action_options"]
    offerings = case.get("observation_options", {})
    bound_choices = {ref: row["action_ref"] for ref, row in offerings.items()}
    option_fields = ("action_ref", "kind", "focus", "reason", "method", "baseline", "record", "candidate_ref",
                     "priority_bases", "alternative_bases")
    offered_choices = _action_refs(schema, "choice")
    schema_actions = list(dict.fromkeys(bound_choices[ref] for ref in offered_choices)) if offered_choices else _action_refs(schema)
    fixed_fields = ("exercise", "equipment", "condition", "mode", "result_field", "applicability", "position")
    prior = case.get("prior_judgment")
    return {
        "response_format": response_format["type"],
        "schema_sha256": _digest(response_format),
        "max_tokens": payload["max_tokens"],
        "seed_in_request": payload.get("seed"),
        "days_to_cutoff": case["relative_days_to_cutoff"],
        "outcomes": case["outcomes"],
        "prior": prior,
        "actions_in_request": {ref: case["exercises"][action["exercise"]] for ref, action in actions.items()},
        "actions_in_schema": schema_actions,
        "choice_action_bindings": bound_choices,
        "observation_options": {ref: {key: row[key] for key in option_fields if key in row}
                                for ref, row in offerings.items()},
        "plan_observation_summary": case.get("plan_observation_summary"),
        "plan_sha256": _digest({ref: {key: item.get(key) for key in fixed_fields} for ref, item in actions.items()}),
        "case_section_sha256": {key: _digest(value) for key, value in case.items()},
        "candidate_count": len(case["numeric_options"]),
        "record_aliases": list(case["records"]),
        "timeline_observations": {key: {"exercise": case["exercises"][track["exercise"]],
                                       "originals": track["timeline"]} for key, track in case["tracks"].items()},
        "ordered_sources": [{"alias": alias, "study_alias": row["study"],
                             "span_text_sha256": hashlib.sha256(row["text"].encode()).hexdigest(),
                             "context_byte_sha256": [hashlib.sha256(line.encode()).hexdigest()
                                                     for line in row.get("context", ())],
                             "supplied_sha256": _digest([row["text"], row.get("context", [])]),
                             "method_sha256": _digest(row["method_claims"]),
                             "method_aliases": list(row["method_claims"])}
                            for alias, row in packet["sources"].items()],
    }


def install(path: Path, *, paired=False, reorder_records=False, controlled_prior=False):
    from healthzip.ai import muscle_judgment

    lock = threading.Lock()
    if getattr(muscle_judgment._send, "synthetic_browser_trace", False):
        return
    send = muscle_judgment._send

    def traced(endpoint, config, payload, timeout):
        if urlsplit(endpoint).hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("Synthetic browser tracing only permits loopback inference")
        system, user = payload["messages"]
        model_input = user["content"]
        packet = json.loads(model_input)
        case = packet["case"]
        if reorder_records:
            case["records"] = dict(reversed(list(case["records"].items())))
            model_input = json.dumps(packet, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            payload = {**payload, "messages": [system, {**user, "content": model_input}]}
        wire = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
        receipt = {"entry": case["entry"], "target": case["target"], "model": payload["model"],
                   "temperature": payload["temperature"], "timeout": timeout,
                   "wire_sha256": hashlib.sha256(wire).hexdigest(),
                   "system_sha256": hashlib.sha256(payload["messages"][0]["content"].encode()).hexdigest(),
                   "request_sha256": hashlib.sha256(model_input.encode()).hexdigest()}
        if paired:
            receipt["paired_manifest"] = _paired_manifest(payload, packet)
        started = perf_counter()
        try:
            if paired and any(token in wire for token in (b"/tmp/", b"/dev/shm/", b"synthetic-judgment-",
                                                         b"J07", b"2026-11-", b"2026-12-")):
                raise ValueError("Synthetic fixture identifiers or local paths escaped the wire boundary")
            if controlled_prior:
                from tests.muscle_judgment_selection_fixture import controlled_selection_response

                action = next(ref for ref, plan in case["action_options"].items()
                              if "上斜" in case["exercises"][plan["exercise"]])
                reply = json.dumps(controlled_selection_response(payload, direction="indeterminate", action=action),
                                   ensure_ascii=False)
                receipt["controlled_prior"] = True
            else:
                reply = send(endpoint, config, payload, timeout)
            receipt["response_text"] = reply
            receipt["response_chars"] = len(reply)
            receipt["response_sha256"] = hashlib.sha256(reply.encode()).hexdigest()
            return reply
        except Exception as error:
            receipt["error_type"] = type(error).__name__
            raise
        finally:
            receipt["seconds"] = round(perf_counter() - started, 3)
            with lock, path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(receipt, ensure_ascii=False) + "\n")

    traced.synthetic_browser_trace = True
    muscle_judgment._send = traced
