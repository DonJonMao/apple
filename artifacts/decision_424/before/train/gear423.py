"""As for train423.py, run python /path/to/gear423.py."""

from healthzip.training.current import save_equipment_loads

from train423 import (
    PLAN,
    confirm,
    describe,
    issue,
    readback,
    run,
    sandbox,
    short,
)


def case(steps, unit="kg", strategy="repetition_progression", permit=True):
    reps = 10 if strategy == "repetition_progression" else 12
    with sandbox(
        permit=permit, plan={**PLAN, "load_value": 55}, value=reps, strategies=[strategy]
    ) as (svc, (src,), target):
        old = issue(svc, target)
        updated = save_equipment_loads(
            svc.repo, target["session_exercise_id"], steps, load_unit=unit
        )
        stale = confirm(svc, old)
        after_stale = readback(svc, [target])
        rev = issue(svc, target)
        settings = rev["actions"][0]["settings"]
        result = {
            "permission": permit,
            "source": short(src),
            "initial": short(target),
            "strategy": strategy,
            "updated": {k: updated[k] for k in ("available_loads", "load_unit", "load_basis")},
            "stale_attempt": stale,
            "after_stale": after_stale,
            "signed_settings": {
                k: settings.get(k) for k in ("available_loads", "load_unit", "load_basis")
            },
            **describe(svc, target, rev),
        }
        result["attempt"] = confirm(svc, rev)
        return {**result, "after": readback(svc, [target])}


if __name__ == "__main__":
    run(
        {
            "missing_60kg": lambda: case([40, 45, 50, 55]),
            "pounds_only": lambda: case([100, 110, 120], "lb"),
            "available_60kg": lambda: case([40, 45, 50, 55, 60]),
            "no_gear": lambda: case([]),
            "double_lower": lambda: case([40, 45, 50, 55], strategy="double_progression"),
            "double_pounds": lambda: case([100, 110, 120], "lb", strategy="double_progression"),
            "no_permission": lambda: case([40, 45, 50, 55], permit=False),
        },
        "gear.json",
    )
