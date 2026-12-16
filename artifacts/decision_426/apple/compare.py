"""Reduce and check the stock replay.sh apple outputs for the historical and repaired builds."""

import json
import sys
from pathlib import Path


def load(folder, name):
    return json.loads((Path(folder) / "apple" / (name + ".json")).read_text())


def read(folder):
    ui = load(folder, "ui")
    weights = load(folder, "weight")
    sessions = load(folder, "receipt")
    return dict(
        service={
            k: {"inputs": v["inputs"], "reopened": v["reopened"]} for k, v in sessions.items()
        },
        controls={
            k: {
                "inputs": v["inputs"],
                "totals": v["totals"],
                "metric": v["app"]["metric"],
                "warning": v["app"]["warning"],
                "button": v["app"]["button"],
            }
            for k, v in ui.items()
        },
        weights={
            k: {
                "inputs": v["inputs"],
                "variants": v["variants"],
                "pending": v["pending"],
                "day": v["stats"]["streams"][0]["points"][0]["value"],
            }
            for k, v in weights.items()
        },
    )


def check(both):
    for version in ("before", "after"):
        result = both[version]
        fixed = version == "after"
        controls = result["controls"]
        assert len(controls) == 8
        for key in ("meters_4001", "meters_4000", "missing_distance"):
            n = 1 if fixed or key == "meters_4000" else 2
            row = controls[key]["totals"]
            assert (row["workout_count"], row["duration_seconds"], row["energy_kcal"]) == (
                n,
                3600 * n,
                350 * n,
            )
        for key in ("no_stats_energy_review", "energy_review"):
            case = controls[key]
            assert case["totals"]["energy_kcal"] is None
            assert bool(case["warning"]) == (fixed or key == "energy_review")
        assert result["weights"]["uuid_only"]["pending"] == int(fixed)
        assert result["weights"]["uuid_only"]["day"] == (78 if fixed else 80)
        assert result["weights"]["sync_chosen_reordered"]["day"] == 79
        assert result["weights"]["different_uuid"]["pending"] == 0
        service = result["service"]
        assert len(service) == 16
        assert service["stats_only_same"]["reopened"]["energy_kcal"] == 320
        assert service["different_ids"]["reopened"]["workout_count"] == 2
        if fixed:
            assert service["stats_only_change"]["reopened"]["body"] == []
            assert service["corrected_seconds"]["reopened"]["duration_seconds"] is None
            for key in (
                "distance_only_missing",
                "distance_later_missing",
                "distance_revision",
                "duration_missing",
                "new_uuid",
            ):
                assert service[key]["reopened"]["workout_count"] == 1


if __name__ == "__main__":
    if len(sys.argv) == 3:
        payload = dict(before=read(sys.argv[1]), after=read(sys.argv[2]))
        check(payload)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        check(json.loads(Path(__file__).with_name("replay.json").read_text()))
        print("PASS 2 × (16 service, 8 AppTest, 5 weight)")
