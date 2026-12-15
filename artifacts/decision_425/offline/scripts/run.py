"""Add one single-page control to the exact same regression suite on all trees."""

from offline_integrity_browser_check import (
    CASES,
    NOTE,
    backup,
    enter,
    expect,
    field,
    main,
    project,
    reps,
    start,
)


def single(c):
    c.ctx.set_offline(True)
    p = c.open()
    start(p)
    enter(p)
    field(p, NOTE).fill("本页未提交的备注")
    first = c.shot(p, "01-first")["saved"]
    assert reps(first) == [11, None]
    p.reload()
    expect(field(p, NOTE)).to_have_value("本页未提交的备注")
    enter(p, 1, 7)
    c.shot(p, "02-second")
    copy = c.results["backup"] = project(backup(p))
    c.sync(p)
    final = c.shot(p, "03-received")["saved"]
    db = c.results["readback"] = c.verify_db()
    assert reps(copy) == reps(final) == reps(db) == [11, 7]
    assert not final["queue"] and not db["conflicts"] and copy["device"] == first["device"]
    assert [row["id"] for row in first["rows"]] == [row["id"] for row in db["rows"]]
    assert all(float(row["kg"]) == 45 and row["rir"] == 2 for row in db["rows"])


CASES["single"] = single
if __name__ == "__main__":
    main()
