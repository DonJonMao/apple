"""Local checks on the closed selection grammar, before any optional request.

The witness is a satisfiability check only. It is discarded before transport,
never included in the prompt, never published and never counted as an answer.
"""
from __future__ import annotations


def _resolve(rule, definitions):
    if "$ref" in rule:
        return definitions[rule["$ref"].removeprefix("#/$defs/")]
    return rule


def matches_selection(value, schema):
    """Verify precisely the closed subset emitted by selection_schema.

    This is also applied to native JSON responses, where the provider has no
    schema. The offline suite independently checks the Draft 2020-12 schema.
    """
    def matches(item, rule):
        rule = _resolve(rule, schema["$defs"])
        if "anyOf" in rule and not any(matches(item, branch) for branch in rule["anyOf"]):
            return False
        kind = rule.get("type")
        if kind == "object":
            fields = rule["properties"]
            return (isinstance(item, dict) and item.keys() == fields.keys()
                    and all(matches(item[key], constraint) for key, constraint in fields.items()))
        if kind == "string":
            return isinstance(item, str) and ("enum" not in rule or item in rule["enum"])
        if kind == "array":
            return (isinstance(item, list) and rule["minItems"] <= len(item) <= rule["maxItems"]
                    and all(matches(element, rule["items"]) for element in item)
                    and (not rule.get("uniqueItems") or len(set(item)) == len(item)))
        if kind == "null":
            return item is None
        return "anyOf" in rule

    return matches(value, schema)


def _one(rule, definitions):
    rule = _resolve(rule, definitions)
    if "anyOf" in rule:
        return _one(rule["anyOf"][0], definitions)
    if rule["type"] == "object":
        return {name: _one(choice, definitions) for name, choice in rule["properties"].items()}
    return None if rule["type"] == "null" else rule["enum"][0]


def _distinct_choices(rules, definitions):
    # Method aliases may have different mandatory companions. Keep every
    # distinct (comparison, method) choice without enumerating prose.
    seen = set()
    for rule in rules:
        choice = _one(rule, definitions)
        key = (choice["comparison"], choice["method"]) if choice else None
        if key not in seen:
            yield choice
            seen.add(key)


def monthly_witnesses(schema, case, choices):
    """Enumerate complete structural examples, including conditional findings."""
    definitions = schema["$defs"]
    fields = schema["properties"]
    observations = _resolve(fields["observe"], definitions)["anyOf"]
    recent = case.get("required_recent_originals") or case["recent_originals"][:1]
    if not observations or not set(recent) <= set(case["recent_originals"]) or len(recent) > 12:
        return
    base = {"confidence":"limited", "direction":"indeterminate", "recent":recent,
            "change":_one(fields["change"], definitions)}
    for shape in _resolve(fields["evidence"], definitions)["anyOf"]:
        evidence = _resolve(shape, definitions)["properties"]
        primary_options = _resolve(evidence["primary"], definitions)["anyOf"]
        exceptions = _resolve(evidence["exception"], definitions)["anyOf"]
        secondary = _resolve(evidence["secondary"], definitions)["items"].get("anyOf", ())
        for primary in _distinct_choices(primary_options, definitions):
            ref = primary["comparison"]
            comparison = case["comparisons"][ref]
            turns = comparison.get("turning_points") if primary["pattern"] != "steady" else None
            for body, context in case["body_options"].items():
                members = set(context["records"]) if context.get("pairs") else set()
                for counter in _distinct_choices(exceptions, definitions):
                    if counter and counter["comparison"] == ref:
                        continue
                    other = []
                    if not members <= set(choices[ref]):
                        # A body contrast can also belong to a second task or
                        # to its documented condition-change counterexample.
                        second = next((item for item in _distinct_choices(secondary, definitions)
                            if (not counter or item["comparison"] != counter["comparison"])
                            and (members <= set(choices[item["comparison"]]) or
                                 counter and members <= set(choices[counter["comparison"]]))), None)
                        if not second:
                            continue
                        other.append(second)
                    roles = {"primary":primary, "secondary":other, "exception":counter}
                    scope = "target_tasks" if other else "single_action" if comparison["matched"] else "insufficient"
                    for observation in observations:
                        yield {**base, "evidence":roles, "sensitivity":ref, "judgment_scope":scope,
                               "transition":turns[0] if turns else None, "body_explanation":body,
                               "observe":_one(observation, definitions)}
