"""Construct via the old product and reopen only copies with a newer product."""

import sqlite3
import sys
from unittest.mock import patch

from cases import (
    Path,
    Repository,
    choose80,
    closing,
    ledger,
    pending_weights,
    readback,
    resolve_weight,
    see,
    send,
    write_json,
)

mode, original, base, output = sys.argv[1:]
root = Path(base).resolve()
root.mkdir(parents=True)
out = Path(output).resolve()
out.mkdir(parents=True)
results = {}
for name, flags in {
    "uuid": {},
    "sync": {"ident": None, "sync": "run-44"},
    "no_id": {"ident": None},
    "lost_unit": {"ident": None, "sync": "run-51"},
    "distinct": {"ident": None, "sync": "run-52"},
    "independent": {"sync": "run-54"},
    "ambiguous": {"ident": None, "device": None, "km": None},
}.items():
    path = root / (name + ".db")
    if mode == "create":
        with closing(Repository(path)) as db:
            send(
                db,
                weight=82,
                energy=350 if name == "lost_unit" else 320,
                unit="kJ" if name == "lost_unit" else "kcal",
                stat=320,
                **flags,
            )
            send(
                db,
                weight=80,
                energy=350,
                stat=320,
                **{**flags, **({"sync": "other-id"} if name == "distinct" else {})},
            )
            if name == "independent":
                resolve_weight(db, pending_weights(db)[0]["token"], "independent")
            else:
                choose80(db)
            send(
                db,
                weight=80,
                energy=350,
                stat=320,
                reverse=True,
                **{**flags, **({"sync": "other-id"} if name == "distinct" else {})},
            )
            results[name] = dict(ledger=ledger(db.conn), **see(db))
    else:
        src = Path(original).resolve() / path.name
        with (
            closing(sqlite3.connect(src.as_uri() + "?mode=ro", uri=True)) as old,
            closing(sqlite3.connect(path)) as copy,
        ):
            old.backup(copy)
            before = ledger(old)
        prior = readback(path)
        normal = Repository._migrate_schema

        def stop(self):
            normal(self)
            raise KeyboardInterrupt("injected after last step")

        with patch.object(Repository, "_migrate_schema", stop):
            try:
                Repository(path)
            except KeyboardInterrupt:
                pass
            else:
                raise AssertionError("no migration")
        assert readback(path) == prior
        with closing(sqlite3.connect(path)) as check:
            assert ledger(check) == before
        with closing(Repository(path)) as db:
            current = ledger(db.conn)
            assert current.items() >= before.items()
            assert db.one("PRAGMA integrity_check")[0] == "ok"
            now = see(db)
        assert now["weight_decisions"] == prior["weight_decisions"]
        with closing(Repository(path)) as db:
            assert see(db) == now and ledger(db.conn) == current
        results[name] = dict(
            ledger=current, unchanged=len(before), reopen_same=True, rollback_same=True, **now
        )
    print(name, results[name]["n"], results[name]["pending"], results[name]["activity"], flush=True)
    write_json(out / "migration.json", results)
