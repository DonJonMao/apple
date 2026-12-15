"""Run with each frozen tree on PYTHONPATH and a separate empty output directory."""

import sys
from tempfile import TemporaryDirectory

from cases import (
    Path,
    Repository,
    choose80,
    choose350,
    closing,
    import_apple_zip,
    import_feedback,
    see,
    send,
    write_json,
)

out = Path(sys.argv[1]).resolve()
out.mkdir(parents=True)
rows = {}


def one(energy, unit="kcal", **extra):
    return dict(energy=energy, unit=unit, **extra)


cases = {
    "identical": [one(350), "same file", one(350)],
    "fill": [one(None), one(350)],
    "known": [one(350), one(None)],
    "conflict": [one(320, stat=320), one(350, stat=320)],
    "reverse": [one(350, stat=320), one(320, stat=320)],
    "unit": [one(350, "kJ"), one(350)],
    "equivalent": [one(350), one("1464.4", "kJ")],
    "zero": [one(None), one(0)],
    "unsupported": [one(None), one(123, "units")],
    "invalid_stat": [one(123, "units", stat=320)],
    "simultaneous": [
        one(350),
        one(350, ident="alt"),
        one(350, source="乙"),
        one(350, device="模拟表 B"),
    ],
    "sync": [one(350, ident=None, sync="run-A"), one(350, ident=None, sync="run-B")],
    "no_uuid": [one(320, ident=None), one(350, ident=None)],
    "reaffirmed": [
        one(320, sync="run-X"),
        one(350, sync="run-X", version=2),
        "350",
        one(320, sync="run-X"),
        one(320, sync="run-X", version=3),
    ],
    "restore": [
        one(320, stat=320),
        one(350, stat=320),
        "350",
        one(320, stat=320),
        one(384, stat=320),
    ],
    "multiplicity": [
        one(350, weight=82, stat=350),
        one(350, weight=80, stat=350),
        "80",
        one(350, weight=80, reverse=True, stat=350),
        one(350, weight=82, reverse=True, stat=350),
        one(350, reverse=True, stat=350, count=2),
        one(350, reverse=True, stat=350, count=2, add="A"),
    ],
}
for key, steps in cases.items():
    data = rows[key] = []
    with TemporaryDirectory() as folder, closing(Repository(Path(folder) / "test.db")) as repo:
        for step in steps:
            if step == "same file":
                repeat = import_apple_zip(repo.path.with_suffix(".zip"), repo)
                assert repeat.status == "already_imported"
                msg = import_feedback(repeat.as_dict())[1]
            elif step == "80":
                choose80(repo)
            elif step == "350":
                if data[-1]["pending"]:
                    choose350(repo)
                else:
                    continue
            else:
                msg = send(repo, **step)
            data.append(
                dict(
                    input=step,
                    receipt=msg if isinstance(step, dict) or step == "same file" else None,
                    **see(repo),
                )
            )
    print(key, [(s["n"], s["kcal"], s["pending"], s["activity"]) for s in data], flush=True)
    write_json(out / "matrix.json", rows)
